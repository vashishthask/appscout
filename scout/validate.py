"""
Enforcement.

Nothing here trusts the model. Each check is mechanical and cheap, and
together they make three specific failures impossible to slip through:

  E1  an evidence_id that does not exist
  E2  a number that appears nowhere in the cited evidence
  E3  a URL (the model has no business emitting one)

A candidate failing any check is REJECTED, not repaired. Repairing model
output means reasoning over data of unknown quality.
"""

import json
import re
from . import db

URL_RE = re.compile(r"https?://|www\.", re.I)
# integers, decimals, and 1,234 style — ignore bare 1-2 digit tokens which are
# usually ordinals ("3 weeks") rather than claimed market data
NUM_RE = re.compile(r"\b\d{1,3}(?:,\d{3})+\b|\b\d+\.\d+\b|\b\d{3,}\b")

REQUIRED = {"idea", "one_line", "keyword", "recurrence",
            "evidence_ids", "reasoning", "fails_criteria", "confidence"}

FREE_TEXT = ("idea", "one_line", "keyword", "paywall_moment", "reasoning")

CRITERIA = ["keyword_opportunity", "payer_geography", "recurrence",
            "paywall_moment", "unit_economics", "buildable",
            "structural", "durability"]


def _text_of(cand):
    return " ".join(str(cand.get(f) or "") for f in FREE_TEXT)


def _evidence_corpus(conn, evidence_ids):
    """Concatenated raw payloads of the cited evidence. Numbers must live here."""
    parts = []
    for eid in evidence_ids:
        row = db.get_evidence(conn, eid)
        if row:
            parts.append(row["payload_json"])
    return " ".join(parts)


def _normalise(tok):
    return tok.replace(",", "")


def check(conn, cand):
    """Return (ok: bool, errors: list[str])."""
    errors = []

    missing = REQUIRED - set(cand)
    if missing:
        errors.append(f"E0 schema: missing {sorted(missing)}")
        return False, errors

    # E1 — every cited id must exist
    ids = cand.get("evidence_ids") or []
    if not ids:
        errors.append("E1 evidence: no evidence_ids cited")
    ghosts = [e for e in ids if not db.exists(conn, e)]
    if ghosts:
        errors.append(f"E1 evidence: fabricated evidence_id {ghosts}")

    text = _text_of(cand)

    # E3 — no URLs
    if URL_RE.search(text):
        errors.append("E3 url: model emitted a URL")

    # E2 — every substantial number must appear in the cited evidence
    corpus = _normalise(_evidence_corpus(conn, [e for e in ids if db.exists(conn, e)]))
    for tok in NUM_RE.findall(text):
        if _normalise(tok) not in corpus:
            errors.append(f"E2 number: '{tok}' not present in cited evidence")

    # unknown criterion names
    for name in cand.get("fails_criteria", []) + cand.get("insufficient_evidence", []):
        if name not in CRITERIA:
            errors.append(f"E4 schema: unknown criterion '{name}'")

    return (len(errors) == 0), errors


def validate_run(conn, run_id, candidates):
    """Persist every candidate with its verdict. Returns (passed, rejected)."""
    import time, uuid

    passed, rejected = [], []
    for cand in candidates:
        ok, errors = check(conn, cand)
        cid = f"c_{uuid.uuid4().hex[:8]}"
        cand["_candidate_id"] = cid
        cand["_errors"] = errors
        conn.execute(
            "INSERT INTO candidates VALUES (?,?,?,?,?,?)",
            (cid, time.time(), run_id, json.dumps(cand, ensure_ascii=False),
             "verified" if ok else "rejected",
             "; ".join(errors) if errors else None),
        )
        for eid in cand.get("evidence_ids", []):
            if db.exists(conn, eid):
                conn.execute(
                    "INSERT OR IGNORE INTO candidate_evidence VALUES (?,?)",
                    (cid, eid),
                )
        (passed if ok else rejected).append(cand)
    conn.commit()
    return passed, rejected


def spot_check_sample(conn, candidates, n=5):
    """
    The five-minute human check. Prints candidates with their cited evidence
    side by side so you can verify by eye. If more than one of five is wrong,
    discard the whole run rather than patching rows.
    """
    import random

    out = []
    for cand in random.sample(candidates, min(n, len(candidates))):
        ev = [db.get_evidence(conn, e) for e in cand["evidence_ids"]]
        out.append({
            "idea": cand["idea"],
            "claim": cand["reasoning"],
            "evidence": [json.loads(e["payload_json"]) for e in ev if e],
            "sources": [e["source_url"] for e in ev if e],
        })
    return out
