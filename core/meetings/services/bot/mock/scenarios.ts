/**
 * The MOCK BOT scenario library (Lane A · A:V0) — a contract-faithful stand-in for the real bot
 * that lets the BACKEND be validated in isolation (SoC: backend ⊥ worker), at L3, on the real
 * compose stack, with NO browser/STT/GPU. It reuses the bot's REAL `createOrchestrator` + the four
 * REAL adapters (lifecycle-http · transcript-redis · acts-redis · the recording uploader); only the
 * two heavy ports are faked here:
 *
 *   JoinDriver → `fakeJoinDriver`  (returns a scenario verdict instead of driving a browser)
 *   Pipeline   → `fakePipeline`    (publishes scenario transcript.v1 segments instead of capturing)
 *
 * Because the orchestrator + adapters are the real ones, the backend sees prod-identical lifecycle.v1
 * emission, and the mock CANNOT emit off-contract (P5/P16, ARCH §5). A scenario drives one backend
 * behaviour: normal · join-timeout · reject · crash · immediate-stop · continue · speak-ack ·
 * emit-n-segments · slow-join · recording · silence-left-alone · left-alone · evicted · paced ·
 * hindi-lines (fixed Devanagari and Roman Hinglish lines) · hold (stays in `active`, one line every
 * 30 s, until stopped or `hold_s` seconds pass — load tests) · retry (two retry notices, then admitted). Selected by env
 * `MOCK_SCENARIO`, a bot name `mock:<scenario>`, or a `mock=<scenario>` query parameter on the meeting
 * URL (`scenarioFromMeetingUrl`), so a caller that sets neither env nor bot name can still pick one.
 */
import type { AlonenessSource, JoinDriver, JoinOutcome, Pipeline, TranscriptSink } from '../src/ports.js';
import type { CompletionReason, DisclosureOutcome, TranscriptSegment } from '../src/contracts.js';
import type { Invocation } from '../src/config.js';

export type ScenarioName =
  | 'normal' | 'join-timeout' | 'reject' | 'crash' | 'immediate-stop'
  | 'continue' | 'speak-ack' | 'emit-n-segments' | 'slow-join' | 'recording'
  | 'silence-left-alone' | 'left-alone' | 'evicted' | 'paced' | 'hindi-lines' | 'hold' | 'retry';

export interface Scenario {
  name: ScenarioName;
  /** the join+admission verdict the FakeJoinDriver returns. */
  join: JoinOutcome;
  /** how long the driver stalls in awaiting_admission before resolving (slow-join). */
  joinDelayMs?: number;
  /** retry notices the driver reports before it reaches the lobby, each followed by `retryGapMs`
   *  (the real driver's join retries, `join-retry.ts`). */
  retries?: number;
  retryGapMs?: number;
  /** transcript.v1 segments published during the active phase. `Infinity` keeps publishing until
   *  the run ends, and then `endAfterMs` counts from the start of the active phase instead. */
  segments?: number;
  /** fixed texts for the published segments, in order (else `mock utterance N`). */
  lines?: readonly string[];
  /** the pause between two published segments (default 50 ms). */
  segmentGapMs?: number;
  /** pipeline.start throws → the orchestrator drives to failed(stage=active) (crash). */
  crashOnStart?: boolean;
  /** upload one recording chunk to the backend during the active phase (recording leg). */
  recording?: boolean;
  /** self-end the active phase after N ms → completed(stopped). undefined ⇒ wait for the backend
   *  (an acts.v1 `leave` on DELETE /bots, or SIGTERM) — the immediate-stop path. */
  endAfterMs?: number;
  /** Use the real silence AlonenessSource instead of a no-op source. */
  silenceAlone?: boolean;
  /** Report the bot alone N ms into the active phase → completed(left_alone). */
  aloneAfterMs?: number;
  /** A participant removes the bot N ms into the active phase → completed(evicted). */
  evictAfterMs?: number;
  /** The chat-disclosure outcome reported after admission when the invocation carries a
   *  `disclosure` (the real reporting path, disclosure.ts, with a fake sender). */
  disclosure?: DisclosureOutcome['channel'];
}

/** The `hindi-lines` meeting: Hinglish as the platform emits it, Devanagari and Roman mixed. */
export const HINDI_LINES: readonly string[] = [
  'कल की मीटिंग में deadline तय हुई',
  'क्या हम Friday तक ship कर सकते हैं',
  'ठीक है, मैं report भेज दूँगा',
  'haan, budget ka kya scene hai?',
  'बजट अभी pending है, सोमवार तक confirm करेंगे',
  'ok, phir milte hain',
];

/** `hold`'s duration: `hold_s` on the meeting URL, in seconds, clamped to this range. */
export const HOLD_DEFAULT_S = 600;
export const HOLD_MIN_S = 60;
export const HOLD_MAX_S = 7200;

