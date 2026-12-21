---
name: ios-lockscreen-surface-design
description: Audit, architect, and visually verify iOS Lock Screen Live Activities, Dynamic Island, interactive notifications, and notification timing/surface topology. Use when designing or auditing Lock Screen cards, Live Activities (ActivityKit + WidgetKit + LiveActivityIntent), Dynamic Island, UNNotificationContentExtension, notification timing, double-notification bugs, auto-clear after tap, 160pt Lock Screen clipping, or planning which user-facing events belong on which iOS surface across any iOS app.
license: MIT
---

# iOS Lock Screen & Notification Surface Design

Design, audit, and ship iOS Lock Screen experiences (Live Activities, Dynamic Island, interactive notifications, and deep links) that stay glanceable, never clip, never double-notify, and clear cleanly after interaction.

## First Progress Marker (Required)

Start the first progress update with the exact prefix `Using ios-lockscreen-surface-design`.

Preferred format: `Using ios-lockscreen-surface-design to <goal>. First I will <next concrete step>.`

## Use This For

- Auditing an iOS app's state transitions, notification timing, and Lock Screen / Dynamic Island interaction points
- Choosing the right iOS surface (Live Activity vs. Notification Banner vs. Notification Content Extension vs. Widget vs. Silent In-App)
- Fixing double notifications, sticky post-tap Lock Screen cards, dead-end taps, or `> 160pt` Lock Screen clipping
- Building and visually proving `ActivityKit` + `LiveActivityIntent` + `UNNotification` flows before TestFlight upload

## Do Not Use This For

- App Store marketing copy, privacy questionnaires, or generic Xcode signing scripts unrelated to Lock Screen / notification surfaces
- Promotional or advertising Live Activities (explicitly prohibited by Apple Human Interface Guidelines)

## Workflow

### Step 1: Inventory Every State Transition (App Surface Audit)

Before writing UI or notification code, audit the app's real state machine and list every event that could ask for the user's attention while the phone is locked or in another app. For each event, record:

1. **Trigger & timing** (state `A -> B`, minimum dwell time, deduplication key, foreground suppression rule)
2. **Urgency tier** (`passive` / `active` / `timeSensitive` — never promote routine status to `timeSensitive`)
3. **Decision shape** (`0` actions glanceable, `1` primary CTA / deep link, `2–3` discrete quick picks, or freeform text input)
4. **Clearing condition** (exact event that extinguishes the card: user tap, state exits, user opens target screen in-app, or timeout)

Apply **Dark-Cockpit / Management-by-Exception**: normal in-flight progress stays silent or quietly updates an existing Live Activity; only real exceptions, decision gates, or meaningful completions interrupt the user.

### Step 2: Apply the Surface Topology & Single-Surface Rule

Assign **exactly one active surface** per entity/event using [references/surface-decision-matrix.md](references/surface-decision-matrix.md):

| Event Shape | Primary Surface | Fallback (when Live Activities off or app closed w/o push-to-start) | Never Do |
|---|---|---|---|
| Ongoing session with live progress, step timer, or active decision gate | **Live Activity** (Lock Screen + Dynamic Island) | Interactive `UNNotification` banner | Fire BOTH a Live Activity AND a banner for the same event |
| Structured 1-tap choice (`<= 3` options, e.g. approve/pick/next step) | **Live Activity** with `Button(intent: LiveActivityIntent)` | `UNNotificationCategory` actions + `UNNotificationContentExtension` | Require long-press when direct 1-tap Lock Screen action is appropriate |
| Waiting on user with **no preset options** (freeform reply, blocked state, error) | **Live Activity** with calm status + single `Link` CTA into exact in-app screen | `UNNotification` banner with `UNTextInputNotificationAction` | Invent fake/noisy buttons or fall back to an ugly stock alert |
| Completed milestone / timer done / response ready | **Live Activity** completion state (shows context + result + 1-tap follow-up or `Link`) | `UNNotification` banner with deep link to exact detail view | Leave stale completion cards pinned after user opens the screen |
| One-off stateless reminder with no live session | **Standard `UNNotification`** (`threadIdentifier` grouped) | — | Abuse a Live Activity as a billboard or static reminder |

