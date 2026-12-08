/**
 * join-retry: which failed join attempts earn another try, and the loop that makes them.
 *
 * Run: tsx src/join-retry.test.ts
 */
import { JOIN_ATTEMPTS, RETRY_PAUSES_MS, joinWithRetries, retryCause, type AttemptResult, type JoinRetryNotice } from './join-retry.js';
import type { JoinResult } from './ports.js';

let passed = 0, failed = 0;
const check = (name: string, cond: boolean, detail?: unknown) => {
  if (cond) { console.log(`  \x1b[32mPASS\x1b[0m  ${name}`); passed++; }
  else { console.log(`  \x1b[31mFAIL\x1b[0m  ${name}${detail === undefined ? '' : ` (got ${JSON.stringify(detail)})`}`); failed++; }
};

const REFUSED = 'meet_bot_check_rejected: Google refused the join request: the Meet page disconnected after "Ask to join" (EndCause 72, HTTP 403) and no one was asked to admit the bot';
const refused: AttemptResult = { result: { outcome: 'rejected', reason: REFUSED, signals: { reachedLobby: false } } };
const admitted: AttemptResult = { result: { outcome: 'admitted' } };

/** A scripted run: each attempt returns the next entry; pauses and notices are recorded. */
async function run(script: AttemptResult[], opts: { canContinue?: () => boolean } = {}) {
  const pauses: number[] = [];
  const notices: JoinRetryNotice[] = [];
  let calls = 0;
  let out: JoinResult | undefined;
  let threw: unknown;
  try {
    out = await joinWithRetries(async () => script[Math.min(calls++, script.length - 1)], {
      sleep: async (ms) => { pauses.push(ms); },
      now: () => Date.parse('2026-12-08T12:00:00Z'),
      onRetry: (n) => { notices.push(n); },
      log: () => {},
      ...opts,
    });
  } catch (e) { threw = e; }
  return { out, threw, calls, pauses, notices };
}

(async () => {
  console.log('\n=== retryCause ===');
  check('Google refused the knock → retry (platform_refused)', retryCause('rejected', REFUSED) === 'platform_refused');
  check('Google bot-check bounce → retry (platform_refused)',
    retryCause('rejected', 'meet_bot_check_rejected: Google turned the guest away (bot check)') === 'platform_refused');
  check('join screen failed before the lobby → retry (join_screen_failed)',
    retryCause('error', 'Error: name input not found within 120000ms', { reachedLobby: false }) === 'join_screen_failed');
  check('a host denial → no retry', retryCause('rejected', 'Bot admission was rejected by meeting admin') === null);
  check('a lobby wait that ran out → no retry', retryCause('timeout', 'still in the waiting room after timeout', { reachedLobby: true }) === null);
  check('a failure after reaching the lobby → no retry',
    retryCause('error', 'no meeting indicators found within timeout', { reachedLobby: true }) === null);
  check('a signed-out profile → no retry', retryCause('auth_missing', 'Browser profile signed out') === null);
  check('Teams kept "Join now" disabled (policy) → no retry',
    retryCause('error', 'teams_join_disabled: Teams kept "Join now" disabled', { reachedLobby: false }) === null);
  check('a link with no meeting → no retry', retryCause('error', 'Meeting not found', { reachedLobby: false }) === null);

  console.log('\n=== joinWithRetries ===');
  {
    const r = await run([admitted]);
    check('admitted on the first try: one attempt, no pause, no notice',
      r.out?.outcome === 'admitted' && r.calls === 1 && r.pauses.length === 0 && r.notices.length === 0, r);
  }
  {
    const r = await run([refused, admitted]);
    check('refused, then admitted: two attempts', r.out?.outcome === 'admitted' && r.calls === 2, r.calls);
    check('…one pause of the first length', r.pauses.length === 1 && r.pauses[0] === RETRY_PAUSES_MS[0], r.pauses);
    check('…announced as attempt 2 of 3, Google refused, starting after the pause',
      r.notices.length === 1 && r.notices[0].attempt === 2 && r.notices[0].max_attempts === JOIN_ATTEMPTS
        && r.notices[0].cause === 'platform_refused'
        && r.notices[0].starts_at === new Date(Date.parse('2026-12-08T12:00:00Z') + RETRY_PAUSES_MS[0]).toISOString(),
      r.notices);
  }
  {
    const r = await run([refused]);
    check('refused every time: three attempts, then the last verdict stands',
      r.calls === JOIN_ATTEMPTS && r.out?.outcome === 'rejected' && r.out?.reason === REFUSED, r);
    check('…growing pauses between them', JSON.stringify(r.pauses) === JSON.stringify(RETRY_PAUSES_MS), r.pauses);
    check('…attempts 2 and 3 announced', r.notices.map((n) => n.attempt).join(',') === '2,3', r.notices);
  }
  {
    const r = await run([{ result: { outcome: 'rejected', reason: 'Bot admission was rejected by meeting admin' } }]);
    check('a host denial ends the join at once', r.calls === 1 && r.notices.length === 0 && r.out?.outcome === 'rejected', r);
  }
  {
    const boom = new Error('page.goto: net::ERR_TIMED_OUT');
    const r = await run([{ error: boom, signals: { reachedLobby: false } }]);
    check('a join screen that keeps failing: three attempts, then the last error is thrown',
      r.calls === JOIN_ATTEMPTS && r.threw === boom && r.notices.every((n) => n.cause === 'join_screen_failed'), r);
  }
  {
    let open = true;
    const r = await run([refused], { canContinue: () => open });
    check('control: with the page open the loop keeps going', r.calls === JOIN_ATTEMPTS, r.calls);
    open = false;
    const r2 = await run([refused], { canContinue: () => open });
    check('a stopped run (page closed) makes no further attempt', r2.calls === 1 && r2.notices.length === 0, r2);
  }

  console.log(`\n=== summary: ${passed} passed, ${failed} failed ===`);
  process.exit(failed > 0 ? 1 : 0);
})();
