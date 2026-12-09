// Words for andai-core's meeting values. The portal decides nothing here: every map is keyed by an
// andai enum, and a value this file does not know is shown in a neutral form rather than guessed.

import type { JoinAttempt, JoinFailureReason, Language, MeetingStatus, OutputLanguage, Platform, Section } from "@/lib/meetings";

export const PLATFORM_NAME: Record<Platform, string> = {
  google_meet: "Google Meet",
  teams: "Microsoft Teams",
  zoom: "Zoom",
};

export const LANGUAGE_NAME: Record<Language, string> = {
  en: "English",
  hi: "Hindi",
  hinglish: "Hinglish",
};

export type Tone = "neutral" | "waiting" | "live" | "success" | "danger";

export const STATUS: Record<MeetingStatus, { label: string; tone: Tone }> = {
  scheduled: { label: "Scheduled", tone: "neutral" },
  dispatching: { label: "Joining", tone: "waiting" },
  awaiting_admission: { label: "Waiting to be let in", tone: "waiting" },
  recording: { label: "Recording", tone: "live" },
  processing: { label: "Finishing up", tone: "waiting" },
  done: { label: "Done", tone: "success" },
  failed: { label: "Could not join", tone: "danger" },
  cancelled: { label: "Cancelled", tone: "neutral" },
};

export function statusLabel(status: string): string {
  return STATUS[status as MeetingStatus]?.label ?? status;
}

/** Why the bot could not join or stay, per JoinFailureReason. */
export const FAILURE: Record<JoinFailureReason, { title: string; text: string }> = {
  admission_denied: {
    title: "The bot was not let in",
    text: "Someone in the meeting declined the bot's request to join.",
  },
  admission_timeout: {
    title: "Nobody let the bot in",
    text: "The bot waited in the lobby, but no one admitted it before the waiting time ran out.",
  },
  meeting_not_found: {
    title: "Meeting not found",
    text: "The link did not lead to a meeting. Check the link and send the bot again.",
  },
  meeting_ended: {
    title: "The meeting had ended",
    text: "The meeting was already over when the bot arrived.",
  },
  auth_required: {
    title: "The meeting needs a signed-in account",
    text: "This meeting admits only signed-in people, so the bot could not join as a guest.",
  },
  blocked_by_policy: {
    title: "Blocked by a meeting policy",
    text: "The meeting platform or the organiser's settings do not allow the bot to join.",
  },
  removed_by_participant: {
    title: "Removed from the meeting",
    text: "A participant removed the bot from the meeting.",
  },
  ui_changed: {
    title: "The bot could not get in",
    text: "The bot could not get through the platform's join screen.",
  },
  capacity_exhausted: {
    title: "Too many bots at once",
    text: "Your organisation is already running as many bots as it can. Try again when a meeting ends.",
  },
  internal_error: {
    title: "Something went wrong",
    text: "The bot stopped because of a problem on our side. Try sending it again.",
  },
};

/** Google refusing the bot (its bot check, or a refused "Ask to join") arrives as
 * `blocked_by_policy`; on Meet the words say so and what to do. The bot has already tried the join
 * again by itself before it gives up (`JoinAttempt`). */
const MEET_POLICY_TEXT =
  "Google refused the bot's request to join each time it tried. Send it again in a few minutes, or start a new meeting and send it there.";

export function failureCopy(reason: string | null, platform?: string | null): { title: string; text: string } {
  const copy = FAILURE[reason as JoinFailureReason] ?? FAILURE.internal_error;
  if (reason === "blocked_by_policy" && platform === "google_meet") return { ...copy, text: MEET_POLICY_TEXT };
  return copy;
}

/** While the bot tries the join again: which attempt, why the last one failed, and when the next
 * one starts. */
export function retryCopy(attempt: JoinAttempt, platform: string): { title: string; text: string } {
  const name = PLATFORM_NAME[platform as Platform] ?? "The platform";
  const why =
    attempt.cause === "platform_refused"
      ? `${name} turned the bot away.`
      : `The ${PLATFORM_NAME[platform as Platform] ?? "meeting"} join screen did not load.`;
  const at = shortTime(attempt.starts_at);
  return {
    title: `Trying to join again (attempt ${attempt.attempt} of ${attempt.max_attempts})`,
    text: at ? `${why} The bot tries again at ${at}.` : `${why} The bot is trying again.`,
  };
}

