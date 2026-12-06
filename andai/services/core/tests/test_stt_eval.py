"""STT eval harness (`andai_core.testing.stt_eval`): scoring, script shares, latency, the manifest
and consent checks, the report's privacy, and the HTTP client. Synthetic strings and generated
tones only; the transcription client is a fake and no test opens a network connection."""

from __future__ import annotations

import csv
import io
import json
import math
import socket
import struct
import wave
from pathlib import Path

import httpx
import pytest

from andai_core.testing import stt_eval
from andai_core.testing.stt_eval import (
    HttpTranscriber,
    ManifestError,
    Route,
    char_errors,
    char_edit_distance,
    evaluate,
    latency_summary,
    load_consent,
    load_manifest,
    percentile,
    script_class,
    script_shares,
    word_edit_distance,
    word_errors,
)


@pytest.fixture(autouse=True)
def _no_network(monkeypatch: pytest.MonkeyPatch) -> None:
    def refuse(*_a: object, **_k: object) -> None:
        raise AssertionError("the STT eval tests must not open a network connection")

    monkeypatch.setattr(socket.socket, "connect", refuse)
    monkeypatch.setattr(socket, "create_connection", refuse)


def tone(path: Path, seconds: float, rate: int = 16_000) -> Path:
    """A synthetic 440 Hz tone (16-bit mono PCM)."""
    frames = b"".join(
        struct.pack("<h", int(8000 * math.sin(2 * math.pi * 440 * i / rate)))
        for i in range(int(seconds * rate))
    )
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(rate)
        w.writeframes(frames)
    return path


class FakeTranscriber:
    """Answers from a script, one text per request in order; records what it was sent."""

    def __init__(self, answers: list[str | Exception]) -> None:
        self.answers = list(answers)
        self.calls: list[dict[str, object]] = []

    def transcribe(
        self, wav: bytes, *, model: str, language: str | None, prompt: str | None
    ) -> str:
        with wave.open(io.BytesIO(wav)) as w:
            seconds = w.getnframes() / w.getframerate()
        self.calls.append(
            {"model": model, "language": language, "prompt": prompt, "seconds": seconds}
        )
        answer = self.answers.pop(0)
        if isinstance(answer, Exception):
            raise answer
        return answer


def ticking(step: float):  # type: ignore[no-untyped-def]
    t = [0.0]

    def clock() -> float:
        t[0] += step
        return t[0]

    return clock


# ─── edit distances and error rates ───────────────────────────────────────────────────────────────


@pytest.mark.parametrize(
    ("ref", "hyp", "edits"),
    [
        (["a", "b", "c", "d"], ["a", "x", "c"], 2),  # one substitution, one deletion
        (["a", "b"], [], 2),
        ([], ["a"], 1),
        (["a", "b", "c"], ["a", "b", "c"], 0),
        (["a", "b", "c"], ["b", "c", "a"], 2),
    ],
)
def test_word_edit_distance(ref: list[str], hyp: list[str], edits: int) -> None:
    assert word_edit_distance(ref, hyp) == edits


def test_char_edit_distance() -> None:
    assert char_edit_distance("kitten", "sitting") == 3
    assert char_edit_distance("", "abc") == 3


def test_word_errors_normalise_both_sides_with_the_shipped_normaliser() -> None:
    assert word_errors("क्या हम कल मिलेंगे", "kya ham kal milenge") == (0, 4)
    assert word_errors("kya ham kal", "کیا ہم کل") == (0, 3)
    assert word_errors("Kya, ham kal?", "kyaa  ham kal") == (0, 3)
    assert word_errors("kal ham milenge", "kal milenge") == (1, 3)


def test_char_errors_use_canonical_without_spaces_or_punctuation() -> None:
    assert char_errors("kya ham", "kyaa ham") == (1, 6)
    assert char_errors("Kal, ham.", "kal ham") == (0, 6)
    assert char_errors("हम", "ham") == (0, 3)


# ─── script shares ────────────────────────────────────────────────────────────────────────────────


@pytest.mark.parametrize(
    ("text", "cls"),
    [
        ("hello", "latn"),
        ("कल", "deva"),
        ("ہم کل", "arab"),
        ("ہم kal", "mixed"),
        ("कल kal", "mixed"),
        ("", "empty"),
        ("123 ?", "empty"),
        ("Привет", "other"),
    ],
)
def test_script_class(text: str, cls: str) -> None:
    assert script_class(text) == cls