/** The scenario registry. Live timings; the fidelity test overrides them to run in milliseconds. */
export const SCENARIOS: Record<ScenarioName, Scenario> = {
  'normal':          { name: 'normal',          join: 'admitted', segments: 3, recording: true, endAfterMs: 1500, disclosure: 'chat' },
  'emit-n-segments': { name: 'emit-n-segments', join: 'admitted', segments: 12,                 endAfterMs: 1500 },
  'slow-join':       { name: 'slow-join',       join: 'admitted', segments: 1, joinDelayMs: 1500, endAfterMs: 1000 },
  'recording':       { name: 'recording',       join: 'admitted', segments: 1, recording: true, endAfterMs: 1000 },
  'speak-ack':       { name: 'speak-ack',       join: 'admitted', segments: 1,                  endAfterMs: 2500 },
  'continue':        { name: 'continue',        join: 'admitted', segments: 2, recording: true, endAfterMs: 1200 },
  'immediate-stop':  { name: 'immediate-stop',  join: 'admitted' /* no endAfterMs → backend drives the stop */ },
  'join-timeout':    { name: 'join-timeout',    join: 'timeout' },
  'reject':          { name: 'reject',          join: 'rejected' },
  'crash':           { name: 'crash',           join: 'admitted', crashOnStart: true },
  'silence-left-alone': { name: 'silence-left-alone', join: 'admitted', silenceAlone: true },
  'left-alone':      { name: 'left-alone',      join: 'admitted', segments: 1, aloneAfterMs: 1500, disclosure: 'chat' },
  'evicted':         { name: 'evicted',         join: 'admitted', segments: 1, evictAfterMs: 1500, disclosure: 'chat' },
  // At human pace, for watching a meeting in a browser: 12 s in the lobby, then 8 lines 1.5 s apart.
  'paced':           { name: 'paced',           join: 'admitted', joinDelayMs: 12000, segments: 8, segmentGapMs: 1500, endAfterMs: 2000, disclosure: 'chat' },
  // A Hindi/Hinglish meeting: the fixed HINDI_LINES and one recording chunk, then the same end as emit-n-segments.
  'hindi-lines':     { name: 'hindi-lines',     join: 'admitted', segments: HINDI_LINES.length, lines: HINDI_LINES, recording: true, endAfterMs: 1500 },
  // Load tests: stays in `active` (andai: `recording`) with one line every 30 s until the backend
  // stops it or `hold_s` seconds pass (holdSecondsFromMeetingUrl; main.ts sets endAfterMs from it).
  'hold':            { name: 'hold',            join: 'admitted', segments: Infinity, segmentGapMs: 30000, endAfterMs: HOLD_DEFAULT_S * 1000 },
  // The platform refuses the first two tries: two retry notices 10 s apart, then the paced meeting.
  'retry':           { name: 'retry',           join: 'admitted', retries: 2, retryGapMs: 10000, joinDelayMs: 3000, segments: 3, segmentGapMs: 1500, endAfterMs: 2000 },
};

export function getScenario(name: string | undefined): Scenario {
  const s = SCENARIOS[(name ?? 'normal') as ScenarioName];
  if (!s) throw new Error(`mock: unknown MOCK_SCENARIO "${name}" — one of: ${Object.keys(SCENARIOS).join(', ')}`);
  return s;
}

/** The scenario a meeting URL names in its `mock` query parameter, or `undefined` (no URL, no
 *  parameter, or not a URL). Only the name is read; the rest of the URL is never logged. */
export function scenarioFromMeetingUrl(meetingUrl: string | null | undefined): string | undefined {
  if (!meetingUrl) return undefined;
  try {
    const value = new URL(meetingUrl).searchParams.get('mock');
    return value ? value : undefined;
  } catch {
    return undefined;
  }
}

/** How long a `hold` meeting stays up, in seconds: the URL's `hold_s` clamped to
 *  [HOLD_MIN_S, HOLD_MAX_S], or HOLD_DEFAULT_S when it is absent or not a whole number. */
export function holdSecondsFromMeetingUrl(meetingUrl: string | null | undefined): number {
  if (!meetingUrl) return HOLD_DEFAULT_S;
  let raw: string | null;
  try {
    raw = new URL(meetingUrl).searchParams.get('hold_s');
  } catch {
    return HOLD_DEFAULT_S;
  }
  if (!raw || !/^\d+$/.test(raw)) return HOLD_DEFAULT_S;
  return Math.min(HOLD_MAX_S, Math.max(HOLD_MIN_S, Number(raw)));
}

const delay = (ms: number) => new Promise<void>((r) => setTimeout(r, ms));

/** A transcript.v1-valid segment (the shape the real gmeet/mixed pipeline emits per utterance). */
export function mockSegment(inv: Invocation, i: number, text?: string): TranscriptSegment {
  return {
    segment_id: `${inv.connectionId ?? inv.nativeMeetingId ?? 'sess'}:mock:${i}`,
    speaker: i % 2 === 0 ? 'Speaker A' : 'Speaker B',
    text: text ?? `mock utterance ${i}`,
    start: i * 1.0,
    end: i * 1.0 + 0.8,
    completed: true,
    source: 'glow-bound',
  };
}

export interface JoinOpts { onRemovalRef?: (fire: () => void) => void; joinDelayMs?: number; evictAfterMs?: number; retryGapMs?: number; }

