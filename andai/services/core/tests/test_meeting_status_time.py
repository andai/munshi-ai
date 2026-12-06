"""`meetings.status_changed_at`: when the meeting's status last changed, set by the database (0022)
on insert and on every status change, whichever writer made it (andai-core's service, the
reconciler, andai-worker, andai-intake's raw SQL). Nothing else moves it."""

from __future__ import annotations

import uuid
from datetime import datetime, timedelta

from sqlalchemy import Engine, text

from andai_core.db.session import transaction
from conftest import give_principal, make_harness, role_org, seed_meeting, sign_in

PAST = timedelta(hours=1)


def _times(engine: Engine, org_id: uuid.UUID, meeting_id: uuid.UUID) -> tuple[str, datetime]:
    with transaction(engine, org_id=org_id) as tx:
        row = tx.execute(
            text("SELECT status, status_changed_at FROM meetings WHERE id = :m"), {"m": meeting_id}
        ).one()
    return row.status, row.status_changed_at


def _db_now(engine: Engine) -> datetime:
    with engine.connect() as conn:
        return conn.execute(text("SELECT now()")).scalar_one()


def _set_back(engine: Engine, org_id: uuid.UUID, meeting_id: uuid.UUID) -> datetime:
    """Move the meeting's change time an hour back (as a writer may), and return it."""
    with transaction(engine, org_id=org_id) as tx:
        return tx.execute(
            text(
                "UPDATE meetings SET status_changed_at = now() - interval '1 hour' WHERE id = :m"
                " RETURNING status_changed_at"
            ),
            {"m": meeting_id},
        ).scalar_one()


def _update(engine: Engine, org_id: uuid.UUID, meeting_id: uuid.UUID, assignment: str) -> None:
    with transaction(engine, org_id=org_id) as tx:
        tx.execute(text(f"UPDATE meetings SET {assignment} WHERE id = :m"), {"m": meeting_id})


def test_set_on_insert(app_engine: Engine) -> None:
    org = role_org(app_engine)
    before = _db_now(app_engine)
    meeting = seed_meeting(app_engine, org.owner.org_id, org.owner.user_id, None, status="dispatching")

    status, changed = _times(app_engine, org.owner.org_id, meeting)

    assert status == "dispatching"
    assert before <= changed <= _db_now(app_engine)


def test_moves_only_when_the_status_changes(app_engine: Engine) -> None:
    org = role_org(app_engine)
    org_id = org.owner.org_id
    meeting = seed_meeting(app_engine, org_id, org.owner.user_id, None, status="recording")
    past = _set_back(app_engine, org_id, meeting)

    for assignment in (
        "title = 'Weekly sync'",
        "transcript_state = 'pending'",
        "mom_state = 'pending'",
        "updated_at = now()",
        "status = status",  # the same status written again
    ):
        _update(app_engine, org_id, meeting, assignment)
        assert _times(app_engine, org_id, meeting) == ("recording", past), assignment

    before = _db_now(app_engine)
    _update(app_engine, org_id, meeting, "status = 'processing'")
    status, changed = _times(app_engine, org_id, meeting)
    assert status == "processing"
    assert before <= changed <= _db_now(app_engine)
    assert changed - past >= PAST - timedelta(seconds=5)


def test_a_raw_sql_writer_moves_it_too(app_engine: Engine) -> None:
    """andai-intake writes meetings with its own SQL; the trigger covers it like any writer."""
    org = role_org(app_engine)
    org_id = org.owner.org_id
    meeting = seed_meeting(app_engine, org_id, org.owner.user_id, None, status="scheduled")
    past = _set_back(app_engine, org_id, meeting)

    _update(app_engine, org_id, meeting, "status = 'cancelled', end_reason = 'invite_cancelled'")

    status, changed = _times(app_engine, org_id, meeting)
    assert status == "cancelled"
    assert changed > past + PAST - timedelta(seconds=5)


def test_a_service_status_change_moves_it_and_the_api_returns_it(app_engine: Engine) -> None:
    harness = make_harness(app_engine)
    org = role_org(app_engine)
    org_id = org.owner.org_id
    give_principal(harness, app_engine, org_id)
    member = sign_in(harness, org.by_role("member"))
    joined = member.post(
        "/api/v1/meetings/join", json={"join_url": "https://meet.google.com/abc-defg-hij"}
    )
    assert joined.status_code == 201, joined.text
    meeting = uuid.UUID(joined.json()["id"])
    assert joined.json()["status_changed_at"] is not None
    past = _set_back(app_engine, org_id, meeting)

    stopped = member.post(f"/api/v1/meetings/{meeting}/stop")

    assert stopped.status_code == 200, stopped.text
    body = stopped.json()
    status, changed = _times(app_engine, org_id, meeting)
    assert (body["status"], status) == ("cancelled", "cancelled")
    assert changed > past + PAST - timedelta(seconds=5)
    assert datetime.fromisoformat(body["status_changed_at"]) == changed
    read = member.get(f"/api/v1/meetings/{meeting}").json()
    assert datetime.fromisoformat(read["status_changed_at"]) == changed
