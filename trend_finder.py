"""
trend_finder.py

Stage 1 of the appscout pipeline. Surfaces promising app categories
by scanning Play Store search results across multiple domains.

Replaces Google Trends (blocked) with Play Store data — which is
actually more useful: shows what people are downloading right now,
not just searching on Google.

Logic:
- Search Play Store across predefined domain queries
- Score each category by opportunity (weak incumbents + high installs)
- Surface the top categories worth drilling into with candidate_finder.py

Usage:
    python trend_finder.py
    python trend_finder.py --domains "caregiver,nurse,shift tracker,time clock"
    python trend_finder.py --output trending.json --top 10

Requirements:
    pip install google-play-scraper anthropic
"""

import json
import time
import argparse
from datetime import datetime
from dataclasses import dataclass, asdict
from google_play_scraper import search
from anthropic import Anthropic


# ── Domain seeds ───────────────────────────────────────────────────────────────
# Broad search queries. The script finds the best candidate in each.

DEFAULT_DOMAINS = [
    # Shift and gig work
    "shift tracker",
    "work hours log",
    "time clock employee",
    "caregiver hours",
    "gig worker tracker",
    "delivery driver log",

    # Personal finance
    "expense tracker",
    "tip tracker server",
    "mileage tracker",
    "receipt scanner",
    "invoice generator small business",

    # Health tracking
    "symptom tracker",
    "medication reminder",
    "water intake tracker",
    "sleep tracker",

    # Productivity
    "habit tracker",
    "focus timer",
    "journal app",
    "task manager simple",

    # Trades and small business
    "contractor estimate",
    "inventory tracker small business",
    "quote calculator",

    # Tenants and landlords
    "rent tracker tenant",
    "repair request log",

    # AI category
    "AI photo editor",
    "AI writing assistant",
    "AI avatar generator",
]


# ── Data class ─────────────────────────────────────────────────────────────────

@dataclass
class CategoryOpportunity:
    domain: str
    opportunity_score: float      # 0-100
    avg_rating: float             # average rating of top apps
    weak_incumbent_count: int     # apps rated below 4.0
    best_clone_target: str        # app title most worth cloning
    best_clone_id: str            # app ID for candidate_finder.py
    best_clone_rating: float
    best_clone_installs: str
    top_apps: list[str]           # top 5 app titles
    rationale: str                # why this category is interesting
    play_store_query: str         # what to pass to candidate_finder.py


# ── Play Store scanner ─────────────────────────────────────────────────────────

def scan_category(query: str, n: int = 15) -> list[dict]:
    """Search Play Store and return app details for a query."""
    try:
        results = search(
            query,
            lang='en',
            country='us',
            n_hits=n,
        )
        time.sleep(0.8)  # polite rate limiting
        return results
    except Exception as e:
        print(f"  Search failed for '{query}': {e}")
        return []


