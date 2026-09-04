"""
Collectors. These are the ONLY things that write facts.

Real mode uses google-play-scraper (pip install google-play-scraper).
Mock mode seeds synthetic rows so you can exercise the whole pipeline
offline before spending any quota.
"""

import random
from . import db

PLAY_APP_URL = "https://play.google.com/store/apps/details?id={}"
PLAY_SEARCH_URL = "https://play.google.com/store/search?q={}&c=apps"


# ---------------------------------------------------------------- real mode

def collect_play_search(conn, keyword, n=20, country="us", lang="en"):
    """Top N apps for a keyword. Writes one app_listing row each."""
    from google_play_scraper import search

    results = search(keyword, lang=lang, country=country, n_hits=n)
    ids = []
    for app in results:
        ids.append(
            db.put_evidence(
                conn,
                kind="app_listing",
                subject=app["appId"],
                source_url=PLAY_APP_URL.format(app["appId"]),
                collector="collect_play_search",
                payload={
                    "appId": app["appId"],
                    "title": app["title"],
                    "score": app.get("score"),
                    "installs": app.get("installs"),
                    "free": app.get("free"),
                    "price": app.get("price"),
                    "keyword": keyword,
                    "country": country,
                },
            )
        )
    conn.commit()
    return ids


def collect_play_details(conn, app_id, country="us", lang="en"):
    """Full listing incl. review count and last-update date."""
    from google_play_scraper import app as gp_app

    d = gp_app(app_id, lang=lang, country=country)
    eid = db.put_evidence(
        conn,
        kind="app_listing",
        subject=app_id,
        source_url=PLAY_APP_URL.format(app_id),
        collector="collect_play_details",
        payload={
            "appId": app_id,
            "title": d.get("title"),
            "score": d.get("score"),
            "ratings": d.get("ratings"),
            "reviews": d.get("reviews"),
            "installs": d.get("installs"),
            "updated": d.get("updated"),
            "genre": d.get("genre"),
            "offersIAP": d.get("offersIAP"),
            "adSupported": d.get("adSupported"),
            "inAppProductPrice": d.get("inAppProductPrice"),
        },
    )
    conn.commit()
    return eid


def collect_play_reviews(conn, app_id, n=100, stars=(2, 3)):
    """
    Mine 2- and 3-star reviews. This is where real ideas come from:
    people who wanted to like the app and told you exactly what was missing.
    """
    from google_play_scraper import Sort, reviews

    ids = []
    for star in stars:
        res, _ = reviews(
            app_id, lang="en", country="us",
            sort=Sort.NEWEST, count=n, filter_score_with=star,
        )
        for r in res:
            ids.append(
                db.put_evidence(
                    conn,
                    kind="review",
                    subject=app_id,
                    source_url=PLAY_APP_URL.format(app_id),
                    collector="collect_play_reviews",
                    payload={
                        "appId": app_id,
                        "score": r.get("score"),
                        "content": r.get("content"),
                        "thumbsUp": r.get("thumbsUpCount"),
                        "at": str(r.get("at")),
                    },
                )
            )
    conn.commit()
    return ids


def collect_play_suggest(conn, prefix, country="us"):
    """
    Play Store autocomplete = real queries ranked by popularity.
    Free, and the best volume proxy you can get without a paid tool.
    """
    import requests

    url = ("https://market.android.com/suggest/SuggRequest"
           f"?json=1&c=3&query={prefix}&hl=en&gl={country}")
    data = requests.get(url, timeout=10).json()
    return [
        db.put_evidence(
            conn, kind="suggest", subject=prefix, source_url=url,
            collector="collect_play_suggest",
            payload={"prefix": prefix, "suggestion": s.get("s"), "rank": i},
        )
        for i, s in enumerate(data)
    ]


# ---------------------------------------------------------------- mock mode

_MOCK_GRIPES = [
    "no way to log readings for more than one person, useless for caregivers",
    "cant export a pdf for my doctor, have to screenshot everything",
    "reminders stop working after a few days on android 14",
    "no tablet layout, everything is stretched",
    "paywall appears before you can even try it once",
    "lost all my history after reinstalling, no backup at all",
    "does not work offline which is the whole reason i wanted it",
    "no way to add notes about why a reading was high",
]


def seed_mock(conn, seed=7):
    """Deterministic synthetic evidence for offline pipeline testing."""
    rnd = random.Random(seed)
    apps = [
        ("com.demo.bptracker", "BP Tracker Pro", 3.9, 1420, "2023-04-11"),
        ("com.demo.bplog", "Blood Pressure Log", 4.1, 8800, "2025-11-02"),
        ("com.demo.heartdiary", "Heart Diary", 3.4, 310, "2022-08-19"),
        ("com.demo.medlog", "Medication Log Simple", 4.4, 22400, "2026-06-01"),
    ]
    for app_id, title, score, revs, updated in apps:
        db.put_evidence(
            conn, kind="app_listing", subject=app_id,
            source_url=PLAY_APP_URL.format(app_id),
            collector="seed_mock",
            payload={"appId": app_id, "title": title, "score": score,
                     "reviews": revs, "updated": updated,
                     "offersIAP": True, "adSupported": rnd.choice([True, False])},
        )
        for gripe in rnd.sample(_MOCK_GRIPES, 4):
            db.put_evidence(
                conn, kind="review", subject=app_id,
                source_url=PLAY_APP_URL.format(app_id),
                collector="seed_mock",
                payload={"appId": app_id, "score": rnd.choice([2, 3]),
                         "content": gripe, "thumbsUp": rnd.randint(0, 90)},
            )
    conn.commit()
    return db.stats(conn)
