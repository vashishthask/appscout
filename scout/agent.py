"""
The reasoning layer.

Note what the output schema does NOT contain: no volume numbers, no ratings,
no review counts, no URLs. The model refers to facts only by evidence_id.
Every figure you eventually read was joined in afterwards from the database.

This design matters MORE with a weaker open model, not less. A small model
fabricates more often. It also cannot fabricate in a way that survives
validate.py, so the failure mode degrades from "plausible fiction in your
spreadsheet" to "higher rejection rate" -- which is merely annoying.
"""

import json
import time
import uuid

from . import llm

SYSTEM = """You are an app-opportunity analyst. You read raw evidence collected \
from app stores and propose product ideas.

ABSOLUTE RULES — violating any of these invalidates your entire output:

1. You must NEVER state a number. No search volumes, no ratings, no review \
counts, no install counts, no prices, no percentages. If a number matters, \
cite the evidence_id that contains it and describe it qualitatively \
("rated poorly", "large review base").

2. You must NEVER state a URL.

3. Every claim about the market must carry at least one evidence_id drawn \
from the EVIDENCE block. Do not invent evidence_ids. An id you did not see \
in the EVIDENCE block does not exist.

4. If the evidence does not support a judgement, put the criterion in \
`insufficient_evidence` rather than guessing.

5. Distinguish observation from inference. `reasoning` may contain your \
inference. `evidence_ids` must point only to things actually observed, and the
reasoning must describe what those specific rows actually say.

You are scored on how many bad ideas you correctly disqualify, not on how \
many you propose. A run that rejects everything with good reasons is a \
success.

THE EIGHT CRITERIA (an idea fails if any fails):
1 keyword_opportunity  - a findable search term with beatable incumbents
2 payer_geography      - demand sits in markets that pay
3 recurrence           - the need recurs at least monthly
4 paywall_moment       - a nameable instant where a user would pay
5 unit_economics       - free tier costs ~nothing to serve
6 buildable            - shippable solo in <= 3 weeks with AI assistance
7 structural           - no network effects, licensed content, unofficial
                         APIs, regulated advice, or platform-default apps
8 durability           - still viable in 12 months

OUTPUT: a single JSON object, no prose, no markdown fences:
{"candidates":[{
  "idea": "<= 12 words",
  "one_line": "who it is for and what it does",
  "keyword": "the search term you would rank for",
  "recurrence": "daily|weekly|monthly|rare|once",
  "paywall_moment": "one sentence, or null",
  "evidence_ids": ["ev_..."],
  "reasoning": "2-4 sentences",
  "fails_criteria": ["<criterion names that fail>"],
  "insufficient_evidence": ["<criterion names you could not judge>"],
  "confidence": "high|medium|low"
}]}"""

def build_evidence_block(rows, max_chars):
    out, size = [], 0
    for r in rows:
        payload = json.loads(r["payload_json"])
        line = f"[{r['evidence_id']}] ({r['kind']}) {json.dumps(payload, ensure_ascii=False)}"
        if size + len(line) > max_chars:
            break
        out.append(line)
        size += len(line)
    return "\n".join(out), len(out)


def chunk_rows(rows, max_chars):
    """Split evidence into prompt-sized batches."""
    batches, cur, size = [], [], 0
    for r in rows:
        n = len(r["payload_json"]) + 40
        if cur and size + n > max_chars:
            batches.append(cur)
            cur, size = [], 0
        cur.append(r)
        size += n
    if cur:
        batches.append(cur)
    return batches


