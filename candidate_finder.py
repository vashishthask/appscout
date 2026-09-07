"""
candidate_finder.py

Finds app candidates worth cloning using Pradeep's framework:
1. Scrapes Play Store categories for apps with weak ratings
2. Estimates revenue using download proxies (Sensor Tower not required)
3. Scores each candidate on clone potential
4. Outputs a ranked shortlist with evidence

Usage:
    python candidate_finder.py --categories "shift tracker,time clock,work log" --max-per-category 30
    python candidate_finder.py --category "home health aide" --output candidates.json

Requirements:
    pip install google-play-scraper requests python-dotenv anthropic
"""

import json
import time
import argparse
from datetime import datetime, timedelta
from dataclasses import dataclass, asdict
from typing import Optional
import os

from google_play_scraper import app, search, reviews, Sort
from groq import Groq

# ── Revenue proxy model ────────────────────────────────────────────────────────
# Without Sensor Tower, we estimate revenue from install count + rating + reviews
# Based on observed correlations in the indie app market

INSTALL_MIDPOINTS = {
    "1+": 5,
    "5+": 5,
    "10+": 10,
    "50+": 50,
    "100+": 100,
    "500+": 500,
    "1,000+": 1000,
    "5,000+": 5000,
    "10,000+": 10000,
    "50,000+": 50000,
    "100,000+": 100000,
    "500,000+": 500000,
    "1,000,000+": 1000000,
    "5,000,000+": 5000000,
    "10,000,000+": 10000000,
}

def estimate_monthly_revenue(installs_str: str, rating: float, has_iap: bool) -> int:
    """
    Rough revenue proxy. Not Sensor Tower — directional only.

    Model:
    - Take midpoint of install range
    - Assume 1% of installs are monthly active (conservative for utility apps)
    - Assume 2% of MAU convert to paid at $4.99/month
    - Adjust down for low ratings (users churning)
    - Adjust up for IAP presence (monetisation confirmed)

    This will be wrong in absolute terms. It's directional:
    < $500/month = skip
    $500–$5,000/month = interesting
    > $5,000/month = strong clone candidate
    """
    installs = INSTALL_MIDPOINTS.get(installs_str, 0)
    if installs == 0:
        return 0

    mau = installs * 0.01  # 1% monthly active
    conversion = 0.02      # 2% paid conversion
    price = 4.99
    
    # Rating penalty — below 3.5 means high churn
    rating_multiplier = max(0.3, (rating - 2.0) / 3.0) if rating > 0 else 0.5
    
    # IAP bonus — confirms someone is paying
    iap_multiplier = 1.5 if has_iap else 0.7

    revenue = mau * conversion * price * rating_multiplier * iap_multiplier
    return int(revenue)


# ── Data classes ───────────────────────────────────────────────────────────────

@dataclass
class AppCandidate:
    app_id: str
    title: str
    category: str
    rating: float
    rating_count: int
    installs: str
    last_updated: str
    has_iap: bool
    price: float
    description_snippet: str
    estimated_monthly_revenue: int
    top_complaints: list[str]
    clone_score: float  # 0-100
    clone_rationale: str
    search_query: str


# ── Play Store scraper ─────────────────────────────────────────────────────────

def scrape_category(query: str, max_results: int = 30) -> list[dict]:
    """Search Play Store for a query and return app details."""
    print(f"  Searching: '{query}'...")
    
    try:
        results = search(
            query,
            lang='en',
            country='us',
            n_hits=max_results,
        )
    except Exception as e:
        print(f"  Search failed: {e}")
        return []

    apps = []
    for result in results:
        try:
            # Get full app details
            details = app(
                result['appId'],
                lang='en',
                country='us',
            )
            apps.append(details)
            time.sleep(0.5)  # Be polite to Play Store
        except Exception as e:
            continue

    print(f"  Found {len(apps)} apps")
    return apps


def get_top_complaints(app_id: str, n: int = 20) -> list[str]:
    """Pull recent 1-3 star reviews and extract complaint themes."""
    try:
        result, _ = reviews(
            app_id,
            lang='en',
            country='us',
            sort=Sort.NEWEST,
            count=50,
            filter_score_with=None,
        )
        
        # Filter 1-3 star only
        negative = [r for r in result if r.get('score', 5) <= 3][:n]
        return [r.get('content', '') for r in negative if r.get('content')]
    except Exception:
        return []


# ── LLM scoring ────────────────────────────────────────────────────────────────

