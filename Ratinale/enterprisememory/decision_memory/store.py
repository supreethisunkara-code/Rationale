"""Hindsight memory: decisions linked to people, outcomes, sources and each other (SQLite + FTS5)."""
import datetime as dt
import sqlite3
import threading

from .textutil import fts_query

SCHEMA = """
PRAGMA foreign_keys=ON;
CREATE TABLE IF NOT EXISTS sources(
  id INTEGER PRIMARY KEY, kind TEXT, ref TEXT, title TEXT, author TEXT, ts TEXT, text TEXT,
  UNIQUE(kind, ref));
CREATE TABLE IF NOT EXISTS decisions(
  id INTEGER PRIMARY KEY, title TEXT NOT NULL, decision TEXT NOT NULL, reasoning TEXT DEFAULT '',
  topic TEXT DEFAULT '', decided_at TEXT, owner TEXT, status TEXT DEFAULT 'active',
  source_id INTEGER REFERENCES sources(id), quote TEXT DEFAULT '', created_at TEXT);
CREATE TABLE IF NOT EXISTS people(id INTEGER PRIMARY KEY, name TEXT UNIQUE);
CREATE TABLE IF NOT EXISTS decision_people(
  decision_id INTEGER REFERENCES decisions(id), person_id INTEGER REFERENCES people(id), role TEXT,
  PRIMARY KEY(decision_id, person_id, role));
CREATE TABLE IF NOT EXISTS outcomes(
  id INTEGER PRIMARY KEY, decision_id INTEGER REFERENCES decisions(id), description TEXT,
  sentiment TEXT, source_id INTEGER, recorded_at TEXT);
CREATE TABLE IF NOT EXISTS links(
  from_id INTEGER, to_id INTEGER, relation TEXT, note TEXT DEFAULT '',
  PRIMARY KEY(from_id, to_id, relation));
CREATE TABLE IF NOT EXISTS flags(
  id INTEGER PRIMARY KEY, kind TEXT, decision_id INTEGER, new_decision_id INTEGER, explanation TEXT,
  owner TEXT, status TEXT DEFAULT 'open', resolution TEXT DEFAULT '', created_at TEXT);
CREATE VIRTUAL TABLE IF NOT EXISTS decisions_fts USING fts5(
  title, decision, reasoning, topic, tokenize='porter unicode61');
"""


def now() -> str:
    return dt.datetime.now().isoformat(timespec="seconds")


