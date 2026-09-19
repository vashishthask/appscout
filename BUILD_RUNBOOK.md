# Flutter App Build Runbook
*Extracted from shipping AideProof (formerly CareLog). Written to be reused for the next app in the appscout pipeline. Lives in `app-agent`, alongside the validation framework, because it's infrastructure for every app — not specific to this one.*

Recommended home: `~/code/ai/app-agent/BUILD_RUNBOOK.md`, committed and pushed.

---

## 0. What this is for

Every step in here was worked out the hard way, once, during the AideProof build. The goal is that the next app takes ~1.5 hours of setup instead of ~10. Where something is app-specific (package name, product IDs), it's marked `<PLACEHOLDER>` — swap it in.

---

## 0. One-time account & console setup (do this once, before your first app)

Everything from Section 1 onward assumes you already have a Play Console developer account, a Google Cloud project, and a RevenueCat account. These four things are set up once and then reused for every future app — they were the real source of confusion during the AideProof build, mostly because "Google Cloud project," "Firebase project," and "Play Console app" all sound like separate things but overlap in a specific way.

### 0a. D-U-N-S number

Needed to register a Google Play Console **Organization** account, and separately for Apple Developer Program enrollment.

- Applying directly through the India D&B portal can take up to 30 business days
- **Faster route:** go to Apple's developer enrollment page (developer.apple.com/enroll) and select "Organization." Apple triggers a D&B lookup/issuance as part of that flow, often resolving in a few business days — and the resulting D-U-N-S number is valid and reusable for Google Play Console's organization verification too, even if you don't complete Apple enrollment at the same time
- The number doesn't expire and covers every future app under the same company — obtain it once

### 0b. Google Play Console developer account

- One-time $25 registration fee
- **Organization** account type (vs Individual) if operating under a company/LLP — requires the D-U-N-S number from 0a, and verification can take a few business days after submitting company details
- Individual accounts skip the D-U-N-S requirement but tie the account to a personal identity rather than the business — fine for a first solo app, worth switching to Organization before it matters for credibility/ownership reasons
- Once verified, this one account covers unlimited future apps — nothing here repeats per-app

### 0c. Understanding "the same project" across three consoles

This caused real delay during the AideProof RevenueCat/Play Console service-account linking (Section 3d): a Firebase project *is* a Google Cloud project, just viewed through a different UI. When `flutterfire configure` creates a Firebase project, it's simultaneously visible and manageable in console.cloud.google.com under the same project name/ID.

This matters concretely: the service account, the enabled APIs (Google Play Android Developer API, Cloud Pub/Sub API), and the IAM role grants must all live in the **same** Cloud project that Firebase is already using for that app. It's easy to create a service account under a different or newly-created project by accident and then spend time wondering why nothing links up. **Before creating anything in Cloud Console, check the project-selector dropdown at the top and confirm it matches your Firebase project's name.**

### 0d. RevenueCat account

- Free signup at app.revenuecat.com, no paperwork or approval step
- One RevenueCat account can hold multiple **Projects**, and each Project can hold multiple **Apps** (e.g. the Android and iOS builds of the same product) — so this account is reused across your entire future app portfolio; each new app idea just gets a new Project inside it
- Pricing (verified, not assumed): **free up to $2,500/month in gross tracked revenue**, then 1% of gross tracked revenue above that — gross meaning before Apple/Google's own 15–30% cut, so the effective rate is closer to ~1.3–1.4% of what actually lands in your account. No fee at all below the $2,500/month threshold, and no card required to start.

### 0e. Apple Developer Program — deferred, but ready when needed

- $99/year, requires the same D-U-N-S number from 0a — no need to re-obtain it
- Not yet enrolled for AideProof (deliberate Android-first decision based on real US OS market-share data, not assumption) — but nothing blocks enrolling later; the D-U-N-S is already valid and sitting ready

---

## 1. Project scaffolding

```bash
flutter create --org <your_reverse_domain> <app_name>
cd <app_name>
```

**Standard dependency set** (add to `pubspec.yaml` under `dependencies`, adjust versions with `flutter pub outdated`):

