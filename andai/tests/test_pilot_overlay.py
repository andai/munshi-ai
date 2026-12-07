"""The demo/pilot overlay (`andai/deploy/compose/docker-compose.pilot.yml`, `PILOT=1`).

Renders the stack through andai/Makefile exactly as `up` would (`config-json`), from the tracked
template or a copy of it with test values, and checks: without `PILOT=1` nothing changes; with it
the TLS edge runs only under the `edge` profile and is the only non-loopback listener; the CPU
transcription unit sits on the stack network with no host port, runs Whisper `small` int8 offline
by default with the stack's STT token, and every STT reader points at it; the 16 GB defaults hold;
and env-check / images-check always see the overlay. Needs the docker CLI with Compose (no daemon
calls beyond `config`); without it the tests skip, and `ANDAI_REQUIRE_DOCKER=1` makes that a failure.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
TEMPLATE = ROOT / ".env.example"
OVERLAY = ROOT / "andai" / "deploy" / "compose" / "docker-compose.pilot.yml"
EDGE_TEMPLATE = ROOT / "andai" / "deploy" / "pilot" / "nginx" / "munshi.conf.template"
DOC = ROOT / "andai" / "docs" / "demo-instance.md"
UNIT = ("transcription-api", "transcription-worker-1")
TOKEN = "f" * 64
GIB = 1024 ** 3


def _docker_reason() -> str | None:
    if shutil.which("docker") is None:
        return "docker CLI not found"
    try:
        r = subprocess.run(["docker", "compose", "version"], capture_output=True, text=True, timeout=30)
    except (OSError, subprocess.TimeoutExpired) as e:
        return f"docker compose not usable: {e}"
    return None if r.returncode == 0 else "docker compose not usable"


@pytest.fixture(autouse=True)
def _needs_docker():
    reason = _docker_reason()
    if reason is None:
        return
    if os.environ.get("ANDAI_REQUIRE_DOCKER") == "1":
        pytest.fail(f"needs Docker Compose: {reason} (ANDAI_REQUIRE_DOCKER=1)", pytrace=False)
    pytest.skip(f"needs Docker Compose: {reason}")


def _env() -> dict[str, str]:
    """A clean environment: nothing from the developer's shell reaches Compose interpolation."""
    keep = ("PATH", "HOME", "DOCKER_HOST", "DOCKER_CONTEXT", "DOCKER_CONFIG", "TMPDIR")
    return {k: os.environ[k] for k in keep if k in os.environ}


def make(*args: str, check: bool = True) -> subprocess.CompletedProcess[str]:
    r = subprocess.run(["make", "--no-print-directory", "-s", "-C", str(ROOT / "andai"), *args],
                       capture_output=True, text=True, env=_env(), timeout=300)
    if check:
        assert r.returncode == 0, f"make {' '.join(args)} failed:\n{r.stderr[-2000:]}"
    return r


def env_file(tmp_path: Path, **overrides: str) -> Path:
    """A copy of the tracked template with KEY=value overrides (replaced in place or appended)."""
    lines = TEMPLATE.read_text().splitlines()
    out, done = [], set()
    for line in lines:
        key = line.split("=", 1)[0] if "=" in line and not line.startswith("#") else None
        if key in overrides:
            out.append(f"{key}={overrides[key]}")
            done.add(key)
        else:
            out.append(line)
    out += [f"{k}={v}" for k, v in overrides.items() if k not in done]
    path = tmp_path / "test.env"
    path.write_text("\n".join(out) + "\n")
    return path


def render(*, pilot: str | None = "1", profiles: str | None = "*", envf: Path = TEMPLATE) -> dict:
    args = ["config-json", f"ENV_FILE={envf}"]
    if pilot is not None:
        args.append(f"PILOT={pilot}")
    if profiles is not None:
        args.append(f"COMPOSE_PROFILES={profiles}")
    return json.loads(make(*args).stdout)


def env_of(svc: dict) -> dict[str, str]:
    env = svc.get("environment") or {}
    if isinstance(env, list):
        env = dict(e.split("=", 1) for e in env if "=" in e)
    return {k: ("" if v is None else str(v)) for k, v in env.items()}


def published(cfg: dict) -> list[tuple[str, str, str]]:
    """(service, host_ip, published port) for every published port in a rendered config."""
    out = []
    for name, svc in cfg["services"].items():
        for p in svc.get("ports") or []:
            if p.get("published"):
                out.append((name, p.get("host_ip") or "0.0.0.0", str(p["published"])))
    return out


