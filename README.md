# appscout

A pipeline for finding, validating, and selecting mobile app ideas worth building — before writing a single line of code.

Built to answer one question: **is this problem real enough, and the market weak enough, that a solo developer can win?**

---

## The Problem This Solves

Most indie apps fail not because they were built badly, but because the idea was never validated. The developer assumed a problem existed, built for weeks, and shipped to silence.

appscout inverts this. Evidence comes first. Code comes last.

---

## The Eight-Step Validation Framework

Every idea goes through eight gates, in order. An idea that fails any gate is dropped — not refined, not reconsidered, dropped. Moving on is faster than convincing yourself a weak idea is strong.

### Gate 1 — Does the problem exist in the wild?

Evidence, not assumption. Look for the problem in:
- App Store / Play Store reviews of existing apps (1-3 star reviews name the pain explicitly)
- Reddit threads where people describe workarounds
- Employer review sites (Payscale, Glassdoor, Indeed) where workers describe daily friction
- Government enforcement records (DOL, CFPB) where the problem has caused legal action

**Pass criteria:** At least 3 independent sources, not asking about the problem — experiencing it.

**Fail signal:** You're finding articles about the problem, not people with the problem.

---

### Gate 2 — Is the behaviour already happening?

The strongest signal is not that people *want* a solution. It's that they've already built one themselves — badly.

Look for:
- Manual workarounds (spreadsheets, Notes apps, paper logs)
- Informal systems that solve the problem imperfectly
- Community-created tools (Reddit threads, shared Google Sheets)

**Pass criteria:** People are already doing the thing your app would do, just without a proper tool.

**Fail signal:** The problem exists but nobody is attempting to solve it at all — this usually means the pain isn't strong enough to motivate action.

---

### Gate 3 — Is the category weak?

A real problem in a well-served market is not an opportunity. Check the incumbents:

- Average rating of top 10 apps in the category
- Percentage of apps rated below 4.2 (below this = user dissatisfaction)
- Most common complaint themes in 1-3 star reviews
- Last update date (old = abandoned = opportunity)
- Download volume vs rating (high downloads + low rating = captive unhappy users)

**Pass criteria:** >50% of category apps rated below 4.2, OR a clear gap theme appearing across multiple apps that none address.

**Fail signal:** Category average above 4.4, recent updates, no recurring complaint theme.

---

### Gate 4 — Is the gap buildable by one person?

Not every gap is a product opportunity. Some gaps exist because:
- The solution requires backend infrastructure (not solo-buildable)
- The solution requires partnerships (agencies, insurers, employers)
- The regulatory environment is prohibitive
- The gap is a feature request for the incumbent, not a standalone product

**Pass criteria:** The core value can be delivered by a mobile app with local-first architecture, no backend, and no third-party dependencies you don't control.

**Fail signal:** The solution requires an API that isn't public, a partnership with an incumbent, or ongoing server infrastructure from day one.

---

### Gate 5 — Is there a natural paywall?

Free apps without a clear monetisation path are hobbies. The paywall must:
- Solve a distinct second job (the first job is free, the second job is paid)
- Be felt as worth paying for by the specific user
- Not paywall the core value (history, access to entered data)

**Pass criteria:** You can describe in one sentence what the free tier does and what the paid tier adds, and the paid tier solves a distinct pain.

**Fail signal:** The paywall is on features, not on outcomes. "Unlimited X" is weaker than "catch your short paycheck."

---

### Gate 6 — Is the user reachable?

Distribution is the hardest problem in indie apps. Before building, identify:
- Where the target user congregates online (specific subreddits, Facebook groups, TikTok hashtags)
- Whether they have a shared identity (home health aides, freelancers, landlords)
- Whether you can post in those communities without being spam

**Pass criteria:** At least 2 specific online communities where the target user is active and where you can post authentically.

**Fail signal:** "Everyone" is the audience. No specific community exists. The user has no shared online identity.

---

### Gate 7 — Is the unit economics clean?

For an indie app with no backend:
- Zero marginal cost per user (SQLite on device, no server)
- RevenueCat handles subscription complexity
- Firebase Crashlytics + Analytics are free at this scale
- Google Play one-time fee, no ongoing platform cost

**Pass criteria:** Every install costs you nothing. Revenue is pure margin above a fixed development cost.

**Fail signal:** The app requires API calls per user (LLM costs, image processing, data feeds). Marginal cost exists at scale.

---

### Gate 8 — Reddit / community validation

Before building, go talk to the user. Not to sell them the app. To understand whether the problem you identified matches the problem they experience.

