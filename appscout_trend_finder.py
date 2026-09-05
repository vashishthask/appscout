"""
trend_finder.py

Stage 1 of the appscout pipeline. Surfaces trending app categories
using Google Trends before you spend time scraping incumbents.

Pradeep's insight: "AI ka zamana chal raha hai. Main waisa hi banata hoon."
He follows trends, not gaps. This script finds the trends.

Usage:
    python trend_finder.py
    python trend_finder.py --domains "health,productivity,finance,gig work"
    python trend_finder.py --output trending.json --top 10

Requirements:
    pip install pytrends anthropic
"""

import json
import time
import argparse
from datetime import datetime
from dataclasses import dataclass, asdict

from pytrends.request import TrendReq
from anthropic import Anthropic


# ── Domain seeds ───────────────────────────────────────────────────────────────
# These are broad domains to search within.
# Google Trends will surface which specific queries within each are rising.

DEFAULT_DOMAINS = [
    # Gig and shift work
    "shift tracker app",
    "work hours log app",
    "time clock app",
    "caregiver app",
    "gig worker app",
    "delivery driver app",

    # Personal finance
    "expense tracker app",
    "budget app",
    "receipt scanner app",
    "tip tracker app",
    "invoice app",

    # Health and wellness
    "symptom tracker app",
    "medication reminder app",
    "period tracker app",
    "sleep tracker app",
    "water intake app",

    # Productivity
    "habit tracker app",
    "focus timer app",
    "note taking app",
    "task manager app",
    "journal app",

    # Trades and small business
    "contractor app",
    "invoice generator app",
    "mileage tracker app",
    "inventory app",
    "quote calculator app",

    # Tenants and renters
    "rent tracker app",
    "repair log app",
    "landlord tenant app",

    # AI category (Pradeep's current focus)
    "AI photo editor app",
    "AI writing app",
    "AI voice app",
    "AI avatar app",
    "AI companion app",
]


# ── Data class ─────────────────────────────────────────────────────────────────

@dataclass
class TrendingCategory:
    query: str
    trend_score: int          # 0-100, Google Trends interest
    trend_direction: str      # RISING / STABLE / DECLINING
    six_month_change: int     # % change over 6 months
    related_queries: list[str]
    play_store_query: str     # what to pass to candidate_finder.py
    rationale: str            # why this is interesting


# ── Google Trends scraper ─────────────────────────────────────────────────────