# ── without PILOT=1 nothing changes ──────────────────────────────────────────────────────────────

def test_without_pilot_the_render_is_byte_identical_to_the_two_file_stack():
    env = _env() | {"ANDAI_ROOT": str(ROOT), "COMPOSE_PROFILES": "*"}
    direct = subprocess.run(
        ["docker", "compose", "-p", "andai-meet", "--project-directory", str(ROOT / "deploy" / "compose"),
         "-f", str(ROOT / "deploy" / "compose" / "docker-compose.yml"),
         "-f", str(ROOT / "andai" / "deploy" / "compose" / "docker-compose.andai.yml"),
         "--env-file", str(TEMPLATE), "config", "--format", "json"],
        capture_output=True, text=True, env=env, timeout=300)
    assert direct.returncode == 0, direct.stderr[-2000:]
    for pilot in (None, "", "0"):
        args = ["config-json", f"ENV_FILE={TEMPLATE}", "COMPOSE_PROFILES=*"]
        if pilot is not None:
            args.append(f"PILOT={pilot}")
        assert make(*args).stdout == direct.stdout, f"PILOT={pilot!r} changed the default render"
    assert not set(UNIT) & set(json.loads(direct.stdout)["services"])


def test_pilot_adds_the_edge_and_the_transcription_unit():
    services = set(render()["services"])
    assert {"edge", *UNIT} <= services


# ── edge: public only under the `edge` profile ───────────────────────────────────────────────────

def test_without_the_edge_profile_nothing_is_published_beyond_loopback():
    cfg = render(profiles="dashboard")
    assert "edge" not in cfg["services"]
    assert {"transcription-api", "transcription-worker-1"} <= set(cfg["services"])
    wide = [p for p in published(cfg) if p[1] != "127.0.0.1"]
    assert wide == [], wide


def test_the_edge_profile_publishes_443_and_80_and_nothing_else_is_public():
    for profiles in ("edge", "*"):
        cfg = render(profiles=profiles)
        wide = sorted((s, port) for s, ip, port in published(cfg) if ip != "127.0.0.1")
        assert wide == [("edge", "443"), ("edge", "80")], (profiles, wide)
        edge = cfg["services"]["edge"]
        assert edge.get("profiles") == ["edge"]
        assert sorted(str(p["target"]) for p in edge["ports"]) == ["443", "80"]


def test_edge_image_is_pinned_and_allowlisted():
    cfg = render()
    catalogue = json.loads((ROOT / "andai" / "images.json").read_text())
    for name in ("edge", "transcription-api"):
        image = cfg["services"][name]["image"]
        assert re.fullmatch(r"nginx:[0-9.]+-alpine@sha256:[0-9a-f]{64}", image), image
        assert image in catalogue["third_party"]


def test_edge_mounts_the_tls_files_read_only_and_the_template(tmp_path):
    envf = env_file(tmp_path, ANDAI_PILOT_TLS_CERT_FILE="/srv/tls/demo-fullchain.pem",
                    ANDAI_PILOT_TLS_KEY_FILE="/srv/tls/demo-privkey.pem")
    edge = render(envf=envf, profiles="edge")["services"]["edge"]
    mounts = {v["target"]: v for v in edge["volumes"]}
    cert = [v for v in mounts.values() if v.get("source") == "/srv/tls/demo-fullchain.pem"]
    key = [v for v in mounts.values() if v.get("source") == "/srv/tls/demo-privkey.pem"]
    assert cert and key
    for v in cert + key:
        assert v["type"] == "bind" and v.get("read_only") is True
        # Long syntax never creates a missing host path (Compose omits the false default).
        assert v.get("bind", {}).get("create_host_path") in (None, False)
    assert "create_host_path: false" in OVERLAY.read_text()
    template = [v for v in mounts.values() if str(v.get("source", "")).endswith("munshi.conf.template")]
    assert template and template[0].get("read_only") is True
    assert template[0]["target"].startswith("/etc/nginx/templates/")
    assert "andai-portal" in json.dumps(edge.get("depends_on", {}))


