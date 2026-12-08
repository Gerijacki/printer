"""Persistència SQLite (stdlib) per a treballs, plantilles i claus API."""
from __future__ import annotations

import json
import os
import sqlite3
import threading
from datetime import datetime, timezone

SCHEMA = """
CREATE TABLE IF NOT EXISTS jobs (
  id TEXT PRIMARY KEY, kind TEXT NOT NULL, title TEXT NOT NULL, status TEXT NOT NULL,
  created TEXT NOT NULL, finished TEXT, error TEXT, size INTEGER NOT NULL DEFAULT 0,
  data BLOB, key_name TEXT, callback_url TEXT, seq INTEGER
);
CREATE INDEX IF NOT EXISTS jobs_seq ON jobs(seq);
CREATE TABLE IF NOT EXISTS templates (
  id TEXT PRIMARY KEY, name TEXT NOT NULL UNIQUE, blocks TEXT NOT NULL, sample TEXT NOT NULL DEFAULT '{}',
  created TEXT NOT NULL, updated TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS api_keys (
  id TEXT PRIMARY KEY, name TEXT NOT NULL, hash TEXT NOT NULL UNIQUE, perms TEXT NOT NULL,
  created TEXT NOT NULL, last_used TEXT
);
"""


def now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


class DB:
    def __init__(self, path: str) -> None:
        if path != ":memory:":
            os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
        self._lock = threading.RLock()
        self._c = sqlite3.connect(path, check_same_thread=False, isolation_level=None)
        self._c.row_factory = sqlite3.Row
        with self._lock:
            if path != ":memory:":
                self._c.execute("PRAGMA journal_mode=WAL")
            self._c.executescript(SCHEMA)

    def q(self, sql: str, args: tuple = ()) -> list[sqlite3.Row]:
        with self._lock:
            return self._c.execute(sql, args).fetchall()

    def x(self, sql: str, args: tuple = ()) -> int:
        with self._lock:
            return self._c.execute(sql, args).rowcount

    # ---- jobs
    def job_insert(self, j: dict, data: bytes | None) -> None:
        with self._lock:
            seq = (self._c.execute("SELECT COALESCE(MAX(seq),0)+1 FROM jobs").fetchone()[0])
            self._c.execute(
                "INSERT INTO jobs(id,kind,title,status,created,finished,error,size,data,key_name,callback_url,seq)"
                " VALUES(?,?,?,?,?,?,?,?,?,?,?,?)",
                (j["id"], j["kind"], j["title"], j["status"], j["created"], j.get("finished"),
                 j.get("error"), j["size"], data, j.get("key_name"), j.get("callback_url"), seq))

    def job_update(self, job_id: str, **fields) -> None:
        if not fields:
            return
        cols = ", ".join(f"{k}=?" for k in fields)
        self.x(f"UPDATE jobs SET {cols} WHERE id=?", (*fields.values(), job_id))

    def job_data(self, job_id: str) -> bytes | None:
        rows = self.q("SELECT data FROM jobs WHERE id=?", (job_id,))
        return rows[0]["data"] if rows else None

    def jobs_recent(self, limit: int) -> list[sqlite3.Row]:
        return self.q("SELECT id,kind,title,status,created,finished,error,size,key_name,callback_url,"
                      "(data IS NOT NULL) AS has_data FROM jobs ORDER BY seq DESC LIMIT ?", (limit,))

    def jobs_pending(self) -> list[sqlite3.Row]:
        return self.q("SELECT id,kind,title,status,created,size,key_name,callback_url,data FROM jobs "
                      "WHERE status IN ('queued','printing') ORDER BY seq ASC")

    def jobs_prune(self, keep: int) -> None:
        self.x("DELETE FROM jobs WHERE seq <= (SELECT MAX(seq) FROM jobs) - ?", (keep,))

    def job_counts(self) -> dict[str, int]:
        return {r["status"]: r["n"] for r in self.q("SELECT status, COUNT(*) n FROM jobs GROUP BY status")}

    # ---- templates
    def tpl_list(self) -> list[dict]:
        return [self._tpl(r) for r in self.q("SELECT * FROM templates ORDER BY name COLLATE NOCASE")]

    def tpl_get(self, tid: str) -> dict | None:
        rows = self.q("SELECT * FROM templates WHERE id=? OR name=?", (tid, tid))
        return self._tpl(rows[0]) if rows else None

    def tpl_save(self, tid: str, name: str, blocks: list, sample: dict, *, create: bool) -> None:
        ts = now()
        if create:
            self.x("INSERT INTO templates(id,name,blocks,sample,created,updated) VALUES(?,?,?,?,?,?)",
                   (tid, name, json.dumps(blocks), json.dumps(sample), ts, ts))
        else:
            self.x("UPDATE templates SET name=?, blocks=?, sample=?, updated=? WHERE id=?",
                   (name, json.dumps(blocks), json.dumps(sample), ts, tid))

    def tpl_delete(self, tid: str) -> bool:
        return self.x("DELETE FROM templates WHERE id=?", (tid,)) > 0

    @staticmethod
    def _tpl(r: sqlite3.Row) -> dict:
        return {"id": r["id"], "name": r["name"], "blocks": json.loads(r["blocks"]),
                "sample": json.loads(r["sample"]), "created": r["created"], "updated": r["updated"]}

    # ---- api keys
    def key_by_hash(self, h: str) -> sqlite3.Row | None:
        rows = self.q("SELECT * FROM api_keys WHERE hash=?", (h,))
        return rows[0] if rows else None

    def key_touch(self, kid: str) -> None:
        self.x("UPDATE api_keys SET last_used=? WHERE id=?", (now(), kid))

    def key_add(self, kid: str, name: str, h: str, perms: list[str]) -> None:
        self.x("INSERT INTO api_keys(id,name,hash,perms,created) VALUES(?,?,?,?,?)",
               (kid, name, h, ",".join(perms), now()))

    def key_list(self) -> list[dict]:
        return [{"id": r["id"], "name": r["name"], "perms": r["perms"].split(","),
                 "created": r["created"], "last_used": r["last_used"]}
                for r in self.q("SELECT * FROM api_keys ORDER BY created")]

    def key_delete(self, kid: str) -> bool:
        return self.x("DELETE FROM api_keys WHERE id=?", (kid,)) > 0
