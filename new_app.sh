#!/bin/bash
# new_app.sh — bootstrap a new Flutter app using the proven AideProof build pattern.
#
# Automates the parts that are file creation and proven to work.
# Deliberately does NOT automate: pubspec.yaml dependency injection, the
# build.gradle.kts signing block, or purchase_service.dart — see the printed
# checklist at the end for why.
#
# Usage:
#   ./new_app.sh <app_name> <package_name>
#   ./new_app.sh shiftproof in.malonus.shiftproof

set -e

APP_NAME=$1
PACKAGE=$2

if [ -z "$APP_NAME" ] || [ -z "$PACKAGE" ]; then
  echo "Usage: ./new_app.sh <app_name> <package_name>"
  echo "Example: ./new_app.sh shiftproof in.malonus.shiftproof"
  exit 1
fi

ORG=$(echo "$PACKAGE" | rev | cut -d. -f2- | rev)

echo "→ Creating Flutter project '$APP_NAME' (package: $PACKAGE)"
flutter create --org "$ORG" "$APP_NAME"
cd "$APP_NAME"

# ── ProGuard rules (proven — used as-is on AideProof) ──────────────────────
mkdir -p android/app
cat > android/app/proguard-rules.pro << 'EOF'
# Crashlytics — keep line numbers for readable stack traces
-keepattributes SourceFile,LineNumberTable
-keepattributes *Annotation*
-keep public class * extends java.lang.Exception

# Flutter
-keep class io.flutter.app.** { *; }
-keep class io.flutter.plugin.** { *; }
-keep class io.flutter.util.** { *; }
-keep class io.flutter.view.** { *; }
-keep class io.flutter.** { *; }
-keep class io.flutter.plugins.** { *; }

# RevenueCat
-keep class com.revenuecat.purchases.** { *; }

# Google Sign-In / Drive
-keep class com.google.android.gms.** { *; }
-keep class com.google.api.** { *; }

# Play Core — Flutter references these for deferred components even if unused;
# without this, R8 fails the release build with "Missing class" errors
-dontwarn com.google.android.play.core.**
-keep class com.google.android.play.core.** { *; }
EOF

# ── key.properties template (never the real one — placeholder only) ───────
cat > android/key.properties.example << EOF
storePassword=CHANGE_ME
keyPassword=CHANGE_ME
keyAlias=$APP_NAME
storeFile=/absolute/path/to/${APP_NAME}-release-key.jks
EOF

echo "android/key.properties" >> .gitignore
echo "*.jks" >> .gitignore

# ── Screenshot generation script (proven, ready to use as-is) ─────────────
mkdir -p scripts
cat > scripts/make_screenshots.py << 'PYEOF'
from PIL import Image, ImageDraw, ImageFont

CANVAS_W, CANVAS_H = 1080, 1920
BRAND_COLOR = (47, 122, 110)   # swap per app
WHITE = (255, 255, 255)
FONT_PATH = "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"