class Memory:
    def __init__(self, path: str = "decision_memory.db"):
        self.path = path
        self.db = sqlite3.connect(path, check_same_thread=False)
        self.db.row_factory = sqlite3.Row
        self.db.executescript(SCHEMA)
        self.lock = threading.RLock()

    # ---- sources -------------------------------------------------------
    def has_source(self, kind, ref) -> bool:
        return self.db.execute("SELECT 1 FROM sources WHERE kind=? AND ref=?", (kind, ref)).fetchone() is not None

    def add_source(self, kind, ref, title, author, ts, text) -> int:
        with self.lock:
            cur = self.db.execute(
                "INSERT INTO sources(kind,ref,title,author,ts,text) VALUES(?,?,?,?,?,?)",
                (kind, ref, title, author, ts, text),
            )
            self.db.commit()
            return cur.lastrowid

    # ---- people --------------------------------------------------------
    def person(self, name: str) -> int:
        name = " ".join((name or "Unknown").split()).strip() or "Unknown"
        row = self.db.execute("SELECT id FROM people WHERE lower(name)=lower(?)", (name,)).fetchone()
        if row:
            return row["id"]
        return self.db.execute("INSERT INTO people(name) VALUES(?)", (name,)).lastrowid

    # ---- decisions -----------------------------------------------------
    def add_decision(self, d: dict, source_id: int) -> int:
        with self.lock:
            dup = self.db.execute(
                "SELECT id FROM decisions WHERE source_id=? AND lower(title)=lower(?)", (source_id, d["title"])
            ).fetchone()
            if dup:
                return dup["id"]
            cur = self.db.execute(
                "INSERT INTO decisions(title,decision,reasoning,topic,decided_at,owner,status,source_id,quote,created_at)"
                " VALUES(?,?,?,?,?,?,?,?,?,?)",
                (d["title"], d["decision"], d.get("reasoning", ""), d.get("topic", ""), d.get("decided_at"),
                 d.get("owner"), "active", source_id, d.get("quote", ""), now()),
            )
            did = cur.lastrowid
            self.db.execute(
                "INSERT INTO decisions_fts(rowid,title,decision,reasoning,topic) VALUES(?,?,?,?,?)",
                (did, d["title"], d["decision"], d.get("reasoning", ""), d.get("topic", "")),
            )
            seen = set()
            people = list(d.get("people") or [])
            if d.get("owner"):
                people.insert(0, {"name": d["owner"], "role": "decider"})
            for p in people:
                key = (p["name"].lower(), p.get("role", "participant"))
                if key in seen:
                    continue
                seen.add(key)
                self.db.execute(
                    "INSERT OR IGNORE INTO decision_people VALUES(?,?,?)",
                    (did, self.person(p["name"]), p.get("role", "participant")),
                )
            self.db.commit()
            return did

    def update_decision_text(self, did, decision, reasoning=None):
        with self.lock:
            row = self.db.execute("SELECT * FROM decisions WHERE id=?", (did,)).fetchone()
            reasoning = row["reasoning"] if reasoning is None else reasoning
            self.db.execute("UPDATE decisions SET decision=?, reasoning=? WHERE id=?", (decision, reasoning, did))
            self.db.execute("DELETE FROM decisions_fts WHERE rowid=?", (did,))
            self.db.execute(
                "INSERT INTO decisions_fts(rowid,title,decision,reasoning,topic) VALUES(?,?,?,?,?)",
                (did, row["title"], decision, reasoning, row["topic"]),
            )
            self.db.commit()

    def set_status(self, did, status):
        with self.lock:
            self.db.execute("UPDATE decisions SET status=? WHERE id=?", (status, did))
            self.db.commit()

    def add_outcome(self, did, description, sentiment, source_id, ts):
        with self.lock:
            self.db.execute(
                "INSERT INTO outcomes(decision_id,description,sentiment,source_id,recorded_at) VALUES(?,?,?,?,?)",
                (did, description, sentiment, source_id, ts),
            )
            self.db.commit()

    def link(self, a, b, relation, note=""):
        with self.lock:
            self.db.execute("INSERT OR REPLACE INTO links VALUES(?,?,?,?)", (a, b, relation, note))
            self.db.commit()

    def get_decision(self, did: int):
        r = self.db.execute("SELECT * FROM decisions WHERE id=?", (did,)).fetchone()
        if not r:
            return None
        d = dict(r)
        d["people"] = [
            dict(x) for x in self.db.execute(
                "SELECT p.name, dp.role FROM decision_people dp JOIN people p ON p.id=dp.person_id"
                " WHERE dp.decision_id=? ORDER BY dp.role", (did,))
        ]
        d["outcomes"] = [
            dict(x) for x in self.db.execute(
                "SELECT description, sentiment, recorded_at FROM outcomes WHERE decision_id=? ORDER BY recorded_at", (did,))
        ]
        links = []
        for x in self.db.execute(
                "SELECT l.*, d.title t, d.decided_at da, d.owner ow, d.status st FROM links l"
                " JOIN decisions d ON d.id=l.to_id WHERE l.from_id=?", (did,)):
            links.append({"relation": x["relation"], "direction": "out", "other_id": x["to_id"], "other_title": x["t"],
                          "other_date": x["da"], "other_owner": x["ow"], "other_status": x["st"], "note": x["note"]})
        for x in self.db.execute(
                "SELECT l.*, d.title t, d.decided_at da, d.owner ow, d.status st FROM links l"
                " JOIN decisions d ON d.id=l.from_id WHERE l.to_id=?", (did,)):
            links.append({"relation": x["relation"], "direction": "in", "other_id": x["from_id"], "other_title": x["t"],
                          "other_date": x["da"], "other_owner": x["ow"], "other_status": x["st"], "note": x["note"]})
        d["links"] = links
        s = self.db.execute("SELECT kind,ref,title,author,ts FROM sources WHERE id=?", (d["source_id"],)).fetchone()
        d["source"] = dict(s) if s else None
        return d

    def list_decisions(self, status=None):
        q = "SELECT id FROM decisions" + (" WHERE status=?" if status else "") + " ORDER BY decided_at, id"
        rows = self.db.execute(q, (status,) if status else ()).fetchall()
        return [self.get_decision(r["id"]) for r in rows]

    def search(self, text: str, limit: int = 6, exclude=(), statuses=None):
        q = fts_query(text)
        if not q:
            return []
        rows = self.db.execute(
            "SELECT rowid, bm25(decisions_fts) AS score FROM decisions_fts WHERE decisions_fts MATCH ?"
            " ORDER BY score LIMIT ?", (q, limit + len(exclude) + 20)).fetchall()
        out = []
        for r in rows:
            if r["rowid"] in exclude:
                continue
            d = self.get_decision(r["rowid"])
            if statuses and d["status"] not in statuses:
                continue
            d["score"] = r["score"]
            out.append(d)
            if len(out) >= limit:
                break
        return out

    # ---- flags (maintenance path) -------------------------------------
    def add_flag(self, kind, decision_id, new_decision_id, explanation, owner):
        with self.lock:
            dup = self.db.execute(
                "SELECT id FROM flags WHERE status='open' AND kind=? AND decision_id=? AND IFNULL(new_decision_id,0)=?",
                (kind, decision_id, new_decision_id or 0)).fetchone()
            if dup:
                return dup["id"]
            cur = self.db.execute(
                "INSERT INTO flags(kind,decision_id,new_decision_id,explanation,owner,created_at) VALUES(?,?,?,?,?,?)",
                (kind, decision_id, new_decision_id, explanation, owner, now()))
            self.db.commit()
            return cur.lastrowid

    def list_flags(self, status="open"):
        q = "SELECT * FROM flags" + (" WHERE status=?" if status else "") + " ORDER BY id"
        return [dict(r) for r in self.db.execute(q, (status,) if status else ())]

    def get_flag(self, fid):
        r = self.db.execute("SELECT * FROM flags WHERE id=?", (fid,)).fetchone()
        return dict(r) if r else None

    def resolve_flag(self, fid, action, text=None):
        """action: retire | keep | update. Returns the resolved flag."""
        with self.lock:
            f = self.get_flag(fid)
            if not f:
                raise KeyError(f"no flag {fid}")
            if f["status"] != "open":
                raise ValueError(f"flag {fid} is already resolved ({f['resolution']})")
            if action not in ("retire", "keep", "update"):
                raise ValueError("action must be retire, keep or update")
            old, new = f["decision_id"], f["new_decision_id"]
            if action == "update" and not text:
                raise ValueError("update needs the new decision text")
            self.db.execute("UPDATE flags SET status='resolved', resolution=? WHERE id=?", (action, fid))
            self.db.commit()
            if action == "retire":
                self.set_status(old, "retired")
            else:
                if action == "update":
                    self.update_decision_text(old, text)
                if new:
                    self.link(new, old, "related", f"owner chose '{action}'")
                    self.db.execute("DELETE FROM links WHERE from_id=? AND to_id=? AND relation IN"
                                    " ('supersedes','contradicts')", (new, old))
                    self.db.commit()
                still_open = self.db.execute(
                    "SELECT COUNT(*) c FROM flags WHERE status='open' AND decision_id=?", (old,)).fetchone()["c"]
                if not still_open:
                    self.set_status(old, "active")
            return self.get_flag(fid)