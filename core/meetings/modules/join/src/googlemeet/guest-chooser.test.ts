/**
 * Google Meet guest chooser — a signed-out visitor can land on "Continue as guest" / "Or sign in
 * to join" before the lobby renders its name input. The bot must click the guest choice (never
 * sign-in), then find the name input; a lobby that shows the name input straight away must
 * resolve exactly as before.
 *
 * FIXTURE HONESTY: the chooser DOM below is fabricated from a bot screenshot of the page (button
 * text "Continue as guest", a "Sign in with Google" button under "Or sign in to join", no text
 * input). It runs through jsdom's real CSS engine and XPath; it cannot prove Google's exact markup.
 *
 * No browser, no live meeting, no Google.
 *
 * Run: npx tsx src/googlemeet/guest-chooser.test.ts
 */

import { JSDOM } from 'jsdom';
import { googleContinueAsGuestSelectors, googleNameInputSelectors } from './selectors';
import { resolveGuestNameField } from './join';

let passed = 0, failed = 0;
function assert(cond: boolean, msg: string): void {
  if (cond) { passed++; console.log(`  \x1b[32mPASS\x1b[0m  ${msg}`); }
  else { failed++; console.log(`  \x1b[31mFAIL\x1b[0m  ${msg}`); }
}

const CHOOSER = `<!doctype html><html lang="en"><body>
  <div jscontroller="aB1cD" class="prejoin">
    <button jsname="hw0c9" aria-label="Turn off microphone"><i class="google-material-icons">mic</i></button>
    <button jsname="psRWwc" aria-label="Turn off camera"><i class="google-material-icons">videocam</i></button>
    <button jsname="Qx7uuf" data-guest="1"><span jsname="V67aGc">Continue as guest</span><i class="google-material-icons">arrow_forward</i></button>
    <div class="signin">
      <div>Or sign in to join</div>
      <button jsname="SiGn1n" data-signin="1"><span>Sign in with Google</span></button>
    </div>
  </div>
</body></html>`;

function selectorMatches(doc: Document, selector: string): Element[] {
  if (selector.startsWith('//')) {
    const r = doc.evaluate(selector, doc, null, 7 /* ORDERED_NODE_SNAPSHOT_TYPE */, null);
    const out: Element[] = [];
    for (let i = 0; i < r.snapshotLength; i++) out.push(r.snapshotItem(i) as Element);
    return out;
  }
  const m = /^(.*):has-text\("(.+)"\)$/.exec(selector);
  if (m) {
    const needle = m[2].toLowerCase();
    return Array.from(doc.querySelectorAll(m[1] || '*')).filter((el) =>
      (el.textContent || '').replace(/\s+/g, ' ').trim().toLowerCase().includes(needle));
  }
  return Array.from(doc.querySelectorAll(selector));
}

/** A Playwright-Page stand-in whose visible set the guest click can change. */
function mockPage(visible: Set<string>) {
  const shots: string[] = [];
  const page = {
    shots,
    url: () => 'https://meet.google.com/abc-defg-hij',
    locator: (sel: string) => ({
      first: () => ({
        isVisible: async () => visible.has(sel),
        elementHandle: async () => (visible.has(sel) ? { sel } : null),
      }),
    }),
    waitForTimeout: async (_ms: number) => { await new Promise((r) => setTimeout(r, 1)); },
    screenshot: async (o: { path: string }) => { shots.push(o.path); },
    evaluate: async (_fn: any) => ({ lang: 'en', nav: 'en-US' }),
  };
  return page;
}

(async () => {
  console.log('\n=== 1. The guest selectors name the guest choice, never sign-in ===');
  {
    const doc = new JSDOM(CHOOSER).window.document;
    for (const sel of googleContinueAsGuestSelectors) {
      const hits = selectorMatches(doc, sel);
      assert(hits.every((el) => el.getAttribute('data-guest') === '1'),
        `${sel} matches nothing but the "Continue as guest" control`);
    }
    assert(googleContinueAsGuestSelectors.slice(0, 2).every((sel) => selectorMatches(doc, sel).length === 1),
      'the <button> chooser is matched by the XPath and the button:has-text selectors');
    const divDoc = new JSDOM(CHOOSER.replace(
      /<button jsname="Qx7uuf" data-guest="1">(.*?)<\/button>/,
      '<div role="button" tabindex="0" data-guest="1">$1</div>',
    )).window.document;
    const roleHits = selectorMatches(divDoc, googleContinueAsGuestSelectors[2]);
    assert(roleHits.length === 1 && roleHits[0].getAttribute('data-guest') === '1',
      'a div[role=button] guest choice is matched by the role fallback');
    const anySignIn = googleContinueAsGuestSelectors.some((sel) =>
      selectorMatches(doc, sel).some((el) => el.getAttribute('data-signin') === '1'));
    assert(!anySignIn, 'no guest selector matches "Sign in with Google"');
    const nameOnChooser = googleNameInputSelectors.some((sel) => selectorMatches(doc, sel).length > 0);
    assert(!nameOnChooser, 'no name-input selector matches the chooser (it has no text input)');
  }

  console.log('\n=== 2. Chooser first: click "Continue as guest", then resolve the name input ===');
  {
    const guestSel = googleContinueAsGuestSelectors[0];
    const nameSel = googleNameInputSelectors[0];
    const visible = new Set([guestSel]);
    const page = mockPage(visible);
    const clicked: string[] = [];
    const hit = await resolveGuestNameField(page as any, async (h: any) => {
      clicked.push(h.sel);
      visible.delete(guestSel);
      visible.add(nameSel);
    }, 5000);
    assert(clicked.length === 1 && clicked[0] === guestSel, 'the guest choice is clicked exactly once');
    assert(hit.selector === nameSel, `the name input is returned after the click (via ${hit.selector})`);
    assert(page.shots.some((p) => /guest-chooser/.test(p)), 'a screenshot records the chooser before the click');
  }

  console.log('\n=== 3. No chooser: the name input resolves directly, nothing is clicked ===');
  {
    const nameSel = googleNameInputSelectors[0];
    const page = mockPage(new Set([nameSel]));
    const clicked: string[] = [];
    const hit = await resolveGuestNameField(page as any, async (h: any) => { clicked.push(h.sel); }, 5000);
    assert(hit.selector === nameSel && clicked.length === 0, 'old lobby: name input returned, no guest click');
  }

  console.log('\n=== 4. Name input wins when both are visible (list order) ===');
  {
    const page = mockPage(new Set([googleNameInputSelectors[0], googleContinueAsGuestSelectors[0]]));
    const clicked: string[] = [];
    const hit = await resolveGuestNameField(page as any, async (h: any) => { clicked.push(h.sel); }, 5000);
    assert(hit.selector === googleNameInputSelectors[0] && clicked.length === 0,
      'a visible name input is used; the guest choice is not clicked');
  }

  console.log('\n=== 5. Chooser clicked but no name input follows: loud miss, not a hang ===');
  {
    const guestSel = googleContinueAsGuestSelectors[0];
    const visible = new Set([guestSel]);
    const page = mockPage(visible);
    let message = '';
    try {
      await resolveGuestNameField(page as any, async () => { visible.delete(guestSel); }, 600);
    } catch (e: any) { message = String(e?.message || e); }
    assert(/^Could not locate name input/.test(message), `the miss is reported (${message.slice(0, 60)}…)`);
  }

  console.log(`\n=== summary: ${passed} passed, ${failed} failed ===`);
  process.exit(failed > 0 ? 1 : 0);
})();
