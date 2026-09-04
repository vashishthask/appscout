#!/usr/bin/env python3
"""
appscout — evidence-grounded app idea screening.

  python run.py init
  python run.py models --provider gemini
  python run.py collect --keyword "blood pressure tracker" --reviews
  python run.py collect --mock
  python run.py propose --niche "chronic condition logging" [--mock]
  python run.py report
  python run.py spotcheck

Pipeline order matters: cheap rule filters run before expensive lookups.
"""

import argparse
import json
import os
import sys
from scout import db, collect, agent, llm, validate, score

TIER_MARK = {"FACT": "  ", "ESTIMATE": " ~", "INFERENCE": " ?"}


def cmd_init(args):
    conn = db.connect()
    print(f"database ready at {db.DB_PATH}")
    print("evidence:", db.stats(conn) or "empty")


def cmd_collect(args):
    conn = db.connect()
    if args.mock:
        print("seeding mock evidence...")
        print(collect.seed_mock(conn))
        return
    if not args.keyword:
        sys.exit("--keyword required (or use --mock)")

    print(f"searching Play Store: {args.keyword}")
    ids = collect.collect_play_search(conn, args.keyword, n=args.n)
    print(f"  {len(ids)} listings")

    app_ids = [json.loads(db.get_evidence(conn, e)["payload_json"])["appId"]
               for e in ids]
    for app_id in app_ids[: args.detail]:
        try:
            collect.collect_play_details(conn, app_id)
            if args.reviews:
                r = collect.collect_play_reviews(conn, app_id, n=args.reviews_n)
                print(f"  {app_id}: {len(r)} reviews")
        except Exception as exc:                      # noqa: BLE001
            print(f"  {app_id}: skipped ({exc})")
    print("evidence:", db.stats(conn))


# substrings that mean "not a text-reasoning model", so not usable here
_NOT_TEXT = ("tts", "image", "transcribe", "audio", "veo-", "lyria",
             "embedding", "robotics", "computer-use", "omni", "aqa",
             "nano-banana", "deep-research", "antigravity")


def _bucket(mid):
    if any(k in mid for k in _NOT_TEXT):
        return "other"
    if mid.endswith("-latest"):
        return "alias"          # shifts under you; never pin a pipeline to it
    if "pro" in mid:
        return "paid"           # Pro left the free tier 2026-04-01
    if "gemma" in mid:
        return "gemma"
    if "flash" in mid:
        return "free"
    return "other"


def _version(mid):
    """Sort key: newest Gemini version first."""
    import re
    m = re.search(r"gemini-(\d+(?:\.\d+)?)", mid)
    return float(m.group(1)) if m else -1.0


def _print_gemini(models, cfg):
    groups = {}
    for m in models:
        groups.setdefault(_bucket(m["id"]), []).append(m)

    def show(key, title, note=""):
        rows = sorted(groups.get(key, []), key=lambda x: -_version(x["id"]))
        if not rows:
            return
        print(f"\n{title}")
        if note:
            print(f"  {note}")
        for m in rows:
            mark = "  <- configured" if m["id"] == cfg["model"] else ""
            print(f"    {m['id']:<40} {m['note']}{mark}")

    show("free", "USABLE HERE (Flash family, free tier)",
         "newest first; prefer -lite if you hit the daily request cap")
    show("gemma", "OPEN WEIGHTS (free, weaker, fine as a fallback)")
    show("paid", "PAID -- Pro left the free tier on 2026-04-01",
         "these will work and will bill you")
    show("alias", "ALIASES -- do NOT pin a pipeline to these",
         "they move without warning, changing quality and limits mid-run")
    n_other = len(groups.get("other", []))
    if n_other:
        print(f"\n  ({n_other} image/audio/video/embedding models hidden)")


def cmd_models(args):
    """List models this key can actually reach. Docs go stale; keys do not."""
    cfg = llm.config(args.provider)
    if cfg["env"] and cfg["env"] not in os.environ:
        sys.exit(f"{cfg['env']} not set")
    try:
        models = llm.list_models(cfg)
    except Exception as exc:                              # noqa: BLE001
        sys.exit(f"could not list models: {exc}")

    if not models:
        sys.exit("key reached the API but returned no usable models")

    if args.provider == "gemini":
        _print_gemini(models, cfg)
    else:
        print(f"\nmodels reachable with your {args.provider} key:\n")
        for m in sorted(models, key=lambda x: x["id"]):
            mark = " <- configured" if m["id"] == cfg["model"] else ""
            print(f"  {m['id']:<44} {m['note']}{mark}")

    ids = {m["id"] for m in models}
    if cfg["model"] not in ids:
        print(f"\n  WARNING: configured model '{cfg['model']}' is NOT in this "
              f"list.\n  Pick one above and set "
              f"{args.provider.upper()}_MODEL=<id>")
    if args.provider == "gemini":
        print("\n  Free tier is Flash / Flash-Lite only (Pro moved to paid "
              "on 2026-04-01).\n  Listing does not prove free access -- a "
              "model can appear here and still bill.")
    print()