```yaml
dependencies:
  flutter:
    sdk: flutter
  sqflite: ^2.3.3+1
  path: ^1.9.0
  provider: ^6.1.2
  intl: ^0.20.3
  purchases_flutter: ^10.10.1
  firebase_core: ^4.14.0
  firebase_analytics: ^12.5.0
  firebase_crashlytics: ^5.3.0
  shared_preferences: ^2.3.2
  cupertino_icons: ^1.0.8
  google_sign_in: ^6.2.2
  googleapis: ^13.2.0
  uuid: ^4.5.1
  share_plus: ^10.1.4
  http: ^1.2.0

dev_dependencies:
  flutter_launcher_icons: ^0.13.1
```

```bash
flutter pub get
```

**Known dependency gotcha:** `vibration` (if used for haptics) requires `compileSdk` 36 in `android/app/build.gradle.kts`, or the AAR metadata check fails against SDK 34.

---

## 2. Firebase setup

```bash
firebase login
flutterfire configure
```

This generates `firebase_options.dart` and `android/app/google-services.json`. Wire into `main.dart`:

```dart
void main() async {
  WidgetsFlutterBinding.ensureInitialized();
  await Firebase.initializeApp(options: DefaultFirebaseOptions.currentPlatform);

  FlutterError.onError = (errorDetails) {
    FirebaseCrashlytics.instance.recordFlutterFatalError(errorDetails);
  };
  PlatformDispatcher.instance.onError = (error, stack) {
    FirebaseCrashlytics.instance.recordError(error, stack, fatal: true);
    return true;
  };
  // ... rest of app init
}
```

Firebase stays on the free Spark plan as long as you only use **Crashlytics** and **Analytics** — no Firestore, no Cloud Functions, no Storage. Confirm this before adding any Firebase feature.

---

## 3. RevenueCat setup — do this BEFORE writing purchase code

This is the part that cost the most debugging time on AideProof. Do every sub-step, in order, don't skip the service account linking even if you think you'll test later.

### 3a. Dashboard setup
1. app.revenuecat.com → create project → **+ Add app** → Google Play → enter your package name
2. **Product catalog → Entitlements** → create one, e.g. `<app>_pro`
3. **Product catalog → Products** → under the section named after your real app (NOT "Test Store") → **+ New**
   - This is critical: RevenueCat has a fake "Test Store" section that products can silently end up in if you're not paying attention. Purchases against Test Store products will **never work on a real device** and will fail with a misleading "no products registered for your offerings" error. Always create products under your actual **`<AppName> (Play Store)`** section.
4. **Product catalog → Offerings** → create `default` → add both products as packages (`$rc_monthly`, `$rc_lifetime`, etc.)

### 3b. Play Console products (must match RevenueCat's product IDs exactly)

**Subscription** (Monetize → Products → Subscriptions → Create subscription):
- Product ID: e.g. `monthly` — **must match exactly** what you'll type in RevenueCat
- Add a base plan: Auto-renewing, billing period Monthly, 7-day grace period (default is fine)
- Set price via the **"Set prices"** button (top right) — do NOT hand-edit all ~190 country rows. Set one USD base price and let Google auto-convert, or restrict availability to specific countries first via "Edit availability and access" if you only want e.g. US + India for testing.
- **Activate** the subscription (it stays inert in Draft otherwise)

