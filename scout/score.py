"""
Scoring.

Two ideas carried through from the design discussion:

  * Facts are computed here, from evidence, in Python. Not by the model.
  * Every output field is tagged FACT / ESTIMATE / INFERENCE so a model's
    guess never sits in the same column as a scraped number wearing the
    same formatting.

Thresholds are deliberately ORDINAL where the underlying data is noisy.
Ranking survives bad estimates; absolute cutoffs do not.
"""

import json
from datetime import datetime
from . import db

FACT, ESTIMATE, INFERENCE = "FACT", "ESTIMATE", "INFERENCE"

# your cost model — edit these, they drive criterion 5
COST_PER_FREE_USER_MONTH = 0.00   # USD, on-device work = 0
COST_PER_PAID_USER_MONTH = 0.40
SUBSCRIPTION_PRICE = 5.99


def _listings_for(conn, evidence_ids):
    rows = [db.get_evidence(conn, e) for e in evidence_ids]
    return [json.loads(r["payload_json"]) for r in rows
            if r and r["kind"] == "app_listing"]


def _stale(updated: str, months=12) -> bool:
    for fmt in ("%Y-%m-%d", "%b %d, %Y"):
        try:
            d = datetime.strptime(updated, fmt)
            return (datetime.now() - d).days > months * 30
        except (ValueError, TypeError):
            continue
    return False


def incumbent_weakness(conn, evidence_ids):
    """
    Computed, not inferred. Weak incumbents are the strongest green light,
    so this is the one signal worth deriving mechanically.
    """
    apps = _listings_for(conn, evidence_ids)
    if not apps:
        return {"value": None, "tier": FACT, "note": "no listing evidence cited"}

    weak = 0
    for a in apps:
        score = a.get("score") or 5.0
        reviews = a.get("reviews") or 10**9
        if score < 4.2:
            weak += 1
        if reviews < 5000:
            weak += 1
        if _stale(a.get("updated", "")):
            weak += 1
    ratio = weak / (len(apps) * 3)
    return {
        "value": round(ratio, 2),
        "tier": FACT,
        "n_apps": len(apps),
        "note": "share of weakness signals across cited incumbents",
    }


def unit_economics(conn, cand):
    """Computed from your cost model. The gate that kills most AI apps."""
    if COST_PER_PAID_USER_MONTH <= 0:
        ratio = float("inf")
    else:
        ratio = (SUBSCRIPTION_PRICE * 0.85) / COST_PER_PAID_USER_MONTH
    return {
        "free_user_cost": COST_PER_FREE_USER_MONTH,
        "paid_margin_ratio": None if ratio == float("inf") else round(ratio, 1),
        "passes": COST_PER_FREE_USER_MONTH < 0.05 and ratio >= 5,
        "tier": ESTIMATE,
        "note": "assumes your configured cost model; verify per idea",
    }


def score(conn, cand):
    """Assemble a full scored record. Ordinal, not absolute."""
    ids = cand["evidence_ids"]
    weakness = incumbent_weakness(conn, ids)
    econ = unit_economics(conn, cand)

    recurrence_rank = {"daily": 3, "weekly": 3, "monthly": 2,
                       "rare": 1, "once": 0}.get(cand.get("recurrence"), 0)

    hard_fails = list(cand.get("fails_criteria", []))
    if recurrence_rank == 0:
        hard_fails.append("recurrence")
    if not cand.get("paywall_moment"):
        hard_fails.append("paywall_moment")
    if not econ["passes"]:
        hard_fails.append("unit_economics")

    rank_points = (
        (weakness["value"] or 0) * 40      # computed, weighted most
        + recurrence_rank * 15
        + (10 if cand.get("confidence") == "high" else 5)
    )

    return {
        "idea": {"value": cand["idea"], "tier": INFERENCE},
        "keyword": {"value": cand["keyword"], "tier": INFERENCE},
        "recurrence": {"value": cand.get("recurrence"), "tier": INFERENCE},
        "paywall_moment": {"value": cand.get("paywall_moment"), "tier": INFERENCE},
        "incumbent_weakness": weakness,
        "unit_economics": econ,
        "evidence_ids": {"value": ids, "tier": FACT},
        "sources": {
            "value": [db.get_evidence(conn, e)["source_url"]
                      for e in ids if db.exists(conn, e)],
            "tier": FACT,
        },
        "fails_criteria": sorted(set(hard_fails)),
        "insufficient_evidence": cand.get("insufficient_evidence", []),
        "rank_points": round(rank_points, 1),
        "verdict": "PASS" if not hard_fails else "FAIL",
    }


def rank(conn, candidates):
    scored = [score(conn, c) for c in candidates]
    scored.sort(key=lambda s: (s["verdict"] == "PASS", s["rank_points"]),
                reverse=True)
    return scored
