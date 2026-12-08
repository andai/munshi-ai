"""The bot's retry notice (lifecycle.v1 ``join_attempt``) → the block stored at
``meeting.data.join_attempt``.

Before the bot tries a failed join again it repeats its current status with ``join_attempt``: the
attempt about to start, out of how many, why the last one failed, and when the next one starts. This
module only normalises that notice. Storing it is the repo's ``record_join_attempt`` (the latest
notice wins); ``app.py`` then publishes a ``meeting.status`` frame so live viewers re-read the
meeting.
"""
from __future__ import annotations

from typing import Any, Dict, Optional

JOIN_ATTEMPT_CAUSES = frozenset({"platform_refused", "join_screen_failed"})
_STARTS_AT_MAX_LEN = 64
_MAX_ATTEMPTS_CAP = 20


def join_attempt_notice(event: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    """The ``{attempt, max_attempts, cause, starts_at}`` block from a lifecycle event, or ``None``
    when the event carries no usable notice. Unknown keys are dropped."""
    raw = event.get("join_attempt") if isinstance(event, dict) else None
    if not isinstance(raw, dict):
        return None
    attempt, max_attempts = raw.get("attempt"), raw.get("max_attempts")
    if not all(isinstance(v, int) and not isinstance(v, bool) for v in (attempt, max_attempts)):
        return None
    if not 2 <= attempt <= max_attempts <= _MAX_ATTEMPTS_CAP:
        return None
    cause = raw.get("cause")
    if cause not in JOIN_ATTEMPT_CAUSES:
        return None
    starts_at = raw.get("starts_at")
    if not isinstance(starts_at, str) or not starts_at.strip():
        return None
    return {
        "attempt": attempt,
        "max_attempts": max_attempts,
        "cause": cause,
        "starts_at": starts_at.strip()[:_STARTS_AT_MAX_LEN],
    }
