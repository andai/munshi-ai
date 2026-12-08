/**
 * Google refusing the knock (refusal.ts): the latch, and the shipped admission wait on the page
 * shape seen live from an Azure VM. After "Ask to join" the page logged a 403 and
 * `DisconnectedError, EndCause = 72`, the host saw no request, and a leftover "Return to home
 * screen" button made the bot believe it was in the waiting room for the whole lobby budget.
 *
 * Run: npx tsx src/googlemeet/refusal.test.ts
 */
import { AdmissionError } from '../shared/admission';
import { resetEscalation } from '../shared/escalation';
import { waitForGoogleMeetingAdmission } from './admission';
import {
  MEET_REFUSAL_SETTLE_MS,
  attachMeetRefusalWatch,
  meetRefusalSeen,
  noteMeetPageMessage,
  resetMeetRefusal,
  settledMeetRefusal,
} from './refusal';

const DISCONNECT =
  '[page-fault] error: CustomError: Error in protected function: DisconnectedError, EndCause = 72, StartupCode = 200';
const HTTP_403 = 'Failed to load resource: the server responded with a status of 403 ()';

/** The admission detectors' page surface; `visible` = selectors that resolve visible. */
function mockPage(visible: string[]): any {
  const handlers: Record<string, ((x: any) => void)[]> = {};
  return {
    on: (ev: string, fn: (x: any) => void) => { (handlers[ev] ??= []).push(fn); },
    emit: (ev: string, x: any) => (handlers[ev] ?? []).forEach((fn) => fn(x)),
    locator: (sel: string) => ({
      first: () => ({ isVisible: async () => visible.includes(sel), getAttribute: async () => null }),
      nth: () => ({ isVisible: async () => false, boundingBox: async () => null, getAttribute: async () => null }),
      count: async () => (visible.includes(sel) ? 1 : 0),
      evaluateAll: async () => [],
    }),
    mouse: { move: async () => {} },
    url: () => 'https://meet.google.com/abc-defg-hij',
    screenshot: async () => {},
    // Yield a macrotask so a wait that never concludes cannot starve the test's watchdog timer.
    waitForTimeout: (_ms: number) => new Promise((r) => setTimeout(r, 0)),
    frames: () => [{ url: () => 'https://meet.google.com/' }],
  };
}

let passed = 0, failed = 0;
function check(name: string, ok: boolean, detail?: unknown) {
  if (ok) { console.log(`  \x1b[32mPASS\x1b[0m  ${name}`); passed++; }
  else { console.log(`  \x1b[31mFAIL\x1b[0m  ${name}${detail === undefined ? '' : ` (got ${String(detail)})`}`); failed++; }
}

async function outcomeOf(run: Promise<unknown>, watchdogMs = 5_000): Promise<{ kind: string; message?: string }> {
  const watchdog = new Promise<{ kind: string }>((resolve) => {
    const t = setTimeout(() => resolve({ kind: 'NO-VERDICT' }), watchdogMs);
    (t as any).unref?.();
  });
  return Promise.race([
    run.then(
      () => ({ kind: 'admitted' }),
      (e: any) => (e instanceof AdmissionError ? { kind: `AdmissionError:${e.outcome}`, message: e.message } : { kind: `Error:${e.message}` }),
    ),
    watchdog,
  ]);
}

/** Latch the refusal as if it happened `agoMs` ago. */
function refusedAgo(page: any, agoMs: number, with403 = true) {
  if (with403) noteMeetPageMessage(page, HTTP_403);
  noteMeetPageMessage(page, DISCONNECT, () => Date.now() - agoMs);
}

(async () => {
  console.log('\n=== the latch ===');
  {
    const page = mockPage([]);
    attachMeetRefusalWatch(page);
    check('nothing seen → not refused', !meetRefusalSeen(page) && settledMeetRefusal(page) === null);
    page.emit('console', { text: () => HTTP_403 });
    check('a 403 alone is not a refusal', !meetRefusalSeen(page));
    page.emit('pageerror', { name: 'CustomError', message: 'Error in protected function: DisconnectedError, EndCause = 72, StartupCode = 200' });
    check('the Meet disconnect (pageerror) latches', meetRefusalSeen(page));
    check('…but does not decide before it settles', settledMeetRefusal(page) === null);
    const later = settledMeetRefusal(page, () => Date.now() + MEET_REFUSAL_SETTLE_MS);
    check('settled: the reason names the disconnect and the 403', !!later && /EndCause 72, HTTP 403/.test(later), later);
    resetMeetRefusal(page);
    check('a new attempt starts with a clear latch', !meetRefusalSeen(page));
    page.emit('console', { text: () => DISCONNECT });
    check('the disconnect through the console latches too', meetRefusalSeen(page));
  }
  {
    const page: any = { on: undefined };
    let threw = false;
    try { attachMeetRefusalWatch(page); } catch { threw = true; }
    check('a page without events (test double) is tolerated', !threw && !meetRefusalSeen(page));
  }

  console.log('\n=== the shipped admission wait ===');
  {
    // The live page: a leftover lobby button and the Meet client's disconnect.
    resetEscalation();
    const page = mockPage(['button:has-text("Return to home screen")']);
    refusedAgo(page, MEET_REFUSAL_SETTLE_MS + 1);
    const got = await outcomeOf(waitForGoogleMeetingAdmission(page, 600_000, {} as any));
    check('refused knock + leftover lobby button → denial within the poll, not a 10-minute wait',
      got.kind === 'AdmissionError:denial', got.kind);
    check('…carrying the bot-check reason code andai maps to blocked_by_policy',
      !!got.message?.startsWith('meet_bot_check_rejected: Google refused the join request'), got.message);
  }
  {
    // The host's own denial copy wins over the disconnect that may come with it.
    resetEscalation();
    const page = mockPage(['text=Asking to be let in', 'text=denied your request']);
    refusedAgo(page, MEET_REFUSAL_SETTLE_MS + 1);
    const got = await outcomeOf(waitForGoogleMeetingAdmission(page, 600_000, {} as any));
    check('host denial copy + disconnect → still a host denial',
      got.kind === 'AdmissionError:denial' && !got.message?.includes('meet_bot_check_rejected'), got.message);
  }
  {
    // Control: a real waiting room with no disconnect keeps waiting (the watchdog fires).
    resetEscalation();
    const page = mockPage(['text=Asking to be let in']);
    const got = await outcomeOf(waitForGoogleMeetingAdmission(page, 600_000, {} as any), 1_500);
    check('a real waiting room without a disconnect keeps waiting', got.kind === 'NO-VERDICT', got.kind);
  }

  console.log(`\n=== summary: ${passed} passed, ${failed} failed ===`);
  process.exit(failed > 0 ? 1 : 0);
})();
