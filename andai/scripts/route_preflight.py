#!/usr/bin/env python3
"""route_preflight.py — is every model route in the rendered stack the one the CTO confirmed?

Run by andai/Makefile (`make -C andai route-preflight EXPECT=<file>`) as

    docker compose … config --format json | python3 -I route_preflight.py --expect EXPECT

stdlib only, so it runs with no uv sync and no network. The rendered config holds secrets; this
script prints none of them: one line per route, `key model host-class status`, and nothing else on
stdout. Exit 0 when every line is `ok`, 1 otherwise, 2 when the config cannot be read.

EXPECT is any text file; only lines starting `Confirmed ` are read, and the last line of each kind
wins (so the whole append-only preflight record can be passed):

    Confirmed route: model=<m>; host=local:<service>
    Confirmed LLM routes: llm=<m>@ollm:<hash8>; agent=<m>@ollm:<hash8>
    Confirmed LLM routes: none (minutes and agent off)

Routes and rows (one row per service that carries the route):

    stt@<svc>         TRANSCRIPTION_SERVICE_URL / TRANSCRIPTION_MODEL (meeting-api, terminal)
    stt-unit@<svc>    MODEL_SIZE of each transcription-worker-* service (the model that really runs)
    llm@<svc>         ANDAI_LLM_BASE_URL / ANDAI_LLM_MODEL (minutes; empty turns minutes off)
    agent@<svc>       ANTHROPIC_BASE_URL / ANTHROPIC_MODEL (+ the three default models); the claude
                      CLI uses its vendor's public API when the URL is empty, so empty is not off
    completion@<svc>  MUNSHI_LLM_BASE_URL / MUNSHI_LLM_MODEL with the provider's fallback host

Host classes: `empty` (no URL), `off` (a host under `.invalid`, which never resolves),
`local:<service>` (a service of the same rendered project), `ollm:<hash8>` (any other host, named by
the first 8 hex of sha256 of its base URL without a trailing `/` or `/v1`, the same tag the live
harness uses), `unknown` (not a URL, e.g. a template placeholder).

Rules: STT is confirmed only as `host=local:<service>` and passes when host and model match (the
unit's MODEL_SIZE must match too). With confirmed LLM routes, `llm` and `agent` rows must equal
their model@host; a `completion` row must equal either pair or be empty/off. With `none`, every
llm, agent and completion row must be `empty` or `off`.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
from urllib.parse import urlsplit

ANTHROPIC_DEFAULT = "https://api.anthropic.com"
OK, MISMATCH, UNCONFIRMED = "ok", "MISMATCH", "UNCONFIRMED"
ROUTE_RE = re.compile(r"^Confirmed route: model=(?P<model>[^;\s]+); host=(?P<host>\S+)$")
LOCAL_RE = re.compile(r"^local:(?P<svc>[a-z0-9][a-z0-9_.-]*)$")
LLM_RE = re.compile(r"^Confirmed LLM routes: llm=(?P<lm>[^@;\s]+)@(?P<lh>ollm:[0-9a-f]{8}); "
                    r"agent=(?P<am>[^@;\s]+)@(?P<ah>ollm:[0-9a-f]{8})$")
NONE_LINE = "Confirmed LLM routes: none (minutes and agent off)"


def ollm_tag(url: str) -> str:
    """`ollm:<first 8 hex of sha256(base URL)>`, the base URL without a trailing `/` or `/v1`."""
    base = url.strip().rstrip("/")
    if base.endswith("/v1"):
        base = base[: -len("/v1")].rstrip("/")
    return "ollm:" + hashlib.sha256(base.encode()).hexdigest()[:8]


def classify(url: str, services: set[str]) -> str:
    url = (url or "").strip()
    if not url:
        return "empty"
    try:
        parts = urlsplit(url)
        host = (parts.hostname or "").lower()
    except ValueError:
        return "unknown"
    if parts.scheme not in ("http", "https") or not host:
        return "unknown"
    if host == "invalid" or host.endswith(".invalid"):
        return "off"
    if host in services:
        return f"local:{host}"
    return ollm_tag(url)


def env_of(service: dict) -> dict[str, str]:
    env = service.get("environment") or {}
    if isinstance(env, list):
        env = dict(item.split("=", 1) if "=" in item else (item, "") for item in env)
    return {str(k): "" if v is None else str(v) for k, v in env.items()}


def parse_expect(text: str) -> dict:
    """{'stt': (model, service) | None, 'llm': ('none',) | ((lm, lh), (am, ah)) | None}, plus notes."""
    route_line = llm_line = None
    for raw in text.splitlines():
        line = raw.strip()
        if line.startswith("Confirmed route:"):
            route_line = line
        elif line.startswith("Confirmed LLM routes:"):
            llm_line = line
    notes = []
    stt = None
    if route_line is not None:
        m = ROUTE_RE.match(route_line)
        local = LOCAL_RE.match(m.group("host")) if m else None
        if m and local:
            stt = (m.group("model"), local.group("svc"))
        else:
            notes.append("the last 'Confirmed route:' line is not 'model=<m>; host=local:<service>'")
    llm = None
    if llm_line is not None:
        if llm_line == NONE_LINE:
            llm = ("none",)
        elif m := LLM_RE.match(llm_line):
            llm = ((m.group("lm"), m.group("lh")), (m.group("am"), m.group("ah")))
        else:
            notes.append("the last 'Confirmed LLM routes:' line is malformed")
    return {"stt": stt, "llm": llm, "notes": notes}


def evaluate(config: dict, expect: dict) -> list[tuple[str, str, str, str]]:
    services = config.get("services") or {}
    names = set(services)
    out: list[tuple[str, str, str, str]] = []
    stt, llm = expect["stt"], expect["llm"]
    off = ("empty", "off")

    def add(key: str, model: str, host: str, status: str) -> None:
        out.append((key, "_".join(model.split()) or "-", host, status))

    stt_rows = 0
    for name in sorted(services):
        env = env_of(services[name])
        if "TRANSCRIPTION_SERVICE_URL" in env:
            stt_rows += 1
            model, host = env.get("TRANSCRIPTION_MODEL", ""), classify(env["TRANSCRIPTION_SERVICE_URL"], names)
            status = UNCONFIRMED if stt is None else OK if (model, host) == (stt[0], f"local:{stt[1]}") else MISMATCH
            add(f"stt@{name}", model, host, status)
        if name.startswith("transcription-worker") and "MODEL_SIZE" in env:
            model = env["MODEL_SIZE"]
            status = UNCONFIRMED if stt is None else OK if model == stt[0] else MISMATCH
            add(f"stt-unit@{name}", model, f"local:{name}", status)
        if "ANDAI_LLM_BASE_URL" in env:
            model, host = env.get("ANDAI_LLM_MODEL", ""), classify(env["ANDAI_LLM_BASE_URL"], names)
            if llm is None:
                status = UNCONFIRMED
            elif llm == ("none",):
                status = OK if host in off else MISMATCH
            else:
                status = OK if (model, host) == llm[0] else MISMATCH
            add(f"llm@{name}", model, host, status)
        if "ANTHROPIC_BASE_URL" in env or "ANTHROPIC_MODEL" in env:
            model = env.get("ANTHROPIC_MODEL", "")
            host = classify(env.get("ANTHROPIC_BASE_URL", "") or ANTHROPIC_DEFAULT, names)
            defaults = {env[k] for k in ("ANTHROPIC_DEFAULT_OPUS_MODEL", "ANTHROPIC_DEFAULT_SONNET_MODEL",
                                         "ANTHROPIC_DEFAULT_HAIKU_MODEL") if env.get(k)}
            if llm is None:
                status = UNCONFIRMED
            elif llm == ("none",):
                status = OK if host in off else MISMATCH
            else:
                status = OK if (model, host) == llm[1] and defaults <= {model} else MISMATCH
            add(f"agent@{name}", model, host, status)
        if "MUNSHI_LLM_BASE_URL" in env or "MUNSHI_LLM_PROVIDER" in env:
            provider = env.get("MUNSHI_LLM_PROVIDER", "").strip() or "openai-compat"
            url = env.get("MUNSHI_LLM_BASE_URL", "")
            if not url.strip():
                if provider == "anthropic":
                    url = ANTHROPIC_DEFAULT
                elif provider == "claude-cli":
                    url = env.get("ANTHROPIC_BASE_URL", "") or ANTHROPIC_DEFAULT
                else:
                    url = env.get("ANTHROPIC_BASE_URL", "")
            model, host = env.get("MUNSHI_LLM_MODEL", ""), classify(url, names)
            if llm is None:
                status = UNCONFIRMED
            elif host in off:
                status = OK
            elif llm == ("none",):
                status = MISMATCH
            else:
                status = OK if (model, host) in (llm[0], llm[1]) else MISMATCH
            add(f"completion@{name}", model, host, status)
    if stt_rows == 0:
        add("stt@none", "", "empty", MISMATCH)
    return out


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Check the rendered stack's model routes against the confirmed lines.")
    ap.add_argument("--expect", required=True, help="file with the 'Confirmed …' lines")
    ap.add_argument("--config", default="-", help="rendered compose config JSON (default: stdin)")
    a = ap.parse_args(argv)
    try:
        raw = sys.stdin.read() if a.config == "-" else open(a.config, encoding="utf-8").read()
        config = json.loads(raw)
        if not isinstance(config, dict):
            raise ValueError("not a JSON object")
    except (OSError, ValueError) as e:
        print(f"route-preflight: cannot read the rendered config ({type(e).__name__})", file=sys.stderr)
        return 2
    try:
        expect = parse_expect(open(a.expect, encoding="utf-8").read())
    except OSError as e:
        print(f"route-preflight: cannot read {a.expect} ({type(e).__name__})", file=sys.stderr)
        return 2
    for note in expect["notes"]:
        print(f"route-preflight: {note}", file=sys.stderr)
    rows = evaluate(config, expect)
    for row in rows:
        print(" ".join(row))
    bad = sum(1 for r in rows if r[3] != OK)
    print(f"route-preflight: {len(rows) - bad}/{len(rows)} ok", file=sys.stderr)
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