/** How a finished meeting ended, per the platform's completion reason andai-core reports. */
const END: Record<string, string> = {
  stopped: "The bot was stopped and left the meeting.",
  left_alone: "The bot left after everyone else had gone.",
  startup_alone: "The bot left because no one else joined.",
  evicted: "A participant removed the bot from the meeting.",
  max_bot_time_exceeded: "The bot left when it reached the longest time it may stay.",
  stopped_with_no_audio: "The bot left because it heard no audio.",
  stopped_before_admission: "The bot was stopped before anyone let it in.",
  // A meeting scheduled from an invitation that ended without the bot being sent.
  already_in_meeting: "The bot was not sent again: it was already in this meeting for another request.",
  removed_by_participant: "The bot was not sent: someone removed it from this meeting in the last 12 hours.",
  invite_cancelled: "The invitation was cancelled, so the bot was not sent.",
  requester_inactive: "The bot was not sent: the person who scheduled it is no longer an active member.",
  meeting_ended: "The bot was not sent: the meeting was already over when it was due to join.",
};

export function endText(reason: string | null): string | null {
  return reason ? (END[reason] ?? null) : null;
}

/** The host part of a meeting link (never its query, where a passcode can sit). */
export function linkHost(url: string): string {
  try {
    return new URL(url).hostname;
  } catch {
    return "";
  }
}

const timeFormat = new Intl.DateTimeFormat(undefined, { hour: "2-digit", minute: "2-digit", second: "2-digit" });

export function clockTime(iso: string | null): string {
  if (!iso) return "";
  const date = new Date(iso);
  return Number.isNaN(date.getTime()) ? "" : timeFormat.format(date);
}

/** Seconds from the start of the meeting as m:ss (h:mm:ss past an hour). */
export function offset(seconds: number | null): string {
  if (seconds === null || !Number.isFinite(seconds) || seconds < 0) return "--:--";
  const total = Math.floor(seconds);
  const h = Math.floor(total / 3600);
  const m = Math.floor((total % 3600) / 60);
  const s = String(total % 60).padStart(2, "0");
  return h > 0 ? `${h}:${String(m).padStart(2, "0")}:${s}` : `${String(m).padStart(2, "0")}:${s}`;
}

// ─── the dashboard list ─────────────────────────────────────────────────────────────────────────

export const SECTION_COPY: Record<Section, { title: string; empty: string }> = {
  live: { title: "Live now", empty: "No meeting is being recorded right now." },
  upcoming: { title: "Upcoming", empty: "Nothing scheduled" },
  past: { title: "Past", empty: "No past meetings yet." },
};

const dayFormat = new Intl.DateTimeFormat(undefined, { day: "numeric", month: "short" });
const whenFormat = new Intl.DateTimeFormat(undefined, {
  weekday: "short",
  day: "numeric",
  month: "short",
  hour: "2-digit",
  minute: "2-digit",
});

function parsed(iso: string | null): Date | null {
  if (!iso) return null;
  const date = new Date(iso);
  return Number.isNaN(date.getTime()) ? null : date;
}

/** A meeting's title, or "<Platform> meeting · <date>" when it has none. */
export function meetingTitle(title: string | null, platform: string, at: string | null): string {
  if (title?.trim()) return title.trim();
  const name = PLATFORM_NAME[platform as Platform] ?? "Online";
  const date = parsed(at);
  return date ? `${name} meeting · ${dayFormat.format(date)}` : `${name} meeting`;
}

/** Weekday, date and time, e.g. "Fri, 23 Oct, 11:00". */
export function whenText(iso: string | null): string {
  const date = parsed(iso);
  return date ? whenFormat.format(date) : "";
}

