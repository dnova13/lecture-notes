"""SQLite 저장."""

from __future__ import annotations

import json
import sqlite3
from collections.abc import Iterable
from dataclasses import asdict
from pathlib import Path

from app.layout import Box, layout
from app.stt import Speech

SCHEMA = """
CREATE TABLE IF NOT EXISTS lectures (
    id INTEGER PRIMARY KEY,
    title TEXT NOT NULL,
    created_at TEXT NOT NULL DEFAULT (datetime('now')),
    finished_at TEXT
);
CREATE TABLE IF NOT EXISTS scenes (
    id INTEGER PRIMARY KEY,
    lecture_id INTEGER NOT NULL REFERENCES lectures(id) ON DELETE CASCADE,
    started_at REAL NOT NULL,
    captured_at REAL NOT NULL,
    text TEXT NOT NULL,
    lines TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS scenes_by_time ON scenes(lecture_id, started_at);
CREATE TABLE IF NOT EXISTS speeches (
    id INTEGER PRIMARY KEY,
    lecture_id INTEGER NOT NULL REFERENCES lectures(id) ON DELETE CASCADE,
    start REAL NOT NULL,
    "end" REAL NOT NULL,
    text TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS speeches_by_time ON speeches(lecture_id, start);
CREATE TABLE IF NOT EXISTS summaries (
    lecture_id INTEGER PRIMARY KEY REFERENCES lectures(id) ON DELETE CASCADE,
    model TEXT NOT NULL,
    data TEXT NOT NULL
);
"""


class Store:
    """기록 파일. 스레드마다 따로 만들어 써야 합니다."""

    def __init__(self, path: str | Path):
        if str(path) != ":memory:":
            Path(path).parent.mkdir(parents=True, exist_ok=True)
        self.db = sqlite3.connect(path, timeout=30)
        self.db.row_factory = sqlite3.Row
        self.db.execute("PRAGMA foreign_keys = ON")
        self.db.executescript(SCHEMA)

    def close(self) -> None:
        self.db.close()

    def __enter__(self) -> Store:
        return self

    def __exit__(self, *_) -> None:
        self.close()

    def add_lecture(self, title: str) -> int:
        with self.db:
            return self.db.execute("INSERT INTO lectures (title) VALUES (?)", (title,)).lastrowid

    def finish_lecture(self, lecture_id: int) -> None:
        with self.db:
            self.db.execute("UPDATE lectures SET finished_at = datetime('now') WHERE id = ?", (lecture_id,))

    def delete_lecture(self, lecture_id: int) -> None:
        with self.db:
            self.db.execute("DELETE FROM lectures WHERE id = ?", (lecture_id,))

    def lecture(self, lecture_id: int) -> sqlite3.Row | None:
        return self.db.execute("SELECT * FROM lectures WHERE id = ?", (lecture_id,)).fetchone()

    def lectures(self) -> list[sqlite3.Row]:
        return self.db.execute("SELECT * FROM lectures ORDER BY id DESC").fetchall()

    def add_scene(self, lecture_id: int, started_at: float, captured_at: float, boxes: list[Box], height: int) -> bool:
        """읽은 글자 상자를 그대로 저장합니다. 글자가 없으면 저장하지 않고 False."""
        text = "\n\n".join(block.text for block in layout(boxes, height))
        if not text:
            return False
        data = json.dumps({"height": height, "boxes": [asdict(b) for b in boxes]}, ensure_ascii=False)
        with self.db:
            self.db.execute(
                "INSERT INTO scenes (lecture_id, started_at, captured_at, text, lines) VALUES (?, ?, ?, ?, ?)",
                (lecture_id, started_at, captured_at, text, data),
            )
        return True

    def scenes(self, lecture_id: int) -> list[tuple[float, float, list[Box], int]]:
        """(바뀐 때, 화면을 잡은 때, 글자 상자, 화면 높이) 목록."""
        rows = self.db.execute(
            "SELECT * FROM scenes WHERE lecture_id = ? ORDER BY started_at, id", (lecture_id,)
        ).fetchall()
        out = []
        for row in rows:
            data = json.loads(row["lines"])
            if isinstance(data, list):  # 줄 단위로 저장하던 예전 기록
                data = {"height": 0, "boxes": data}
            boxes = [Box(**b) for b in data["boxes"]]
            out.append((row["started_at"], row["captured_at"], boxes, data["height"]))
        return out

    def add_speeches(self, lecture_id: int, speeches: Iterable[Speech]) -> None:
        with self.db:
            self.db.executemany(
                'INSERT INTO speeches (lecture_id, start, "end", text) VALUES (?, ?, ?, ?)',
                [(lecture_id, s.start, s.end, s.text) for s in speeches],
            )

    def speeches(self, lecture_id: int) -> list[sqlite3.Row]:
        return self.db.execute(
            "SELECT * FROM speeches WHERE lecture_id = ? ORDER BY start, id", (lecture_id,)
        ).fetchall()

    def save_summary(self, lecture_id: int, model: str, data: dict) -> None:
        with self.db:
            self.db.execute("INSERT OR REPLACE INTO summaries VALUES (?, ?, ?)",
                            (lecture_id, model, json.dumps(data, ensure_ascii=False)))

    def summary(self, lecture_id: int) -> dict | None:
        row = self.db.execute("SELECT data FROM summaries WHERE lecture_id = ?", (lecture_id,)).fetchone()
        return json.loads(row["data"]) if row else None
