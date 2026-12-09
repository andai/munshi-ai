/**
 * Trying the join again, in place.
 *
 * Some join failures say nothing about the meeting: Google refusing a knock it may accept a minute
 * later, or a join screen that did not load. For those the bot tries again on the same page, up to
 * `JOIN_ATTEMPTS` times with growing pauses, before the meeting fails. A failure that another try
 * cannot change ends the join at once: a host's denial, a lobby wait that ran out, a signed-out
 * profile, a meeting policy, a link that leads to no meeting.
 *
 * Each retry is announced before its pause (`JoinRetryNotice`, lifecycle.v1 `join_attempt`), so the
 * meeting's page can say the bot is trying again instead of showing a silent "Joining".
 */
import type { JoinAttempt } from './contracts.js';
import type { JoinOutcome, JoinResult, JoinSignals } from './ports.js';

/** Join attempts in all, the first included. */
export const JOIN_ATTEMPTS = 3;
/** The pause before attempt 2, then before attempt 3. */
export const RETRY_PAUSES_MS: readonly number[] = [30_000, 90_000];

/** Why the next attempt is worth making. */
export type RetryCause = JoinAttempt['cause'];

/** lifecycle.v1 `join_attempt`: the attempt about to start, and when. */
export type JoinRetryNotice = JoinAttempt;

/** Google turned the knock away (googlemeet/bot-check.ts, googlemeet/refusal.ts). */
const PLATFORM_REFUSED = 'meet_bot_check_rejected';

/** Text that marks a failure no retry can change (the same words andai-core's status map reads). */
const PERMANENT_MARKERS = [
  // meeting or platform policy
  'teams_join_disabled', 'zoom_requires_rtms', 'blocks automated browser joins', 'captcha',
  // sign-in
  'teams_auth_redirect', 'teams_off_meeting_origin', 'auth_required', 'auth_session_missing',
  'sign in to join', 'requires sign-in',
  // the meeting itself
  'meeting has ended', 'meeting has been ended', 'invalid meeting', 'meeting not found',
  'does not exist', 'not a valid meeting',
  // ours
  'unsupported platform', 'control_plane_unreachable',
];

/** Why a failed attempt deserves another, or null when it does not. */
export function retryCause(outcome: JoinOutcome, detail: string | undefined, signals?: JoinSignals): RetryCause | null {
  const text = (detail ?? '').toLowerCase();
  if (text.includes(PLATFORM_REFUSED)) return 'platform_refused';
  if (outcome !== 'error' || signals?.reachedLobby) return null;
  if (PERMANENT_MARKERS.some((m) => text.includes(m))) return null;
  return 'join_screen_failed';
}

/** One attempt's verdict, or the error it threw. */
export type AttemptResult = { result: JoinResult } | { error: unknown; signals?: JoinSignals };

export interface RetryOptions {
  attempts?: number;
  pausesMs?: readonly number[];
  sleep?: (ms: number) => Promise<void>;
  now?: () => number;
  /** False once the page is gone (the run was stopped): no further attempt is made. */
  canContinue?: () => boolean;
  onRetry?: (notice: JoinRetryNotice) => void | Promise<void>;
  log?: (line: string) => void;
}

const defaultSleep = (ms: number) => new Promise<void>((resolve) => setTimeout(resolve, ms));

/**
 * Run `attempt` until it is admitted, fails for good, or the attempts run out. Returns the last
 * verdict, or throws the last attempt's error, exactly as a single attempt would.
 */
export async function joinWithRetries(
  attempt: (n: number) => Promise<AttemptResult>,
  opts: RetryOptions = {},
): Promise<JoinResult> {
  const attempts = Math.max(1, opts.attempts ?? JOIN_ATTEMPTS);
  const pauses = opts.pausesMs ?? RETRY_PAUSES_MS;
  const sleep = opts.sleep ?? defaultSleep;
  const now = opts.now ?? Date.now;
  const log = opts.log ?? ((line: string) => console.error(line));
  for (let n = 1; ; n++) {
    const got = await attempt(n);
    if ('result' in got && got.result.outcome === 'admitted') return got.result;
    const finish = (): JoinResult => {
      if ('result' in got) return got.result;
      throw got.error;
    };
    const outcome: JoinOutcome = 'result' in got ? got.result.outcome : 'error';
    const detail = 'result' in got ? (got.result.reason ?? got.result.signals?.detail) : String(got.error);
    const signals = 'result' in got ? got.result.signals : got.signals;
    const cause = retryCause(outcome, detail, signals);
    if (n >= attempts || cause === null || (opts.canContinue && !opts.canContinue())) return finish();
    const pause = pauses[Math.min(n - 1, pauses.length - 1)] ?? 0;
    const notice: JoinRetryNotice = {
      attempt: n + 1, max_attempts: attempts, cause, starts_at: new Date(now() + pause).toISOString(),
    };
    log(`[bot] join attempt ${n} of ${attempts} failed (${cause}): ${detail ?? outcome}; trying again in ${Math.round(pause / 1000)}s`);
    try { await opts.onRetry?.(notice); } catch { /* the notice is best-effort; the retry is not */ }
    await sleep(pause);
    if (opts.canContinue && !opts.canContinue()) return finish();
  }
}