def test_edge_template_is_tls_hsts_redirect_and_sse_safe():
    text = EDGE_TEMPLATE.read_text()
    assert re.search(r"ssl_protocols\s+TLSv1\.2\s+TLSv1\.3;", text)
    assert "Strict-Transport-Security" in text
    assert re.search(r"return\s+301\s+https://", text)
    assert re.search(r"set\s+\$portal\s+http://andai-portal:3000;", text)
    assert re.search(r"proxy_pass\s+\$portal;", text)
    assert re.search(r"proxy_buffering\s+off;", text)
    assert re.search(r"proxy_read_timeout\s+\d+[sm]?;", text)
    assert re.search(r"proxy_http_version\s+1\.1;", text)
    assert re.search(r"server_tokens\s+off;", text)
    assert "listen 443 ssl" in text and "listen 80" in text


# ── the CPU transcription unit ───────────────────────────────────────────────────────────────────

def test_transcription_unit_is_on_the_stack_network_with_no_host_port():
    cfg = render()
    for name in UNIT:
        svc = cfg["services"][name]
        assert "munshi" in svc.get("networks", {}), name
        assert not svc.get("ports"), name


def test_worker_runs_small_int8_offline_with_the_stack_token(tmp_path):
    envf = env_file(tmp_path, TRANSCRIPTION_SERVICE_TOKEN=TOKEN)
    cfg = render(envf=envf)
    worker = cfg["services"]["transcription-worker-1"]
    env = env_of(worker)
    assert env["MODEL_SIZE"] == "small"
    assert env["DEVICE"] == "cpu"
    assert env["COMPUTE_TYPE"] == "int8"
    assert env["CPU_THREADS"] == "4"
    assert env["HF_HUB_OFFLINE"] == "1"
    assert env["API_TOKEN"] == TOKEN
    assert env_of(cfg["services"]["meeting-api"])["TRANSCRIPTION_SERVICE_TOKEN"] == TOKEN
    assert worker["image"] == "ghcr.io/andai/munshi-transcription-cpu:0.1.0"
    models = [v for v in worker["volumes"] if v["target"] == "/app/models"]
    assert models and models[0]["type"] == "volume" and models[0]["source"] == "transcription-models"
    assert "transcription-models" in cfg["volumes"]
    assert 0 < int(worker["mem_limit"]) <= 2 * GIB


def test_worker_settings_follow_the_pilot_keys(tmp_path):
    envf = env_file(tmp_path, ANDAI_PILOT_STT_OFFLINE="0", ANDAI_PILOT_STT_MODEL="base", ANDAI_PILOT_STT_THREADS="6")
    env = env_of(render(envf=envf)["services"]["transcription-worker-1"])
    assert (env["HF_HUB_OFFLINE"], env["MODEL_SIZE"], env["CPU_THREADS"]) == ("0", "base", "6")


def test_transcription_api_uses_the_units_nginx_conf():
    api = render()["services"]["transcription-api"]
    conf = [v for v in api["volumes"] if v["target"] == "/etc/nginx/nginx.conf"]
    assert conf and conf[0]["read_only"] is True
    assert Path(conf[0]["source"]) == ROOT / "deploy" / "transcription" / "nginx.conf"
    # nginx resolves the worker once; a recreated worker must restart the balancer.
    assert api["depends_on"]["transcription-worker-1"].get("restart") is True


def test_every_stt_reader_points_at_the_unit(tmp_path):
    envf = env_file(tmp_path, TRANSCRIPTION_SERVICE_URL="https://stt.example.test")
    cfg = render(envf=envf)
    readers = {n: env_of(s)["TRANSCRIPTION_SERVICE_URL"] for n, s in cfg["services"].items()
               if "TRANSCRIPTION_SERVICE_URL" in env_of(s)}
    assert {"meeting-api", "terminal"} <= set(readers)
    assert set(readers.values()) == {"http://transcription-api"}, readers


def test_unit_token_and_stack_token_interpolate_the_same_variable():
    default, stack = json.loads(make("_env-stack-json").stdout)
    raw = lambda svc, key: json.dumps(env_of(stack["services"][svc])[key])  # noqa: E731
    assert "${TRANSCRIPTION_SERVICE_TOKEN" in raw("transcription-worker-1", "API_TOKEN")
    for svc in ("meeting-api", "terminal"):
        assert "${TRANSCRIPTION_SERVICE_TOKEN" in raw(svc, "TRANSCRIPTION_SERVICE_TOKEN")