/** FakeJoinDriver — reports the scenario's retry notices (each followed by its pause), then
 *  awaiting_admission, optionally stalls, then returns the scenario verdict (admitted → also reports
 *  active). The real orchestrator turns this into the lifecycle.v1 sequence. */
export function fakeJoinDriver(sc: Scenario, opts: JoinOpts = {}): JoinDriver {
  const stall = opts.joinDelayMs ?? sc.joinDelayMs ?? 0;
  const retries = sc.retries ?? 0;
  const gap = opts.retryGapMs ?? sc.retryGapMs ?? 0;
  return {
    async join(report, onRetry) {
      for (let n = 2; n <= retries + 1; n++) {
        const startsAt = new Date(Date.now() + gap).toISOString();
        await onRetry?.({ attempt: n, max_attempts: retries + 1, cause: 'platform_refused', starts_at: startsAt });
        if (gap) await delay(gap);
      }
      await report('awaiting_admission');
      if (stall) await delay(stall);
      if (sc.join === 'admitted') { await report('active'); return 'admitted'; }
      return sc.join;
    },
    onRemoval(cb) {
      opts.onRemovalRef?.(cb);
      const after = opts.evictAfterMs ?? sc.evictAfterMs;
      const timer = after != null ? setTimeout(cb, after) : null;
      return () => { if (timer) clearTimeout(timer); };
    },
    async leave() { /* best-effort no-op */ },
  };
}

/** FakeAloneness — reports the bot alone `aloneAfterMs` into the active phase (left-alone), or never. */
export function fakeAloneness(sc: Scenario, aloneAfterMs?: number): AlonenessSource {
  const after = aloneAfterMs ?? sc.aloneAfterMs;
  return {
    onAlone(cb) {
      const timer = after != null ? setTimeout(cb, after) : null;
      return () => { if (timer) clearTimeout(timer); };
    },
  };
}

export interface PipelineOpts {
  /** wired to the orchestrator's `stop` at the composition root, so a self-ending scenario completes. */
  endRun?: (reason: CompletionReason) => void;
  /** wired to the recording uploader (main.ts) — POSTs a chunk to the backend. */
  recordChunk?: () => Promise<void>;
  segGapMs?: number;
  endAfterMs?: number;        // overrides sc.endAfterMs (the fidelity test runs fast)
  log?: (m: string) => void;
}

/** FakePipeline — on start() (post-admission), publishes the scenario's transcript.v1 segments through
 *  the REAL transcript sink, optionally uploads a recording chunk, then self-ends (→ stopped) unless the
 *  scenario waits for the backend. `crashOnStart` throws → the orchestrator emits failed(stage=active).
 *  An unbounded stream (`segments: Infinity`) runs until stop(), and its end timer starts with it. */
export function fakePipeline(sc: Scenario, inv: Invocation, transcript: TranscriptSink, opts: PipelineOpts = {}): Pipeline {
  const gap = opts.segGapMs ?? sc.segmentGapMs ?? 50;
  const endAfter = opts.endAfterMs ?? sc.endAfterMs;
  let cancelled = false;
  let endTimer: ReturnType<typeof setTimeout> | undefined;
  let wake: (() => void) | undefined;
  // The pause between segments; stop() cuts it short, so a 30 s gap never outlives the run.
  const sleep = (ms: number) => new Promise<void>((r) => {
    const t = setTimeout(() => { wake = undefined; r(); }, ms);
    wake = () => { clearTimeout(t); wake = undefined; r(); };
  });
  return {
    async start() {
      if (sc.crashOnStart) throw new Error('mock: simulated capture-init failure (crash scenario)');
      const n = sc.segments ?? 0;
      const unbounded = !Number.isFinite(n);
      if (unbounded && endAfter != null) {
        endTimer = setTimeout(() => { if (!cancelled) opts.endRun?.('stopped'); }, endAfter);
      }
      // Run the active-phase work AFTER start() returns (the orchestrator subscribes acts next).
      void (async () => {
        for (let i = 0; i < n && !cancelled; i++) {
          await transcript.publish(mockSegment(inv, i, sc.lines?.[i])).catch((e) => opts.log?.(`mock: publish failed: ${String(e)}`));
          if (gap) await sleep(gap);
        }
        if (sc.recording && opts.recordChunk) await opts.recordChunk().catch((e) => opts.log?.(`mock: recordChunk failed: ${String(e)}`));
        if (!unbounded && endAfter != null) { await delay(endAfter); if (!cancelled) opts.endRun?.('stopped'); }
      })();
    },
    async stop() {
      cancelled = true;
      if (endTimer) clearTimeout(endTimer);
      wake?.();
    },
  };
}

/** FakeChatSender — the scenario's chat outcome, at once (no browser). */
export function fakeChatSender(channel: DisclosureOutcome['channel']): (message: string, timeoutMs: number) => Promise<DisclosureOutcome> {
  return async () => (channel === 'chat'
    ? { channel: 'chat', posted_at: new Date().toISOString() }
    : { channel: 'bot_name_only', detail: 'mock_scenario' });
}
