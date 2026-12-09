import { Page } from "playwright";
import { log, callBlockedCallback, BotConfig } from "../_host";
import { AdmissionError } from "../shared/admission";

/**
 * Google Meet's bot check.
 *
 * When Google decides an anonymous guest is automated it does not show a lobby error: after the
 * "Getting ready…" interstitial it navigates the tab off `meet.google.com` to a Google marketing or
 * sign-up page (seen: `workspace.google.com/products/meet/`). That page carries a text box the
 * name-input selectors match, so without this check the bot types its name into Google's page and
 * fails a minute later as a UI change.
 *
 * Detection is by the page URL only, and it is deliberately narrow: precision beats recall. It
 * never fires on any `meet.google.com` page (lobby, interstitial, call, landing). It fires on
 * `workspace.google.com`, on any Google host serving `/products/meet` (any locale prefix), and on
 * `accounts.google.com` when the URL carries no Meet code (a sign-in for the meeting itself keeps
 * the code in its `continue` parameter and is an auth case, not a bounce).
 *
 * There is no way past the check from inside the bot and none is attempted: the attempt fails as
 * blocked by policy. The bot tries the join again a few times (services/bot join-driver.ts) before
 * the meeting fails, and the user may paste the link again later.
 */

export const MEET_BOT_CHECK_REASON = "meet_bot_check_rejected";

const MEET_HOST = "meet.google.com";
const MEET_CODE = /\b[a-z]{3}-[a-z]{4}-[a-z]{3}\b/;

function isGoogleHost(host: string): boolean {
  return host === "google.com" || host.endsWith(".google.com");
}

/** True when `url` is a Google page a bot-check bounce lands on (never a Meet page). */
export function isMeetBotCheckBounceUrl(url: string): boolean {
  let parsed: URL;
  try {
    parsed = new URL(url);
  } catch {
    return false;
  }
  if (parsed.protocol !== "https:" && parsed.protocol !== "http:") return false;
  const host = parsed.hostname.toLowerCase();
  if (host === MEET_HOST || !isGoogleHost(host)) return false;
  if (host === "workspace.google.com") return true;
  if (host === "accounts.google.com") {
    let whole = url;
    try { whole = decodeURIComponent(url); } catch { /* keep the raw URL */ }
    return !MEET_CODE.test(whole.toLowerCase());
  }
  return /\/products\/meet(\/|$)/i.test(parsed.pathname);
}

/** The bounce page's host when the page has been bounced, else null. A page whose URL cannot be
 *  read is not a bounce. */
export async function detectMeetBotCheckBounce(page: Page): Promise<string | null> {
  let url: string;
  try {
    url = page.url();
  } catch {
    return null;
  }
  if (!isMeetBotCheckBounceUrl(url)) return null;
  try {
    return new URL(url).hostname.toLowerCase();
  } catch {
    return null;
  }
}

/**
 * Stop the join when the page has been bounced: screenshot, report the blocked state with the
 * typed reason, and throw a denial. Never touches the page's inputs.
 */
export async function failOnMeetBotCheckBounce(page: Page, botConfig: BotConfig, phase: string): Promise<void> {
  const host = await detectMeetBotCheckBounce(page);
  if (!host) return;
  try {
    await page.screenshot({ path: "/app/storage/screenshots/bot-checkpoint-meet-bot-check.png", fullPage: true });
  } catch { /* best-effort */ }
  log(`🚫 Google's bot check turned the guest away (landed on ${host}, phase ${phase}); not typing into that page.`);
  await callBlockedCallback(botConfig, MEET_BOT_CHECK_REASON, { phase, host });
  throw new AdmissionError("denial", `${MEET_BOT_CHECK_REASON}: Google turned the guest away (bot check)`);
}
