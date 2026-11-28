"""Reference library: a local SQLite file. Zero configuration.

Dedup is by DOI first, then by normalised title. A paper that is already
in the library is skipped and the skip is logged — re-running the agent
never creates duplicates.
"""

import sqlite3

from . import config

SCHEMA = """
CREATE TABLE IF NOT EXISTS papers (
    id INTEGER PRIMARY KEY,
    doi TEXT UNIQUE,
    title TEXT NOT NULL,
    authors TEXT,
    year INTEGER,
    abstract TEXT,
    summary TEXT,
    keywords TEXT,
    status TEXT NOT NULL DEFAULT 'new',
    flagged INTEGER NOT NULL DEFAULT 0,
    flag_reasons TEXT,
    source TEXT,
    added_at TEXT NOT NULL DEFAULT (datetime('now'))
);
CREATE TABLE IF NOT EXISTS deadlines (
    id TEXT PRIMARY KEY,
    title TEXT NOT NULL,
    due TEXT NOT NULL,
    kind TEXT,
    reminded INTEGER NOT NULL DEFAULT 0
);
"""


class Library:
    def __init__(self, db_path=None):
        self.db_path = db_path or config.LIBRARY_DB
        self.conn = sqlite3.connect(self.db_path)
        self.conn.executescript(SCHEMA)
        self.conn.commit()

    def close(self):
        self.conn.close()

    def find_by_doi(self, doi: str):
        if not doi:
            return None
        row = self.conn.execute(
            "SELECT * FROM papers WHERE doi = ?", (doi,)).fetchone()
        return row

    def find_by_title(self, title: str):
        row = self.conn.execute(
            "SELECT * FROM papers WHERE lower(title) = lower(?)",
            (title.strip(),)).fetchone()
        return row

    def add_paper(self, paper: dict, summary: str, keywords: list[str],
                  flagged: bool = False, reasons: str = "") -> int:
        cur = self.conn.execute(
            """INSERT INTO papers (doi, title, authors, year, abstract,
                                   summary, keywords, status, flagged,
                                   flag_reasons, source)
               VALUES (?, ?, ?, ?, ?, ?, ?, 'new', ?, ?, ?)""",
            (paper.get("doi"), paper.get("title"), paper.get("authors"),
             paper.get("year"), paper.get("abstract"), summary,
             ", ".join(keywords), 1 if flagged else 0, reasons,
             paper.get("source", "seed")))
        self.conn.commit()
        return cur.lastrowid

    def list_new(self):
        return self.conn.execute(
            "SELECT doi, title, summary, keywords, flagged FROM papers "
            "WHERE status = 'new' ORDER BY added_at").fetchall()

    def count(self) -> int:
        return self.conn.execute("SELECT COUNT(*) FROM papers").fetchone()[0]

    def upsert_deadline(self, deadline: dict) -> None:
        self.conn.execute(
            """INSERT INTO deadlines (id, title, due, kind) VALUES (?, ?, ?, ?)
               ON CONFLICT(id) DO UPDATE SET title=excluded.title,
               due=excluded.due, kind=excluded.kind""",
            (deadline["id"], deadline["title"], deadline["due"],
             deadline.get("kind", "")))
        self.conn.commit()

    def list_deadlines(self):
        return self.conn.execute(
            "SELECT id, title, due, kind FROM deadlines ORDER BY due").fetchall()
