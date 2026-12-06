"""andai/scripts/route_preflight.py: every model route in a rendered compose config is the one the
CTO confirmed (STT local to the stack, LLM and agent on a confirmed OLLM host or off).

The script is stdlib-only and runs as `python3 -I`, so it is loaded from its path here and also run
as a subprocess the way `make -C andai route-preflight` runs it.
"""

from __future__ import annotations

import ast
import importlib.util
import json
import re
import subprocess
import sys
from pathlib import Path

import pytest

SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"
SCRIPT = SCRIPTS / "route_preflight.py"


def _load(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


rp = _load("route_preflight", SCRIPT)

OLLM = "https://ollm.internal.example/prefix"
OLLM_KEY = "sk-ollm-secret-value-123"
STT_TOKEN = "0123456789abcdef" * 4
PUBLIC_STT = "https://api.stt-vendor.example.com"
ROUTE = "Confirmed route: model=small; host=local:transcription-api"
NONE = "Confirmed LLM routes: none (minutes and agent off)"


def tag(url: str) -> str:
    return rp.ollm_tag(url)


def routes_line(llm: str = "chat-1", agent: str = "agent-1", host: str = OLLM) -> str:
    return f"Confirmed LLM routes: llm={llm}@{tag(host)}; agent={agent}@{tag(host)}"


def config(*, stt_url: str = "http://transcription-api", stt_model: str = "small", unit_model: str = "small",
           llm_url: str = "", llm_model: str = "", agent_url: str = "http://agent-off.invalid",
           agent_model: str = "off", completion_url: str = "", completion_model: str = "",
           provider: str = "openai-compat", unit: bool = True, list_env: bool = False) -> dict:
    """A rendered config shaped like `docker compose config --format json` with the pilot overlay."""
    stt = {"TRANSCRIPTION_SERVICE_URL": stt_url, "TRANSCRIPTION_SERVICE_TOKEN": STT_TOKEN,
           "TRANSCRIPTION_MODEL": stt_model}
    llm = {"ANDAI_LLM_BASE_URL": llm_url, "ANDAI_LLM_API_KEY": OLLM_KEY if llm_url else "",
           "ANDAI_LLM_MODEL": llm_model}
    agent = {"ANTHROPIC_BASE_URL": agent_url, "ANTHROPIC_AUTH_TOKEN": OLLM_KEY, "ANTHROPIC_MODEL": agent_model,
             "ANTHROPIC_DEFAULT_OPUS_MODEL": agent_model, "ANTHROPIC_DEFAULT_SONNET_MODEL": agent_model,
             "ANTHROPIC_DEFAULT_HAIKU_MODEL": agent_model, "MUNSHI_LLM_PROVIDER": provider,
             "MUNSHI_LLM_BASE_URL": completion_url, "MUNSHI_LLM_API_KEY": OLLM_KEY if completion_url else "",
             "MUNSHI_LLM_MODEL": completion_model}
    services = {
        "meeting-api": {"environment": dict(stt)},
        "terminal": {"environment": dict(stt)},
        "andai-core": {"environment": dict(llm)},
        "andai-worker": {"environment": dict(llm)},
        "runtime": {"environment": dict(agent)},
        "agent-api": {"environment": dict(agent)},
        "postgres": {"environment": {"POSTGRES_PASSWORD": "pg-secret"}},
    }
    if unit:
        services["transcription-api"] = {"image": "nginx"}
        services["transcription-worker-1"] = {"environment": {"MODEL_SIZE": unit_model, "API_TOKEN": STT_TOKEN}}
    if list_env:
        for body in services.values():
            if "environment" in body:
                body["environment"] = [f"{k}={v}" for k, v in body["environment"].items()]
    return {"name": "munshi-demo", "services": services}


def run(cfg: dict | str, expect: str, tmp_path: Path) -> subprocess.CompletedProcess[str]:
    exp = tmp_path / "expect.txt"
    exp.write_text(expect)
    payload = cfg if isinstance(cfg, str) else json.dumps(cfg)
    return subprocess.run([sys.executable, "-I", str(SCRIPT), "--expect", str(exp)], input=payload,
                          capture_output=True, text=True, cwd=tmp_path)


def rows(out: str) -> dict[str, tuple[str, str, str]]:
    found = {}
    for line in out.splitlines():
        key, model, host, status = line.split(" ")
        found[key] = (model, host, status)
    return found


def statuses(out: str) -> set[str]:
    return {status for _, _, status in rows(out).values()}


# ── the demo's happy paths ───────────────────────────────────────────────────────────────────────

def test_local_stt_with_llm_and_agent_off_passes(tmp_path):
    r = run(config(), f"{ROUTE}\n{NONE}\n", tmp_path)
    assert r.returncode == 0, r.stdout + r.stderr
    got = rows(r.stdout)
    assert got["stt@meeting-api"] == ("small", "local:transcription-api", "ok")
    assert got["stt@terminal"] == ("small", "local:transcription-api", "ok")
    assert got["stt-unit@transcription-worker-1"] == ("small", "local:transcription-worker-1", "ok")
    assert got["llm@andai-core"][1:] == ("empty", "ok")
    assert got["agent@runtime"] == ("off", "off", "ok")
    assert got["completion@agent-api"][2] == "ok"


def test_confirmed_ollm_routes_pass(tmp_path):
    cfg = config(llm_url=OLLM, llm_model="chat-1", agent_url=OLLM, agent_model="agent-1",
                 completion_url=OLLM + "/v1", completion_model="chat-1")
    r = run(cfg, f"{ROUTE}\n{routes_line()}\n", tmp_path)
    assert r.returncode == 0, r.stdout + r.stderr
    got = rows(r.stdout)
    assert got["llm@andai-worker"] == ("chat-1", tag(OLLM), "ok")
    assert got["agent@agent-api"] == ("agent-1", tag(OLLM), "ok")
    assert got["completion@runtime"] == ("chat-1", tag(OLLM), "ok")


def test_environment_as_a_list_is_read_too(tmp_path):
    r = run(config(list_env=True), f"{ROUTE}\n{NONE}\n", tmp_path)
    assert r.returncode == 0, r.stdout + r.stderr


def test_the_whole_preflight_file_can_be_the_expect_file(tmp_path):
    text = f"# preflight\nnotes\n{ROUTE}\nstt@meeting-api small local:transcription-api ok\n{NONE}\n"
    assert run(config(), text, tmp_path).returncode == 0


def test_the_last_confirmed_line_of_each_kind_wins(tmp_path):
    cfg = config(llm_url=OLLM, llm_model="chat-1", agent_url=OLLM, agent_model="agent-1",
                 completion_url=OLLM + "/v1", completion_model="chat-1")
    assert run(cfg, f"{ROUTE}\n{NONE}\n{routes_line()}\n", tmp_path).returncode == 0
    assert run(cfg, f"{ROUTE}\n{routes_line()}\n{NONE}\n", tmp_path).returncode == 1


# ── STT never leaves the stack ───────────────────────────────────────────────────────────────────

def test_a_public_stt_host_fails(tmp_path):
    r = run(config(stt_url=PUBLIC_STT), f"{ROUTE}\n{NONE}\n", tmp_path)
    assert r.returncode == 1
    model, host, status = rows(r.stdout)["stt@meeting-api"]
    assert status == "MISMATCH" and host.startswith("ollm:")


def test_an_stt_confirmation_must_name_a_local_service(tmp_path):
    line = f"Confirmed route: model=small; host={tag(PUBLIC_STT)}"
    r = run(config(stt_url=PUBLIC_STT), f"{line}\n{NONE}\n", tmp_path)
    assert r.returncode == 1
    assert rows(r.stdout)["stt@meeting-api"][2] == "UNCONFIRMED"


def test_a_local_host_must_be_a_service_of_the_same_project(tmp_path):
    r = run(config(unit=False), f"{ROUTE}\n{NONE}\n", tmp_path)
    assert r.returncode == 1
    assert rows(r.stdout)["stt@meeting-api"][2] == "MISMATCH"


def test_stt_model_and_unit_model_must_match_the_confirmation(tmp_path):
    r = run(config(unit_model="medium"), f"{ROUTE}\n{NONE}\n", tmp_path)
    assert r.returncode == 1
    assert rows(r.stdout)["stt-unit@transcription-worker-1"] == ("medium", "local:transcription-worker-1", "MISMATCH")
    r = run(config(stt_model="whisper-1"), f"{ROUTE}\n{NONE}\n", tmp_path)
    assert r.returncode == 1
    assert rows(r.stdout)["stt@terminal"][2] == "MISMATCH"


def test_a_config_with_no_stt_reader_fails(tmp_path):
    cfg = config()
    for svc in ("meeting-api", "terminal"):
        cfg["services"][svc]["environment"] = {}
    r = run(cfg, f"{ROUTE}\n{NONE}\n", tmp_path)
    assert r.returncode == 1
    assert "MISMATCH" in statuses(r.stdout)


# ── LLM and agent routes: confirmed or off ───────────────────────────────────────────────────────

def test_none_requires_empty_minutes_llm(tmp_path):
    r = run(config(llm_url=OLLM, llm_model="chat-1"), f"{ROUTE}\n{NONE}\n", tmp_path)
    assert r.returncode == 1
    assert rows(r.stdout)["llm@andai-core"] == ("chat-1", tag(OLLM), "MISMATCH")


def test_none_requires_the_agent_off(tmp_path):
    r = run(config(agent_url=OLLM, agent_model="agent-1"), f"{ROUTE}\n{NONE}\n", tmp_path)
    assert r.returncode == 1
    assert rows(r.stdout)["agent@runtime"][2] == "MISMATCH"


def test_an_empty_agent_url_is_not_off(tmp_path):
    # The claude CLI falls back to its vendor's public API when ANTHROPIC_BASE_URL is empty.
    r = run(config(agent_url=""), f"{ROUTE}\n{NONE}\n", tmp_path)
    assert r.returncode == 1
    model, host, status = rows(r.stdout)["agent@runtime"]
    assert status == "MISMATCH" and host.startswith("ollm:")


def test_none_requires_empty_completion_routes(tmp_path):
    r = run(config(completion_url=OLLM + "/v1", completion_model="chat-1"), f"{ROUTE}\n{NONE}\n", tmp_path)
    assert r.returncode == 1
    assert rows(r.stdout)["completion@runtime"][2] == "MISMATCH"


def test_the_anthropic_completion_provider_default_host_fails(tmp_path):
    r = run(config(provider="anthropic"), f"{ROUTE}\n{NONE}\n", tmp_path)
    assert r.returncode == 1
    assert rows(r.stdout)["completion@agent-api"][2] == "MISMATCH"


def test_a_confirmed_route_with_another_model_or_host_fails(tmp_path):
    cfg = config(llm_url=OLLM, llm_model="chat-2", agent_url=OLLM, agent_model="agent-1")
    r = run(cfg, f"{ROUTE}\n{routes_line()}\n", tmp_path)
    assert r.returncode == 1
    assert rows(r.stdout)["llm@andai-core"][2] == "MISMATCH"
    cfg = config(llm_url="https://elsewhere.example", llm_model="chat-1", agent_url=OLLM, agent_model="agent-1")
    r = run(cfg, f"{ROUTE}\n{routes_line()}\n", tmp_path)
    assert r.returncode == 1
    assert rows(r.stdout)["llm@andai-worker"][2] == "MISMATCH"


def test_completion_falling_back_to_the_agent_host_without_a_confirmed_model_fails(tmp_path):
    cfg = config(llm_url=OLLM, llm_model="chat-1", agent_url=OLLM, agent_model="agent-1")
    r = run(cfg, f"{ROUTE}\n{routes_line()}\n", tmp_path)
    assert r.returncode == 1
    assert rows(r.stdout)["completion@runtime"] == ("-", tag(OLLM), "MISMATCH")


def test_agent_default_models_must_match_too(tmp_path):
    cfg = config(llm_url=OLLM, llm_model="chat-1", agent_url=OLLM, agent_model="agent-1")
    cfg["services"]["runtime"]["environment"]["ANTHROPIC_DEFAULT_HAIKU_MODEL"] = "other"
    r = run(cfg, f"{ROUTE}\n{routes_line()}\n", tmp_path)
    assert r.returncode == 1
    assert rows(r.stdout)["agent@runtime"][2] == "MISMATCH"


def test_confirmed_minutes_route_left_empty_is_a_mismatch(tmp_path):
    cfg = config(agent_url=OLLM, agent_model="agent-1")
    r = run(cfg, f"{ROUTE}\n{routes_line()}\n", tmp_path)
    assert r.returncode == 1
    assert rows(r.stdout)["llm@andai-core"][2] == "MISMATCH"


def test_missing_confirmations_are_unconfirmed(tmp_path):
    r = run(config(), "", tmp_path)
    assert r.returncode == 1
    assert statuses(r.stdout) == {"UNCONFIRMED"}
    r = run(config(), f"{ROUTE}\n", tmp_path)
    assert r.returncode == 1
    got = rows(r.stdout)
    assert got["stt@meeting-api"][2] == "ok"
    assert got["llm@andai-core"][2] == "UNCONFIRMED"


def test_a_malformed_later_line_unconfirms(tmp_path):
    r = run(config(), f"{ROUTE}\nConfirmed route: model=small; host=transcription-api\n{NONE}\n", tmp_path)
    assert r.returncode == 1
    assert rows(r.stdout)["stt@meeting-api"][2] == "UNCONFIRMED"


def test_the_template_placeholders_fail(tmp_path):
    cfg = config(stt_url="__OLLM_BASE_URL__", stt_model="__OLLM_STT_MODEL__", llm_url="__OLLM_BASE_URL__",
                 llm_model="__OLLM_CHAT_MODEL__", agent_url="__OLLM_BASE_URL__", agent_model="__OLLM_AGENT_MODEL__")
    assert run(cfg, f"{ROUTE}\n{NONE}\n", tmp_path).returncode == 1


# ── output: only key, model, host class and status ───────────────────────────────────────────────

def test_output_format_and_no_urls_or_tokens(tmp_path):
    cfg = config(stt_url=PUBLIC_STT, llm_url=OLLM, llm_model="chat-1", agent_url=OLLM, agent_model="agent-1",
                 completion_url=OLLM + "/v1", completion_model="chat-1")
    r = run(cfg, f"{ROUTE}\n{routes_line()}\n", tmp_path)
    assert r.stdout.strip()
    for line in r.stdout.splitlines():
        assert re.fullmatch(r"[a-z-]+@[a-z0-9_.-]+ \S+ (local:[a-z0-9_.-]+|ollm:[0-9a-f]{8}|empty|off|unknown) "
                            r"(ok|MISMATCH|UNCONFIRMED)", line), line
    text = r.stdout + r.stderr
    for secret in (OLLM, "ollm.internal.example", PUBLIC_STT, "stt-vendor", OLLM_KEY, STT_TOKEN, "pg-secret"):
        assert secret not in text


def test_invalid_config_json_exits_2(tmp_path):
    r = run("not json", f"{ROUTE}\n{NONE}\n", tmp_path)
    assert r.returncode == 2
    assert run("", f"{ROUTE}\n{NONE}\n", tmp_path).returncode == 2


# ── the hash rule and the stdlib-only contract ───────────────────────────────────────────────────

def test_tag_matches_the_live_harness_rule():
    ld = _load("live_dispatch", SCRIPTS / "live_dispatch.py")
    assert rp.ollm_tag(OLLM) == ld.ollm_tag(OLLM)
    assert rp.ollm_tag(OLLM + "/") == ld.ollm_tag(OLLM)
    assert rp.ollm_tag(OLLM + "/v1") == rp.ollm_tag(OLLM)
    assert re.fullmatch(r"ollm:[0-9a-f]{8}", rp.ollm_tag(OLLM))


@pytest.mark.parametrize("url,expected", [
    ("", "empty"), ("   ", "empty"), ("http://agent-off.invalid", "off"), ("https://x.invalid/v1", "off"),
    ("http://transcription-api", "local:transcription-api"), ("http://transcription-api:80/", "local:transcription-api"),
    ("__OLLM_BASE_URL__", "unknown"),
])
def test_classify(url, expected):
    assert rp.classify(url, {"transcription-api", "meeting-api"}) == expected


def test_classify_names_any_other_host_by_hash():
    assert rp.classify(PUBLIC_STT, {"transcription-api"}) == rp.ollm_tag(PUBLIC_STT)
    assert rp.classify("http://localhost:8083", {"transcription-api"}).startswith("ollm:")


def test_imports_only_the_standard_library():
    tree = ast.parse(SCRIPT.read_text())
    names = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            names.update(a.name.split(".")[0] for a in node.names)
        elif isinstance(node, ast.ImportFrom):
            assert node.level == 0, "no relative imports"
            names.add(node.module.split(".")[0])
    assert names, "expected some imports"
    assert names <= set(sys.stdlib_module_names) | {"__future__"}, names - set(sys.stdlib_module_names)