def test_script_shares_raw_and_after_canonical() -> None:
    raw = script_shares(["hello", "कल", "ہم", "ہم kal"])
    assert raw["latn"] == raw["deva"] == raw["arab"] == raw["mixed"] == 0.25
    assert raw["arabic_any"] == 0.5
    after = script_shares(["hello", "कल", "ہم", "ہم kal"], normalised=True)
    assert after["latn"] == 1.0
    assert after["arabic_any"] == 0.0


# ─── latency ──────────────────────────────────────────────────────────────────────────────────────


def test_percentile_is_nearest_rank() -> None:
    values = [float(v) for v in range(1, 11)]
    assert percentile(values, 0.5) == 5.0
    assert percentile(values, 0.95) == 10.0
    assert percentile([0.5, 1.0, 1.5, 2.0], 0.95) == 2.0


def test_latency_summary_median_p95_and_rtf() -> None:
    summary = latency_summary([0.5, 1.0, 1.5, 2.0], [2.0, 2.0, 2.0, 2.0])
    assert summary == {"latency_median_s": 1.25, "latency_p95_s": 2.0, "rtf": 0.625}
    assert latency_summary([], []) == {"latency_median_s": None, "latency_p95_s": None, "rtf": None}


# ─── manifest and consent ─────────────────────────────────────────────────────────────────────────

FIELDS = ["audio", "language", "platform", "reference", "consent_ids", "draft_source"]


