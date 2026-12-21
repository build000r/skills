# iOS Lock Screen Surface Decision Matrix & Platform Constraints

Reference guide for `ios-lockscreen-surface-design`. Consult this when auditing an app's notification topology or mapping domain events to iOS system surfaces.

## 1. Surface Capabilities & Constraints

| Surface | Max Visual Budget | Direct Tap (No Long-Press) | Works App Closed | Apple Constraint / Gotcha |
|---|---|---|---|---|
| **Live Activity (Lock Screen)** | **160pt hard height cap** (truncated above 160pt) | Yes (`Button(intent: LiveActivityIntent)`, `Link`) | Updates via APNs `liveactivity` push; iOS 17.2+ supports push-to-start | Max ~8h active + 4h ended on Lock Screen; no ads/promotions ([Apple HIG: Live Activities](https://developer.apple.com/design/human-interface-guidelines/live-activities)) |
| **Dynamic Island** | Compact pill + expanded sheet | Yes (`Button(intent:)`, `Link` in expanded view) | Same as Live Activity | Only visible on Dynamic Island devices; keep compact leading/trailing ultra-terse |
| **Standard `UNNotification` Banner** | ~3 lines + small thumbnail (`UNNotificationAttachment`) | Tap opens app; swipe/long-press for actions | Yes (APNs alert push) | Governed by [`UNNotificationInterruptionLevel`](https://developer.apple.com/documentation/usernotifications/unnotificationinterruptionlevel) (`.passive`, `.active`, `.timeSensitive`, `.critical`) |
| **`UNNotificationContentExtension`** | Custom expanded height (`UNNotificationExtensionInitialContentSizeRatio`) | Interactive **only after** long-press / pull-down | Yes (triggered by matching `categoryIdentifier`) | `@objc(Name)` strips module prefix — `NSExtensionPrincipalClass` must match exact ObjC symbol ([UNNotificationContentExtension](https://developer.apple.com/documentation/usernotificationsui/unnotificationcontentextension)) |
| **Interactive Widget (Home/Lock/StandBy)** | Fixed widget families | Yes (`Button(intent: AppIntent)`) | Timeline + WidgetCenter reloads | User must manually place widget; cannot self-summon on demand |

## 2. Timing & Interruption Rules

1. **Seed silently on cold launch:** Never fire notifications for states already present on the first snapshot after app launch.
2. **Debounce & coalesce by entity:** Key every Live Activity and fallback notification by stable entity ID (e.g. pane ID, timer ID, order ID) so updates replace in place instead of stacking.
3. **Single-Surface Arbitration:**
   - Live Activity active → update Live Activity (with [`AlertConfiguration`](https://developer.apple.com/documentation/activitykit/alertconfiguration) if audio/haptic wake is warranted) and remove any matching standard banners.
   - Live Activity disabled/unavailable → schedule fallback `UNNotification` banner with `threadIdentifier` grouping.
4. **Confirm-and-Auto-Sweep:** After a `LiveActivityIntent` succeeds, update state with a brief confirmation (~0.9s), then call `activity.end(nil, dismissalPolicy: .immediate)` ([`ActivityUIDismissalPolicy`](https://developer.apple.com/documentation/activitykit/activityuidismissalpolicy)) and purge matching banners.
5. **Foreground quiet rule:** If the user is actively viewing the exact entity screen in-app, suppress external banners and clear any active Live Activity for that entity.

## 3. Worked App Archetype Examples

### A. Agent / DevOps Cockpit (e.g. remote terminal / agent fleet)
- **Working quietly** → Silent (Dark Cockpit). Never notify.
- **Structured choice (`2–3` options)** → Live Activity with 1-tap `LiveActivityIntent` pills; option #1 recommended full-width, #2/#3 side-by-side; confirm & auto-clear in `0.9s`.
- **Command approval** → Live Activity with 2-line monospace command + `Decline` / `Approve` (`LiveActivityIntent`) + `Terminal ↗` link.
- **Waiting on user (no preset options)** → Live Activity with `Re:` prompt + 2pt amber/coral rail + single-line `Reply in Terminal ↗` link (no fake options).
- **Turn completed (green checkmark)** → Live Activity showing original prompt + response summary + 1–2 quick follow-up chips + `Open` link.

### B. Cooking / Recipe Companion (e.g. hands-free cooking app)
- **Active step with countdown timer** → Live Activity with live `Text(timerInterval:countsDown: true)` (zero wakeups needed for ticking!), current step name, and 1-tap `Next Step` / `+1 min` `LiveActivityIntent` buttons.
- **Timer hit 0:00 (hands messy / phone locked)** → Update Live Activity with `AlertConfiguration(sound: .default)` (single surface, no duplicate banner!) + 1-tap `Done` (auto-clears!) / `+2 min` snooze button.
- **Waiting on manual step (no timer, e.g. "Let dough rise until doubled")** → Calm Live Activity showing current step + `Ready for Next Step` 1-tap button (no fake countdown).
- **Meal prep completed** → Confirm-and-auto-sweep after tapping `Finish`, or clear automatically when the user opens the recipe summary in-app.

## 4. Authoritative References

- [Apple HIG: Live Activities](https://developer.apple.com/design/human-interface-guidelines/live-activities)
- [Apple HIG: Notifications](https://developer.apple.com/design/human-interface-guidelines/notifications)
- [Apple HIG: Widgets](https://developer.apple.com/design/human-interface-guidelines/widgets)
- [Apple HIG: Playing Haptics](https://developer.apple.com/design/human-interface-guidelines/playing-haptics)
- [ActivityKit: Displaying live data with Live Activities](https://developer.apple.com/documentation/activitykit/displaying-live-data-with-live-activities)
- [ActivityKit: Starting and updating Live Activities with push notifications](https://developer.apple.com/documentation/activitykit/starting-and-updating-live-activities-with-activitykit-push-notifications)
- [ActivityKit: AlertConfiguration](https://developer.apple.com/documentation/activitykit/alertconfiguration)
- [ActivityKit: ActivityUIDismissalPolicy](https://developer.apple.com/documentation/activitykit/activityuidismissalpolicy)
- [AppIntents: LiveActivityIntent](https://developer.apple.com/documentation/appintents/liveactivityintent)
- [UserNotifications: UNNotificationInterruptionLevel](https://developer.apple.com/documentation/usernotifications/unnotificationinterruptionlevel)
- [UserNotificationsUI: UNNotificationContentExtension](https://developer.apple.com/documentation/usernotificationsui/unnotificationcontentextension)
- [SKYbrary: Dark Cockpit Philosophy](https://skybrary.aero/articles/dark-cockpit)
