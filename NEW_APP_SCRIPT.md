# new_app.sh — Design Notes

*Companion to `new_app.sh`. Read this before trusting the script, and again before extending it. Lives next to it: `~/code/ai/app-agent/new_app.sh` + `NEW_APP_SCRIPT.md`.*

---

## ⚠️ Honest caveat before anything else

This script has been **syntax-checked** (`bash -n`) but **not end-to-end test-run**. There is no Flutter SDK in the environment it was written in, so `flutter create` succeeding, the files landing in the right place, and the app actually building were never verified in practice — only reasoned through against what worked manually while building AideProof.

**The first time you run this for a real app, treat it as the test run.** Don't trust it blindly just because it's written down carefully. If something's off, fix the script itself before using it a second time — that's the whole point of it existing.

---

## What it actually does, and why each piece is safe to trust

| Step | What | Why this is low-risk |
|---|---|---|
| `flutter create` | Standard scaffold | This is Flutter's own tooling, not something we're guessing at |
| `proguard-rules.pro` | Copied verbatim | This exact file is what fixed the R8 "Missing class" build failure on AideProof — proven against a real release build, not theorized |
| `key.properties.example` | Placeholder only | Never contains a real password — just a fillable template, so there's nothing to get wrong |
| `scripts/make_screenshots.py` | Copied verbatim | Used as-is to generate AideProof's actual Play Store screenshots — proven |
| `CLAUDE.md` skeleton | Structure only, content blank | The *shape* (non-negotiables, architecture, paywall logic sections) is proven useful; the *content* is necessarily per-app and left for you to fill in |
| `.gitignore` additions | Two lines appended | Prevents the exact mistake of committing a keystore or its password |

None of these depend on anything currently unresolved in AideProof's build. They were correct before the paywall broke and they're correct now.

---

## What it deliberately does NOT automate, and why

This is the more important section. Each of these was a real, considered decision — not an oversight.

### 1. `pubspec.yaml` dependencies

**Why not scripted:** sed-patching a freshly-generated YAML file is fragile — a single indentation slip silently produces a broken or half-applied dependency block, and YAML doesn't fail loudly the way code does. Copy-pasting the dependency list from `BUILD_RUNBOOK.md` §1 takes about two minutes and you can *see* it land correctly. The automation would save two minutes and risk a debugging session — not a good trade.

### 2. `android/app/build.gradle.kts` signing config

**Why not scripted:** this is the single file that broke hardest while building AideProof — a Kotlin DSL syntax mismatch cost real debugging time, and separately, a pasted file once silently overwrote a different screen's code because two files got mixed up during a copy step. `build.gradle.kts` is also genuinely Gradle/Flutter-version-sensitive; a blind patch that works today could silently target the wrong block after a Flutter upgrade changes the generated file's structure. A script that "usually" edits this file correctly is worse than no script at all, because a silent partial edit is much harder to debug than an empty file you know you still need to fill in.

### 3. `purchase_service.dart`

**Why not scripted — and this is the important one:** as of writing this, AideProof's own purchase flow is still being debugged. The RevenueCat↔Play Console service account link has been through three separate permission fixes (Test Store vs real store, Pub/Sub Lite vs regular Pub/Sub, and a "Can validate subscription purchases" check that turns out to specifically need a real purchase attempt to resolve, not just correct permissions). If `purchase_service.dart` had been templated at the *start* of that debugging process, this script would now be quietly propagating an unconfirmed pattern into every future app.

This is the concrete argument for the general principle: **template from something proven, not something plausible.** The moment a real purchase succeeds on AideProof, copy that exact working file into this script's heredoc block. Until then, the placeholder stays empty on purpose — an empty gap you notice beats a wrong pattern you don't.

---

## What's still left to do — for a new app you scaffold with this

Everything the script prints at the end, expanded with the reasoning:

1. **Add `pubspec.yaml` dependencies** — `BUILD_RUNBOOK.md` §1
2. **`flutterfire configure`** — creates the Firebase project, which is also the Google Cloud project (same underlying project, different consoles — see `BUILD_RUNBOOK.md` §0c if this trips you up again)
3. **RevenueCat setup** — entitlement, products under the *real* Play Store section (not Test Store), offering — `BUILD_RUNBOOK.md` §3a–3c
4. **Service account linking** — this is the part that's currently eating time on AideProof. Do it early, not as an afterthought, and expect the "up to 36 hours" propagation window RevenueCat's own staff cite for the final purchase-validation check specifically — `BUILD_RUNBOOK.md` §3d
5. **Release keystore** — generate it, store the file and its password *separately* from each other — `BUILD_RUNBOOK.md` §4
6. **Add the `signingConfigs` block by hand** to `build.gradle.kts` — `BUILD_RUNBOOK.md` §4
7. **Play Console app + store listing** — `BUILD_RUNBOOK.md` §7
8. **Write `purchase_service.dart`** — copy the proven AideProof version once it exists; until then, write it fresh using the pattern in `BUILD_RUNBOOK.md` §3e, knowing it's unconfirmed until you watch a real transaction succeed

---

## What's still left to do — to the script/template itself

This is a living document, not a finished one.

- **Backport the working `purchase_service.dart`** into the script's heredoc the moment AideProof completes one real purchase. This is the single highest-value update this file will ever get.
- **Consider templating `database_service.dart`'s general shape** (SQLite + ChangeNotifier pattern) — discussed as part of the original "flutter-app-template" idea, not yet pulled into this script. Worth doing once a second app confirms the pattern generalizes rather than being CareLog/AideProof-specific.
- **Not planned, and deliberately so:** scripting the Play Developer API / RevenueCat API to automate the actual console clicking (creating the Play Console app, uploading listings, provisioning RevenueCat via API). This exists as a real possibility in principle, but it's a meaningfully bigger engineering investment than anything in this script so far, and the actual bottleneck in this whole build has consistently been calendar time (review queues, propagation windows, real-device testing) and one-off debugging — not the few minutes console-clicking costs. Automating it now would be solving a problem that isn't the real constraint.

---

## The underlying principle, stated once

Every "not automated" decision above follows the same rule: **automate what's been proven, leave a visible gap for what hasn't.** A script that silently does the wrong thing is worse than one that visibly does nothing — the first wastes a future debugging session, the second just asks you to spend two minutes doing it right.
