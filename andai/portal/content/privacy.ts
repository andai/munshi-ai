// The public privacy notice at /privacy: the page the meeting bot links to in its chat notice
// (andai-core's `ANDAI_PRIVACY_NOTICE_URL`, empty = this page). A factual draft of what this
// deployment does; the reviewed notice replaces it before launch. It names no operator: the
// contact line stays a placeholder until the deployment's operator details are configured.

export type PrivacySection = {
  heading: string;
  paragraphs: string[];
  items?: string[];
};

export const PRIVACY_STATUS = "Draft — pending review";

export const PRIVACY_INTRO =
  "munshi.ai is a meeting notetaker. When someone in an organisation using this deployment sends it to a meeting, a bot joins the call, records and transcribes it, and writes minutes for that organisation. This notice explains what it collects and what you can do about it.";

export const PRIVACY_SECTIONS: PrivacySection[] = [
  {
    heading: "What the bot records",
    paragraphs: [
      "The bot joins as “munshi.ai (recording)” and posts a notice with a link to this page in the meeting chat once it is admitted (when the meeting allows chat). While it is in the call it records:",
    ],
    items: [
      "the meeting audio, and a transcript of what is said, with the speaker names the meeting platform shows;",
      "the meeting's title, platform, start and end times, and the names of the participants it can see;",
      "minutes and action items written from the transcript.",
    ],
  },
  {
    heading: "How to stop it",
    paragraphs: [
      "The organiser or any participant who can remove people from the call can remove the bot; recording stops when it leaves. The person who sent the bot can also stop it from their meeting page.",
    ],
  },
  {
    heading: "Who operates this deployment",
    paragraphs: [
      "munshi.ai is self-hosted software. This deployment is run by its operator for the organisations it serves; the organisation that sent the bot decides why its meetings are recorded and who in it can read them.",
    ],
  },
  {
    heading: "Where data is processed and stored",
    paragraphs: [
      "Recordings, transcripts and minutes are stored on the operator's own servers. Speech-to-text and the language model that writes minutes run on endpoints the operator runs; they are not sent to a hosted third-party service. munshi.ai sends no analytics or telemetry.",
    ],
  },
  {
    heading: "How long it is kept",
    paragraphs: [
      "By default a meeting's recording, transcript and minutes are kept until the person who sent the bot, or an admin of their organisation, deletes the meeting. A deleted meeting is removed from the stored recordings and from the database shortly afterwards; backups taken earlier expire on the operator's backup schedule.",
    ],
  },
  {
    heading: "Removal, erasure and copies",
    paragraphs: [
      "You can ask the organisation that recorded the meeting to delete it, or to erase the data held about you. Members of an organisation can also ask for a machine-readable copy of their own data. If you cannot reach the organisation, contact the operator of this deployment.",
    ],
  },
];

// Placeholder until the deployment's operator contact is configured (no address on purpose).
export const PRIVACY_CONTACT = "Contact the operator of this deployment.";
