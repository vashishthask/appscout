"""
Evidence store.

Design rule: every fact in this database was written by a collector that
fetched it. The language model has READ-ONLY access and can never insert.
That is what makes fabricated data structurally impossible rather than
merely discouraged.
"""

import hashlib
import json
import sqlite3
import time
from pathlib import Path

DB_PATH = Path(__file__).resolve().parent.parent / "data" / "evidence.db"

SCHEMA = """
CREATE TABLE IF NOT EXISTS evidence (
    evidence_id   TEXT PRIMARY KEY,
    kind          TEXT NOT NULL,        -- app_listing | review | suggest | chart
    subject       TEXT NOT NULL,        -- app id, keyword, etc.
    source_url    TEXT NOT NULL,
    fetched_at    REAL NOT NULL,
    collector     TEXT NOT NULL,        -- which script wrote this
    payload_json  TEXT NOT NULL,        -- raw, unmodified
    payload_sha   TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_ev_kind    ON evidence(kind);
CREATE INDEX IF NOT EXISTS idx_ev_subject ON evidence(subject);

CREATE TABLE IF NOT EXISTS candidates (
    candidate_id   TEXT PRIMARY KEY,
    created_at     REAL NOT NULL,
    run_id         TEXT NOT NULL,
    payload_json   TEXT NOT NULL,       -- raw model output
    status         TEXT NOT NULL,       -- proposed | rejected | verified
    reject_reason  TEXT
);

CREATE TABLE IF NOT EXISTS candidate_evidence (
    candidate_id TEXT NOT NULL,
    evidence_id  TEXT NOT NULL,
    PRIMARY KEY (candidate_id, evidence_id)
);
"""


def connect():
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    conn.executescript(SCHEMA)
    return conn


def _make_id(kind: str, source_url: str, payload_sha: str) -> str:
    h = hashlib.sha256(f"{kind}|{source_url}|{payload_sha}".encode()).hexdigest()
    return f"ev_{h[:10]}"


def put_evidence(conn, *, kind, subject, source_url, collector, payload) -> str:
    """Insert one evidence row. Idempotent: same content -> same id."""
    blob = json.dumps(payload, sort_keys=True, ensure_ascii=False)
    sha = hashlib.sha256(blob.encode()).hexdigest()
    eid = _make_id(kind, source_url, sha)
    conn.execute(
        "INSERT OR IGNORE INTO evidence VALUES (?,?,?,?,?,?,?,?)",
        (eid, kind, subject, source_url, time.time(), collector, blob, sha),
    )
    return eid


def get_evidence(conn, evidence_id):
    row = conn.execute(
        "SELECT * FROM evidence WHERE evidence_id = ?", (evidence_id,)
    ).fetchone()
    return dict(row) if row else None


def exists(conn, evidence_id) -> bool:
    return get_evidence(conn, evidence_id) is not None


def query_evidence(conn, kind=None, subject=None, limit=200):
    sql = "SELECT * FROM evidence WHERE 1=1"
    args = []
    if kind:
        sql += " AND kind = ?"
        args.append(kind)
    if subject:
        sql += " AND subject LIKE ?"
        args.append(f"%{subject}%")
    sql += " ORDER BY fetched_at DESC LIMIT ?"
    args.append(limit)
    return [dict(r) for r in conn.execute(sql, args).fetchall()]


def sample_evidence(conn, limit=600, per_subject=12):
    """
    Breadth-first sample across apps, not newest-first.

    query_evidence orders by fetched_at DESC, so a plain LIMIT hands you only
    the most recently collected keyword -- which silently defeats the point of
    collecting several. This round-robins across subjects so every batch sees a
    mix of niches, and guarantees the app_listing rows come along because the
    scorer needs their ratings and update dates.
    """
    listings = [dict(r) for r in conn.execute(
        "SELECT * FROM evidence WHERE kind='app_listing'").fetchall()]

    by_subject = {}
    for r in conn.execute(
            "SELECT * FROM evidence WHERE kind!='app_listing' "
            "ORDER BY subject, fetched_at DESC").fetchall():
        by_subject.setdefault(r["subject"], []).append(dict(r))

    # trim each app's reviews so one noisy app cannot dominate
    pools = [rows[:per_subject] for rows in by_subject.values()]

    out, i = list(listings), 0
    while len(out) < limit and any(i < len(p) for p in pools):
        for p in pools:
            if i < len(p) and len(out) < limit:
                out.append(p[i])
        i += 1
    return out[:limit]


def total_evidence(conn):
    return conn.execute("SELECT COUNT(*) c FROM evidence").fetchone()["c"]


def stats(conn):
    rows = conn.execute(
        "SELECT kind, COUNT(*) n FROM evidence GROUP BY kind"
    ).fetchall()
    return {r["kind"]: r["n"] for r in rows}