def score_category(query: str, apps: list[dict]) -> CategoryOpportunity:
    """
    Score a category based on incumbent weakness and market size.

    High opportunity = weak incumbents (low ratings) + proven demand (high installs)
    """
    if not apps:
        return CategoryOpportunity(
            domain=query,
            opportunity_score=0,
            avg_rating=0,
            weak_incumbent_count=0,
            best_clone_target="",
            best_clone_id="",
            best_clone_rating=0,
            best_clone_installs="0",
            top_apps=[],
            rationale="No apps found",
            play_store_query=query,
        )

    # Filter apps with ratings
    rated = [a for a in apps if a.get('score') and a.get('score') > 0]
    if not rated:
        return CategoryOpportunity(
            domain=query,
            opportunity_score=0,
            avg_rating=0,
            weak_incumbent_count=0,
            best_clone_target="",
            best_clone_id="",
            best_clone_rating=0,
            best_clone_installs="0",
            top_apps=[a.get('title', '') for a in apps[:5]],
            rationale="No rated apps found",
            play_store_query=query,
        )

    ratings = [a['score'] for a in rated]
    avg_rating = sum(ratings) / len(ratings)
    weak_count = sum(1 for r in ratings if r < 4.0)

    # Find best clone target:
    # - Has meaningful installs (not a dead app)
    # - Rating below 4.2 (unhappy users)
    # - Not rated below 2.0 (probably crashed/abandoned, no users to steal)
    clone_candidates = [
        a for a in rated
        if 2.0 < a.get('score', 5) < 4.2
        and a.get('installs', '0') not in ['0', '1+', '5+', '10+', '50+']
    ]

    install_order = {
            '100+': 1, '500+': 2, '1,000+': 3, '5,000+': 4,
            '10,000+': 5, '50,000+': 6, '100,000+': 7,
            '500,000+': 8, '1,000,000+': 9, '5,000,000+': 10,
            '10,000,000+': 11,
        }

    if clone_candidates:
        # Sort by installs (highest first) as proxy for market size
        install_order = {
            '100+': 1, '500+': 2, '1,000+': 3, '5,000+': 4,
            '10,000+': 5, '50,000+': 6, '100,000+': 7,
            '500,000+': 8, '1,000,000+': 9, '5,000,000+': 10,
            '10,000,000+': 11,
        }
        clone_candidates.sort(
            key=lambda a: install_order.get(a.get('installs', '0'), 0),
            reverse=True
        )
        best = clone_candidates[0]
    elif rated:
        best = min(rated, key=lambda a: a.get('score', 5))
    else:
        best = apps[0]

    # Opportunity score formula:
    # - Low average rating = more opportunity (max 40 points)
    # - High weak incumbent count = more opportunity (max 30 points)
    # - Best target has meaningful installs = proven demand (max 30 points)
    rating_score = max(0, (4.5 - avg_rating) / 2.5 * 40)
    weak_score = min(30, weak_count * 6)
    
    best_installs = best.get('installs', '0')
    install_score = install_order.get(best_installs, 0) * 3
    install_score = min(30, install_score)

    opportunity = round(rating_score + weak_score + install_score, 1)

    # Rationale
    if avg_rating < 3.5:
        rationale = f"Very weak category — avg {avg_rating:.1f}/5. {weak_count} of {len(rated)} apps below 4.0."
    elif avg_rating < 4.0:
        rationale = f"Weak category — avg {avg_rating:.1f}/5. Best clone target: {best.get('title', '')} ({best.get('installs', '?')} installs, {best.get('score', '?')}/5)."
    elif weak_count >= 3:
        rationale = f"Mixed category — {weak_count} weak incumbents despite avg {avg_rating:.1f}/5. Clone opportunity exists."
    else:
        rationale = f"Strong category — avg {avg_rating:.1f}/5. Limited opportunity."

    return CategoryOpportunity(
        domain=query,
        opportunity_score=opportunity,
        avg_rating=round(avg_rating, 2),
        weak_incumbent_count=weak_count,
        best_clone_target=best.get('title', ''),
        best_clone_id=best.get('appId', ''),
        best_clone_rating=best.get('score', 0),
        best_clone_installs=best.get('installs', '0'),
        top_apps=[a.get('title', '') for a in apps[:5]],
        rationale=rationale,
        play_store_query=query,
    )


# ── LLM interpretation ─────────────────────────────────────────────────────────

def interpret_opportunities(opportunities: list[CategoryOpportunity]) -> list[CategoryOpportunity]:
    """
    Use Claude to add qualitative interpretation to the top opportunities.
    Enriches the rationale with market context.
    """
    client = Anthropic()

    top = [o for o in opportunities if o.opportunity_score > 30][:8]
    if not top:
        return opportunities

    summary = "\n".join([
        f"- '{o.domain}': score={o.opportunity_score}, avg_rating={o.avg_rating}, "
        f"weak_count={o.weak_incumbent_count}, best_target='{o.best_clone_target}' "
        f"({o.best_clone_installs}, {o.best_clone_rating}/5)"
        for o in top
    ])

    prompt = f"""You are helping a solo indie developer identify the best app categories to enter.

The developer builds Android utility apps with:
- Local-first architecture (SQLite, no backend)
- $4.99/month or $14.99 one-time pricing
- Target: US workers, gig economy, small business, caregivers
- Builds with Flutter + RevenueCat + Firebase

PLAY STORE SCAN RESULTS (opportunity score 0-100):
{summary}

For each category, add one sentence of market context:
- Is this a growing or shrinking need?
- Is there a specific user type who clearly needs this?
- Is the weak incumbent weak because of a fixable gap or a structural problem?

Respond ONLY with valid JSON:
{{
  "interpretations": [
    {{
      "domain": "<exact domain string from input>",
      "market_context": "<one sentence of market context>"
    }}
  ]
}}"""

    try:
        response = client.messages.create(
            model="groq/compound-mini",
            max_tokens=800,
            messages=[{"role": "user", "content": prompt}]
        )

        result = json.loads(response.content[0].text)
        context_map = {
            item['domain']: item['market_context']
            for item in result.get('interpretations', [])
        }

        # Enrich rationales
        for o in opportunities:
            if o.domain in context_map:
                o.rationale = f"{o.rationale} {context_map[o.domain]}"

    except Exception as e:
        print(f"  LLM interpretation failed: {e}")

    return opportunities


