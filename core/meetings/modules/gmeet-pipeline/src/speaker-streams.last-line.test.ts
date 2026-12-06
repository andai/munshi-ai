/**
 * Regression — a speaker's last line is emitted soon after they stop speaking.
 *
 * Google Meet's capture drops near-silent frames, so when a speaker stops, their channel stops
 * receiving audio. The lane closes a turn only when that channel's NEXT audio arrives, so the
 * stream's unconfirmed tail waits for the manager's own timer. When less than `minAudioDuration` of
 * it is left after the last confirmation, nothing submits it until the idle timeout (15 s), and the
 * last line reaches the transcript ≥ 15 s after speech end. `speechEndFlushSec` (default 3 s)
 * submits that tail as final once after a short silence; the 15 s idle reset stays as housekeeping.
 *
 * Model-free and wall-clock-free: an injected clock drives `Date.now`, `setInterval` and `setTimeout`,
 * and a mock transcribe answers one word per second of speech (the second's index is carried in the
 * audio level), so LocalAgreement confirms leading words and leaves a short tail, as Whisper does.
 *
 *   tsx src/speaker-streams.last-line.test.ts
 */
import { createGmeetPipeline } from './gmeet-pipeline.js';
import { SpeakerStreamManager, type SpeakerStreamManagerConfig } from './speaker-streams.js';
import { setLogger } from './log.js';
import type { TranscriptSegment } from './contracts/transcript-v1.js';

let checks = 0;
function ok(cond: boolean, msg: string): void {
  if (!cond) throw new Error(`assertion failed: ${msg}`);
  console.log(`  ✅ ${msg}`);
  checks++;
}

const logs: { at: number; line: string }[] = [];

// ── The injected clock ───────────────────────────────────────────────────────────────────────
const T0 = 1_800_000_000_000;
let now = T0;
interface Timer { id: number; every: number; next: number; fn: () => void; repeat: boolean }
const timers = new Map<number, Timer>();
let nextId = 1;
const realNow = Date.now;
const realSetInterval = globalThis.setInterval;
const realClearInterval = globalThis.clearInterval;
const realSetTimeout = globalThis.setTimeout;
const realClearTimeout = globalThis.clearTimeout;
const g = globalThis as unknown as Record<string, unknown>;
Date.now = () => now;
const schedule = (repeat: boolean) => (fn: () => void, ms: number) => {
  const t: Timer = { id: nextId++, every: Math.max(1, ms), next: now + Math.max(1, ms), fn, repeat };
  timers.set(t.id, t);
  return { id: t.id, unref() { /* virtual */ } };
};
const cancel = (h: { id: number } | undefined) => { if (h) timers.delete(h.id); };
g.setInterval = schedule(true);
g.setTimeout = schedule(false);
g.clearInterval = cancel;
g.clearTimeout = cancel;
setLogger((m) => { logs.push({ at: now, line: String(m) }); });

const settle = async () => { for (let i = 0; i < 5; i++) await new Promise<void>((r) => setImmediate(r)); };

/** Run every timer due up to `t` in time order, letting each callback's promises settle. */
async function advanceTo(t: number): Promise<void> {
  for (;;) {
    let due: Timer | undefined;
    for (const x of timers.values()) if (x.next <= t && (!due || x.next < due.next || (x.next === due.next && x.id < due.id))) due = x;
    if (!due) break;
    now = due.next;
    if (due.repeat) due.next += due.every; else timers.delete(due.id);
    due.fn();
    await settle();
  }
  now = t;
  await settle();
}

// ── Synthetic speech and a mock Whisper ──────────────────────────────────────────────────────
const SR = 16000;
const FRAME = 4096;                                   // one capture frame, 256 ms
const FRAME_MS = (FRAME / SR) * 1000;
const level = (second: number) => 0.05 + 0.01 * second;

/** Frames of `seconds` of speech whose sample i carries the level of second floor((offset+i)/SR). */
function speechFrames(seconds: number, offsetSamples = 0): Float32Array[] {
  const total = Math.round(seconds * SR);
  const frames: Float32Array[] = [];
  for (let s = 0; s < total; s += FRAME) {
    const f = new Float32Array(Math.min(FRAME, total - s));
    for (let i = 0; i < f.length; i++) f[i] = level(Math.floor((offsetSamples + s + i) / SR));
    frames.push(f);
  }
  return frames;
}

