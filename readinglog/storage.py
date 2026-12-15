from __future__ import annotations

import sqlite3
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from typing import Iterator


@dataclass(frozen=True)
class Book:
    id: int
    title: str
    total_pages: int | None
    pages_read: int
    status: str

    @property
    def percent_read(self) -> int | None:
        if self.total_pages is None:
            return None
        return min(100, round(self.pages_read * 100 / self.total_pages))


@dataclass(frozen=True)
class ReadingEntry:
    book_id: int
    day: date
    pages: int


@dataclass(frozen=True)
class ProgressData:
    entries: tuple[ReadingEntry, ...]


class ReadingStore:
    def __init__(self, database: str | Path):
        self.database = str(database)

    def _connect(self) -> sqlite3.Connection:
        connection = sqlite3.connect(self.database)
        connection.row_factory = sqlite3.Row
        connection.execute("PRAGMA foreign_keys = ON")
        return connection

    @contextmanager
    def _connection(self) -> Iterator[sqlite3.Connection]:
        connection = self._connect()
        try:
            with connection:
                yield connection
        finally:
            connection.close()

    def initialize(self) -> None:
        if self.database != ":memory:":
            Path(self.database).parent.mkdir(parents=True, exist_ok=True)
        with self._connection() as connection:
            connection.executescript(
                """
                CREATE TABLE IF NOT EXISTS books (
                    id INTEGER PRIMARY KEY,
                    title TEXT NOT NULL,
                    total_pages INTEGER CHECK (total_pages IS NULL OR total_pages > 0),
                    status TEXT NOT NULL DEFAULT 'reading'
                        CHECK (status IN ('reading', 'paused', 'finished'))
                );
                CREATE TABLE IF NOT EXISTS reading_entries (
                    id INTEGER PRIMARY KEY,
                    book_id INTEGER NOT NULL REFERENCES books(id) ON DELETE CASCADE,
                    day TEXT NOT NULL,
                    pages INTEGER NOT NULL CHECK (pages > 0)
                );
                CREATE INDEX IF NOT EXISTS reading_entries_by_day
                    ON reading_entries(day);
                """
            )

    @staticmethod
    def _clean_title(title: object) -> str:
        if not isinstance(title, str):
            raise ValueError("Book title must be text.")
        title = title.strip()
        if not title:
            raise ValueError("Enter a book title.")
        if len(title) > 120:
            raise ValueError("Book titles must be 120 characters or fewer.")
        return title

    @staticmethod
    def _page_count(value: object, *, optional: bool = False) -> int | None:
        if optional and value == "":
            return None
        try:
            count = int(value)
        except (TypeError, ValueError) as exc:
            raise ValueError("Enter a whole number of pages.") from exc
        if count <= 0:
            raise ValueError("Page counts must be greater than zero.")
        return count

    def add_book(self, title: str, total_pages: object) -> int:
        clean_title = self._clean_title(title)
        page_total = self._page_count(total_pages, optional=True)
        with self._connection() as connection:
            cursor = connection.execute(
                "INSERT INTO books (title, total_pages) VALUES (?, ?)",
                (clean_title, page_total),
            )
            return int(cursor.lastrowid)

    def rename_book(self, book_id: int, title: str) -> bool:
        clean_title = self._clean_title(title)
        with self._connection() as connection:
            cursor = connection.execute(
                "UPDATE books SET title = ? WHERE id = ?", (clean_title, book_id)
            )
            return cursor.rowcount == 1

    def log_pages(self, book_id: int, pages: object, day: date) -> bool:
        page_count = self._page_count(pages)
        with self._connection() as connection:
            book = connection.execute(
                "SELECT status FROM books WHERE id = ?", (book_id,)
            ).fetchone()
            if book is None:
                return False
            if book["status"] == "finished":
                raise ValueError("A finished book cannot receive more reading pages.")
            if book["status"] == "paused":
                raise ValueError("Resume a paused book before logging pages.")
            connection.execute(
                "INSERT INTO reading_entries (book_id, day, pages) VALUES (?, ?, ?)",
                (book_id, day.isoformat(), page_count),
            )
            return True

    def set_status(self, book_id: int, status: str) -> bool:
        if status not in {"reading", "paused", "finished"}:
            raise ValueError("Invalid book status.")
        with self._connection() as connection:
            cursor = connection.execute(
                "UPDATE books SET status = ? WHERE id = ?", (status, book_id)
            )
            return cursor.rowcount == 1

    def delete_book(self, book_id: int) -> bool:
        with self._connection() as connection:
            cursor = connection.execute("DELETE FROM books WHERE id = ?", (book_id,))
            return cursor.rowcount == 1

    def list_books(self) -> tuple[Book, ...]:
        with self._connection() as connection:
            rows = connection.execute(
                """
                SELECT b.id, b.title, b.total_pages, b.status,
                       COALESCE(SUM(e.pages), 0) AS pages_read
                  FROM books AS b
                  LEFT JOIN reading_entries AS e ON e.book_id = b.id
                 GROUP BY b.id
                 ORDER BY b.id DESC
                """
            ).fetchall()
        return tuple(
            Book(
                id=row["id"],
                title=row["title"],
                total_pages=row["total_pages"],
                pages_read=row["pages_read"],
                status=row["status"],
            )
            for row in rows
        )

    def progress_data(self) -> ProgressData:
        with self._connection() as connection:
            rows = connection.execute(
                "SELECT book_id, day, pages FROM reading_entries"
            ).fetchall()
        return ProgressData(
            tuple(
                ReadingEntry(
                    row["book_id"], date.fromisoformat(row["day"]), row["pages"]
                )
                for row in rows
            )
        )