def score_candidate(candidate_data: dict, complaints: list[str]) -> tuple[float, str, list[str]]:
    client = Groq(api_key=os.environ.get("GROQ_API_KEY"))
    
    complaints_text = "\n".join(f"- {c[:200]}" for c in complaints[:15]) if complaints else "No negative reviews found."
    
    prompt = f"""You are evaluating an Android app as a potential clone candidate for a solo indie developer.

APP DETAILS:
Title: {candidate_data.get('title')}
Category search: {candidate_data.get('search_query')}
Rating: {candidate_data.get('score', 0)}/5 from {candidate_data.get('ratings', 0):,} reviews
Installs: {candidate_data.get('installs', 'Unknown')}
Last updated: {candidate_data.get('updated', 'Unknown')}
Has in-app purchases: {candidate_data.get('inAppProductPrice', False)}
Price: {candidate_data.get('price', 0)}
Description (first 300 chars): {str(candidate_data.get('description', ''))[:300]}

RECENT NEGATIVE REVIEWS (1-3 star):
{complaints_text}

Evaluate this app as a clone candidate. Score it 0-100 on clone potential based on:

POSITIVE signals (increase score):
- Rating below 4.0 with many reviews (unhappy captive users)
- Last updated 6+ months ago (abandoned by developer)
- Clear, specific missing feature mentioned repeatedly in complaints
- Missing feature is buildable in a weekend (not a fundamental architectural problem)
- High installs = proven demand
- Has IAP = segment pays for things

NEGATIVE signals (decrease score):
- Rating above 4.3 (users are happy, hard to displace)
- Updated recently (active developer will copy your improvement)
- Complaints are crashes/technical (OS constraint, not missing feature)
- Complaints are just "it costs money" (can't monetise a price-resistant segment)
- Low installs = unproven demand

Respond ONLY with valid JSON, no other text:
{{
  "clone_score": <0-100>,
  "rationale": "<one sentence explaining the score>",
  "top_complaints": ["<complaint theme 1>", "<complaint theme 2>", "<complaint theme 3>"],
  "missing_feature": "<the single most requested missing feature, or NONE>",
  "recommendation": "<STRONG CANDIDATE | WORTH INVESTIGATING | SKIP>"
}}"""    # ... prompt stays the same ...
    
    try:
        response = client.chat.completions.create(
            model="groq/compound-mini",
            max_tokens=500,
            messages=[{"role": "user", "content": prompt}],
            response_format={"type": "json_object"},
        )
        
        result = json.loads(response.choices[0].message.content)
        return (
            result.get('clone_score', 0),
            result.get('rationale', ''),
            result.get('top_complaints', [])
        )
    except Exception as e:
        return (0, f"Scoring failed: {e}", [])

# ── K1 quick check ─────────────────────────────────────────────────────────────
def quick_k1_check(estimated_revenue: int, installs: str) -> tuple[bool, str]:
    install_thresholds = {
        '100,000+': True, '500,000+': True, '1,000,000+': True,
        '5,000,000+': True, '10,000,000+': True,
    }
    has_meaningful_installs = install_thresholds.get(installs, False)

    if estimated_revenue >= 500:
        return True, f"~${estimated_revenue}/month — strong signal."
    elif estimated_revenue >= 50 or has_meaningful_installs:
        return True, f"~${estimated_revenue}/month — low but {installs} installs suggest demand. Verify Sensor Tower."
    else:
        return False, f"~${estimated_revenue}/month — too low. Skip."

# ── Main pipeline ──────────────────────────────────────────────────────────────