def write_set(
    tmp_path: Path, rows: list[dict[str, str]], consent: list[dict[str, str]]
) -> tuple[Path, Path]:
    consent_path = tmp_path / "consent.csv"
    with consent_path.open("w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=["consent_id", "name", "withdrawn"])
        w.writeheader()
        w.writerows(consent)
    manifest = tmp_path / "manifest.csv"
    with manifest.open("w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=FIELDS)
        w.writeheader()
        w.writerows(rows)
    return manifest, consent_path


CONSENT = [
    {"consent_id": "c1", "name": "Synthetic Speaker One", "withdrawn": ""},
    {"consent_id": "c2", "name": "Synthetic Speaker Two", "withdrawn": ""},
    {"consent_id": "c3", "name": "Synthetic Speaker Three", "withdrawn": "2026-12-01"},
]


def row(audio: str, consent_ids: str, language: str = "hinglish", **extra: str) -> dict[str, str]:
    return {
        "audio": audio,
        "language": language,
        "platform": extra.get("platform", "meet"),
        "reference": extra.get("reference", audio.replace(".wav", ".txt")),
        "consent_ids": consent_ids,
        "draft_source": extra.get("draft_source", "human"),
    }


def clip(tmp_path: Path, name: str, seconds: float, reference: str) -> None:
    tone(tmp_path / f"{name}.wav", seconds)
    (tmp_path / f"{name}.txt").write_text(reference, encoding="utf-8")


def test_the_consent_log_yields_ids_that_are_not_withdrawn(tmp_path: Path) -> None:
    _, consent_path = write_set(tmp_path, [], CONSENT)
    assert load_consent(consent_path) == {"c1", "c2"}


def test_the_manifest_loads_rows_with_every_speaker_consented(tmp_path: Path) -> None:
    clip(tmp_path, "one", 1.0, "kal milte hain")
    clip(tmp_path, "two", 2.0, "क्या हम")
    manifest, consent_path = write_set(
        tmp_path, [row("one.wav", "c1"), row("two.wav", "c1;c2", language="hi")], CONSENT
    )
    items = load_manifest(manifest, load_consent(consent_path))
    assert [(i.language, i.consent_ids, round(i.seconds, 3)) for i in items] == [
        ("hinglish", ("c1",), 1.0),
        ("hi", ("c1", "c2"), 2.0),
    ]


@pytest.mark.parametrize(
    ("consent_ids", "why"),
    [("", "no consent entry"), ("c9", "id not in the log"), ("c1;c3", "one speaker withdrew")],
)
def test_the_manifest_refuses_a_file_without_a_consent_entry(
    tmp_path: Path, consent_ids: str, why: str
) -> None:
    clip(tmp_path, "privatefilename", 1.0, "kal")
    manifest, consent_path = write_set(tmp_path, [row("privatefilename.wav", consent_ids)], CONSENT)
    with pytest.raises(ManifestError) as err:
        load_manifest(manifest, load_consent(consent_path))
    message = str(err.value)
    assert "row 2" in message, why
    assert "privatefilename" not in message
    assert "c9" not in message and "c3" not in message


@pytest.mark.parametrize(
    "bad",
    [
        {"language": "fr"},
        {"platform": "Meet with Asha"},
        {"draft_source": "drafted by a named person"},
        {"audio": "missing.wav"},
    ],
)
def test_the_manifest_refuses_unknown_languages_free_text_labels_and_missing_files(
    tmp_path: Path, bad: dict[str, str]
) -> None:
    clip(tmp_path, "one", 1.0, "kal")
    manifest, consent_path = write_set(tmp_path, [row("one.wav", "c1") | bad], CONSENT)
    with pytest.raises(ManifestError):
        load_manifest(manifest, load_consent(consent_path))


def test_hinglish_is_sent_to_the_stt_as_the_platform_sends_it() -> None:
    from andai_core.meetings.service import HINGLISH_STT_LANGUAGE

    assert stt_eval.STT_LANGUAGE == {"en": "en", "hi": "hi", "hinglish": HINGLISH_STT_LANGUAGE}


# ─── evaluate ─────────────────────────────────────────────────────────────────────────────────────


def two_clips(tmp_path: Path) -> list[stt_eval.Item]:
    clip(tmp_path, "clip-alpha", 2.0, "zebraword quantumword kal")
    clip(tmp_path, "clip-beta", 2.0, "हम कल")
    manifest, consent_path = write_set(
        tmp_path,
        [
            row("clip-alpha.wav", "c1", draft_source="human"),
            row("clip-beta.wav", "c2", language="hi", platform="teams", draft_source="model-b"),
        ],
        CONSENT,
    )
    return load_manifest(manifest, load_consent(consent_path))


def test_evaluate_scores_each_model_per_language_and_draft_source(tmp_path: Path) -> None:
    items = two_clips(tmp_path)
    good = FakeTranscriber(["zebraword quantumword kal", "ہم کل"])
    worse = FakeTranscriber(["zebraword kal", "ham"])
    report = evaluate(
        items,
        [Route("model-a", good, "ollm:00000000"), Route("model-b", worse, "ollm:11111111")],
        clock=ticking(0.25),
    )
    a, b = report["models"]
    assert (a["model"], a["host"], a["wer"], a["cer"]) == ("model-a", "ollm:00000000", 0.0, 0.0)
    assert a["script_arabic_raw"] == 0.5 and a["script_arabic_after_normalise"] == 0.0
    assert a["by_language"]["hi"]["script_consistency"] == 0.0  # Urdu script, not Devanagari
    assert a["by_language"]["hinglish"]["script_consistency"] == 1.0
    assert b["wer"] == 2 / 5  # one word dropped in each clip
    assert b["by_draft_source"]["model-b"]["wer"] == 0.5
    assert a["latency_p95_s"] == 0.25 and a["rtf"] == 0.125
    assert a["requests"] == 2 and a["failures"] == 0
    assert good.calls[0]["language"] == "hi" and good.calls[1]["language"] == "hi"
    assert good.calls[0]["prompt"] is None
    assert report["data"]["audio_hours"] == round(4.0 / 3600, 4)
    assert report["data"]["consent_entries"] == 2
    assert report["data"]["by_platform"] == {"meet": {"files": 1, "hours": round(2 / 3600, 4)},
                                             "teams": {"files": 1, "hours": round(2 / 3600, 4)}}


def test_the_report_holds_no_transcript_text_or_file_names(tmp_path: Path) -> None:
    items = two_clips(tmp_path)
    fake = FakeTranscriber(["zebraword quantumword kal", "ہم کل"])
    report = evaluate(items, [Route("model-a", fake, "ollm:00000000")], clock=ticking(0.1))
    dumped = json.dumps(report, ensure_ascii=False)
    for leak in ("zebraword", "quantumword", "ہم", "हम", "clip-alpha", "clip-beta", str(tmp_path),
                 "Synthetic Speaker", "c1", "c2"):
        assert leak not in dumped, leak


def test_a_failed_request_is_counted_and_scored_as_empty(tmp_path: Path) -> None:
    items = two_clips(tmp_path)
    fake = FakeTranscriber(["zebraword quantumword kal", RuntimeError("backend down")])
    report = evaluate(items, [Route("model-a", fake, "ollm:00000000")], clock=ticking(0.1))
    model = report["models"][0]
    assert model["failures"] == 1
    assert model["wer"] == 2 / 5  # the failed clip's two reference words are deletions


def test_windowed_mode_sends_bot_sized_windows_with_the_last_text_as_prompt(tmp_path: Path) -> None:
    clip(tmp_path, "long", 9.0, "ek do teen")
    manifest, consent_path = write_set(tmp_path, [row("long.wav", "c1")], CONSENT)
    items = load_manifest(manifest, load_consent(consent_path))
    fake = FakeTranscriber(["ek", "do", "teen"])
    report = evaluate(
        items, [Route("m", fake, "ollm:00000000")], windowed=True, window_s=4.0, clock=ticking(0.5)
    )
    seconds = [round(float(str(c["seconds"])), 3) for c in fake.calls]
    assert seconds == [4.0, 4.0, 1.0]
    assert [c["prompt"] for c in fake.calls] == [None, "ek", "do"]
    model = report["models"][0]
    assert model["wer"] == 0.0 and model["requests"] == 3
    assert report["mode"] == "windowed" and report["window_s"] == 4.0


def test_windowed_mode_refuses_windows_under_the_bot_minimum(tmp_path: Path) -> None:
    with pytest.raises(ValueError):
        evaluate([], [], windowed=True, window_s=1.5)


# ─── the HTTP client (mock transport, no network) ─────────────────────────────────────────────────


def test_http_transcriber_posts_an_openai_compatible_request() -> None:
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(200, json={"text": " kal milte hain "})

    client = HttpTranscriber(
        "http://stt.test/", "synthetic-token", transport=httpx.MockTransport(handler)
    )
    text = client.transcribe(b"RIFF....", model="whisper-x", language="hi", prompt="pichhla")
    assert text == "kal milte hain"
    request = seen[0]
    assert request.url == "http://stt.test/v1/audio/transcriptions"
    assert request.headers["authorization"] == "Bearer synthetic-token"
    body = request.read()
    for field, value in (("model", b"whisper-x"), ("language", b"hi"), ("prompt", b"pichhla")):
        assert f'name="{field}"'.encode() in body and value in body
    assert b'filename="audio.wav"' in body


def test_http_transcriber_does_not_double_the_route_and_raises_on_errors() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.path == "/v1/audio/transcriptions"
        return httpx.Response(503)

    client = HttpTranscriber(
        "http://stt.test/v1/audio/transcriptions", "", transport=httpx.MockTransport(handler)
    )
    with pytest.raises(httpx.HTTPStatusError):
        client.transcribe(b"RIFF", model="m", language=None, prompt=None)


# ─── the command line ─────────────────────────────────────────────────────────────────────────────


def test_main_writes_a_report_and_prints_counts_only(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    two_clips(tmp_path)
    env = tmp_path / "stt.env"
    env.write_text(
        "TRANSCRIPTION_SERVICE_URL=http://synthetic-host.test\n"
        "TRANSCRIPTION_SERVICE_TOKEN=synthetic-secret-token\n"
        "STT_EVAL_URL_MODEL_B=http://other-host.test\n",
        encoding="utf-8",
    )
    made: list[tuple[str, str]] = []

    def factory(base_url: str, token: str) -> FakeTranscriber:
        made.append((base_url, token))
        return FakeTranscriber(["zebraword quantumword kal", "हम कल"])

    out = tmp_path / "report.json"
    code = stt_eval.main(
        [
            "--manifest", str(tmp_path / "manifest.csv"),
            "--consent", str(tmp_path / "consent.csv"),
            "--env-file", str(env),
            "--models", "model-a,model-b",
            "--report", str(out),
        ],
        client_factory=factory,
    )
    assert code == 0
    assert made == [("http://synthetic-host.test", "synthetic-secret-token"),
                    ("http://other-host.test", "synthetic-secret-token")]
    report = json.loads(out.read_text(encoding="utf-8"))
    assert [m["model"] for m in report["models"]] == ["model-a", "model-b"]
    assert report["models"][0]["host"] == stt_eval.host_tag("http://synthetic-host.test")
    assert report["models"][0]["host"] != report["models"][1]["host"]
    printed = capsys.readouterr()
    text = printed.out + printed.err + out.read_text(encoding="utf-8")
    leaks = ("synthetic-secret-token", "synthetic-host", "other-host", "zebraword", "clip-alpha")
    for leak in (*leaks, str(tmp_path)):
        assert leak not in text, leak


def test_main_refuses_an_env_file_without_a_route(tmp_path: Path) -> None:
    two_clips(tmp_path)
    env = tmp_path / "stt.env"
    env.write_text("TRANSCRIPTION_SERVICE_TOKEN=x\n", encoding="utf-8")
    code = stt_eval.main(
        [
            "--manifest", str(tmp_path / "manifest.csv"),
            "--consent", str(tmp_path / "consent.csv"),
            "--env-file", str(env),
            "--models", "model-a",
            "--report", str(tmp_path / "r.json"),
        ],
        client_factory=lambda *_: FakeTranscriber([]),
    )
    assert code == 2
    assert not (tmp_path / "r.json").exists()