def get_trend_data(queries: list[str], timeframe: str = "today 6-m") -> dict:
    """
    Pull Google Trends data for a list of queries.
    Returns dict of query -> interest data.

    Timeframes:
        "today 1-m"  = last month
        "today 6-m"  = last 6 months (default — good for app trends)
        "today 12-m" = last year
    """
    pytrends = TrendReq(hl='en-US', tz=360)
    results = {}

    # Google Trends accepts max 5 queries at once
    for i in range(0, len(queries), 5):
        batch = queries[i:i+5]
        try:
            pytrends.build_payload(
                batch,
                cat=0,
                timeframe=timeframe,
                geo='US',  # US market — where your users are
            )

            interest = pytrends.interest_over_time()

            if interest.empty:
                for q in batch:
                    results[q] = {"current": 0, "average": 0, "change": 0, "related": []}
                continue

            # Get related queries for rising terms
            related = {}
            try:
                related_data = pytrends.related_queries()
                for q in batch:
                    if q in related_data and related_data[q]['rising'] is not None:
                        related[q] = related_data[q]['rising']['query'].tolist()[:5]
                    else:
                        related[q] = []
            except Exception:
                related = {q: [] for q in batch}

            for q in batch:
                if q in interest.columns:
                    values = interest[q].tolist()
                    if len(values) < 2:
                        results[q] = {"current": 0, "average": 0, "change": 0, "related": []}
                        continue

                    current = values[-1]
                    average = sum(values) / len(values)
                    first_half_avg = sum(values[:len(values)//2]) / (len(values)//2)
                    second_half_avg = sum(values[len(values)//2:]) / (len(values)//2)

                    if first_half_avg > 0:
                        change = int(((second_half_avg - first_half_avg) / first_half_avg) * 100)
                    else:
                        change = 0

                    results[q] = {
                        "current": int(current),
                        "average": int(average),
                        "change": change,
                        "related": related.get(q, []),
                    }
                else:
                    results[q] = {"current": 0, "average": 0, "change": 0, "related": []}

        except Exception as e:
            print(f"  Trends API error for batch {batch}: {e}")
            for q in batch:
                results[q] = {"current": 0, "average": 0, "change": 0, "related": []}

        time.sleep(1)  # Rate limiting — Google Trends throttles aggressively

    return results


def classify_trend(current: int, change: int) -> str:
    """Classify a trend as RISING, STABLE, or DECLINING."""
    if change > 20:
        return "RISING"
    elif change < -20:
        return "DECLINING"
    else:
        return "STABLE"


# ── LLM interpretation ─────────────────────────────────────────────────────────

def interpret_trends(trend_data: dict) -> list[TrendingCategory]:
    """
    Use Claude to interpret the raw trend data and identify the most
    promising categories for app development.
    """
    client = Anthropic()

    # Filter to only queries with some signal
    meaningful = {
        q: d for q, d in trend_data.items()
        if d["current"] > 10 or d["change"] > 15
    }

    if not meaningful:
        print("  No meaningful trend data found.")
        return []

    trend_summary = "\n".join([
        f"- '{q}': score={d['current']}/100, 6mo change={d['change']:+}%, related={d['related'][:3]}"
        for q, d in sorted(meaningful.items(), key=lambda x: x[1]['change'], reverse=True)
    ])

    prompt = f"""You are helping a solo indie developer find trending app categories worth building in.

The developer targets the Android Play Store, US market, niche utility apps with:
- Problem-shaped value (solves a specific recurring pain)
- Local-first architecture (no backend)
- $4.99/month or $14.99 one-time monetisation
- Target users: workers, gig economy, small business, caregivers

GOOGLE TRENDS DATA (last 6 months, US):
{trend_summary}

Identify the TOP 5 most promising app categories from this data. For each:
1. Is the trend RISING, STABLE, or DECLINING?
2. Is there a clear user pain behind the search query?
3. What specific Play Store search query would find relevant apps to clone?
4. Why is this interesting for a solo developer right now?

Respond ONLY with valid JSON, no other text:
{{
  "categories": [
    {{
      "query": "<original trend query>",
      "trend_score": <0-100, the current Google Trends score>,
      "trend_direction": "<RISING|STABLE|DECLINING>",
      "six_month_change": <integer % change>,
      "related_queries": ["<related 1>", "<related 2>"],
      "play_store_query": "<what to search on Play Store to find apps in this space>",
      "rationale": "<one sentence: why this is interesting for a solo developer>"
    }}
  ]
}}"""

    try:
        response = client.messages.create(
            model="claude-sonnet-4-6",
            max_tokens=1000,
            messages=[{"role": "user", "content": prompt}]
        )

        result = json.loads(response.content[0].text)
        categories = []

        for item in result.get("categories", []):
            categories.append(TrendingCategory(
                query=item.get("query", ""),
                trend_score=item.get("trend_score", 0),
                trend_direction=item.get("trend_direction", "STABLE"),
                six_month_change=item.get("six_month_change", 0),
                related_queries=item.get("related_queries", []),
                play_store_query=item.get("play_store_query", ""),
                rationale=item.get("rationale", ""),
            ))

        return categories

    except Exception as e:
        print(f"  LLM interpretation failed: {e}")
        return []


# ── Main pipeline ─────────────────────────────────────────────────────────────

def find_trending_categories(
    domains: list[str],
    output_file: str = "trending.json",
    top_n: int = 10,
) -> list[TrendingCategory]:

    print(f"Pulling Google Trends data for {len(domains)} queries...")
    print("(This takes 1-2 minutes due to rate limiting)")

    trend_data = get_trend_data(domains)

    print(f"\nInterpreting trends with LLM...")
    categories = interpret_trends(trend_data)

    # Sort by trend score
    categories.sort(key=lambda x: x.trend_score, reverse=True)

    # Save
    output = {
        "generated_at": datetime.now().isoformat(),
        "queries_checked": len(domains),
        "trending_categories": [asdict(c) for c in categories[:top_n]],
        "raw_trend_data": trend_data,
    }

    with open(output_file, 'w') as f:
        json.dump(output, f, indent=2)

    return categories[:top_n]


def print_results(categories: list[TrendingCategory]):
    print(f"\n{'='*60}")
    print("TRENDING APP CATEGORIES")
    print('='*60)

    for i, c in enumerate(categories, 1):
        direction_emoji = {"RISING": "↑", "STABLE": "→", "DECLINING": "↓"}.get(c.trend_direction, "?")
        print(f"\n#{i} — {c.query}")
        print(f"  Trend:     {direction_emoji} {c.trend_direction} ({c.six_month_change:+}% over 6 months)")
        print(f"  Score:     {c.trend_score}/100")
        print(f"  Why:       {c.rationale}")
        print(f"  Related:   {', '.join(c.related_queries[:3])}")
        print(f"\n  → Next step:")
        print(f"    python candidate_finder.py --categories \"{c.play_store_query}\"")

    print(f"\n{'='*60}")
    print("FULL WORKFLOW")
    print('='*60)
    print("\nStep 1 (done): trend_finder.py → trending categories identified")
    print("\nStep 2: Run candidate_finder.py on the top categories:")
    for c in categories[:3]:
        print(f"  python candidate_finder.py --categories \"{c.play_store_query}\"")
    print("\nStep 3: Open Sensor Tower for top 3 candidates (5 min, manual)")
    print("  https://sensortower.com → search each app by name")
    print("  Verify estimated revenue > $1,000/month")
    print("\nStep 4: Check Astro for keyword opportunity (5 min, manual)")
    print("  https://asotools.io → check top keywords for each candidate")
    print("  Look for: volume > low, competition < 40")
    print("\nStep 5: Run full v2.1 validation on best candidate")
    print("  python run.py collect --app-id <app_id>")
    print("  python run.py analyze --single-app <app_id>")
    print("  Then apply all kill-gates manually (K1-K4)")


# ── CLI ───────────────────────────────────────────────────────────────────────

if __name__ == "__main__":
    parser = argparse.ArgumentParser(
        description="Find trending app categories using Google Trends"
    )
    parser.add_argument(
        "--domains",
        type=str,
        default=None,
        help="Comma-separated list of trend queries (default: built-in list of 35 queries)"
    )
    parser.add_argument("--output", type=str, default="trending.json")
    parser.add_argument("--top", type=int, default=10)

    args = parser.parse_args()

    if args.domains:
        domains = [d.strip() for d in args.domains.split(",")]
    else:
        domains = DEFAULT_DOMAINS

    categories = find_trending_categories(
        domains=domains,
        output_file=args.output,
        top_n=args.top,
    )

    print_results(categories)
