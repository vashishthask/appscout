#!/usr/bin/env python3
"""
Pull caregiver / timesheet reviews out of the evidence DB, grouped by theme.

The question this exists to answer:
    Do caregivers complain about HOURS BEING WRONG or PAY BEING DISPUTED?

  yes  -> there is a product here
  only crashes and logins -> you would be rebuilding a compliance tool,
                             which is a worse business

Usage:
    python extract_caregiver_reviews.py                 # summary + samples
    python extract_caregiver_reviews.py --theme pay     # all of one theme
    python extract_caregiver_reviews.py --app com.shiftkey.provider
"""

import argparse
import json
import re
import sqlite3
from collections import Counter, defaultdict

DB = "data/evidence.db"

# apps that are caregiver / home-care / shift / timesheet tools.
# BP trackers and pill reminders are deliberately excluded -- that branch
# is closed on ratings evidence.
CARE_HINTS = ("caregiver", "careview", "clearcare", "shiftkey", "shiftcare",
              "carelinx", "homecare", "home care", "matrixcare", "timesheet",
              "publicpartnerships", "idbsys", "billiyo", "worklog",
              "doltimesheet", "restup", "gtindependence", "incapsulate",
              "helpathome", "hcmcaregiver", "emerest", "encompas",
              "time.sheet", "worktime", "employee.scheduling")

EXCLUDE = ("bloodpressure", "bptracker", "bplogger", "bpjournal", "medm",
           "pillo", "mytherapy", "medisafe", "takeyourpills", "pillstime",
           "medicine", "mewdicate", "demo.")

# ordered: first match wins, so put the decisive themes first
THEMES = [
    ("pay_dispute", r"\b(underpaid|not paid|didn'?t get paid|wrong pay|"
                    r"missing hours|lost hours|hours (are |were )?(wrong|missing)|"
                    r"short(ed)? (my )?(pay|hours)|pay ?check|payroll|"
                    r"dispute|shorted|unpaid)\b"),
    ("clock_failure", r"\b(clock ?(in|out)|punch (in|out)|didn'?t (clock|record)|"
                      r"failed to (clock|record|save)|won'?t clock|"
                      r"lost my (entry|entries|time))\b"),
    ("gps_evv",      r"\b(gps|location|evv|geofenc|verif)\w*\b"),
    ("offline",      r"\b(offline|no signal|no service|without internet|"
                     r"poor connection)\b"),
    ("export",       r"\b(export|pdf|csv|print|email (it|the|my)|spreadsheet)\b"),
    ("multi_client", r"\b(multiple (clients|patients|jobs)|second (client|job)|"
                     r"more than one (client|patient|job)|different clients)\b"),
    ("crash_login",  r"\b(crash|freeze|froze|won'?t (open|load|log ?in)|"
                     r"can'?t log ?in|password|force clos)\w*\b"),
]


def is_care_app(app_id):
    a = app_id.lower()
    if any(x in a for x in EXCLUDE):
        return False
    return any(h in a for h in CARE_HINTS)


def theme_of(text):
    t = text.lower()
    for name, pat in THEMES:
        if re.search(pat, t):
            return name
    return None


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--theme")
    ap.add_argument("--app")
    ap.add_argument("--limit", type=int, default=6,
                    help="samples per theme in summary mode")
    args = ap.parse_args()

    conn = sqlite3.connect(DB)
    conn.row_factory = sqlite3.Row

    buckets = defaultdict(list)
    apps_per_theme = defaultdict(set)
    total = 0

    for r in conn.execute("SELECT * FROM evidence WHERE kind='review'"):
        p = json.loads(r["payload_json"])
        app = p.get("appId", "")
        if not is_care_app(app):
            continue
        if args.app and app != args.app:
            continue
        text = (p.get("content") or "").strip()
        if not text:
            continue
        total += 1
        th = theme_of(text)
        if th:
            buckets[th].append((p.get("score"), app, text))
            apps_per_theme[th].add(app)

    if args.theme:
        rows = buckets.get(args.theme, [])
        print(f"\n{args.theme}: {len(rows)} reviews "
              f"across {len(apps_per_theme[args.theme])} apps\n")
        for score, app, text in rows:
            print(f"[{score}] {app}\n    {text[:400]}\n")
        return

    print(f"\ncaregiver/timesheet reviews scanned: {total}\n")
    print(f"{'theme':<15} {'reviews':>8} {'apps':>6}   verdict")
    print("-" * 62)
    for name, _ in THEMES:
        n = len(buckets[name])
        na = len(apps_per_theme[name])
        # a theme appearing across 3+ apps is a category gap, not one bad app
        flag = "CATEGORY GAP" if na >= 3 and n >= 5 else ""
        print(f"{name:<15} {n:>8} {na:>6}   {flag}")

    print("\n" + "=" * 62)
    print("SAMPLES (the decisive themes first)")
    print("=" * 62)
    for name in ("pay_dispute", "clock_failure", "multi_client", "offline"):
        rows = buckets[name]
        if not rows:
            continue
        print(f"\n--- {name} ({len(rows)}) ---")
        for score, app, text in rows[:args.limit]:
            print(f"  [{score}] {app.split('.')[-1]}: {text[:220]}")

    print("\n" + "=" * 62)
    pay = len(buckets["pay_dispute"]) + len(buckets["clock_failure"])
    pay_apps = len(apps_per_theme["pay_dispute"] | apps_per_theme["clock_failure"])
    if pay >= 8 and pay_apps >= 3:
        print("READ: pay/clock failures recur across multiple apps.")
        print("      That is an unmet need. Build it.")
    elif pay >= 3:
        print("READ: some signal, but thin. Read the samples yourself before")
        print("      committing three weekends.")
    else:
        print("READ: no real pay-dispute signal. You would be rebuilding a")
        print("      compliance tool. Pick a different wedge.")
    print("=" * 62)


if __name__ == "__main__":
    main()