/** The words heard in a window: one per second of speech that has at least half a second of audio
 *  in it, `utterance<second>` (long enough for the hallucination filter's one-short-word rule). */
function wordsIn(pcm: Float32Array) {
  const words: { text: string; start: number; end: number }[] = [];
  for (let b = 0; b < pcm.length; b += SR) {
    const end = Math.min(b + SR, pcm.length);
    if (end - b < SR / 2) break;
    words.push({ text: `utterance${Math.round((pcm[b] - 0.05) / 0.01)}`, start: b / SR, end: end / SR });
  }
  return words;
}

/** One Whisper segment per word, as Whisper splits a growing window. */
function perSecondWhisper(pcm: Float32Array) {
  const segments = wordsIn(pcm);
  return { text: segments.map((s) => s.text).join(' '), segments, language: 'en' };
}

/** The whole window as ONE growing segment (the counting shape): confirms only on identical text. */
function wholeWindowWhisper(pcm: Float32Array) {
  const text = wordsIn(pcm).map((w) => w.text).join(' ');
  return { text, segments: [{ text, start: 0, end: pcm.length / SR }], language: 'en' };
}

/** How many words `seconds` of speech holds for the mock. */
const heard = (seconds: number) => Math.floor(seconds) + (seconds % 1 >= 0.5 ? 1 : 0);

const wordsOf = (texts: string[]) => texts.join(' ').split(/\s+/).filter(Boolean);
const range = (n: number) => Array.from({ length: n }, (_, k) => `utterance${k}`);

// ── Scenario: one speaker on the Meet lane speaks, then their channel goes quiet ──────────────
async function lastLineLag(config: SpeakerStreamManagerConfig | undefined, seconds: number) {
  timers.clear();
  logs.length = 0;
  now = T0;
  const emitted: { at: number; seg: TranscriptSegment }[] = [];
  const lane = createGmeetPipeline({
    transcribe: async (pcm) => perSecondWhisper(pcm),
    sink: { segment: (seg) => { emitted.push({ at: now, seg }); }, finalize: async () => { /* */ } },
    config,
  });
  const start = T0 + 500;
  const frames = speechFrames(seconds);
  let fedUntil = start;
  for (const [k, f] of frames.entries()) {
    fedUntil = start + k * FRAME_MS;
    await advanceTo(fedUntil);
    lane.feedAudio(0, 'Alice', f, fedUntil);
  }
  const speechEnd = fedUntil + (frames.at(-1)!.length / SR) * 1000;
  await advanceTo(speechEnd + 30_000);               // the channel stays quiet; nothing else happens
  const finals = emitted.filter((e) => e.seg.completed);
  const lastWord = `utterance${heard(seconds) - 1}`;
  const last = finals.find((e) => e.seg.text.split(/\s+/).includes(lastWord));
  const lagS = last ? (last.at - speechEnd) / 1000 : Infinity;
  const timeline = [...finals.map((e) => `${((e.at - speechEnd) / 1000).toFixed(1)}s "${e.seg.text}"`),
    ...logs.filter((l) => /Idle|Speech-end/.test(l.line)).map((l) => `${((l.at - speechEnd) / 1000).toFixed(1)}s ${l.line}`)];
  await lane.dispose();
  return { lagS, words: wordsOf(finals.map((e) => e.seg.text)), timeline };
}

const SPEECH_S = 7.5;   // leaves a 1.5 s unconfirmed tail after the last LocalAgreement confirm

{
  // The cause, reproduced: with the speech-end flush at the idle timeout (the behaviour before
  // `speechEndFlushSec`), only the 15 s idle path ever submits the tail.
  const before = await lastLineLag({ speechEndFlushSec: 15 }, SPEECH_S);
  console.log('  timeline (flush at 15 s):\n    ' + before.timeline.join('\n    '));
  ok(before.lagS >= 15, `the tail waits for the 15 s idle path when nothing flushes it earlier (lag ${before.lagS.toFixed(1)} s)`);
  ok(before.timeline.some((t) => t.includes('Idle submit')), 'the late emit comes from the idle submit');
  ok(JSON.stringify(before.words) === JSON.stringify(range(8)), `every word arrives once, in order (${before.words.join(' ')})`);

  const after = await lastLineLag(undefined, SPEECH_S);
  console.log('  timeline (default):\n    ' + after.timeline.join('\n    '));
  ok(after.lagS <= 5, `the last line is emitted within 5 s of speech end (lag ${after.lagS.toFixed(1)} s)`);
  ok(JSON.stringify(after.words) === JSON.stringify(before.words), 'the same words in the same order as before: only the tail is earlier');
}