Post open questions in the communities identified in Gate 6:
- "Do you keep your own record of X?"
- "Has anyone ever caught Y being wrong?"
- "How do you handle Z when it happens?"

**Pass criteria:** At least 3 independent responses confirming the behaviour or problem, without being prompted.

**Fail signal:** No responses, or responses that reframe the problem differently than you understood it.

---

## Evidence Grounding — The Anti-Hallucination Layer

The eight gates are only as good as the evidence behind them. The pipeline enforces evidence grounding:

### How it works

1. **Scrapers write facts to SQLite** — app names, ratings, review text, download counts. The LLM never generates these.
2. **LLM gets read-only access** — it reasons over the SQLite evidence, it doesn't generate it.
3. **Three mechanical checks** catch fabrication:
   - Evidence IDs cited must exist in the database
   - Numbers cited must appear in the evidence rows cited
   - URLs must not be model-emitted (only scraped URLs are valid)
4. **Semantic drift** is the residual risk — real IDs cited but evidence mischaracterised. The `spotcheck` command surfaces these for human review.

### Why this matters

An LLM asked "is there a gap in the home health aide app category?" will hallucinate a confident answer. appscout doesn't ask the LLM that question. It asks the LLM to reason over 1,210 real reviews and identify patterns — with every claim traceable to a specific review row.

---

## The Validation Output

A passing idea produces:

```
IDEA: [app name]
PROBLEM: [one sentence — the P1 pain]
EVIDENCE BASE:
  - [N] app store reviews citing [gap theme] across [M] apps
  - Reddit: [specific quotes with usernames]
  - [enforcement/employer review source]: [specific finding]
CATEGORY WEAKNESS: [X]% of top apps rated below 4.2
GAP: [specific gap theme, with evidence IDs]
PAYWALL: Free = [X]. Pro = [Y]. Natural because [reason].
DISTRIBUTION: [specific communities]
VERDICT: BUILD / MARGINAL / PICK ANOTHER
```

A MARGINAL verdict means one gate is weak. An idea can be MARGINAL and still worth building — but you go in knowing the risk.

---

## Pipeline Architecture

```
run.py              — entry point, orchestrates the pipeline
incumbents.py       — downloads and scores category incumbents
scout/
  collect.py        — scrapes Play Store reviews into SQLite
  db.py             — SQLite schema and query layer
  llm.py            — LLM provider abstraction (Anthropic/Groq/Gemini)
  agent.py          — reasoning layer over the evidence
  score.py          — gap scoring and ranking
  validate.py       — mechanical anti-hallucination checks
```

### LLM providers

The pipeline supports three providers, switchable via environment variable:

```bash
export LLM_PROVIDER=anthropic  # claude-sonnet-4-6 (default)
export LLM_PROVIDER=groq       # llama3 (fast, cheap, for iteration)
export LLM_PROVIDER=gemini     # gemini-flash (large context window)
```

Use Groq for rapid iteration during collection. Use Anthropic for final scoring — it's more conservative about gap claims and less likely to hallucinate confidence.

---

## Usage

### Setup

```bash
python -m venv env
source env/bin/activate
pip install -r requirements.txt

# Set API keys
export ANTHROPIC_API_KEY=sk-ant-...
export GROQ_API_KEY=gsk_...
export GEMINI_API_KEY=AIza...
```

### Run the pipeline

```bash
# Collect reviews for a category
python run.py collect --category "home health aide" --max-apps 50

# Score incumbents
python incumbents.py --category "home health aide"

# Run gap analysis
python run.py analyze --category "home health aide"

# Spot-check for semantic drift
python run.py spotcheck --n 10
```

---

## Key Learnings

**Research has diminishing returns past a certain point.**

Once an idea has cleared all eight gates with 3+ independent data points, further research is distraction. The compulsion to keep validating is often a proxy for fear of building. Set a clear stopping rule before you start.

**Structural fabrication prevention beats trust.**

Don't trust the LLM to be honest about what it found. Build the pipeline so it can't lie — scrapers write facts, the model reads facts, mechanical checks verify citations. Residual risk is semantic drift, which requires human spotcheck.

**The behaviour already existing is the strongest signal.**

Some-Butterfly keeping hours in Notes before CareLog existed is more valuable than 1,000 survey responses. Look for the workaround. The workaround is the product.

**Paywall design should align with the strongest felt pain, not the most obvious feature.**

CSV export generates the most negative reviews in adjacent categories. The right paywall is on the outcome (catching a short paycheck), not the feature (exporting data).