def make(src_path, caption, out_path):
    canvas = Image.new("RGB", (CANVAS_W, CANVAS_H), BRAND_COLOR)
    draw = ImageDraw.Draw(canvas)
    caption_h = 260
    font = ImageFont.truetype(FONT_PATH, 54)
    words, lines, cur = caption.split(), [], ""
    for w in words:
        test = (cur + " " + w).strip()
        if draw.textlength(test, font=font) < CANVAS_W - 120:
            cur = test
        else:
            lines.append(cur); cur = w
    if cur: lines.append(cur)
    y = (caption_h - len(lines) * 70) // 2 + 5
    for line in lines:
        w = draw.textlength(line, font=font)
        draw.text(((CANVAS_W - w) / 2, y), line, font=font, fill=WHITE)
        y += 70
    shot = Image.open(src_path).convert("RGB")
    avail_h, avail_w = CANVAS_H - caption_h - 40, CANVAS_W - 100
    ratio = min(avail_w / shot.width, avail_h / shot.height)
    new_w, new_h = int(shot.width * ratio), int(shot.height * ratio)
    shot = shot.resize((new_w, new_h), Image.LANCZOS)
    mask = Image.new("L", (new_w, new_h), 0)
    ImageDraw.Draw(mask).rounded_rectangle([0, 0, new_w, new_h], radius=32, fill=255)
    canvas.paste(shot, ((CANVAS_W - new_w) // 2, caption_h + 20), mask)
    canvas.save(out_path, "PNG")

# make("raw1.png", "Your caption here.", "store_01.png")
PYEOF

# ── CLAUDE.md skeleton (structure proven, content is per-app) ─────────────
cat > CLAUDE.md << EOF
# $APP_NAME — Claude Code instructions

Read this before every session. These are not suggestions.

## What this app is

<one paragraph: what problem it solves, who for, what the free workaround
it's replacing is, and the paywall's job>

Validated by: <link to or summary of the appscout evidence base for this idea>

## Non-negotiable constraints

NEVER violate these, regardless of what a prompt asks:

1. <e.g. core action completes in one tap, under N seconds, offline>
2. <e.g. works fully offline — no network call on the hot path>
3. <e.g. no login on first launch>
4. <e.g. never paywall data the user already entered>
5. <e.g. paywall fires only after N uses, not before>

## Architecture

- **State:** Provider + ChangeNotifier
- **Database:** SQLite via sqflite, local only
- **Payments:** RevenueCat — entitlement \`${APP_NAME}_pro\`, products \`monthly\` + \`lifetime\`
  ⚠️ purchase_service.dart pattern: confirm it against a WORKING purchase flow
  before trusting it — see BUILD_RUNBOOK.md §3e-3f for the known gotchas.
- **Analytics:** Firebase Analytics — track only what you'll actually look at
- **Crashes:** Firebase Crashlytics

## Paywall logic

Free tier:  <what's free, forever>
Pro tier:   <what's gated>
Pricing:    Monthly \$X.XX, Lifetime \$Y.YY via RevenueCat
Entitlement check: RevenueCat CustomerInfo on app start, cache in SharedPreferences

## Things to never add without being asked

- User accounts or authentication
- Cloud sync beyond optional backup
- Any feature that requires a network call on the core hot path
- Ads (unless conversion data says otherwise post-launch)

## Before ending any session

1. \`flutter analyze\` — fix all warnings, zero-warning bar
2. \`flutter run\` — confirm the core flow still works
3. Update this file if architecture decisions changed
EOF

echo ""
echo "✅ Scaffolding complete."
echo ""
echo "Automated (proven, safe to trust as-is):"
echo "  • android/app/proguard-rules.pro"
echo "  • android/key.properties.example"
echo "  • scripts/make_screenshots.py"
echo "  • CLAUDE.md skeleton"
echo "  • .gitignore entries for key.properties and *.jks"
echo ""
echo "⚠️  Manual — NOT automated, and deliberately so:"
echo ""
echo "  1. pubspec.yaml dependencies — copy from BUILD_RUNBOOK.md §1 by hand."
echo "     (Not scripted: naive sed edits to a freshly-generated YAML file are"
echo "     fragile and this is a 2-minute copy-paste anyway.)"
echo ""
echo "  2. android/app/build.gradle.kts signingConfigs block — add by hand from"
echo "     BUILD_RUNBOOK.md §4. (Not scripted: this file is Flutter/Gradle-"
echo "     version-sensitive; a blind patch risks the exact silent syntax"
echo "     breakage that happened building AideProof.)"
echo ""
echo "  3. Firebase: flutterfire configure"
echo "  4. RevenueCat: project/app/entitlement/products/offering — BUILD_RUNBOOK.md §3a-3d"
echo "  5. Release keystore generation — BUILD_RUNBOOK.md §4"
echo "  6. Play Console app + store listing — BUILD_RUNBOOK.md §7"
echo ""
echo "  7. purchase_service.dart — intentionally NOT templated."
echo "     The RevenueCat purchase pattern hasn't been confirmed against a real"
echo "     completed transaction yet on AideProof. Once one succeeds, copy that"
echo "     working file into this script's heredoc and every future app inherits"
echo "     a pattern that's actually been proven, not just theorized."