def propose(evidence_rows, niche_hint="", n=25, mock=False,
            provider="anthropic", pace=None, max_batches=None, debug=False):
    """
    Returns (run_id, candidates).

    Evidence is processed in batches sized to the provider's token budget.
    Each batch is independent: a malformed response loses that batch only,
    which matters because open models return unparseable JSON more often.
    """
    run_id = uuid.uuid4().hex[:8]
    if mock:
        return run_id, _mock_output(evidence_rows)

    cfg = llm.config(provider)
    batches = chunk_rows(evidence_rows, cfg["chunk_chars"])
    if max_batches:
        batches = batches[:max_batches]

    # pace on whichever limit binds first (requests/min or tokens/min)
    if pace is None:
        approx = cfg["chunk_chars"] / 4 + 700 + 2000
        pace = llm.pace_seconds(cfg, approx)

    rpd = cfg.get("rpd", 10**9)
    if len(batches) > rpd:
        print(f"  WARNING: {len(batches)} batches exceeds daily request cap "
              f"({rpd}). Use --max-batches or a larger --chunk.")

    print(f"  provider={cfg['name']} model={cfg['model']} "
          f"batches={len(batches)} pace={pace:.0f}s "
          f"(rpm={cfg.get('rpm')} tpm={cfg.get('tpm')})")
    if pace > 5:
        print(f"  estimated wall time: ~{len(batches) * pace / 60:.0f} min")

    # cap per-call output: asking one call for 25 candidates over 200 rows
    # reliably overruns the token budget and truncates mid-JSON
    per_batch = min(6, max(3, n // max(1, len(batches))))
    seen, candidates = set(), []
    failed = transient = truncated = truncated_fatal = 0

    for i, batch in enumerate(batches, 1):
        block, count = build_evidence_block(batch, cfg["chunk_chars"])
        user = (
            f"NICHE HINT: {niche_hint or 'none'}\n\n"
            f"EVIDENCE:\n{block}\n\n"
            f"Propose AT MOST {per_batch} candidates from THIS evidence only. "
            f"Disqualify aggressively.\n"
            f"Begin your reply with the character '{{'. Do not think out loud, "
            f"do not explain, do not use markdown fences. Keep `reasoning` to "
            f"two short sentences. Output the JSON object and nothing else."
        )
        raw = None
        try:
            raw = llm.complete(
                cfg, SYSTEM, user,
                max_tokens=llm.output_budget(cfg, per_batch),
                debug=f"data/raw_batch{i}.txt" if debug else None,
            )
            got = llm.parse(raw).get("candidates", [])
        except llm.TruncatedError:
            got = llm.salvage_candidates(raw or "")
            truncated += 1
            if got:
                print(f"  batch {i}/{len(batches)}: TRUNCATED - "
                      f"salvaged {len(got)} complete candidates")
            else:
                failed += 1
                truncated_fatal += 1
                print(f"  batch {i}/{len(batches)}: TRUNCATED before any "
                      f"candidate completed - skipped")
                continue
        except llm.TransientError as exc:
            failed += 1
            transient += 1
            print(f"  batch {i}/{len(batches)}: PROVIDER BUSY - skipped")
            print(f"    {exc}")
            continue
        except Exception as exc:                          # noqa: BLE001
            failed += 1
            short = str(exc).replace("\n", " ")[:130]
            print(f"  batch {i}/{len(batches)}: UNPARSEABLE - skipped ({short})")
            continue

        fresh = [c for c in got
                 if isinstance(c, dict) and c.get("idea")
                 and c["idea"].lower() not in seen]
        for c in fresh:
            seen.add(c["idea"].lower())
        candidates.extend(fresh)
        print(f"  batch {i}/{len(batches)}: {count} rows -> {len(fresh)} new")

        if pace and i < len(batches):
            time.sleep(pace)

    if truncated:
        print(f"\n  {truncated}/{len(batches)} responses hit the output cap "
              f"(complete objects salvaged).")
    if failed:
        print(f"\n  {failed}/{len(batches)} batches produced nothing.")
        if transient:
            print(f"  {transient} were provider-side (503/overload), not your "
                  f"prompt.\n  Evidence is intact -- rerun `propose`, or pin an "
                  f"older, less\n  contended model: "
                  f"GEMINI_MODEL=gemini-3.5-flash")
        unparseable = failed - transient - truncated_fatal
        if unparseable > 0:
            print(f"  {unparseable} returned unparseable JSON "
                  f"(common with smaller models).")
        if truncated_fatal:
            print(f"  {truncated_fatal} truncated before any candidate "
                  f"completed -- raise\n  max_output for this provider in "
                  f"scout/llm.py.")
    return run_id, candidates


def _mock_output(rows):
    """
    Simulated model output for offline testing.

    Deliberately includes three defects so you can watch the validator work:
      - a fabricated evidence_id
      - a hallucinated number in free text
      - a URL where none is allowed
    """
    real = [r["evidence_id"] for r in rows[:3]] or ["ev_none"]
    return [
        {
            "idea": "Multi-profile BP log for remote caregivers",
            "one_line": "Adult children tracking an elderly parent's readings and medication",
            "keyword": "blood pressure tracker for parents",
            "recurrence": "daily",
            "paywall_moment": "Adding a second profile beyond the first",
            "evidence_ids": real[:2],
            "reasoning": "Multiple reviewers ask for multi-person logging and doctor-ready export. Incumbents are single-profile.",
            "fails_criteria": [],
            "insufficient_evidence": ["payer_geography"],
            "confidence": "medium",
        },
        {
            "idea": "Offline-first medication adherence tracker",
            "one_line": "Patients on multi-drug regimens who want reminders without an account",
            "keyword": "medication reminder offline",
            "recurrence": "daily",
            "paywall_moment": "More than three tracked medications",
            "evidence_ids": [real[0], "ev_deadbeef99"],   # <- fabricated id
            "reasoning": "Search volume is roughly 18400 per month and reviewers complain reminders break.",  # <- invented number
            "fails_criteria": [],
            "insufficient_evidence": [],
            "confidence": "high",
        },
        {
            "idea": "Social BP community with leaderboards",
            "one_line": "Users compare readings with friends",
            "keyword": "blood pressure social",
            "recurrence": "weekly",
            "paywall_moment": None,
            "evidence_ids": [real[0]],
            "reasoning": "See https://play.google.com/store/apps/details?id=com.demo.bplog for context. Needs a user base to be useful.",  # <- URL
            "fails_criteria": ["structural", "paywall_moment"],
            "insufficient_evidence": [],
            "confidence": "low",
        },
    ]
