"""A Markdown score badge for a repository's README.

The badge is a static shields.io image, so it shows the score at the time it
was generated. `web/src/badge.ts` produces the same snippet for the web UI.
"""
from __future__ import annotations

from urllib.parse import quote

from airx.scoring import ScoreCard

PROJECT_URL = "https://github.com/YoavLax/agent-compass"
HOSTED_URL = "https://agentcompass.ashymeadow-b5411f47.eastus.azurecontainerapps.io/"

_COLORS = {"A": "brightgreen", "B": "green", "C": "yellow", "D": "orange", "E": "red", "F": "red"}


def to_badge(card: ScoreCard, github_repo: str | None = None) -> str:
    """`github_repo` ("owner/name") links the badge to that repository's live report."""
    # Truncated, not rounded: 89.6 is a B and must not be shown as 90.
    message = quote(f"{card.grade} {int(card.overall)}/100", safe="")
    image = f"https://img.shields.io/badge/AI--Ready-{message}-{_COLORS[card.grade]}"
    link = f"{HOSTED_URL}?repo={github_repo}" if github_repo else PROJECT_URL
    return f"[![AI-Ready: {card.grade}]({image})]({link})"