**One-time purchase** (Monetize → Products → In-app products → Create product):
- Product ID: e.g. `lifetime`
- Purchase type: **Buy** (this is the one-time, non-renewing type — subscriptions are always recurring even with a long base plan, don't try to model a "lifetime" purchase as a subscription)
- Set price the same way
- **Activate**

### 3c. Link the real Play Store product in RevenueCat

Go to RevenueCat → Products → under your real `<AppName> (Play Store)` section → **+ New** → try **Import Products** first (needs the service account link from §3d to work). If Import fails or returns nothing, fill in manually:
- Product type: Subscription or Non-consumable, matching what you created in Play Console
- Subscription/Product field: the exact Product ID from Play Console (e.g. `monthly`)
- Base plan ID: the exact base plan ID (e.g. `monthly-autorenew`)

### 3d. Service account link (RevenueCat ↔ Google Play) — the part that actually validates purchases

Without this, RevenueCat can create product *records* but can never actually validate a real transaction. Do this even if "Import Products" seems to work without it — it silently fails on the purchase-validation step later otherwise.

**In Google Cloud Console** (console.cloud.google.com, same project as your Firebase app):
1. IAM & Admin → Service Accounts → **+ Create Service Account**
   - Name: `revenuecat-play-integration` (or similar)
   - Skip role assignment at creation — grant from Play Console side instead
2. Click into the new service account → **Keys** tab → **Add Key → Create new key → JSON** → downloads a `.json` file
3. **APIs & Services → Library** → enable these two APIs for the project:
   - **Google Play Android Developer API**
   - **Cloud Pub/Sub API** *(needed even if you don't plan to use real-time webhooks yet — RevenueCat's credential validator checks for this permission regardless)*
4. **IAM & Admin → IAM** → find the service account → edit → **Add another role** → grant **Pub/Sub Editor** (or Admin)

**In Play Console:**
1. Go to account-level **Users and permissions** (not inside the app — at the org level)
2. The service account email (`...@<project>.iam.gserviceaccount.com`) may already auto-appear as a pending/active user once the Cloud project is linked. If not, **Invite new users** with that exact email.
3. Click **Manage** on that row → grant:
   - View app information (read-only)
   - View financial data
   - Manage orders and subscriptions
4. **Apply**

**Back in RevenueCat:**
1. App settings → **Service Account Credentials JSON** → upload the JSON key from step 2 above
2. Click **Check credentials** — it validates three things independently:
   - Can read the in-app product catalog
   - Can read the subscription catalog and base plans
   - Can validate actual subscription purchases (this one specifically needs the Pub/Sub role — don't skip §3d steps 3–4 or this stays red)
3. If it's still red after all of the above, wait 15–30 minutes. Google's permission propagation is not instant despite the UI showing changes as applied immediately.

### 3e. Wire the Dart code

```dart
// main.dart, after Firebase.initializeApp:
await Purchases.configure(
  PurchasesConfiguration('<your_revenuecat_public_sdk_key>'),
);
```

```dart
// purchase_service.dart pattern
class PurchaseService {
  static const _entitlement = '<app>_pro'; // must match RevenueCat entitlement identifier exactly

  static Future<bool> isPro() async {
    try {
      final info = await Purchases.getCustomerInfo();
      return info.entitlements.active.containsKey(_entitlement);
    } catch (_) {
      return false; // fall back to cached value if you want offline support
    }
  }

  static Future<bool> purchase(String productIdentifier) async {
    try {
      final offerings = await Purchases.getOfferings();
      final current = offerings.current;
      if (current == null) return false;
      final package = current.availablePackages.firstWhere(
        (p) => p.storeProduct.identifier == productIdentifier,
      );
      await Purchases.purchasePackage(package); // returns PurchaseResult in SDK v10+, not CustomerInfo directly
      final info = await Purchases.getCustomerInfo(); // re-fetch to check entitlement
      return info.entitlements.active.containsKey(_entitlement);
    } catch (e) {
      return false;
    }
  }
}
```

**Version-specific gotcha:** `purchases_flutter` v10 changed `purchasePackage` to return `PurchaseResult`, not `CustomerInfo` directly — re-fetch `getCustomerInfo()` after the purchase call rather than trying to read the entitlement off the purchase result.

### 3f. How to actually debug a silent/dead paywall button

If tapping a purchase button does nothing with no visible error:
1. Connect a **real device** via USB (Google Play Billing does not reliably work on emulators)
   ```bash
   flutter devices          # confirm the phone is listed
   flutter run              # watch terminal while tapping the button
   ```
2. If USB won't detect the device: check `adb devices` directly, re-check the "Allow USB debugging" popup wasn't missed, try a different cable (some are charge-only)
3. If USB genuinely won't cooperate, check **RevenueCat → Customers** dashboard — any purchase attempt that reached RevenueCat at all (success or failure) is logged there, no cable needed
4. The most common root cause, in order of likelihood: (a) product only exists under Test Store, not the real Play Store section (§3c), (b) service account link missing or incomplete (§3d), (c) product ID typo mismatch between Play Console / RevenueCat / Dart code, (d) products created but never Activated in Play Console

---

## 4. Release signing

```bash
keytool -genkey -v -keystore ~/<app>-release-key.jks \
  -keyalg RSA -keysize 2048 -validity 10000 -alias <app>
```

Save the keystore file **and** its passwords somewhere permanent and separate from each other (e.g. keystore in cloud backup, passwords in a password manager). Losing this keystore means you can never update the app again on Play Store — there is no recovery.

Get the SHA-1 (needed for Firebase / Google Sign-In):
```bash
keytool -list -v -keystore ~/<app>-release-key.jks -alias <app>
```

`android/key.properties` (add to `.gitignore` immediately, before committing anything):
```
storePassword=<password>
keyPassword=<password>
keyAlias=<app>
storeFile=/absolute/path/to/<app>-release-key.jks
```

`android/app/build.gradle.kts` (Kotlin DSL — note this differs from the older Groovy `build.gradle` syntax found in older tutorials):
```kotlin
import java.util.Properties
import java.io.FileInputStream

val keystoreProperties = Properties()
val keystorePropertiesFile = rootProject.file("key.properties")
if (keystorePropertiesFile.exists()) {
    keystoreProperties.load(FileInputStream(keystorePropertiesFile))
}

android {
    // ... existing namespace, compileSdk, defaultConfig ...

    signingConfigs {
        create("release") {
            keyAlias = keystoreProperties["keyAlias"] as String
            keyPassword = keystoreProperties["keyPassword"] as String
            storeFile = keystoreProperties["storeFile"]?.let { file(it) }
            storePassword = keystoreProperties["storePassword"] as String
        }
    }

    buildTypes {
        release {
            signingConfig = signingConfigs.getByName("release")
            isMinifyEnabled = true
            isShrinkResources = true
            proguardFiles(
                getDefaultProguardFile("proguard-android-optimize.txt"),
                "proguard-rules.pro"
            )
        }
    }
}
```

**Add both SHA-1s to Firebase** (Project Settings → Your apps → Add fingerprint) — the debug one AND this release one. Both are needed: debug for local `flutter run`, release for the production build and for Google Sign-In to work in a signed release APK.

---

## 5. ProGuard rules (`android/app/proguard-rules.pro`)

```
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
```

---

## 6. Build commands cheat sheet

```bash
# Debug run on connected device/emulator
flutter run

# Full clean rebuild (use when hot reload/restart won't pick up a real change)
flutter clean && flutter pub get && flutter run

# Production bundle for Play Console upload
flutter build appbundle --release

# Split APKs to see real per-device download size (AAB itself looks huge — this is normal, Play splits it)
flutter build apk --release --split-per-abi
ls -lh build/app/outputs/flutter-apk/

# List/launch emulators
flutter emulators
flutter emulators --launch <emulator_id>

# Confirm a connected real device
flutter devices
```

**Version bumping:** in `pubspec.yaml`, `version: 1.0.0+2` — the number after `+` is the build number and **must increase on every Play Console upload** or it's rejected as a duplicate. The part before `+` is the user-facing version name and can stay the same across small updates.

---

## 7. Google Play Console — app setup checklist

Roughly in the order Play Console's own dashboard presents them:

1. **Create app** — name, default language, Free (with in-app purchases), both declaration boxes checked
2. **Privacy policy** — must be a live URL before submission is possible. Simplest path: a static HTML page hosted anywhere, or a WordPress page. Must cover what data is collected (see §8 template) and, if any is collected, a data-deletion path.
3. **Data safety questionnaire** — for a Firebase Crashlytics + Analytics only app with no login: declare "Yes, collects data" → App info and performance (Crash logs, Diagnostics) + App activity (App interactions), both marked Required, both "not processed ephemerally," purpose = Analytics only, encrypted in transit = Yes, data deletion = Yes (point to the privacy policy URL, which should describe how — e.g. "uninstall the app" for a fully local-storage app)
4. **Content rating questionnaire** — answer honestly; a plain utility app with no UGC, violence, etc. lands at Everyone
5. **Target audience** — 18+ only if not designed for children; "does it appeal to children" = No
6. **Ads declaration** — No, if no ad SDK is integrated
7. **Financial features / Health apps declarations** — No unless the app is literally in those categories (a time-tracking app is not a "financial" or "health" app even if it touches wages or is used by healthcare workers)
8. **App category and contact details** — pick 3–5 relevant categories/tags; email + website for support contact
9. **Main store listing** — app name, short description (80 chars), full description, icon (512×512 PNG), feature graphic (1024×500), 2–8 phone screenshots (see §9 for a script that generates these)
10. **AI asset declaration** — if the icon or any graphic was AI-generated (Gemini, Midjourney, etc.), declare it — Play Store increasingly enforces this
11. **Internal testing track** — Testing → Internal testing → create a tester list (your own Gmail works), create a release, upload the AAB, publish. Copy the tester opt-in link and open it on the actual test device (not just add yourself as a "licence tester," which only lets you *install* unpublished apps — it does NOT make in-app purchases work; that requires the RevenueCat/service-account setup in §3).

**Common surprise:** if your app name collides with several existing apps of the same name (search Play Store first), add a distinguishing subtitle, e.g. `AppName: What It Actually Does` — cheap to fix before launch, expensive to fix after.

---

## 8. Privacy policy — minimal honest template

Adjust the specifics; keep the structure. Every claim in it should be checkable against what the app's code actually does — don't overclaim "we never collect X" if a dependency (e.g. Firebase Analytics) technically does.

```
1. What we store on-device (SQLite, no server) — user data never leaves the phone unless...
2. Optional cloud backup, if applicable — scope of Google Drive/other permission requested, exactly what's uploaded
3. Third-party services table — Firebase Crashlytics (crash logs), Firebase Analytics (usage stats),
   RevenueCat (purchase status), Google Play Billing (payment, handled entirely by Google)
4. What we never collect — be specific and accurate (name, location, contacts, payment card details, etc.)
5. Sharing feature, if any — confirm data goes device-to-recipient directly, not through your servers
6. User rights — how to delete data (usually: uninstall, or Settings → Clear App Data)
7. Children's privacy — state the intended audience is adults
8. Contact — a real, working email address
```

---

## 9. Store screenshot generation (no design tool needed)

Canva is slow for this and gets aspect ratios wrong by default. This Python/Pillow script produces Play-Store-ready 1080×1920 screenshots with a branded background and burned-in caption, from raw phone screenshots:

```python
from PIL import Image, ImageDraw, ImageFont

CANVAS_W, CANVAS_H = 1080, 1920
BRAND_COLOR = (47, 122, 110)   # swap per app
WHITE = (255, 255, 255)
FONT_PATH = "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"  # any bold TTF works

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

# Usage:
# make("raw_screenshot_1.png", "One tap in. One tap out.", "store_01.png")
```

Capture raw screenshots from a connected device or emulator with:
```bash
adb exec-out screencap -p > screenshot1.png
```

---

## 10. Debugging patterns worth remembering

- **A stuck SnackBar that won't auto-dismiss**, especially right after a state-mutating call like a delete: wrap the `showSnackBar` call in `Future.delayed(Duration.zero, () { if (context.mounted) { ... } })` and add `behavior: SnackBarBehavior.floating`. The mutation's `notifyListeners()` rebuilding the widget tree can interrupt the SnackBar's own animation ticker if it's called synchronously in the same frame.
- **R8/ProGuard "Missing class" errors mentioning `com.google.android.play.core.*`** on first enabling `isMinifyEnabled` — this is Flutter's deferred-components code referencing Play Core classes that most apps don't actually use. Fix is the `-dontwarn` + `-keep` block in §5, not adding the Play Core library as a real dependency.
- **Groq model deprecation**: model names change without much notice. If a previously-working Groq model call suddenly 404s or 400s, run:
  ```python
  from groq import Groq
  for m in Groq(api_key=...).models.list().data: print(m.id)
  ```
  and pick a live one from the list rather than guessing a new name.
  As of this build, `groq/compound-mini` was confirmed working when `llama3-8b-8192` and `llama-3.1-8b-instant` were not available on this account.
- **pytrends (Google Trends API wrapper) returning 400 on every request**: this is Google blocking the library at the network level, not a code bug — retries, headers, and urllib3 version changes don't fix it. If you need "what's trending" signal, scrape Play Store search results directly instead (ranked incumbents + install counts are a fine proxy and don't get blocked).