def cmd_propose(args):
    conn = db.connect()
    rows = db.sample_evidence(conn, limit=args.evidence_limit)
    if not rows:
        sys.exit("no evidence collected yet — run `collect` first")

    total = db.total_evidence(conn)
    subjects = len({r["subject"] for r in rows})
    print(f"reasoning over {len(rows)} of {total} evidence rows "
          f"({subjects} apps, sampled breadth-first)...")
    run_id, candidates = agent.propose(
        rows, niche_hint=args.niche, n=args.n, mock=args.mock,
        provider=args.provider, pace=args.pace, max_batches=args.max_batches,
        debug=args.debug,
    )
    passed, rejected = validate.validate_run(conn, run_id, candidates)

    print(f"\nrun {run_id}: {len(passed)} verified, {len(rejected)} rejected\n")
    for c in rejected:
        print(f"  REJECTED  {c['idea'][:52]}")
        for e in c["_errors"]:
            print(f"            └─ {e}")
    print(f"\n{len(passed)} candidates survived to scoring.")


def cmd_report(args):
    conn = db.connect()
    rows = conn.execute(
        "SELECT payload_json FROM candidates WHERE status='verified'"
    ).fetchall()
    if not rows:
        sys.exit("nothing verified yet")

    cands = [json.loads(r["payload_json"]) for r in rows]
    for s in score.rank(conn, cands):
        print(f"\n{'='*68}")
        print(f"{s['verdict']}  [{s['rank_points']:>5}]  {s['idea']['value']}")
        print(f"{'='*68}")
        print(f"?  keyword          {s['keyword']['value']}")
        print(f"?  recurrence       {s['recurrence']['value']}")
        print(f"?  paywall          {s['paywall_moment']['value']}")
        w = s["incumbent_weakness"]
        print(f"   incumbent weak   {w['value']} across {w.get('n_apps', 0)} apps")
        e = s["unit_economics"]
        print(f"~  margin ratio     {e['paid_margin_ratio']}  (passes={e['passes']})")
        if s["fails_criteria"]:
            print(f"   FAILS            {', '.join(s['fails_criteria'])}")
        if s["insufficient_evidence"]:
            print(f"   NO DATA          {', '.join(s['insufficient_evidence'])}")
        for u in s["sources"]["value"][:3]:
            print(f"   source           {u}")
    print("\nlegend:  (blank)=FACT   ~=ESTIMATE   ?=INFERENCE")


def cmd_spotcheck(args):
    conn = db.connect()
    rows = conn.execute(
        "SELECT payload_json FROM candidates WHERE status='verified'"
    ).fetchall()
    cands = [json.loads(r["payload_json"]) for r in rows]
    sample = validate.spot_check_sample(conn, cands, n=args.n)
    print("Verify each by hand. If >1 of 5 is wrong, DISCARD THE WHOLE RUN.\n")
    print(json.dumps(sample, indent=2, ensure_ascii=False))


def main():
    p = argparse.ArgumentParser(prog="appscout")
    sub = p.add_subparsers(dest="cmd", required=True)

    sub.add_parser("init").set_defaults(fn=cmd_init)

    c = sub.add_parser("collect")
    c.add_argument("--keyword")
    c.add_argument("--n", type=int, default=20)
    c.add_argument("--detail", type=int, default=8)
    c.add_argument("--reviews", action="store_true")
    c.add_argument("--reviews-n", type=int, default=60)
    c.add_argument("--mock", action="store_true")
    c.set_defaults(fn=cmd_collect)

    pr = sub.add_parser("propose")
    pr.add_argument("--niche", default="")
    pr.add_argument("--n", type=int, default=25)
    pr.add_argument("--evidence-limit", type=int, default=600,
                    help="rows to sample; spread across apps, not newest-first")
    pr.add_argument("--mock", action="store_true")
    pr.add_argument("--provider", default=os.environ.get("SCOUT_PROVIDER", "groq"),
                    help="groq | anthropic | gemini | ollama")
    pr.add_argument("--pace", type=float, default=None,
                    help="seconds between batches (auto from provider TPM)")
    pr.add_argument("--max-batches", type=int, default=None,
                    help="cap batches, useful for a cheap smoke test")
    pr.add_argument("--debug", action="store_true",
                    help="write each raw model response to data/raw_batchN.txt")
    pr.set_defaults(fn=cmd_propose)

    m = sub.add_parser("models", help="list models your key can reach")
    m.add_argument("--provider", default=os.environ.get("SCOUT_PROVIDER", "groq"))
    m.set_defaults(fn=cmd_models)

    sub.add_parser("report").set_defaults(fn=cmd_report)

    sc = sub.add_parser("spotcheck")
    sc.add_argument("--n", type=int, default=5)
    sc.set_defaults(fn=cmd_spotcheck)

    args = p.parse_args()
    args.fn(args)


if __name__ == "__main__":
    main()