**The category gap matters more than the category size.**

A small category with weak incumbents is better than a large category with strong ones. You don't need the whole market. You need a defensible wedge.

---

## CareLog — The First App Built With This Framework

CareLog is a shadow-record app for US home health aides. It passed all eight gates:

| Gate | Evidence |
|------|----------|
| Problem exists | DOL enforcement: $93K back wages for 16hr days paid as 12-13hrs |
| Behaviour already happening | Reddit: "I keep it in a note app... make sure my paystubs match up" |
| Category weak | 61% of 27 apps rated below 4.2. clock_failure gap in 11 apps |
| Buildable solo | Local-first SQLite, no backend, no agency API needed |
| Natural paywall | Free: clock in/out + history. Pro: paystub comparison |
| User reachable | r/HomeHealthAides, r/CNA, Facebook caregiver groups, TikTok #homehealth |
| Unit economics clean | Zero marginal cost per install |
| Community validated | 5 independent Reddit responses confirming manual record-keeping |

---

## License

MIT. Use it, fork it, build on it. If you find a good idea with it, ship the app.

---

## How to Reuse This Framework

### Total time from domain to build decision

| Step | Active time | Elapsed time |
|------|-------------|--------------|
| Pick domain | 30 min | 30 min |
| Collect reviews | 2 hours | 2 hours |
| Score incumbents | 30 min | 30 min |
| Gap analysis + spotcheck | 1 hour | 1 hour |
| Eight gates research | 3 hours | 3 hours |
| Reddit posts + wait | 15 min | 72 hours |
| Verdict document | 1 hour | 1 hour |
| Store listing | 2 hours | 2 hours |
| **Total** | **~10 hours** | **~4-5 days** |

10 hours of active work spread over 4-5 days. The alternative is 4-6 weeks building something nobody wants.

### Step 1 — Pick a domain, not an idea

Don't start with "I want to build an app for X." Start with a domain where you have familiarity or curiosity — gig workers, landlords, teachers, nurses, truckers, small restaurant owners. The idea comes from the evidence, not before it.

### Step 2 — Run appscout collect

Pick a Play Store category adjacent to your domain. Pull the top 50 apps and their reviews into SQLite.

```bash
python run.py collect --category "your category" --max-apps 50
```

If the category average rating is above 4.4 with recent updates and no clear complaint theme — stop. Pick a different domain. Don't force a weak idea through.

### Step 3 — Score incumbents

```bash
python incumbents.py --category "your category"
```

Looking for: average rating below 4.2, high percentage of apps not updated recently, a recurring complaint theme across multiple apps.

### Step 4 — Run gap analysis and spotcheck

```bash
python run.py analyze --category "your category"
python run.py spotcheck --n 10
```

Read the actual review rows the gap claim cites. Does the evidence say what the analysis claims? This is the semantic drift check — your eyes, not the machine.

### Step 5 — Apply the eight gates manually

Take the top gap candidate and walk it through all eight gates. One sentence per gate, written down. Gates requiring external research:

- **Gate 1:** Google the problem + enforcement records (DOL, CFPB, state labour agencies)
- **Gate 2:** Search Reddit for workarounds ("does anyone keep their own X")
- **Gate 6:** Find specific communities — subreddit names, Facebook groups, TikTok hashtags

### Step 6 — Reddit validation posts

Post 2-3 open questions in the communities you found. Don't mention an app. Don't mention you're building anything. Just ask about the behaviour.

Wait 48-72 hours. 3+ independent responses confirming the problem = signal. Silence or reframing = the problem isn't what you thought.

### Step 7 — Verdict

- 8/8 gates + 3+ Reddit responses = **BUILD**
- 6-7/8 gates + 2 Reddit responses = **MARGINAL** — note which gate is weak
- Below 6/8 = **PICK ANOTHER** — back to step 1

Write the verdict as a table: one row per gate, one cell for evidence. This becomes the PRD foundation.

### Step 8 — Write the store listing before code

Before Flutter. Before pubspec.yaml. Before anything. Write:
- App title
- Short description (80 characters)
- Long description
- Five screenshot captions

If you can't write a compelling store listing, the idea isn't clear enough yet.

### What makes the second idea faster

Everything from the first app carries over:
- appscout already set up and working
- Play Console account, Firebase project template, RevenueCat account
- Flutter + SQLite + RevenueCat boilerplate
- CLAUDE.md pattern
- Knowledge of which communities respond to research questions

The second idea should take half the time of the first. The tenth should be nearly automatic.