# ── 16 GB defaults ───────────────────────────────────────────────────────────────────────────────

def test_demo_defaults_for_a_16_gb_host():
    cfg = render()
    runtime = env_of(cfg["services"]["runtime"])
    assert runtime["RUNTIME_MAX_ACTIVE_BOTS"] == "1"
    assert runtime["DOCKER_SHM_SIZE"] == "2g"
    assert env_of(cfg["services"]["andai-core"])["ANDAI_ORG_MAX_CONCURRENT_BOTS"] == "1"
    for name in ("edge", "transcription-api"):
        assert 0 < int(cfg["services"][name]["mem_limit"]) <= GIB // 4, name


# ── the checks always see the overlay ────────────────────────────────────────────────────────────

def test_env_check_and_images_check_see_the_overlay():
    default, pilot = json.loads(make("_env-stack-json").stdout)
    assert {"edge", *UNIT} <= set(pilot["services"])
    assert not {"edge", *UNIT} & set(default["services"])
    # The default render keeps the STT readers' own references, so env-check still counts them.
    assert "${TRANSCRIPTION_SERVICE_URL" in json.dumps(default["services"]["meeting-api"]["environment"])
    make("env-check")
    out = make("images-check").stdout
    assert re.search(r"nginx:[0-9.]+-alpine@sha256:[0-9a-f]{64}\s+stack\.json: service edge", out), out[-3000:]
    assert "ghcr.io/andai/munshi-transcription-cpu:0.1.0" in out and "service transcription-worker-1" in out
    assert make("images-check", "PILOT=1").stdout == out


def test_every_pilot_key_is_in_the_template_and_the_doc():
    keys = sorted(set(re.findall(r"\$\{(ANDAI_PILOT_[A-Z0-9_]+)", OVERLAY.read_text())))
    assert keys, "the overlay reads ANDAI_PILOT_* keys"
    template = TEMPLATE.read_text()
    doc = DOC.read_text()
    for key in keys:
        assert re.search(rf"^#?{key}=", template, re.M), f"{key} missing from .env.example"
        assert key in doc, f"{key} missing from demo-instance.md"


def test_doc_documents_the_stt_wiring_it_relies_on():
    doc = DOC.read_text()
    for needle in ("TRANSCRIPTION_SERVICE_URL=http://transcription-api", "TRANSCRIPTION_SERVICE_TOKEN",
                   "TRANSCRIPTION_MODEL=small", "transcription-models", "model.bin", "route-preflight",
                   "PILOT=1", "bootstrap", "Mailpit"):
        assert needle in doc, needle


# ── route preflight through make ─────────────────────────────────────────────────────────────────

def test_route_preflight_target_passes_on_a_demo_env_and_fails_on_the_template(tmp_path):
    expect = tmp_path / "expect.txt"
    expect.write_text("Confirmed route: model=small; host=local:transcription-api\n"
                      "Confirmed LLM routes: none (minutes and agent off)\n")
    envf = env_file(tmp_path, TRANSCRIPTION_SERVICE_URL="http://transcription-api", TRANSCRIPTION_SERVICE_TOKEN=TOKEN,
                    TRANSCRIPTION_MODEL="small", ANDAI_LLM_BASE_URL="", ANDAI_LLM_API_KEY="", ANDAI_LLM_MODEL="",
                    MUNSHI_LLM_BASE_URL="", MUNSHI_LLM_API_KEY="", MUNSHI_LLM_MODEL="", MUNSHI_MODEL_ALLOWLIST="",
                    ANDAI_AGENT_BASE_URL="http://agent-off.invalid", ANDAI_AGENT_AUTH_TOKEN="off",
                    ANDAI_AGENT_MODEL="off")
    ok = make("route-preflight", f"ENV_FILE={envf}", "PILOT=1", f"EXPECT={expect}", check=False)
    assert ok.returncode == 0, ok.stdout + ok.stderr
    assert "stt-unit@transcription-worker-1 small local:transcription-worker-1 ok" in ok.stdout
    assert TOKEN not in ok.stdout + ok.stderr
    bad = make("route-preflight", f"ENV_FILE={TEMPLATE}", "PILOT=1", f"EXPECT={expect}", check=False)
    assert bad.returncode != 0
    usage = make("route-preflight", f"ENV_FILE={envf}", "PILOT=1", check=False)
    assert usage.returncode == 2
