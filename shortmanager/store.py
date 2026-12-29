"""Stan programu w SQLite: filmy, rolki i dziennik błędów. Przeżywa restart w dowolnym momencie."""
import json
import re
import sqlite3
import threading
import time
from pathlib import Path

SCHEMA = """
CREATE TABLE IF NOT EXISTS films (
    id TEXT PRIMARY KEY, url TEXT NOT NULL, title TEXT NOT NULL DEFAULT '', duration REAL,
    status TEXT NOT NULL DEFAULT 'queued', progress REAL NOT NULL DEFAULT 0, message TEXT NOT NULL DEFAULT '',
    file TEXT, moments TEXT, attempts INTEGER NOT NULL DEFAULT 0, retry_at REAL, created REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS shorts (
    id INTEGER PRIMARY KEY AUTOINCREMENT, film_id TEXT NOT NULL REFERENCES films(id) ON DELETE CASCADE,
    pair INTEGER NOT NULL DEFAULT 0, part TEXT, title TEXT NOT NULL, start_s REAL NOT NULL, end_s REAL NOT NULL,
    latest_start_s REAL, first_words TEXT, why TEXT, score REAL, opening TEXT,
    status TEXT NOT NULL DEFAULT 'queued', progress REAL NOT NULL DEFAULT 0, message TEXT NOT NULL DEFAULT '', file TEXT
);
CREATE TABLE IF NOT EXISTS journal (
    id INTEGER PRIMARY KEY AUTOINCREMENT, at REAL NOT NULL, area TEXT NOT NULL, what TEXT NOT NULL,
    why TEXT NOT NULL, todo TEXT NOT NULL, details TEXT NOT NULL
);
"""
JSON_FIELDS = {"moments", "opening"}
SHORT_FIELDS = ("pair", "part", "title", "start_s", "end_s", "latest_start_s", "first_words", "why", "score")

_SECRETS = [
    (re.compile(r"AIza[\w-]{20,}|AQ\.[\w-]{20,}"), "[klucz]"),
    (re.compile(r"gh[pousr]_\w{20,}|github_pat_\w{20,}"), "[token]"),
    (re.compile(r"(?i)\b(key|token|access_token|secret|password)=[^&\s\"']+"), r"\1=[ukryte]"),
    (re.compile(r"[\w.+-]+@[\w-]+\.[\w.-]+"), "[e-mail]"),
]


def scrub(text):
    """Usuwa klucze, adresy e-mail i nazwę katalogu domowego z tekstu, który ktoś może zobaczyć."""
    text = str(text).replace(str(Path.home()), "~")
    for pattern, replacement in _SECRETS:
        text = pattern.sub(replacement, text)
    return text


class Store:
    def __init__(self, path):
        self._lock = threading.RLock()
        self._db = sqlite3.connect(path, check_same_thread=False, isolation_level=None)
        self._db.row_factory = sqlite3.Row
        self._db.execute("PRAGMA foreign_keys = ON")
        self._db.executescript(SCHEMA)

    def _run(self, sql, args=()):
        with self._lock:
            return self._db.execute(sql, args)

    def _rows(self, sql, args=()):
        with self._lock:
            rows = [dict(r) for r in self._db.execute(sql, args)]
        for row in rows:
            for key in JSON_FIELDS & row.keys():
                row[key] = json.loads(row[key]) if row[key] else None
        return rows

    def _update(self, table, row_id, fields):
        values = [json.dumps(v, ensure_ascii=False) if k in JSON_FIELDS and v is not None else v
                  for k, v in fields.items()]
        columns = ", ".join(f"{k} = ?" for k in fields)
        self._run(f"UPDATE {table} SET {columns} WHERE id = ?", (*values, row_id))

    def add_film(self, video_id, url):
        cursor = self._run("INSERT OR IGNORE INTO films (id, url, created) VALUES (?, ?, ?)", (video_id, url, time.time()))
        return self.film(video_id), cursor.rowcount == 1

    def films(self):
        return self._rows("SELECT * FROM films ORDER BY created, rowid")

    def film(self, film_id):
        return next(iter(self._rows("SELECT * FROM films WHERE id = ?", (film_id,))), None)

    def update_film(self, film_id, **fields):
        self._update("films", film_id, fields)

    def remove_film(self, film_id):
        self._run("DELETE FROM films WHERE id = ?", (film_id,))

    def add_shorts(self, film_id, shorts):
        with self._lock:
            for short in shorts:
                fields = {k: short[k] for k in SHORT_FIELDS if k in short}
                marks = ", ".join("?" * (len(fields) + 1))
                self._run(f"INSERT INTO shorts (film_id, {', '.join(fields)}) VALUES ({marks})", (film_id, *fields.values()))

    def shorts(self, film_id):
        return self._rows("SELECT * FROM shorts WHERE film_id = ? ORDER BY id", (film_id,))

    def short(self, short_id):
        return next(iter(self._rows("SELECT * FROM shorts WHERE id = ?", (short_id,))), None)

    def update_short(self, short_id, **fields):
        self._update("shorts", short_id, fields)

    def log(self, area, what, why="", todo="", details=""):
        """Wpis w dzienniku: co robił program, co się stało, dlaczego i co z tym zrobić."""
        self._run("INSERT INTO journal (at, area, what, why, todo, details) VALUES (?, ?, ?, ?, ?, ?)",
                  (time.time(), *(scrub(t) for t in (area, what, why, todo, str(details)[-4000:]))))

    def journal(self, limit=200):
        return self._rows("SELECT * FROM journal ORDER BY id DESC LIMIT ?", (limit,))
