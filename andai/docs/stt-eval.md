# STT eval harness

How to compare speech-to-text models on consented AND AI meeting audio before choosing the
deployment's default (`TRANSCRIPTION_MODEL`). The tool is `andai_core.testing.stt_eval`. It sends
audio to the transcription routes you name and writes a report of error rates, script shares and
latency per model and language. It never joins a meeting.

## Rules before you run it

- **Only AND AI-hosted routes.** Every route in the env file must run on a backend that AND AI hosts
  and the CTO has confirmed as AND AI-hosted. A hosted third-party STT route is never a candidate,
  not even for test speech.
- **Only consented audio.** Every speaker in every clip has a consent entry for STT evaluation on
  AND AI-hosted systems. The harness refuses the whole manifest if one clip lacks an entry for any of
  its speakers, or if a speaker has withdrawn. Drop that clip from the manifest and report the hours
  left; do not edit the consent log to make it pass.
- **Keep the set in-house.** Audio, references, the consent log, the manifest and the env file stay
  in `.work/.local/stt-eval/` (git-ignored, on an encrypted disk) or an AND AI location the CTO
  names. Never commit them, paste them into chat or attach them as evidence.
- **Only aggregates leave that folder.** The report holds counts, rates and labels: no transcript
  or reference text, no file names, paths or consent ids, no URL or token. A route's host appears as
  `ollm:<hash8>`, the first 8 hex digits of the SHA-256 of its base URL.

## Inputs

All paths below are examples inside `.work/.local/stt-eval/`.

**`consent.csv`**: one row per speaker. The harness reads only the `consent_id` column and an
optional `withdrawn` column (any value there means the consent no longer counts). Names and other
columns stay in the file and are never read.

**`manifest.csv`**: one row per clip, paths relative to the manifest's folder.

| Column | Meaning |
|---|---|
| `audio` | 16-bit mono PCM WAV (16 kHz recommended) |
| `language` | `en`, `hi` or `hinglish`: what was spoken, as the meeting's language would be set |
| `platform` | short lower-case label: `meet`, `teams`, `zoom` |
| `reference` | UTF-8 text file: the corrected transcript, Hinglish in Roman, Hindi in Devanagari |
| `consent_ids` | the consent ids of every speaker in the clip, separated by `;` |
| `draft_source` | short label for where the reference draft came from (`human`, or the model id whose draft was corrected); the report gives WER per draft source so a reference drafted from one candidate cannot quietly favour it |

Keep clips short (utterances or turns up to about 30 s): whole mode sends a clip in one request.

**`stt.env`** (mode 0600): the routes.

```
TRANSCRIPTION_SERVICE_URL=<base URL of the default route>
TRANSCRIPTION_SERVICE_TOKEN=<its token>
# one model on another route (model id upper-cased, other characters as _):
STT_EVAL_URL_LARGE_V3_TURBO=<base URL>
STT_EVAL_TOKEN_LARGE_V3_TURBO=<token>
```

The base URL is the same value the stack's `TRANSCRIPTION_SERVICE_URL` takes; the harness appends
`/v1/audio/transcriptions`.

## Running it

From the repo root, with the andai workspace:

```
uv run --directory andai python -m andai_core.testing.stt_eval \
  --manifest "$PWD/.work/.local/stt-eval/manifest.csv" \
  --consent "$PWD/.work/.local/stt-eval/consent.csv" \
  --env-file "$PWD/.work/.local/stt-eval/stt.env" \
  --models model-a,model-b \
  --report "$PWD/.work/.local/stt-eval/reports/whole.json"
```

Add `--windowed` (and `--window-s`, default 4, at least 2) to send each clip in consecutive windows
the size the live bot sends, each with the previous window's text as the prompt. Latency in windowed
mode is the number that matters live (one request per window); whole mode is the quality
cross-check. The report says which mode it used. The console prints counts only.

Exit status: 0 when the report is written, 2 when the manifest, consent log or env file cannot be
used (the message names the row and column, never the value).

## What the report holds

- `data`: clips, audio hours per language and per platform, the number of distinct consent ids
  (speakers), clips per draft source.
- `models[]`, one entry per model id, with its `host` tag, and the same block per language under
  `by_language`:
  - `wer`: word error rate after both sides go through the shipped normaliser,
    `fold(canonical(text))`, so `क्या`, `کیا`, `kya` and `kyaa` are the same word;
  - `cer`: character error rate on `canonical(text)`, case-folded, letters and digits only;
  - `script_consistency`: share of requests whose raw text is in the language's expected script
    (Roman for `en` and `hinglish`, Devanagari for `hi`);
  - `script_arabic_raw` and `script_arabic_after_normalise`: share of requests with any Arabic-script
    letter before and after `canonical`. After normalising it should be 0; anything else is a letter
    the normaliser has no rule for, which it leaves visible on purpose;
  - `script_shares_raw` and `script_shares_canonical`: shares of `latn`, `deva`, `arab`, `mixed`,
    `other`, `empty`;
  - `latency_median_s`, `latency_p95_s` (nearest rank) and `rtf` (request time over audio time);
  - `requests` and `failures` (a failed request is scored as an empty transcript, so failures raise
    the WER instead of hiding);
  - `by_draft_source`: WER and CER per reference draft source.

## Not covered

The harness measures what the routes return for the clips given. It is not a capacity or GPU sizing
test, and it does not tune prompts, voice activity detection or language detection.
