/**
 * Google Meet bot-check bounce (F-3): when Google's check turns a guest away it navigates the tab
 * off `meet.google.com` to a Google marketing or sign-up page. That page has a text box the name
 * selectors match, so the bot used to type its name into Google's page and fail 60 s later as a UI
 * change. The detector must fire on that bounce and on nothing that is a Meet page.
 *
 * Pages are synthetic jsdom documents (no browser, no Google, no live meeting); the join flow runs
 * joinGoogleMeeting itself against a Playwright-Page stand-in backed by those documents.
 *
 * Run: npx tsx src/googlemeet/bot-check.test.ts
 */

import { JSDOM } from 'jsdom';

import { setHooks } from '../_host';
import { AdmissionError } from '../shared/admission';
import { MEET_BOT_CHECK_REASON, detectMeetBotCheckBounce, isMeetBotCheckBounceUrl } from './bot-check';
import { joinGoogleMeeting } from './join';

let passed = 0, failed = 0;
function check(name: string, ok: boolean, detail = '') {
  if (ok) { console.log(`  \x1b[32mPASS\x1b[0m  ${name}`); passed++; }
  else { console.log(`  \x1b[31mFAIL\x1b[0m  ${name}${detail ? ` — ${detail}` : ''}`); failed++; }
}

// ─── synthetic pages ──────────────────────────────────────────────────────────────────────────────

type Stage = { url: string; html: string };

const MEET = 'https://meet.google.com/abc-defg-hij';

const INTERSTITIAL: Stage = {
  url: MEET,
  html: '<div role="status"><p>Getting ready…</p><p>System info will be sent to Google.</p></div>',
};
const GUEST_LOBBY: Stage = {
  url: MEET,
  html: `<div jscontroller="lobby"><h1>What's your name?</h1>
           <input jsname="name" type="text" aria-label="Your name" placeholder="Your name">
           <button jsname="ask"><span>Ask to join</span></button></div>`,
};
const SIGNED_OUT_LOBBY: Stage = {
  url: MEET,
  html: `<div jscontroller="lobby"><p>Ready to join?</p><a href="#">Sign in</a>
           <input type="text" aria-label="Your name">
           <button jsname="ask"><span>Ask to join</span></button></div>`,
};
const IN_CALL: Stage = {
  url: MEET,
  html: '<div jscontroller="call"><button aria-label="Leave call"><i>call_end</i></button></div>',
};
const MARKETING: Stage = {
  url: 'https://workspace.google.com/products/meet/',
  html: `<header><h1>Google Meet</h1><a href="#">Try Meet</a></header>
           <form><input jsname="email" type="text" placeholder="Enter your name or email"><button>Join</button></form>`,
};

/** The element a Playwright selector would resolve on this document (xpath, `:has-text`, CSS). */
function resolve(doc: Document, sel: string): Element | null {
  try {
    if (sel.startsWith('//')) {
      const win = doc.defaultView as any;
      const hit = doc.evaluate(sel, doc, null, win.XPathResult.FIRST_ORDERED_NODE_TYPE, null);
      return hit.singleNodeValue as Element | null;
    }
    const hasText = /^(.*):has-text\("([^"]*)"\)$/.exec(sel);
    if (hasText) {
      return Array.from(doc.querySelectorAll(hasText[1] || '*')).find(
        (el) => (el.textContent || '').includes(hasText[2]),
      ) ?? null;
    }
    return doc.querySelector(sel);
  } catch {
    return null; // a selector jsdom cannot parse resolves nothing, as an unmatched one would
  }
}

/** A Page stand-in that shows `stages[0]`, then moves to the next stage after `pollsPerStage`
 *  waits — a navigation the page does by itself, like Google's bounce after "Getting ready…". */
function stagedPage(stages: Stage[], pollsPerStage = 3) {
  let index = 0;
  let polls = 0;
  const docs = stages.map((s) => new JSDOM(`<!doctype html><html><body>${s.html}</body></html>`, { url: s.url }));
  const current = () => docs[index].window.document;
  const fills: string[] = [];
  const clicks: string[] = [];
  const handle = (sel: string) => ({ click: async () => { clicks.push(sel); }, isVisible: async () => true });
  const page: any = {
    fills,
    clicks,
    goto: async () => {},
    bringToFront: async () => {},
    screenshot: async () => {},
    waitForTimeout: async (ms: number) => {
      clock.advance(ms);
      polls++;
      if (polls >= pollsPerStage && index < stages.length - 1) { index++; polls = 0; }
    },
    fill: async (sel: string, text: string) => {
      if (!resolve(current(), sel)) throw new Error(`fill: ${sel} not on page`);
      fills.push(`${new URL(page.url()).host}:${text}`);
    },
    url: () => docs[index].window.location.href,
    evaluate: async () => ({ lang: 'en', nav: 'en-US' }),
    evaluateHandle: async () => ({
      getProperty: async (k: string) => ({ jsonValue: async () => (k === 'labels' ? [] : null), asElement: () => null }),
      dispose: async () => {},
    }),
    waitForSelector: async (sel: string) => {
      if (resolve(current(), sel)) return handle(sel);
      throw new Error(`waitForSelector: ${sel} not on page`);
    },
    locator: (sel: string) => ({
      first: () => ({
        isVisible: async () => resolve(current(), sel) !== null,
        elementHandle: async () => (resolve(current(), sel) ? handle(sel) : null),
      }),
    }),
  };
  return page;
}

