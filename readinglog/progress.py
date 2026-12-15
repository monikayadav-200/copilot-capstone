from __future__ import annotations

from dataclasses import dataclass
from datetime import date, timedelta

from readinglog.storage import ProgressData


@dataclass(frozen=True)
class ReadingProgress:
    daily_pages: int
    weekly_pages: int
    week_start: date


def calculate_progress(data: ProgressData, today: date) -> ReadingProgress:
    daily_pages = sum(entry.pages for entry in data.entries if entry.day == today)
    week_start = today - timedelta(days=today.weekday())
    weekly_pages = sum(
        entry.pages for entry in data.entries if week_start <= entry.day <= today
    )
    return ReadingProgress(daily_pages, weekly_pages, week_start)
