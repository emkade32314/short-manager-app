"""Stan programu w SQLite: filmy, rolki, pomysły, pobrania, urządzenia i dziennik błędów. Przeżywa restart w dowolnym momencie."""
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
CREATE TABLE IF NOT EXISTS idea_jobs (
    id INTEGER PRIMARY KEY AUTOINCREMENT, topic TEXT NOT NULL, status TEXT NOT NULL DEFAULT 'queued', message TEXT NOT NULL DEFAULT '',
    work TEXT, attempts INTEGER NOT NULL DEFAULT 0, retry_at REAL, created REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS ideas (
    id INTEGER PRIMARY KEY AUTOINCREMENT, title TEXT NOT NULL, body TEXT, done INTEGER NOT NULL DEFAULT 0,
    removed INTEGER NOT NULL DEFAULT 0, created REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS downloads (
    id INTEGER PRIMARY KEY AUTOINCREMENT, url TEXT NOT NULL, platform TEXT NOT NULL, title TEXT NOT NULL DEFAULT '', kind TEXT NOT NULL,
    lines INTEGER NOT NULL, status TEXT NOT NULL DEFAULT 'queued', progress REAL NOT NULL DEFAULT 0, message TEXT NOT NULL DEFAULT '',
    count INTEGER, files TEXT, attempts INTEGER NOT NULL DEFAULT 0, retry_at REAL, created REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS devices (
    id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT NOT NULL, secret_hash TEXT NOT NULL UNIQUE, added REAL NOT NULL, seen REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS journal (
    id INTEGER PRIMARY KEY AUTOINCREMENT, at REAL NOT NULL, area TEXT NOT NULL, what TEXT NOT NULL,
    why TEXT NOT NULL, todo TEXT NOT NULL, details TEXT NOT NULL
);
"""
ADDED = {"shorts": {"speech": "TEXT", "length": "REAL"}}  # kolumny dopisywane także do bazy sprzed ich dodania
JSON_FIELDS = {"moments", "opening", "speech", "work", "body", "files"}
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


# Foldery zdradzają nazwy dysków i właściciela, a do zrozumienia błędu wystarczy nazwa pliku.
_FOLDERS = re.compile(r'(?:/Volumes/[^/\n"]+|/Users/[^/\s"]+|~(?=/))(?:/(?:[^/\n"~]*[^/\s"~]/)*)?')


def hide_paths(text):
    return _FOLDERS.sub(lambda found: "…/" if found[0].endswith("/") else "…", text)


class Store:
    def __init__(self, path):
        self._lock = threading.RLock()
        self._db = sqlite3.connect(path, check_same_thread=False, isolation_level=None)
        self._db.row_factory = sqlite3.Row
        self._db.execute("PRAGMA foreign_keys = ON")
        self._db.executescript(SCHEMA)
        for table, columns in ADDED.items():
            known = {row["name"] for row in self._db.execute(f"PRAGMA table_info({table})")}
            for name in columns.keys() - known:
                self._db.execute(f"ALTER TABLE {table} ADD COLUMN {name} {columns[name]}")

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

    def end_waiting(self):
        """Nowy klucz, model albo folder: to, co czeka na swoją godzinę, może spróbować od razu."""
        for table in ("films", "idea_jobs", "downloads"):
            self._run(f"UPDATE {table} SET retry_at = NULL WHERE status = 'waiting'")

    def unfinished(self):
        """Ile filmów, rolek i pobrań jest jeszcze w drodze."""
        return self._rows("""SELECT (SELECT count(*) FROM films WHERE status NOT IN ('done', 'error'))
                                  + (SELECT count(*) FROM shorts WHERE status = 'waiting_folder')
                                  + (SELECT count(*) FROM downloads WHERE status NOT IN ('done', 'error')) AS total""")[0]["total"]

    def busy(self):
        """Czy jest coś do zrobienia, razem z pomysłami."""
        return self.unfinished() > 0 or any(job["status"] != "error" for job in self.idea_jobs())

    def add_idea_job(self, topic):
        return self._run("INSERT INTO idea_jobs (topic, created) VALUES (?, ?)", (topic, time.time())).lastrowid

    def idea_jobs(self):
        return self._rows("SELECT * FROM idea_jobs ORDER BY id")

    def idea_job(self, job_id):
        return next(iter(self._rows("SELECT * FROM idea_jobs WHERE id = ?", (job_id,))), None)

    def update_idea_job(self, job_id, **fields):
        self._update("idea_jobs", job_id, fields)

    def remove_idea_job(self, job_id):
        self._run("DELETE FROM idea_jobs WHERE id = ?", (job_id,))

    def finish_idea_job(self, job_id, ideas):
        """Pomysły na listę, a zlecenie z listy, w jednym ruchu. Odwołane zlecenie nie zostawia pomysłów."""
        with self._lock:
            self._db.execute("BEGIN")
            try:
                if self._db.execute("DELETE FROM idea_jobs WHERE id = ?", (job_id,)).rowcount:
                    self._db.executemany("INSERT INTO ideas (title, body, created) VALUES (?, ?, ?)",
                                         [(i["title"], json.dumps(i, ensure_ascii=False), time.time()) for i in ideas])
                self._db.execute("COMMIT")
            except BaseException:
                self._db.execute("ROLLBACK")
                raise

    def ideas(self):
        """Same nazwy. Treść jednego pomysłu daje `idea`."""
        return self._rows("SELECT id, title, done, created FROM ideas WHERE NOT removed ORDER BY id")

    def idea(self, idea_id):
        return next(iter(self._rows("SELECT * FROM ideas WHERE id = ? AND NOT removed", (idea_id,))), None)

    def idea_titles(self):
        """Wszystkie nazwy, także usuniętych, żeby nie wracały w nowych pomysłach."""
        return [row["title"] for row in self._rows("SELECT title FROM ideas ORDER BY id")]

    def update_idea(self, idea_id, **fields):
        self._update("ideas", idea_id, fields)

    def remove_idea(self, idea_id):
        self._run("UPDATE ideas SET removed = 1, body = NULL WHERE id = ?", (idea_id,))

    def add_download(self, url, platform, title, kind, lines):
        return self._run("INSERT INTO downloads (url, platform, title, kind, lines, created) VALUES (?, ?, ?, ?, ?, ?)",
                         (url, platform, title, kind, lines, time.time())).lastrowid

    def downloads(self):
        return self._rows("SELECT * FROM downloads ORDER BY id")

    def download(self, download_id):
        return next(iter(self._rows("SELECT * FROM downloads WHERE id = ?", (download_id,))), None)

    def update_download(self, download_id, **fields):
        self._update("downloads", download_id, fields)

    def remove_download(self, download_id):
        self._run("DELETE FROM downloads WHERE id = ?", (download_id,))

    def add_device(self, name, secret_hash, now):
        self._run("INSERT INTO devices (name, secret_hash, added, seen) VALUES (?, ?, ?, ?)", (name, secret_hash, now, now))

    def devices(self):
        return self._rows("SELECT id, name, added, seen FROM devices ORDER BY id")

    def device(self, secret_hash):
        return next(iter(self._rows("SELECT id, name, added, seen FROM devices WHERE secret_hash = ?", (secret_hash,))), None)

    def see_device(self, device_id, now):
        self._update("devices", device_id, {"seen": now})

    def remove_device(self, device_id):
        self._run("DELETE FROM devices WHERE id = ?", (device_id,))

    def log(self, area, what, why="", todo="", details=""):
        """Wpis w dzienniku: co robił program, co się stało, dlaczego i co z tym zrobić."""
        self._run("INSERT INTO journal (at, area, what, why, todo, details) VALUES (?, ?, ?, ?, ?, ?)",
                  (time.time(), *(scrub(t) for t in (area, what, why, todo, str(details)[-4000:]))))

    def journal(self, limit=200):
        return self._rows("SELECT * FROM journal ORDER BY id DESC LIMIT ?", (limit,))