def find_candidates(
    categories: list[str],
    max_per_category: int = 30,
    min_clone_score: int = 60,
    output_file: str = "candidates.json"
) -> list[AppCandidate]:
    
    all_candidates = []
    seen_app_ids = set()

    for query in categories:
        print(f"\n{'='*50}")
        print(f"Category: {query}")
        print('='*50)

        apps_data = scrape_category(query, max_per_category)
        
        for app_data in apps_data:
            app_id = app_data.get('appId')
            if not app_id or app_id in seen_app_ids:
                continue
            seen_app_ids.add(app_id)

            title = app_data.get('title', 'Unknown')
            rating = app_data.get('score', 0) or 0
            installs_str = app_data.get('installs', '0')
            has_iap = bool(app_data.get('inAppProductPrice'))

            # Skip obvious non-candidates
            if rating > 4.3:
                print(f"  Skip {title}: rating {rating} too high")
                continue
            
            if rating == 0:
                print(f"  Skip {title}: no rating data")
                continue

            # Revenue estimate
            est_revenue = estimate_monthly_revenue(installs_str, rating, has_iap)
            k1_pass, k1_note = quick_k1_check(est_revenue, installs_str)
            
            if not k1_pass:
                print(f"  Skip {title}: {k1_note}")
                continue

            print(f"  Evaluating {title} (rating: {rating}, installs: {installs_str}, est: ${est_revenue}/mo)...")

            # Get complaints
            complaints = get_top_complaints(app_id)
            
            # LLM scoring
            app_data['search_query'] = query
            score, rationale, top_complaints = score_candidate(app_data, complaints)

            if score < min_clone_score:
                print(f"  Skip {title}: clone score {score} below threshold")
                continue

            # Build candidate
            last_updated = app_data.get('updated', '')
            if isinstance(last_updated, (int, float)):
                if last_updated > 0:
                    last_updated = datetime.fromtimestamp(last_updated/1000).strftime('%Y-%m-%d')
                else:
                    last_updated = "unknown"
            candidate = AppCandidate(
                app_id=app_id,
                title=title,
                category=query,
                rating=rating,
                rating_count=app_data.get('ratings', 0) or 0,
                installs=installs_str,
                last_updated=str(last_updated),
                has_iap=has_iap,
                price=app_data.get('price', 0) or 0,
                description_snippet=str(app_data.get('description', ''))[:200],
                estimated_monthly_revenue=est_revenue,
                top_complaints=top_complaints,
                clone_score=score,
                clone_rationale=rationale,
                search_query=query,
            )

            all_candidates.append(candidate)
            print(f"  ✓ Added {title}: score {score}, est ${est_revenue}/mo")

            time.sleep(1)  # Rate limiting

    # Sort by clone score descending
    all_candidates.sort(key=lambda x: x.clone_score, reverse=True)

    # Save results
    output = {
        "generated_at": datetime.now().isoformat(),
        "categories_searched": categories,
        "total_candidates": len(all_candidates),
        "candidates": [asdict(c) for c in all_candidates]
    }
    
    with open(output_file, 'w') as f:
        json.dump(output, f, indent=2)

    return all_candidates


def print_shortlist(candidates: list[AppCandidate], top_n: int = 10):
    """Print a readable shortlist."""
    print(f"\n{'='*60}")
    print(f"TOP {min(top_n, len(candidates))} CLONE CANDIDATES")
    print('='*60)

    for i, c in enumerate(candidates[:top_n], 1):
        print(f"\n#{i} — {c.title}")
        print(f"  App ID:    {c.app_id}")
        print(f"  Category:  {c.category}")
        print(f"  Rating:    {c.rating}/5 ({c.rating_count:,} reviews)")
        print(f"  Installs:  {c.installs}")
        print(f"  Updated:   {c.last_updated}")
        print(f"  Revenue:   ~${c.estimated_monthly_revenue}/month (estimate)")
        print(f"  Clone score: {c.clone_score}/100")
        print(f"  Why:       {c.clone_rationale}")
        if c.top_complaints:
            print(f"  Top gaps:  {' · '.join(c.top_complaints[:3])}")
        print(f"  Play Store: https://play.google.com/store/apps/details?id={c.app_id}")


# ── CLI ────────────────────────────────────────────────────────────────────────

if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Find app clone candidates using Pradeep's framework")
    parser.add_argument(
        "--categories",
        type=str,
        default="shift tracker,time clock,work hours log,employee timesheet",
        help="Comma-separated list of Play Store search queries"
    )
    parser.add_argument("--max-per-category", type=int, default=30)
    parser.add_argument("--min-score", type=int, default=60, help="Minimum clone score to include (0-100)")
    parser.add_argument("--output", type=str, default="candidates.json")
    parser.add_argument("--top", type=int, default=10, help="Number of top candidates to display")

    args = parser.parse_args()
    categories = [c.strip() for c in args.categories.split(",")]

    print("appscout — candidate finder")
    print(f"Searching {len(categories)} categories...")
    print(f"Categories: {', '.join(categories)}")

    candidates = find_candidates(
        categories=categories,
        max_per_category=args.max_per_category,
        min_clone_score=args.min_score,
        output_file=args.output,
    )

    print_shortlist(candidates, args.top)

    print(f"\nFull results saved to: {args.output}")
    print(f"Total candidates found: {len(candidates)}")
    print("\nNext step: run the top candidates through the full v2.1 pipeline")
    print("  python run.py collect --app-id <app_id>")
    print("  python run.py analyze --single-app <app_id>")