{
  // Other speech lengths: whatever tail is left, it is emitted within 5 s and no word is lost.
  for (const seconds of [3.6, 5.0, 6.0, 9.7, 12.5]) {
    const r = await lastLineLag(undefined, seconds);
    ok(r.lagS <= 5 && JSON.stringify(r.words) === JSON.stringify(range(heard(seconds))),
      `${seconds} s of speech: last line within 5 s (lag ${r.lagS.toFixed(1)} s), all ${heard(seconds)} words once`);
  }
}

// ── Scenario: a mid-sentence pause on one stream ─────────────────────────────────────────────
// The manager directly (the lane would open a new turn after a 1 s gap). Speech, a pause with no
// audio, more speech. A pause of up to `speechEndFlushSec` must not close the line: no speech-end
// flush inside it, and the segments are the same as with the flush at 15 s. (Whether the confirm
// loop itself splits at a pause depends on where its 2 s timer falls: two identical submissions
// with no audio between them confirm. That is unchanged.)
async function withPause(config: SpeakerStreamManagerConfig | undefined, pauseMs: number, offsetMs: number) {
  timers.clear();
  logs.length = 0;
  now = T0;
  const mgr = new SpeakerStreamManager(config);
  const confirmed: string[] = [];
  mgr.onSegmentReady = (id, _name, audio) => {
    const r = wholeWindowWhisper(audio);
    void Promise.resolve().then(() => mgr.handleTranscriptionResult(id, r.text, r.segments.at(-1)!.end, r.segments, r.language));
  };
  mgr.onSegmentConfirmed = (_id, _name, text) => { confirmed.push(text); };
  mgr.addSpeaker('s', 'Alice');
  let t = T0 + offsetMs;
  const feed = async (frames: Float32Array[]) => {
    for (const f of frames) { await advanceTo(t); mgr.feedAudio('s', f); t += FRAME_MS; }
  };
  await feed(speechFrames(3));
  t += pauseMs - FRAME_MS;                            // the next frame arrives `pauseMs` after the last
  const resumeAt = t;
  await feed(speechFrames(3, 3 * SR));
  await advanceTo(t + 30_000);
  mgr.removeAll();
  const flushedInPause = logs.some((l) => l.line.includes('Speech-end flush') && l.at <= resumeAt);
  return { confirmed, flushedInPause };
}

let oneSegmentPhases = 0;
for (const offsetMs of [0, 250, 500, 750, 1000, 1250, 1500, 1750]) {
  const ref = await withPause({ speechEndFlushSec: 15 }, 3000, offsetMs);
  const got = await withPause(undefined, 3000, offsetMs);
  ok(!got.flushedInPause, `3 s pause (timer phase ${offsetMs} ms): no speech-end flush inside the sentence`);
  ok(JSON.stringify(got.confirmed) === JSON.stringify(ref.confirmed),
    `3 s pause (timer phase ${offsetMs} ms): segments unchanged (${JSON.stringify(got.confirmed)})`);
  ok(JSON.stringify(wordsOf(got.confirmed)) === JSON.stringify(range(6)), `3 s pause (timer phase ${offsetMs} ms): all 6 words once`);
  if (ref.confirmed.length === 1) {
    oneSegmentPhases++;
    ok(got.confirmed.length === 1, `3 s pause (timer phase ${offsetMs} ms): still one segment`);
  }
}
ok(oneSegmentPhases > 0, `a 3 s mid-sentence pause still yields one segment where it did before (${oneSegmentPhases} of 8 timer phases)`);

Date.now = realNow;
g.setInterval = realSetInterval;
g.clearInterval = realClearInterval;
g.setTimeout = realSetTimeout;
g.clearTimeout = realClearTimeout;
console.log(`\n✅ speaker-streams last line: ${checks} checks passed`);
