"""When a meeting's status last changed, kept by the database for every writer.

* `meetings.status_changed_at timestamptz NOT NULL DEFAULT now()`: set on insert, and backfilled
  from `updated_at` for the meetings that exist at this revision (their last row change is the
  closest record of their last status change).
* `andai_meeting_status_changed()` and the trigger `trg_meetings_status_changed_at` (BEFORE UPDATE
  OF status, per row): when `OLD.status IS DISTINCT FROM NEW.status` the row's
  `status_changed_at` becomes `now()`. Every writer of `meetings.status` (andai-core's service and
  reconciler, andai-worker, andai-intake's own SQL, the SECURITY DEFINER claims) goes through it, so
  none of them sets the time itself; any other column change leaves it alone.

The trigger function is owned by the owner role like the table (no SECURITY DEFINER): it only
changes the row being written, so grants and row-level security are unchanged.

The downgrade drops the trigger, its function and the column.

Revision ID: 0022
Revises: 0021
Create Date: 2026-12-05
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0022"
down_revision: str | None = "0021"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

FUNCTION = "andai_meeting_status_changed()"
TRIGGER = "trg_meetings_status_changed_at"


def upgrade() -> None:
    op.add_column(
        "meetings",
        sa.Column(
            "status_changed_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
    )
    # FORCE ROW LEVEL SECURITY binds the owner too; it is lifted for this one statement, inside
    # the migration's transaction, so the meetings of every org are backfilled.
    op.execute("ALTER TABLE meetings NO FORCE ROW LEVEL SECURITY")
    op.execute("UPDATE meetings SET status_changed_at = updated_at")
    op.execute("ALTER TABLE meetings FORCE ROW LEVEL SECURITY")
    op.execute(
        f"""
        CREATE FUNCTION {FUNCTION}
        RETURNS trigger
        LANGUAGE plpgsql
        SET search_path = public, pg_temp
        AS $$
        BEGIN
          IF OLD.status IS DISTINCT FROM NEW.status THEN
            NEW.status_changed_at := now();
          END IF;
          RETURN NEW;
        END
        $$
        """
    )
    op.execute(f"REVOKE EXECUTE ON FUNCTION {FUNCTION} FROM PUBLIC")
    op.execute(
        f"CREATE TRIGGER {TRIGGER} BEFORE UPDATE OF status ON meetings"
        f" FOR EACH ROW EXECUTE FUNCTION {FUNCTION}"
    )


def downgrade() -> None:
    op.execute(f"DROP TRIGGER {TRIGGER} ON meetings")
    op.execute(f"DROP FUNCTION {FUNCTION}")
    op.drop_column("meetings", "status_changed_at")