const zonedWhenFormat = new Intl.DateTimeFormat(undefined, {
  weekday: "short",
  day: "numeric",
  month: "short",
  hour: "2-digit",
  minute: "2-digit",
  timeZoneName: "short",
});

/** `whenText` with the viewer's time zone, e.g. "Fri, 23 Oct, 11:00 GMT+5:30" (the browser's zone). */
export function zonedWhenText(iso: string | null): string {
  const date = parsed(iso);
  return date ? zonedWhenFormat.format(date) : "";
}

const shortTimeFormat = new Intl.DateTimeFormat(undefined, { hour: "2-digit", minute: "2-digit" });

/** Hours and minutes, e.g. "10:30". */
export function shortTime(iso: string | null): string {
  const date = parsed(iso);
  return date ? shortTimeFormat.format(date) : "";
}

/** A duration in seconds as "38 min" or "1 h 04 min"; under a minute, "under 1 min". */
export function durationText(seconds: number | null): string {
  if (seconds === null || !Number.isFinite(seconds) || seconds < 0) return "";
  const minutes = Math.round(seconds / 60);
  if (minutes < 1) return "under 1 min";
  if (minutes < 60) return `${minutes} min`;
  return `${Math.floor(minutes / 60)} h ${String(minutes % 60).padStart(2, "0")} min`;
}

// ─── the meeting page ───────────────────────────────────────────────────────────────────────────

/** Up to two initials of a name ("Priya Raghavan" → "PR"); "?" when it has no letters. */
export function initials(name: string): string {
  const words = name.match(/[\p{L}\p{N}]+/gu) ?? [];
  const letters = words.slice(0, 2).map((word) => Array.from(word)[0].toUpperCase());
  return letters.join("") || "?";
}

const dateFormat = new Intl.DateTimeFormat(undefined, { weekday: "short", day: "numeric", month: "short", year: "numeric" });

/** "Fri, 23 Oct 2026 · 11:00–11:38" from a meeting's start and end (either may be missing). */
export function meetingWhen(start: string | null, end: string | null): string {
  const from = parsed(start);
  if (!from) return "";
  const to = parsed(end);
  const times = to ? `${shortTimeFormat.format(from)}–${shortTimeFormat.format(to)}` : shortTimeFormat.format(from);
  return `${dateFormat.format(from)} · ${times}`;
}

/** An action item's due date (ISO date, no time) as "3 Nov". */
export function dueText(due: string | undefined): string {
  if (!due) return "";
  const date = /^\d{4}-\d{2}-\d{2}$/.test(due) ? new Date(`${due}T00:00:00`) : null;
  return date && !Number.isNaN(date.getTime()) ? dayFormat.format(date) : due;
}

// ─── minutes ────────────────────────────────────────────────────────────────────────────────────

/** andai-core's minutes templates (`minutes.templates`), by id, in the order the portal offers them. */
export const TEMPLATE_NAME: Record<string, string> = {
  standard: "Standard",
  indian_formal_mom: "Indian formal MoM",
  standup: "Stand-up",
  client_call: "Client call",
};

export function templateName(id: string): string {
  return TEMPLATE_NAME[id] ?? id;
}

/** The output languages of the minutes. */
export const OUTPUT_LANGUAGE_NAME: Record<OutputLanguage, string> = {
  en: "English",
  hi: "Hindi",
  hinglish: "Hinglish",
};

/** Why the minutes could not be prepared, per the typed code andai-core stores (`mom_error`). */
const MOM_ERROR: Record<string, string> = {
  llm_not_configured: "No language model is set up for minutes on this server.",
  llm_unavailable: "The language model did not answer in time.",
  llm_invalid_output: "The language model's answer was not usable minutes.",
  llm_truncated: "The language model's answer was cut off before it finished.",
  llm_error: "The language model refused the request.",
  mom_invalid: "The language model's answer was not usable minutes.",
  mom_invalid_request: "The template or language asked for is not available.",
  mom_context_too_small: "The language model's context is too small for this meeting.",
  internal_error: "Something went wrong on our side.",
};

export function momErrorText(code: string | null): string {
  return (code && MOM_ERROR[code]) || MOM_ERROR.internal_error;
}
