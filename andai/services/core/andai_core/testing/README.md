# andai/services/core/andai_core/testing

Test instruments shipped in the andai-core image that no default stack runs:

- `fake_llm.py` — a deterministic OpenAI-compatible `POST /v1/chat/completions` (and `/healthz`).
  It answers andai's minutes prompts with schema-valid drafts built from the prompt itself: one
  decision, topic and risk citing transcript segment ids, one action item owned by the first
  attendee ("kal" due), one with no owner, in the requested output language (Devanagari for `hi`).
  Tests use it in-process (`httpx.ASGITransport`); the e2e compose profile runs it as the
  `fake-llm` service (`python -m andai_core.testing.fake_llm`).
- `load.py` — the load driver (`python -m andai_core.testing.load`, `make -C andai load-test`):
  dispatches N mock meetings that play the mock bot's `hold` scenario, samples how many are in
  `recording` at once, checks that dispatches over the runtime's bot cap fail as
  `capacity_exhausted`, stops them all and writes a report of counts and timings
  (`andai/docs/load-test.md`). Runs on the operator's machine against a test stack, not in a
  service.
- `alert_sink.py` — a local stand-in for Slack and Teams webhooks (`POST /slack`, `/teams`, counts at
  `GET /captured`) that appends each body to a file, and `--scan FILE`, which counts email
  addresses, UUIDs, URLs, IP addresses and meeting-link shapes in captured bodies (counts only;
  exit 1 on any hit). The `monitoring-test` compose profile runs it as `alert-sink`
  (`andai/docs/monitoring.md`).
- `stt_eval.py` — the STT eval harness (`python -m andai_core.testing.stt_eval`,
  `andai/docs/stt-eval.md`): sends consented clips from a manifest to each named OpenAI-compatible
  transcription route and reports WER and CER after the shared normaliser, script shares before and
  after `canonical`, and request latency, per model and language. It refuses a manifest with a clip
  whose speakers lack consent entries; the report holds counts and rates only. Runs on the
  operator's machine against AND AI-hosted routes only, not in a service.