**Single-Surface Rule (Mandatory):**
- When presenting or updating a Live Activity succeeds, **suppress** scheduling a duplicate `UNNotification` banner for that same entity/transition and remove any stale delivered banners for that entity (`removeDeliveredNotifications(withIdentifiers:)`).
- To chime or wake the Lock Screen on a Live Activity state change without creating a duplicate banner row, pass `AlertConfiguration(title:body:sound:)` on `activity.update(_:alertConfiguration:)`.

### Step 3: Enforce Interaction & Auto-Clear Lifecycle

Every Lock Screen interaction must follow a closed loop:

1. **Zero-Launch Micro-Interactions (`LiveActivityIntent`):** Use `Button(intent:)` for 1-tap actions that do not need a keyboard (pick option, approve/decline, mark step done, snooze timer). `LiveActivityIntent.perform()` runs in the app process in the background without foregrounding the app.
2. **Confirm-and-Auto-Sweep:** On a successful Lock Screen tap:
   - Immediately update the Live Activity to a brief confirmation state (e.g., checkmark + concise confirmation text, no duplicate checkmarks).
   - After a short confirmation dwell (~`0.8s–1.2s`), call `activity.end(nil, dismissalPolicy: .immediate)` and clear matching delivered `UNNotification` banners.
   - On failure, keep the Live Activity visible with a clear error message and deep link so the user can retry or open the app.
3. **In-App Extinction:** Opening the target screen inside the app immediately ends that entity's Live Activity and clears its delivered banners.
4. **Exact Deep-Link Target:** Every `Link` / `.widgetURL` and `UNUserNotificationCenterDelegate` tap must route to the *specific* entity screen (including cold launch buffering until state hydrates), never dumping the user on a generic home screen.

### Step 4: Enforce the 160pt Hard-Box Layout Contract & Visual Proof Gate

Apple hard-clips Lock Screen Live Activities taller than **160pt**. Never ship a Lock Screen card without measuring and visually inspecting it.

1. **Single-Card Composition:** The Lock Screen Live Activity container *is* the card — never nest a second padded card inside it. Match the host app's exact surface palette, hairline borders, typography scale, and accent rails.
2. **Exact Vertical Budget (`<= 156pt` target, `160pt` hard cap):**
   - Header bar: single compact line (`~20pt`) with entity pill, title, right-aligned status or primary `Link`, and quiet dismiss `✕`.
   - Content block: max 2 lines for prompt/summary; use a 2pt vertical accent rail instead of bulky icon boxes.
   - Action row: for `<= 2` choices, stack full-width rows; for `3` choices, put recommended choice #1 full-width and choices #2/#3 side-by-side; always set `.lineLimit(1).fixedSize(horizontal: true, vertical: false)` on capsule CTA pills so labels never wrap vertically inside a pill.
3. **Automated Height + Visual Snapshot Proof (Required before archive):**
   - Place the Lock Screen SwiftUI view in a shared package/module so both the Widget Extension and `XCTest` render the exact same view.
   - Write an `XCTest` that measures `UIHostingController.sizeThatFits` at both `345pt` (standard iPhone) and `362pt` (Pro Max) for every card state (choices, waiting-without-options, completion, error/confirmation) and **asserts `height <= 160pt`**.
   - Render `@3x` PNGs with `ImageRenderer` clipped inside a `24pt` rounded `width × 160pt` Lock Screen frame and visually inspect every PNG before uploading.
4. **Extension Packaging & Signing Checks:**
   - For `UNNotificationContentExtension`, verify `NSExtensionPrincipalClass` in the archived `.appex/Info.plist` matches the exact `_OBJC_CLASS_$_...` symbol in the compiled extension binary (`nm`).
   - Prefer a **Shared Keychain Access Group** (`$(AppIdentifierPrefix)<bundle>.shared` with `kSecAttrAccessibleAfterFirstUnlock`) over App Groups when sharing credentials or small routing payloads between app and extensions — it encrypts tokens and avoids App Group portal failures under headless App Store Connect API key signing.
   - Ensure `NSSupportsLiveActivities = true` (and `NSSupportsLiveActivitiesFrequentUpdates = true` for multi-step cascades) in the host `Info.plist`, and verify all embedded `.appex` targets share the host app's `MARKETING_VERSION` and `CURRENT_PROJECT_VERSION`.

