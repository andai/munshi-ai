"""The bot's retry notice: a repeated status carrying lifecycle.v1 ``join_attempt`` lands at
``meeting.data.join_attempt`` (the latest wins), leaves the status alone, and is published as a
``meeting.status`` frame so live viewers re-read the meeting.

OFFLINE over the in-memory fakes and the shipped ``create_app`` (the same callback handler prod runs).
"""
from __future__ import annotations

import json

import pytest
from fastapi.testclient import TestClient

from meeting_api import create_app
from meeting_api.bot_spawn.fakes import FakeRuntimeClient, InMemoryMeetingRepo
from meeting_api.lifecycle import join_attempt_notice

SECRET = "test-admin-token"
USER = 7
HEADERS = {"x-user-id": str(USER)}
CALLBACK = "/bots/internal/callback/lifecycle"
NOTICE = {"attempt": 2, "max_attempts": 3, "cause": "platform_refused",
          "starts_at": "2026-12-08T12:00:34.000Z"}


class _CaptureRedis:
    def __init__(self):
        self.published: list[tuple[str, dict]] = []

    async def publish(self, channel, data):
        self.published.append((channel, json.loads(data)))


@pytest.fixture
def stack(monkeypatch):
    monkeypatch.setenv("ADMIN_TOKEN", SECRET)
    repo, runtime, redis = InMemoryMeetingRepo(), FakeRuntimeClient(), _CaptureRedis()
    client = TestClient(create_app(meeting_repo=repo, runtime=runtime, redis=redis))
    return repo, runtime, redis, client


def _spawned(client: TestClient, runtime: FakeRuntimeClient, native: str) -> tuple[int, str]:
    r = client.post("/bots", headers=HEADERS,
                    json={"platform": "google_meet", "native_meeting_id": native})
    assert r.status_code == 201, r.text
    inv = json.loads(runtime.specs[-1]["env"]["BOT_CONFIG"])
    return inv["meeting_id"], inv["connectionId"]


def _post(client: TestClient, body: dict):
    return client.post(CALLBACK, json=body)


def _status_frames(redis: _CaptureRedis, mid: int) -> list[dict]:
    return [f for ch, f in redis.published if ch == f"bm:meeting:{mid}:status"]


def test_notice_is_stored_and_status_is_unchanged(stack):
    repo, runtime, redis, client = stack
    mid, sid = _spawned(client, runtime, "abc-defg-hij")
    assert _post(client, {"connection_id": sid, "status": "joining"}).status_code == 200
    before = len(_status_frames(redis, mid))
    r = _post(client, {"connection_id": sid, "status": "joining", "join_attempt": NOTICE})
    assert r.status_code == 200, r.text
    row = repo._meetings[mid]
    assert row["data"]["join_attempt"] == NOTICE
    assert row["status"] == "joining"
    # A replay for the state machine: no second `joining` on the trail.
    assert [t["to"] for t in row["data"]["status_transition"]] == ["joining"]
    # …but viewers are told to re-read the meeting.
    frames = _status_frames(redis, mid)
    assert len(frames) == before + 1
    assert frames[-1]["payload"] == {"status": "joining"}


def test_latest_notice_wins_and_survives_the_terminal_advance(stack):
    repo, runtime, redis, client = stack
    mid, sid = _spawned(client, runtime, "lat-estw-ins")
    _post(client, {"connection_id": sid, "status": "joining"})
    _post(client, {"connection_id": sid, "status": "joining", "join_attempt": NOTICE})
    third = {**NOTICE, "attempt": 3, "starts_at": "2026-12-08T12:02:10.000Z"}
    _post(client, {"connection_id": sid, "status": "joining", "join_attempt": third})
    assert repo._meetings[mid]["data"]["join_attempt"] == third
    r = _post(client, {"connection_id": sid, "status": "failed", "failure_stage": "joining",
                       "completion_reason": "awaiting_admission_rejected",
                       "reason": "meet_bot_check_rejected: Google refused the join request"})
    assert r.status_code == 200, r.text
    assert repo._meetings[mid]["status"] == "failed"
    assert repo._meetings[mid]["data"]["join_attempt"] == third


def test_a_malformed_notice_is_refused_by_the_contract(stack):
    repo, runtime, redis, client = stack
    mid, sid = _spawned(client, runtime, "bad-noti-cee")
    _post(client, {"connection_id": sid, "status": "joining"})
    r = _post(client, {"connection_id": sid, "status": "joining",
                       "join_attempt": {**NOTICE, "cause": "because"}})
    assert r.status_code == 422, r.text
    assert "join_attempt" not in repo._meetings[mid]["data"]


def test_join_attempt_notice_normalises():
    assert join_attempt_notice({}) is None
    assert join_attempt_notice({"join_attempt": "2"}) is None
    assert join_attempt_notice({"join_attempt": {**NOTICE, "attempt": 1}}) is None
    assert join_attempt_notice({"join_attempt": {**NOTICE, "attempt": 4}}) is None
    assert join_attempt_notice({"join_attempt": {**NOTICE, "attempt": True}}) is None
    assert join_attempt_notice({"join_attempt": {**NOTICE, "starts_at": " "}}) is None
    assert join_attempt_notice({"join_attempt": {**NOTICE, "extra": "x"}}) == NOTICE
