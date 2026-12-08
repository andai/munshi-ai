import type { Page } from "playwright";

/**
 * Google refusing a knock without a lobby.
 *
 * When Google will not let a guest knock (seen from datacenter egress), "Ask to join" is followed
 * within seconds by the Meet client failing its connection: an uncaught
 * `DisconnectedError, EndCause = <n>` in the page, usually next to a resource that answered 403.
 * The host is never asked. The page that remains can still match a waiting-room selector, so
 * without this signal the bot sits out its whole lobby budget and the meeting ends as a lobby
 * timeout ("nobody let the bot in"), which is not what happened.
 *
 * The watch is a latch on the page object, fed by Playwright page events (the same shape as
 * jitsi's members-only latch). `join.ts` attaches it before navigation and clears it at the start
 * of every join attempt; `admission.ts` reads it while waiting for admission. A host denial renders
 * its own copy, which `admission.ts` checks first; the latch only decides once it has been set for
 * `MEET_REFUSAL_SETTLE_MS`, so denial copy that renders just after the disconnect still wins.
 */

/** The Meet client's fatal connection error. */
const DISCONNECT_RE = /DisconnectedError,\s*EndCause\s*=\s*(\d+)/;
/** Chromium's console line for a resource that answered 403. */
const HTTP_403_RE = /status of 403\b/;

/** How long the latch must have been set before it decides the attempt. */
export const MEET_REFUSAL_SETTLE_MS = 3_000;

interface RefusalLatch {
  at?: number;
  endCause?: string;
  saw403: boolean;
}

type WatchedPage = Page & { __munshiMeetRefusal?: RefusalLatch; __munshiMeetRefusalWatch?: boolean };

function latchOf(page: Page): RefusalLatch | undefined {
  return (page as WatchedPage).__munshiMeetRefusal;
}

/** Record one page message against the latch. Exported for tests. */
export function noteMeetPageMessage(page: Page, text: string, now: () => number = Date.now): void {
  const p = page as WatchedPage;
  const latch = p.__munshiMeetRefusal ?? (p.__munshiMeetRefusal = { saw403: false });
  if (HTTP_403_RE.test(text)) latch.saw403 = true;
  const m = DISCONNECT_RE.exec(text);
  if (m && latch.at === undefined) {
    latch.at = now();
    latch.endCause = m[1];
  }
}

/** Start watching `page` (idempotent). */
export function attachMeetRefusalWatch(page: Page, now: () => number = Date.now): void {
  const p = page as WatchedPage;
  if (p.__munshiMeetRefusalWatch || typeof page.on !== "function") return;
  p.__munshiMeetRefusalWatch = true;
  p.__munshiMeetRefusal = { saw403: false };
  page.on("pageerror", (err) => {
    try { noteMeetPageMessage(page, `${err?.name ?? ""}: ${err?.message ?? ""} ${err?.stack ?? ""}`, now); } catch { /* never breaks the join */ }
  });
  page.on("console", (msg) => {
    try { noteMeetPageMessage(page, msg.text(), now); } catch { /* never breaks the join */ }
  });
}

/** Forget anything seen so far: a new join attempt starts clean. */
export function resetMeetRefusal(page: Page): void {
  const p = page as WatchedPage;
  if (p.__munshiMeetRefusal) p.__munshiMeetRefusal = { saw403: false };
}

/** True as soon as the Meet client has reported the fatal disconnect on this attempt. */
export function meetRefusalSeen(page: Page): boolean {
  return latchOf(page)?.at !== undefined;
}

/**
 * The refusal, once it has settled: the reason text for the attempt's failure, or null while
 * nothing was seen or the disconnect is too recent to rule out a host denial.
 */
export function settledMeetRefusal(page: Page, now: () => number = Date.now): string | null {
  const latch = latchOf(page);
  if (latch?.at === undefined || now() - latch.at < MEET_REFUSAL_SETTLE_MS) return null;
  const http = latch.saw403 ? ", HTTP 403" : "";
  return `Google refused the join request: the Meet page disconnected after "Ask to join" ` +
    `(EndCause ${latch.endCause}${http}) and no one was asked to admit the bot`;
}
