# appscout

Evidence-grounded screening for app ideas. The point is not that the model is
asked to be honest about where facts came from — it is that facts never pass
through the model at all.

```
collectors ──write──> SQLite (evidence) ──read-only──> model
                             │                           │
                             │                    evidence_ids only
                             ▼                           ▼
                        validator <───────────── proposed candidates
                             │
                        scorer (computes facts in Python)
                             │
                        ranked report
```

## Setup

```bash
pip install -r requirements.txt

# free, no credit card -- console.groq.com
export GROQ_API_KEY=gsk_...
export SCOUT_PROVIDER=groq        # default

python run.py init
```

### Providers

| `--provider` | Key | Free? | Chunk | Pace | Notes |
|---|---|---|---|---|---|
| `groq` | `GROQ_API_KEY` | yes, no card | 9k chars | ~50s | 6k TPM is the binding limit |
| `gemini` | `GEMINI_API_KEY` | yes | 60k chars | ~6s | ~1M TPM but only ~10 RPM — send few, huge prompts |
| `anthropic` | `ANTHROPIC_API_KEY` | no | 60k chars | ~27s | strongest instruction-following |
| `ollama` | none | local | 20k chars | 0s | fully offline, needs a 14B+ model |

Override the model with e.g. `GROQ_MODEL=openai/gpt-oss-120b`.

Limits apply **per organisation (Groq) or per project (Gemini)**, not per key —
extra API keys do not raise them, and Groq's terms prohibit multiple accounts
to get around this.

### Groq and Gemini bind on opposite axes

Getting this backwards is how you spend an afternoon staring at 429s.

- **Groq** — ~30 RPM but only 6,000 TPM. *Tokens* bind. Send small prompts,
  many of them, ~50s apart.
- **Gemini** — ~1M TPM but only ~10 RPM / 250 RPD on Flash. *Requests* bind.
  The opposite shape: send few, very large prompts.

`llm.pace_seconds()` takes the stricter of the two, so adding a provider is
just filling in its numbers. Measured on a 600-row evidence set:

```
provider     chunk  batches   pace     wall  binds on
groq          9000       12    50s    9.9m  tokens
gemini       60000        2     6s    0.2m  requests
anthropic    60000        2    27s    0.9m  tokens
ollama       20000        6     0s    0.0m  tokens
```

Gemini finishes a full run in seconds and spends 2 of its 250 daily requests.
For this workload it is the best free option by a wide margin.

**Two Gemini caveats.** Pro models left the free tier on 1 April 2026, so free
means Flash or Flash-Lite only. And free-tier prompts may be used to improve
Google's products — irrelevant here, since your evidence is public store data,
but do not point this at anything confidential.

## Use

```bash
# offline dry run — proves the pipeline works, costs nothing
python run.py collect --mock
python run.py propose --mock
python run.py report

# real run
python run.py collect --keyword "blood pressure tracker" --reviews --n 20
python run.py collect --keyword "medication reminder" --reviews
python run.py propose --niche "chronic condition logging"
python run.py report
python run.py spotcheck        # <- do not skip this
```

## Why a weak model is acceptable here

Open models fabricate more than frontier ones and follow "never state a number"
less reliably. That matters less than you would expect, because nothing they
say is trusted: E1/E2/E3 reject fabrications mechanically. Switching from a
frontier model to a free one does not move fiction into your output — it raises
the **rejection rate**. Budget for roughly 20-40% of candidates being rejected
on Groq versus 5-15% on a frontier model, and for the occasional batch
returning unparseable JSON (logged, skipped, evidence not lost).

The place the weak model genuinely costs you is idea *quality* — sharper
wedges, better paywall moments. A workable split: screen wide and cheap on
Groq, then re-run the survivors once through a frontier model.

## Why the model's output schema has no numbers in it

The schema it must return contains no volume field, no rating field, no URL
field. It refers to facts only by `evidence_id`. Numbers are joined back in
afterwards, from rows a scraper wrote. A model that never types a figure
cannot invent one.

## The three mechanical checks

| Code | Catches | Action |
|------|---------|--------|
| E1 | `evidence_id` that isn't in the database | reject |
| E2 | a number in free text that appears nowhere in the cited evidence | reject |
| E3 | a URL emitted by the model | reject |

Rejected candidates are stored with their reasons, never repaired. Patching
model output means reasoning over data of unknown quality.

Run `propose --mock` to watch all three fire: the mock output deliberately
contains a fabricated id, an invented search volume, and a stray URL.

## What these checks do NOT catch

A candidate can pass every mechanical check and still be wrong, because the
cited evidence may simply not support the claim made about it. The mock run
shows exactly this: the surviving candidate asserts that reviewers asked for
multi-person logging, while its two cited reviews are actually about note-taking
and offline support. Real ids, no invented numbers, no URL — and a claim the
evidence does not back.

That class of error is only catchable by a human reading claim and evidence
side by side. Which is what `spotcheck` is for, and why the rule is:

> Sample 5. Verify by hand. If more than one fails, discard the entire run.

Semantic drift like this is systematic, not random. Two bad rows in five means
the prompt or the evidence selection is broken, and the other rows are suspect
even if they look fine.

## Tuning

- `scout/score.py` — `COST_PER_*` and `SUBSCRIPTION_PRICE` drive criterion 5.
  Set these per idea before trusting the unit-economics verdict.
- `scout/agent.py` — `SYSTEM` holds the eight criteria and the output contract.
- `scout/validate.py` — `NUM_RE` ignores bare 1–2 digit tokens so that
  "3 weeks" isn't flagged. Tighten if you want stricter behaviour.
- `scout/llm.py` — `PROVIDERS` holds chunk sizes and TPM per provider. If you
  upgrade a tier, raise `tpm` and pacing recalculates automatically.

## Deliberate design choices

**Ordinal, not absolute.** Keyword volume is a modelled estimate even at the
source, so `score.py` ranks candidates rather than applying cutoffs like
"volume > 10,000". Ranking survives noisy inputs; thresholds don't.

**Tiered output.** Every reported field is marked FACT, ESTIMATE or INFERENCE.
Most bad decisions come from a model's guess sitting in the same column as a
scraped number, formatted identically.

**Cheap filters first.** Rule checks and model reasoning run over all
candidates; paid API lookups only run on survivors. Running expensive lookups
across 200 candidates burns quota and produces noise.

## Expected yield

From ~200 candidates, expect 3–5 to pass all eight criteria and 1–2 worth
building. If a run returns 40 passes, the criteria aren't being applied
strictly — usually `keyword_opportunity` (it will call any crowded keyword
beatable) or `paywall_moment` (it will invent one for anything).
