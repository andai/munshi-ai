"""The name the bot shows in the meeting, per platform.

The configured name (`settings_snapshot["bot_name"]`, "munshi.ai (recording)" by default) is what
andai sends with the dispatch. Teams' guest pre-join accepts only letters, numbers, spaces and
`- ' . _ @`, so the bot joins Teams under an adapted name ("munshi.ai - recording"); the rule lives
with the join (core/meetings/modules/join/src/msteams/display-name.ts, `teamsGuestName`) and is
mirrored here so the meeting page, the admit instructions and the consent record name the bot the
way the meeting shows it. Both sides are tested against the same cases.
"""

from __future__ import annotations

import re
import unicodedata

TEAMS_FALLBACK_GUEST_NAME = "munshi.ai - recording"
_TEAMS_ALLOWED_PUNCT = frozenset("-'._@")
_REJECTED = "\x00"


def _teams_accepts(char: str) -> bool:
    return (
        char.isspace()
        or char in _TEAMS_ALLOWED_PUNCT
        or unicodedata.category(char)[0] in ("L", "M", "N")
    )


def teams_guest_name(name: str) -> str:
    """`name` rewritten to pass Teams' guest-name check: each run of rejected characters becomes a
    " - " separator."""
    marked = "".join(c if _teams_accepts(c) else _REJECTED for c in name)
    adapted = re.sub(r"\s*\x00+\s*", " - ", marked)
    adapted = re.sub(r"(\s*-\s*){2,}", " - ", adapted)
    adapted = re.sub(r"\s+", " ", adapted)
    adapted = re.sub(r"^[\s-]+|[\s-]+$", "", adapted)
    return adapted or TEAMS_FALLBACK_GUEST_NAME


def platform_bot_name(platform: str | None, name: str) -> str:
    """The name the bot shows on `platform` when it is configured as `name`."""
    if not name:
        return name
    return teams_guest_name(name) if platform == "teams" else name
