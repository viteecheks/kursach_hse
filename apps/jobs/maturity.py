"""Один локальный проход фоновой задачи без обращения к почте или банку."""

import argparse
import sqlite3
from contextlib import closing
from dataclasses import dataclass
from datetime import date, datetime, timezone
from pathlib import Path
from uuid import uuid4
from zoneinfo import ZoneInfo


@dataclass(frozen=True)
class Holding:
    holding_id: int
    maturity: date
    user_zone: str
    active: bool = True


def run_once(database: Path, holding: Holding, now: datetime) -> bool:
    """Создать одно событие на договор и срок, включая пропущенный T−14."""
    if now.utcoffset() is None:
        raise ValueError("Нужно время с часовым поясом")
    today = now.astimezone(ZoneInfo(holding.user_zone)).date()
    if not holding.active or not 1 <= (holding.maturity - today).days <= 14:
        return False

    key = f"holding-{holding.holding_id}-maturity-{holding.maturity}-d14"
    with closing(sqlite3.connect(database, timeout=10)) as db, db:
        db.execute("""
            CREATE TABLE IF NOT EXISTS maturity_events (
                event_key TEXT PRIMARY KEY NOT NULL,
                event_id TEXT UNIQUE NOT NULL,
                kind TEXT NOT NULL,
                holding_id INTEGER NOT NULL,
                maturity TEXT NOT NULL,
                created_at TEXT NOT NULL
            )
        """)
        inserted = db.execute("""
            INSERT INTO maturity_events
                (event_key, event_id, kind, holding_id, maturity, created_at)
            VALUES (?, ?, 'maturity.due.v1', ?, ?, ?)
            ON CONFLICT(event_key) DO NOTHING
        """, (key, str(uuid4()), holding.holding_id, holding.maturity.isoformat(),
              now.astimezone(timezone.utc).isoformat()))
        return inserted.rowcount == 1


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("database", type=Path)
    args = parser.parse_args()
    demo = Holding(7, date(2027, 4, 15), "Europe/Moscow")
    created = run_once(args.database, demo, datetime(2027, 4, 1, 9, tzinfo=timezone.utc))
    print("Создано событий:", int(created))
