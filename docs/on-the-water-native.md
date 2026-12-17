# On the water on iPhone

The TheRise scheme builds and embeds the RiseOnWater WidgetKit extension.
The iPhone target enables Live Activities in its Info.plist. The minimum
deployment target is iOS 17. See [Apple Watch](watch-app.md) for the
companion that can log catches while disconnected.

## Session lifecycle

Trip → On the water starts a session. The page sends `start` and changed
`update` messages to the weak `riseLiveActivity` handler. These include
the water ID and name, prime-window state, ISO start and end instants,
closure label, flow and temperature text with provenance, next fly and
today's fish count. Exit sends `end`. Browsers have no handler and
continue to show the in-app session.

The iPhone compiles RiseLiveActivityController.swift. It serializes updates
and ends, checks authorization before requesting an activity and clears any
orphaned activity when a new web session loads. The phone and widget both
compile RiseOnWaterAttributes.swift. All display data goes through ActivityKit.
The widget requires no shared file storage, server, push token or App Group.

RiseOnWaterLiveActivity.swift draws the banner, Lock Screen and Dynamic
Island. Countdown text uses system timers. The next prime-window boundary
is the stale date. If the app is suspended through the start, the widget
prints the end time until the next update. Closed or snowed-in waters show
a closure label. Readings and catch totals reflect the last submitted state.

## Verification

Build the TheRise scheme, then pass the .app path to
`python3 scripts/test-native-launch.py --app-bundle`. The browser tests
exercise the session messages. Before release, check a signed device with
Live Activities enabled and disabled. Start a session, lock the phone,
check the countdown, log and undo a catch, cycle the fly, test a closed
water, exit, and reopen immediately. Check that a single card tracks the
active session and disappears on exit. Verify the compact and expanded
Dynamic Island on supported hardware.
