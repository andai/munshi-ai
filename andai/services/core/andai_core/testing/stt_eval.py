r"""STT eval harness: score candidate STT models on a consented audio set.

    python -m andai_core.testing.stt_eval \
        --manifest /abs/manifest.csv --consent /abs/consent.csv --env-file /abs/stt.env \
        --models model-a,model-b --report /abs/report.json [--windowed [--window-s 4]]

The manifest is a CSV with the columns `audio, language, platform, reference, consent_ids,
draft_source`, one row per clip (16-bit mono PCM WAV). Paths are relative to the manifest's folder.
`language` is `en`, `hi` or `hinglish`; `consent_ids` names every speaker in the clip
(`;`-separated) and each must be in the consent log (a CSV with a `consent_id` column; a row with
a non-empty `withdrawn` value does not count). A clip without a consent entry for every speaker
stops the run: the manifest is refused, never trimmed silently. `platform` and `draft_source` are
short labels (`meet`, `human`, a model id) so that no free text reaches the report.

Each model is called at the OpenAI-compatible `POST {base}/v1/audio/transcriptions` with the base
URL and token from the env file: `TRANSCRIPTION_SERVICE_URL` and `TRANSCRIPTION_SERVICE_TOKEN`, or
`STT_EVAL_URL_<MODEL>` / `STT_EVAL_TOKEN_<MODEL>` for one model (the id upper-cased, other
characters as `_`). The language sent is the one the platform sends for the meeting's language.
Whole mode sends each clip in one request; `--windowed` sends consecutive windows of `--window-s` seconds (at
least the bot's 2 s minimum), each with the previous window's text as the prompt, as the live bot's
confirmed-text prompt does.

Scores use the normaliser display and search use (`andai_core.text`): WER on the words of
`fold(canonical(text))` for both reference and hypothesis, CER on `canonical(text)` case-folded with
only letters and digits kept. Script shares count each request's raw text (and the same text after
`canonical`) as `latn`, `deva`, `arab`, `mixed`, `other` or `empty`; `script_consistency` is the
share in the language's expected script (Roman for `en` and `hinglish`, Devanagari for `hi`).
Latency is per request: median, p95 (nearest rank) and real-time factor (request time over audio
time). A failed request counts as a failure and its clip is scored as an empty hypothesis.

The report and the console hold counts, rates and labels only: no transcript or reference text, no
file names or paths, no consent ids, no URL or token (the host appears as `ollm:<hash8>`). Run it on
an operator machine against AND AI-hosted routes only (andai/docs/stt-eval.md). Exit 0 done,
2 setup error.
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import io
import json
import math
import re
import statistics
import sys
import time
import wave
from collections import Counter, defaultdict
from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Protocol

import httpx

from andai_core.text import canonical, fold, script_of

LANGUAGES = ("en", "hi", "hinglish")
# What the platform sends to STT for each meeting language (andai_core.meetings.service).
STT_LANGUAGE = {"en": "en", "hi": "hi", "hinglish": "hi"}
EXPECTED_SCRIPT = {"en": "latn", "hi": "deva", "hinglish": "latn"}
SCRIPT_CLASSES = ("latn", "deva", "arab", "mixed", "other", "empty")
BOT_MIN_WINDOW_S = 2.0
LABEL = re.compile(r"[a-z0-9][a-z0-9._-]{0,47}")
MANIFEST_FIELDS = ("audio", "language", "platform", "reference", "consent_ids", "draft_source")
ROUTE = "/v1/audio/transcriptions"


class ManifestError(Exception):
    """The manifest, consent log or env file cannot be used; exit 2. Messages name rows and
    columns, never values."""


# ─── scoring ──────────────────────────────────────────────────────────────────────────────────────


def _edit_distance(ref: Sequence[str], hyp: Sequence[str]) -> int:
    previous = list(range(len(hyp) + 1))
    for i, r in enumerate(ref, 1):
        current = [i]
        for j, h in enumerate(hyp, 1):
            current.append(min(previous[j] + 1, current[j - 1] + 1, previous[j - 1] + (r != h)))
        previous = current
    return previous[-1]


def word_edit_distance(ref: Sequence[str], hyp: Sequence[str]) -> int:
    """Substitutions + deletions + insertions between two word lists."""
    return _edit_distance(ref, hyp)


def char_edit_distance(ref: str, hyp: str) -> int:
    return _edit_distance(ref, hyp)


def score_words(text: str) -> list[str]:
    return fold(canonical(text)).split()


def score_chars(text: str) -> str:
    return "".join(c for c in canonical(text).casefold() if c.isalnum())


def word_errors(reference: str, hypothesis: str) -> tuple[int, int]:
    """(word edits, reference words) after normalising both sides."""
    ref = score_words(reference)
    return word_edit_distance(ref, score_words(hypothesis)), len(ref)


def char_errors(reference: str, hypothesis: str) -> tuple[int, int]:
    """(character edits, reference characters) on the canonical form without spaces."""
    ref = score_chars(reference)
    return char_edit_distance(ref, score_chars(hypothesis)), len(ref)


# ─── script shares ────────────────────────────────────────────────────────────────────────────────

_ARABIC_BLOCKS = (
    (0x0600, 0x06FF),
    (0x0750, 0x077F),
    (0x08A0, 0x08FF),
    (0xFB50, 0xFDFF),
    (0xFE70, 0xFEFF),
)


def has_arabic_letter(text: str) -> bool:
    return any(c.isalpha() and any(lo <= ord(c) <= hi for lo, hi in _ARABIC_BLOCKS) for c in text)


def script_class(text: str) -> str:
    """`latn`, `deva`, `arab`, `mixed`, `other` or `empty` (no letters)."""
    tag = script_of(text)
    if tag != "other":
        return tag
    letters = [c for c in text if c.isalpha()]
    if not letters:
        return "empty"
    if all(has_arabic_letter(c) for c in letters):
        return "arab"
    return "mixed" if any(has_arabic_letter(c) for c in letters) else "other"


def script_shares(texts: Sequence[str], *, normalised: bool = False) -> dict[str, float]:
    """Share of `texts` in each script class, plus `arabic_any` (any Arabic letter at all).
    `normalised` counts the texts after `canonical`."""
    if normalised:
        texts = [canonical(t) for t in texts]
    n = len(texts)
    counts = Counter(script_class(t) for t in texts)
    shares = {cls: _ratio(counts[cls], n) for cls in SCRIPT_CLASSES}
    shares["arabic_any"] = _ratio(sum(has_arabic_letter(t) for t in texts), n)
    return shares


def _ratio(part: float, whole: float) -> float:
    return part / whole if whole else 0.0


# ─── latency ──────────────────────────────────────────────────────────────────────────────────────


def percentile(values: Sequence[float], q: float) -> float:
    """Nearest-rank percentile (q in 0..1) of a non-empty list."""
    ordered = sorted(values)
    return ordered[max(0, math.ceil(q * len(ordered)) - 1)]


def latency_summary(
    latencies: Sequence[float], audio_s: Sequence[float]
) -> dict[str, float | None]:
    if not latencies:
        return {"latency_median_s": None, "latency_p95_s": None, "rtf": None}
    return {
        "latency_median_s": round(statistics.median(latencies), 4),
        "latency_p95_s": round(percentile(latencies, 0.95), 4),
        "rtf": round(sum(latencies) / sum(audio_s), 4) if sum(audio_s) else None,
    }


# ─── manifest and consent ─────────────────────────────────────────────────────────────────────────


@dataclass(frozen=True)
class Item:
    """One clip. `audio` and `reference` stay in the process; the report never sees them."""

    audio: Path
    reference: str
    language: str
    platform: str
    consent_ids: tuple[str, ...]
    draft_source: str
    seconds: float


def load_consent(path: Path) -> set[str]:
    """The consent ids in the log that have not been withdrawn. Only ids are read."""
    with path.open(newline="", encoding="utf-8") as f:
        reader = csv.DictReader(f)
        if "consent_id" not in (reader.fieldnames or []):
            raise ManifestError("the consent log has no consent_id column")
        return {
            r["consent_id"].strip()
            for r in reader
            if (r.get("consent_id") or "").strip() and not (r.get("withdrawn") or "").strip()
        }


def wav_seconds(path: Path) -> float:
    with wave.open(str(path), "rb") as w:
        if w.getnchannels() != 1 or w.getsampwidth() != 2:
            raise ManifestError("audio must be 16-bit mono PCM WAV")
        return w.getnframes() / w.getframerate()


def load_manifest(path: Path, consent: set[str]) -> list[Item]:
    """Every row of the manifest, checked. Refuses the whole manifest on the first bad row."""
    base = path.parent
    items: list[Item] = []
    with path.open(newline="", encoding="utf-8") as f:
        reader = csv.DictReader(f)
        missing = [c for c in MANIFEST_FIELDS if c not in (reader.fieldnames or [])]
        if missing:
            raise ManifestError(f"the manifest lacks the columns {', '.join(missing)}")
        for n, r in enumerate(reader, start=2):
            items.append(_item(base, n, r, consent))
    return items


def _item(base: Path, n: int, r: dict[str, str], consent: set[str]) -> Item:
    where = f"manifest row {n}"
    ids = tuple(i.strip() for i in (r.get("consent_ids") or "").split(";") if i.strip())
    if not ids:
        raise ManifestError(f"{where}: no consent entry")
    if any(i not in consent for i in ids):
        raise ManifestError(f"{where}: a speaker has no current consent entry in the log")
    language = (r.get("language") or "").strip()
    if language not in LANGUAGES:
        raise ManifestError(f"{where}: language must be one of {', '.join(LANGUAGES)}")
    labels = {k: (r.get(k) or "").strip() for k in ("platform", "draft_source")}
    for column, value in labels.items():
        if not LABEL.fullmatch(value):
            raise ManifestError(f"{where}: {column} must be a short lower-case label")
    audio, reference = (base / (r.get(k) or "").strip() for k in ("audio", "reference"))
    for column, file in (("audio", audio), ("reference", reference)):
        if not file.is_file():
            raise ManifestError(f"{where}: the {column} file is missing")
    try:
        seconds = wav_seconds(audio)
    except (wave.Error, EOFError) as e:
        raise ManifestError(f"{where}: the audio file is not a readable WAV") from e
    except ManifestError as e:
        raise ManifestError(f"{where}: {e}") from e
    return Item(
        audio=audio,
        reference=reference.read_text(encoding="utf-8"),
        language=language,
        platform=labels["platform"],
        consent_ids=ids,
        draft_source=labels["draft_source"],
        seconds=seconds,
    )


# ─── transcription clients ────────────────────────────────────────────────────────────────────────


class Transcriber(Protocol):
    def transcribe(
        self, wav: bytes, *, model: str, language: str | None, prompt: str | None
    ) -> str: ...


class HttpTranscriber:
    """One OpenAI-compatible transcription route. The token is sent, never logged."""

    def __init__(
        self,
        base_url: str,
        token: str,
        *,
        timeout_s: float = 30.0,
        transport: httpx.BaseTransport | None = None,
    ) -> None:
        url = base_url.strip().rstrip("/")
        self.url = url if url.endswith(ROUTE) else url + ROUTE
        headers = {"Authorization": f"Bearer {token}"} if token else {}
        self.client = httpx.Client(headers=headers, timeout=timeout_s, transport=transport)

    def transcribe(
        self, wav: bytes, *, model: str, language: str | None, prompt: str | None
    ) -> str:
        data = {"model": model, "response_format": "json"}
        if language:
            data["language"] = language
        if prompt:
            data["prompt"] = prompt
        response = self.client.post(
            self.url, data=data, files={"file": ("audio.wav", wav, "audio/wav")}
        )
        response.raise_for_status()
        return str(response.json().get("text") or "").strip()


@dataclass(frozen=True)
class Route:
    model: str
    client: Transcriber
    host: str  # `ollm:<hash8>`, never the URL


def host_tag(url: str) -> str:
    """A stable, non-reversible label for a route: `ollm:<first 8 hex of sha256(url)>`."""
    url = url.strip().rstrip("/")
    return "ollm:" + hashlib.sha256(url.encode()).hexdigest()[:8] if url else "ollm:unset"


# ─── evaluate ─────────────────────────────────────────────────────────────────────────────────────


def _windows(path: Path, window_s: float | None) -> list[tuple[bytes, float]]:
    """The clip as WAV bytes: whole, or in consecutive windows of `window_s` seconds."""
    with wave.open(str(path), "rb") as w:
        params, rate = w.getparams(), w.getframerate()
        frames = w.readframes(w.getnframes())
    step = len(frames) if window_s is None else int(window_s * rate) * 2
    out: list[tuple[bytes, float]] = []
    for start in range(0, max(len(frames), 1), max(step, 1)):
        chunk = frames[start : start + step]
        buf = io.BytesIO()
        with wave.open(buf, "wb") as w:
            w.setparams(params)
            w.writeframes(chunk)
        out.append((buf.getvalue(), len(chunk) / 2 / rate))
    return out


@dataclass
class _Run:
    """One model's results per clip, in the clips' order."""

    hypotheses: list[str]
    requests: list[tuple[str, str, float, float]]  # see _Request
    failures: int = 0


def _run_model(
    route: Route, items: Sequence[Item], window_s: float | None, clock: Callable[[], float]
) -> _Run:
    run = _Run(hypotheses=[], requests=[])
    for item in items:
        parts: list[str] = []
        prompt: str | None = None
        for wav, seconds in _windows(item.audio, window_s):
            started = clock()
            try:
                text = route.client.transcribe(
                    wav, model=route.model, language=STT_LANGUAGE[item.language], prompt=prompt
                )
            except Exception:  # noqa: BLE001 — any failure is counted, the run goes on
                run.failures += 1
                text = ""
            latency = clock() - started
            run.requests.append((item.language, text, latency, seconds))
            parts.append(text)
            prompt = text or None
        run.hypotheses.append(" ".join(p for p in parts if p))
    return run


def _scores(pairs: Iterable[tuple[str, str]]) -> dict[str, float | None]:
    word = [0, 0]
    char = [0, 0]
    for reference, hypothesis in pairs:
        for acc, (edits, total) in ((word, word_errors(reference, hypothesis)),
                                    (char, char_errors(reference, hypothesis))):
            acc[0] += edits
            acc[1] += total
    return {
        "wer": round(word[0] / word[1], 4) if word[1] else None,
        "cer": round(char[0] / char[1], 4) if char[1] else None,
    }


_Request = tuple[str, str, float, float]  # (language, raw text, latency s, audio s)


def _block(
    items: Sequence[Item], hypotheses: Sequence[str], requests: Sequence[_Request]
) -> dict[str, object]:
    texts = [r[1] for r in requests]
    raw = script_shares(texts)
    after = script_shares(texts, normalised=True)
    languages = {i.language for i in items}
    expected = [EXPECTED_SCRIPT[r[0]] for r in requests]
    consistent = sum(script_class(t) == e for t, e in zip(texts, expected, strict=True))
    block: dict[str, object] = {
        "files": len(items),
        "requests": len(requests),
        **_scores(zip((i.reference for i in items), hypotheses, strict=True)),
        "script_consistency": round(_ratio(consistent, len(texts)), 4),
        "script_arabic_raw": round(raw["arabic_any"], 4),
        "script_arabic_after_normalise": round(after["arabic_any"], 4),
        "script_shares_raw": {k: round(v, 4) for k, v in raw.items() if k != "arabic_any"},
        "script_shares_canonical": {k: round(v, 4) for k, v in after.items() if k != "arabic_any"},
        **latency_summary([r[2] for r in requests], [r[3] for r in requests]),
    }
    if len(languages) == 1:
        block["expected_script"] = EXPECTED_SCRIPT[next(iter(languages))]
    return block


def _model_report(route: Route, items: Sequence[Item], run: _Run) -> dict[str, object]:
    report: dict[str, object] = {"model": route.model, "host": route.host}
    report |= _block(items, run.hypotheses, run.requests)
    report["failures"] = run.failures
    by_language: dict[str, object] = {}
    for language in LANGUAGES:
        idx = [k for k, i in enumerate(items) if i.language == language]
        if idx:
            reqs = [r for r in run.requests if r[0] == language]
            by_language[language] = _block(
                [items[k] for k in idx], [run.hypotheses[k] for k in idx], reqs
            )
    report["by_language"] = by_language
    by_source: dict[str, dict[str, object]] = {}
    for source in sorted({i.draft_source for i in items}):
        idx = [k for k, i in enumerate(items) if i.draft_source == source]
        pairs = [(items[k].reference, run.hypotheses[k]) for k in idx]
        by_source[source] = {"files": len(idx), **_scores(pairs)}
    report["by_draft_source"] = by_source
    return report


def _data_card(items: Sequence[Item]) -> dict[str, object]:
    def group(key: Callable[[Item], str]) -> dict[str, dict[str, float]]:
        out: dict[str, list[float]] = defaultdict(list)
        for i in items:
            out[key(i)].append(i.seconds)
        return {
            k: {"files": len(v), "hours": round(sum(v) / 3600, 4)} for k, v in sorted(out.items())
        }

    return {
        "files": len(items),
        "audio_hours": round(sum(i.seconds for i in items) / 3600, 4),
        "by_language": group(lambda i: i.language),
        "by_platform": group(lambda i: i.platform),
        "consent_entries": len({c for i in items for c in i.consent_ids}),
        "draft_sources": dict(sorted(Counter(i.draft_source for i in items).items())),
    }


def evaluate(
    items: Sequence[Item],
    routes: Sequence[Route],
    *,
    windowed: bool = False,
    window_s: float = 4.0,
    clock: Callable[[], float] = time.perf_counter,
    progress: Callable[[str], None] | None = None,
) -> dict[str, object]:
    """Score every route on every clip. The result holds counts, rates and labels only."""
    if windowed and window_s < BOT_MIN_WINDOW_S:
        raise ValueError(f"window_s must be at least the bot's {BOT_MIN_WINDOW_S} s minimum")
    models = []
    for n, route in enumerate(routes, 1):
        run = _run_model(route, items, window_s if windowed else None, clock)
        models.append(_model_report(route, items, run))
        if progress:
            progress(f"model {n}/{len(routes)}: {len(items)} clips, {len(run.requests)} requests, "
                     f"{run.failures} failures")
    return {
        "harness": "andai_core.testing.stt_eval",
        "generated_at": datetime.now(UTC).isoformat(timespec="seconds"),
        "mode": "windowed" if windowed else "whole",
        "window_s": window_s if windowed else None,
        "data": _data_card(items),
        "models": models,
    }


# ─── command line ─────────────────────────────────────────────────────────────────────────────────


def env_values(path: Path) -> dict[str, str]:
    values: dict[str, str] = {}
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.removeprefix("export ").partition("=")
        value = value.strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in "'\"":
            value = value[1:-1]
        values[key.strip()] = value
    return values


def model_slug(model: str) -> str:
    return re.sub(r"[^A-Z0-9]", "_", model.upper())


def route_settings(values: dict[str, str], model: str) -> tuple[str, str]:
    """(base URL, token) for `model`: its `STT_EVAL_*_<MODEL>` override, else the stack's STT
    route."""
    slug = model_slug(model)
    url = values.get(f"STT_EVAL_URL_{slug}") or values.get("TRANSCRIPTION_SERVICE_URL", "")
    token = values.get(f"STT_EVAL_TOKEN_{slug}") or values.get("TRANSCRIPTION_SERVICE_TOKEN", "")
    return url.strip(), token.strip()


def parse_args(argv: Sequence[str] | None) -> argparse.Namespace:
    p = argparse.ArgumentParser(
        prog="python -m andai_core.testing.stt_eval",
        description=__doc__,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    p.add_argument("--manifest", required=True, type=Path)
    p.add_argument("--consent", required=True, type=Path)
    p.add_argument("--env-file", required=True, type=Path)
    p.add_argument("--models", required=True, help="comma-separated model ids")
    p.add_argument("--report", required=True, type=Path)
    p.add_argument(
        "--windowed", action="store_true", help="send bot-sized windows, not whole clips"
    )
    p.add_argument("--window-s", type=float, default=4.0)
    return p.parse_args(argv)


def main(
    argv: Sequence[str] | None = None,
    client_factory: Callable[[str, str], Transcriber] | None = None,
) -> int:
    args = parse_args(argv)
    factory = client_factory or (lambda url, token: HttpTranscriber(url, token))
    say = lambda message: print(f"stt-eval: {message}", file=sys.stderr)  # noqa: E731
    try:
        models = [m.strip() for m in args.models.split(",") if m.strip()]
        if not models:
            raise ManifestError("no model ids given")
        if args.windowed and args.window_s < BOT_MIN_WINDOW_S:
            raise ManifestError(f"--window-s must be at least {BOT_MIN_WINDOW_S}")
        items = load_manifest(args.manifest, load_consent(args.consent))
        values = env_values(args.env_file)
        routes = []
        for model in models:
            url, token = route_settings(values, model)
            if not url:
                raise ManifestError("the env file names no transcription URL for a model")
            routes.append(Route(model, factory(url, token), host_tag(url)))
    except (ManifestError, OSError) as e:
        say(f"setup error: {e if isinstance(e, ManifestError) else type(e).__name__}")
        return 2
    mode = "windowed" if args.windowed else "whole"
    say(f"{len(items)} clips, {len(models)} models, mode {mode}")
    report = evaluate(
        items, routes, windowed=args.windowed, window_s=args.window_s, progress=say
    )
    args.report.parent.mkdir(parents=True, exist_ok=True)
    text = json.dumps(report, indent=2, ensure_ascii=False) + "\n"
    args.report.write_text(text, encoding="utf-8")
    say(f"report written: {len(report['models'])} models")  # type: ignore[arg-type]
    return 0


if __name__ == "__main__":
    sys.exit(main())
