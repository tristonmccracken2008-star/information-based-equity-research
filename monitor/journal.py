"""Persistent event journal (SQLite, WAL mode).

Two kinds of repetition are removed: a filing seen by several pollers, and a sentence that already appeared in
an earlier document. An item whose processing was interrupted is returned again after a restart.
"""
from __future__ import annotations

import hashlib
import re
import sqlite3
import threading
from pathlib import Path

from .clock import iso, now_utc

SCHEMA = """
PRAGMA journal_mode=WAL;
CREATE TABLE IF NOT EXISTS items(
  source TEXT, item_id TEXT, first_seen_utc TEXT, published_utc TEXT, form TEXT, title TEXT, url TEXT,
  finished_utc TEXT, PRIMARY KEY(source, item_id));
CREATE TABLE IF NOT EXISTS sentences(hash TEXT PRIMARY KEY, first_seen_utc TEXT, origin TEXT);
CREATE TABLE IF NOT EXISTS source_health(
  source TEXT PRIMARY KEY, last_ok_utc TEXT, last_error_utc TEXT, last_error TEXT, failures INTEGER DEFAULT 0);
"""

_SPACES = re.compile(r"\s+")
_OTHER = re.compile(r"[^a-z0-9$%.,]+")


def sentence_hash(sentence: str) -> str:
    text = _SPACES.sub(" ", _OTHER.sub(" ", sentence.lower().replace("\u2019", "'"))).strip()
    return hashlib.sha1(text.encode()).hexdigest()


class Journal:
    def __init__(self, path: str | Path):
        self.lock = threading.RLock()
        self.db = sqlite3.connect(str(path), check_same_thread=False, timeout=30, isolation_level=None)
        self.db.row_factory = sqlite3.Row
        self.db.executescript(SCHEMA)

    def first_time(self, item) -> bool:
        """Record an item. True only for the first poller that reports it."""
        with self.lock:
            cursor = self.db.execute(
                "INSERT OR IGNORE INTO items(source,item_id,first_seen_utc,published_utc,form,title,url)"
                " VALUES(?,?,?,?,?,?,?)",
                (item.source, item.item_id, iso(now_utc()), iso(item.published), item.form, item.title, item.url))
            return cursor.rowcount == 1

    def finish(self, item):
        with self.lock:
            self.db.execute("UPDATE items SET finished_utc=? WHERE source=? AND item_id=?",
                            (iso(now_utc()), item.source, item.item_id))

    def unfinished(self) -> list[dict]:
        """Items detected but never finished, for example because the process stopped in between."""
        with self.lock:
            return [dict(row) for row in self.db.execute(
                "SELECT * FROM items WHERE finished_utc IS NULL ORDER BY first_seen_utc")]

    def new_sentences(self, sentences: list[str], origin: str) -> list[str]:
        """Return the sentences not seen in any earlier document, and remember them."""
        fresh = []
        with self.lock:
            for sentence in sentences:
                cursor = self.db.execute("INSERT OR IGNORE INTO sentences VALUES(?,?,?)",
                                         (sentence_hash(sentence), iso(now_utc()), origin))
                if cursor.rowcount == 1:
                    fresh.append(sentence)
        return fresh

    def source_ok(self, source: str):
        with self.lock:
            self.db.execute("INSERT INTO source_health(source,last_ok_utc) VALUES(?,?) ON CONFLICT(source)"
                            " DO UPDATE SET last_ok_utc=excluded.last_ok_utc, failures=0", (source, iso(now_utc())))

    def source_failed(self, source: str, error: str) -> int:
        """Record a failure and return the number of consecutive failures."""
        with self.lock:
            self.db.execute("INSERT INTO source_health(source,last_error_utc,last_error,failures) VALUES(?,?,?,1)"
                            " ON CONFLICT(source) DO UPDATE SET last_error_utc=excluded.last_error_utc,"
                            " last_error=excluded.last_error, failures=failures+1",
                            (source, iso(now_utc()), error[:500]))
            return self.db.execute("SELECT failures FROM source_health WHERE source=?", (source,)).fetchone()[0]

    def close(self):
        self.db.close()