# ── Main pipeline ─────────────────────────────────────────────────────────────

def find_opportunities(
    domains: list[str],
    output_file: str = "trending.json",
    top_n: int = 10,
) -> list[CategoryOpportunity]:

    print(f"Scanning {len(domains)} categories on Play Store...")
    opportunities = []

    for i, domain in enumerate(domains, 1):
        print(f"  [{i}/{len(domains)}] '{domain}'...")
        apps = scan_category(domain)
        opp = score_category(domain, apps)
        opportunities.append(opp)

    # Sort by opportunity score
    opportunities.sort(key=lambda o: o.opportunity_score, reverse=True)

    print(f"\nAdding market context with LLM...")
    opportunities = interpret_opportunities(opportunities)

    # Save
    output = {
        "generated_at": datetime.now().isoformat(),
        "domains_scanned": len(domains),
        "method": "Play Store search (Google Trends unavailable)",
        "opportunities": [asdict(o) for o in opportunities[:top_n]],
    }

    with open(output_file, 'w') as f:
        json.dump(output, f, indent=2)

    return opportunities[:top_n]


def print_results(opportunities: list[CategoryOpportunity]):
    print(f"\n{'='*60}")
    print("TOP APP CATEGORY OPPORTUNITIES")
    print("Ranked by: weak incumbents × proven demand")
    print('='*60)

    for i, o in enumerate(opportunities, 1):
        print(f"\n#{i} — {o.domain}")
        print(f"  Opportunity score: {o.opportunity_score}/100")
        print(f"  Avg category rating: {o.avg_rating}/5")
        print(f"  Weak incumbents: {o.weak_incumbent_count} apps below 4.0")
        print(f"  Best clone target: {o.best_clone_target}")
        print(f"    Rating: {o.best_clone_rating}/5 | Installs: {o.best_clone_installs}")
        if o.best_clone_id:
            print(f"    Play Store: https://play.google.com/store/apps/details?id={o.best_clone_id}")
        print(f"  Why: {o.rationale}")
        print(f"\n  → Next step:")
        print(f"    python candidate_finder.py --categories \"{o.play_store_query}\"")

    print(f"\n{'='*60}")
    print("FULL WORKFLOW — NEXT STEPS")
    print('='*60)
    print("\nStep 1 (done) ✓  trend_finder.py → top categories identified")
    print("\nStep 2: Run candidate_finder.py on top 2-3 categories:")
    for o in opportunities[:3]:
        print(f"  python candidate_finder.py --categories \"{o.play_store_query}\"")
    print("\nStep 3: Verify revenue on Sensor Tower (5 min, manual)")
    print("  → https://sensortower.com — search top candidates by name")
    print("  → Pass threshold: estimated revenue > $1,000/month")
    print("\nStep 4: Check keyword opportunity on Astro (5 min, manual)")
    print("  → https://asotools.io — check keywords for top candidates")
    print("  → Pass threshold: volume > low AND competition < 40")
    print("\nStep 5: Full v2.1 validation on best candidate")
    print("  python run.py collect --app-id <app_id>")
    print("  python run.py analyze --single-app <app_id>")
    print("  Then apply kill-gates K1-K4 manually")
    print("\nStep 6: Write store listing before writing any code")


# ── CLI ───────────────────────────────────────────────────────────────────────

if __name__ == "__main__":
    parser = argparse.ArgumentParser(
        description="Find promising app categories by scanning Play Store"
    )
    parser.add_argument(
        "--domains",
        type=str,
        default=None,
        help="Comma-separated search queries (default: built-in list of 27)"
    )
    parser.add_argument("--output", type=str, default="trending.json")
    parser.add_argument("--top", type=int, default=10)

    args = parser.parse_args()

    if args.domains:
        domains = [d.strip() for d in args.domains.split(",")]
    else:
        domains = DEFAULT_DOMAINS

    opportunities = find_opportunities(
        domains=domains,
        output_file=args.output,
        top_n=args.top,
    )

    print_results(opportunities)