/** Waits advance a virtual clock, so the join flow's 60–120 s selector budgets run instantly. */
const realNow = Date.now;
const clock = {
  offset: 0,
  advance(ms: number) { this.offset += ms; },
  install() { this.offset = 0; Date.now = () => realNow() + this.offset; },
  restore() { Date.now = realNow; },
};

const config = { platform: 'google_meet', uiInteractionMode: 'synthetic' } as any;

async function runJoin(page: any) {
  const states: { state: string; detail?: any }[] = [];
  setHooks({ onState: (state, detail) => { states.push({ state, detail }); } });
  clock.install();
  try {
    const error = await joinGoogleMeeting(page, MEET, 'munshi.ai (recording)', config).then(() => null, (e: unknown) => e);
    return { error, states };
  } finally {
    clock.restore();
    setHooks({});
  }
}

function pageAt(stage: Stage) {
  return stagedPage([stage]);
}

// ─── the detector ─────────────────────────────────────────────────────────────────────────────────

(async () => {
  console.log('\n=== F-3 — bounce detected only off meet.google.com ===');
  check('Google marketing page with a text box → detected', (await detectMeetBotCheckBounce(pageAt(MARKETING))) !== null);
  for (const url of [
    'https://workspace.google.com/intl/en_in/products/meet/',
    'https://workspace.google.com/',
    'https://www.google.com/products/meet/',
    'https://accounts.google.com/signup/v2/createaccount?flowName=GlifWebSignIn',
  ]) {
    check(`bounce URL ${url} → detected`, isMeetBotCheckBounceUrl(url));
  }
  check('"Getting ready…" interstitial on meet.google.com → not detected (wait)',
    (await detectMeetBotCheckBounce(pageAt(INTERSTITIAL))) === null);
  check('normal guest lobby → not detected', (await detectMeetBotCheckBounce(pageAt(GUEST_LOBBY))) === null);
  check('signed-out lobby → not detected', (await detectMeetBotCheckBounce(pageAt(SIGNED_OUT_LOBBY))) === null);
  check('in-call page → not detected', (await detectMeetBotCheckBounce(pageAt(IN_CALL))) === null);
  for (const url of [
    'https://meet.google.com/abc-defg-hij?hl=en',
    'https://meet.google.com/landing',
    'https://meet.google.com/products/meet/',
    'https://accounts.google.com/ServiceLogin?continue=https%3A%2F%2Fmeet.google.com%2Fabc-defg-hij',
    'https://notgoogle.example.test/products/meet/',
    'https://google.com.example.test/products/meet/',
    'https://evilgoogle.com/products/meet/',
    'not a url',
  ]) {
    check(`URL ${url} → not detected`, !isMeetBotCheckBounceUrl(url));
  }

  console.log('\n=== F-3 — the join flow never types into the bounce page ===');
  {
    const page = stagedPage([INTERSTITIAL, MARKETING]);
    const { error, states } = await runJoin(page);
    check('bounce after "Getting ready…" → AdmissionError("denial")',
      error instanceof AdmissionError && error.outcome === 'denial',
      `got ${error ? (error as Error).name + ': ' + (error as Error).message : 'RESOLVED'}`);
    check('…its message starts with meet_bot_check_rejected',
      error instanceof Error && error.message.startsWith(`${MEET_BOT_CHECK_REASON}:`), String(error));
    check('…nothing was typed into the page', page.fills.length === 0, `fills: ${page.fills}`);
    check('…nothing was clicked', page.clicks.length === 0, `clicks: ${page.clicks}`);
    const blocked = states.find((s) => s.state === 'blocked');
    check('…the blocked state carries reason meet_bot_check_rejected',
      blocked?.detail?.reason === MEET_BOT_CHECK_REASON, JSON.stringify(states));
  }
  {
    const page = stagedPage([MARKETING]);
    const { error } = await runJoin(page);
    check('bounce already at navigation → denial, nothing typed',
      error instanceof AdmissionError && error.outcome === 'denial' && page.fills.length === 0,
      `error=${String(error)} fills=${page.fills}`);
  }
  {
    const page = stagedPage([INTERSTITIAL, GUEST_LOBBY]);
    const { error, states } = await runJoin(page);
    check('interstitial then a normal guest lobby → join proceeds', error === null, String(error));
    check('…the name was typed on meet.google.com', page.fills.length === 1 && page.fills[0] === 'meet.google.com:munshi.ai (recording)',
      `fills: ${page.fills}`);
    check('…and no blocked state', !states.some((s) => s.state === 'blocked'), JSON.stringify(states));
  }

  console.log(`\n${passed} passed, ${failed} failed`);
  if (failed > 0) process.exit(1);
})();