## Soft Optimization Score

Evaluate every Lock Screen / notification surface design or audit against this loss model before shipping:

- **Objective:** Maximize Lock Screen clarity, speed-to-resolution, and aesthetic parity with the host app while minimizing attention waste and clipping defects.
- **Dimensions (0–1000 each):**
  1. **Surface discipline (`weight: 200`)** — `0`: double-notifies or uses Live Activities for static ads; `500`: mostly single-surface with occasional stale banners; `1000`: strict Single-Surface Rule, Dark-Cockpit filtering, zero duplicate alerts.
  2. **Fit & visual fidelity (`weight: 220`)** — `0`: clipped >160pt or off-brand chrome; `500`: fits 160pt but cramped/wrapped pills; `1000`: visually proven `<= 156pt` at 345pt & 362pt, matches in-app design system pixel-for-pixel.
  3. **Interaction closure (`weight: 200`)** — `0`: dead-end taps or sticky post-tap cards; `500`: actions work but require manual dismissal; `1000`: 1-tap `LiveActivityIntent` with confirm-and-auto-sweep + exact cold-launch deep linking.
  4. **Timing & interruption restraint (`weight: 160`)** — `0`: fires on cold start or spams in-flight progress; `500`: dedupes transitions but overuses `.timeSensitive`; `1000`: baseline-seeded transition engine, quiet progress, interruption levels matched to urgency.
  5. **State coverage (`weight: 120`)** — `0`: only happy path styled; `500`: structured choices styled but waiting/error/completion fall back to stock alerts; `1000`: choices, optionless waiting, completion, confirmation, and error all styled and snapshot-tested.
  6. **Packaging & degraded reliability (`weight: 100`)** — `0`: unverified extension symbol or broken fallback; `500`: builds locally but untested when Live Activities are disabled; `1000`: symbol-verified `.appex`, clean banner fallback when Live Activities are off, secret-safe credential sharing.
- **Weights:** sum = `1000` (`200 + 220 + 200 + 160 + 120 + 100`).
- **Formula:**
  `surface_score = (200*d1 + 220*d2 + 200*d3 + 160*d4 + 120*d5 + 100*d6) / 1000`
  `surface_loss = 1000 - surface_score`
- **Loss & decision effect:**
  - Any `height > 160pt` or double-notification bug is a hard stop (`fit` or `surface_discipline` capped at `<= 400`); fix and re-render before TestFlight upload.
  - If `surface_score < 850`, identify the top 1–2 weighted loss contributors and patch those specific defects before shipping.
- **Evidence calibration:** Anchor scores to actual `sizeThatFits` measurements, inspected `@3x` PNG snapshots, transition unit tests, and archived `.appex` symbol checks — never intuition.
- **Anti-gaming note:** Do not inflate `fit` by shrinking fonts below `10.5pt` or truncating essential meaning, and do not inflate `surface_discipline` by suppressing genuinely urgent user blocks.

## Degraded Mode & Recovery

- **Live Activities disabled on device:** Automatically fall back to interactive `UNNotification` banner + `UNNotificationContentExtension` without dropping the event; surface a non-blocking status hint in settings.
- **No APNs `.p8` auth key provisioned yet:** Local Live Activities, local fallback banners, and device token registration (`POST /v1/push-tokens`) still ship and verify end-to-end; explicitly flag remote closed-app push as the remaining external credential gate.
- **iOS Simulator unavailable:** Still run Swift package transition tests and compile checks, and report that `@3x` visual snapshot proof is pending until a simulator destination is available.

## Required Verification

Before closing or uploading to TestFlight, prove all applicable checks:

1. Transition engine unit tests pass (cold-start seed silence, dedupe, waiting/choice/ready transitions, stale removal).
2. Automated `<= 160pt` height assertions pass at `345pt` and `362pt` for every Lock Screen card variant.
3. Rendered `@3x` PNG snapshots are visually inspected (zero clipping, zero wrapped capsule pills, zero double icons).
4. If `UNNotificationContentExtension` is present, archived `Info.plist` `NSExtensionPrincipalClass` matches the binary's ObjC class symbol (`nm`).
5. Release build embeds all `.appex` targets cleanly with matching `MARKETING_VERSION` and `CURRENT_PROJECT_VERSION`.
