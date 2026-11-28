# The Rise

A fly-fishing companion app for Central Oregon waters. The app is a single HTML
file rendered in a `WKWebView`; the native shell handles RevenueCat, network
fetches, and durable storage for the catch journal.

## Run locally

Serve this folder and open `the-rise-app.html`.

```bash
python3 -m http.server 4877
```

Then visit:

```text
http://127.0.0.1:4877/the-rise-app.html
```

## App Store pages

The App Store Connect marketing and support pages live in `docs/`.

Recommended GitHub Pages settings:

- Source: `Deploy from a branch`
- Branch: `main`
- Folder: `/docs`

Expected URLs after GitHub Pages is enabled:

- Marketing URL: `https://mattbrown0406.github.io/TheRise/`
- Support URL: `https://mattbrown0406.github.io/TheRise/support.html`
- Privacy Policy URL: `https://mattbrown0406.github.io/TheRise/privacy.html`
- Terms of Use URL: `https://mattbrown0406.github.io/TheRise/terms.html`
- Apple Standard EULA URL: `https://www.apple.com/legal/internet-services/itunes/dev/stdeula/`

## Tests

No suite needs Xcode, a simulator, or a device. Run all three:

```bash
npm install   # once, for the browser driver the DOM suite uses
npm test
```

App behaviour, run against a stub DOM — scoring, seasonality, data provenance,
catch-log durability, escaping, report parsing:

```bash
node scripts/test-app-logic.mjs
```

Real DOM, run in real Chromium against the real file — event binding, catch-log
editing and deletion, injection, request volume, iPad layout, fresh install:

```bash
node scripts/test-app-dom.mjs
```

The stub DOM has no event dispatch, no bubbling and no HTML parser. A
duplicated-handler bug that deleted several catches per tap, and an unescaped
`innerHTML` bug that truncated fly names, both passed the stub suite and shipped.
Anything about listeners, clicks, parsed markup, computed styles or viewport size
belongs in the DOM suite.

Every page opens in its own browser context. All `file://` pages share one
storage origin, so tests used to inherit each other's journal and water cache —
which made a fresh-install test impossible to write, which is why the
fresh-install path was never tested and shipped inventing a fishing history.
Start a test that cares about first-run state with `openApp`, never with a
reused page.

Chrome or Chromium is found automatically; override with `RISE_CHROME`. Snap
Chromium is confined — it has a private `/tmp` and no access to dot-directories —
so the file under test is staged in a plain directory inside `$HOME`. Override
with `RISE_DOM_TEST_WORKDIR`.

Native storage, alert and Apple Watch decisions, compiled and run with any Swift
toolchain. `RiseStore`, `RiseAlerts` and `RiseWatchModels` import only Foundation
for exactly this reason; keep it that way. `RisePhotoSchemeHandler`,
`RiseNotifications` and `RiseWatchBridge` hold the WebKit, UserNotifications,
BackgroundTasks and WatchConnectivity halves:

```bash
scripts/test-rise-store.sh
```

## App Store release checks

Run the deterministic pre-build checks, including live legal-link validation:

```bash
python3 scripts/verify-release-readiness.py --online
```

The release checks run all three test suites. Without a Swift toolchain the
native storage tests cannot run; the release check then fails rather than
reporting them as passed. On Linux, accept that explicitly — the native suite is
then unverified and must be run on a Mac before submission:

```bash
python3 scripts/verify-release-readiness.py --skip-native
```

## App Store screenshots

Any change to `the-rise-app.html` invalidates the screenshots. Regenerate them:

```bash
node scripts/create-app-store-screenshots.mjs
```

The generator finds Chrome or Chromium and ImageMagick automatically on macOS and
Linux; override with `RISE_CHROME` and `RISE_MAGICK`. A sandboxed browser (snap
Chromium) has a private `/tmp` and no access to dot-directories, so point the
working directory at a plain directory inside `$HOME`. A working directory the
browser cannot read fails as `overflow=missing`: the harness never loads, so it
never reports its layout.

```bash
RISE_SCREENSHOT_WORKDIR="$HOME/rise-screenshots" node scripts/create-app-store-screenshots.mjs
```

A slow, snap-confined Chromium cold-starts on every capture because each one uses
its own user data directory. Override the per-launch budget with
`RISE_CHROME_TIMEOUT_MS` if a run times out.

Captures are deterministic: the harness pins the clock to a fixed June evening,
freezes animation, and stages the artwork beside the harness. Two runs produce
byte-identical PNGs, so a changed screenshot always means a changed app.

**The harness must never inject layout.** It used to paint an entire iPad layout
on at capture time that existed nowhere in the app, so the iPad screenshots
submitted to Apple showed a layout no device could render — and the bug the
screenshots were supposed to reveal was the one thing they were hiding. The
harness may pin the clock, freeze animation, set app state and seed storage. If a
capture looks wrong, fix the app. A release check fails on any
`html.screenshot-ipad` layout rule.

If you cannot run the generator, the freshness check can be skipped — but the
screenshots are then stale and must not be submitted:

```bash
python3 scripts/verify-release-readiness.py --skip-screenshots
```

## Event handling

Every handler is delegated once from the document by `bindDelegatedEvents()`, and
every action lives in the `clickActions` table. Do not call `addEventListener`
from a render path. Rendering replaces the markup of one screen at a time, so a
listener attached per render accumulates on the six screens that were not
replaced — that is how one Delete tap came to erase several catches. The release
checks fail if per-render binding returns.

## The page owns the whole window

The web view is pinned to the view controller's `view`, not to
`safeAreaLayoutGuide`, with `contentInsetAdjustmentBehavior = .never` and
`viewport-fit=cover` on the viewport. Every screen's top block and the tab bar
pad themselves with `env(safe-area-inset-*)`, and the scroller's bottom padding
grows with the home-indicator inset. Pinning the web view to the safe area
instead left a ~59pt band of the window's own background above a teal header on
every notched iPhone, and the launch screen is teal, so the app opened teal,
band, teal. The release checks fail if the constraints go back to the safe area.

Today and Waters are teal to the top edge and need light status-bar glyphs; the
other four screens are paper and need dark ones. `activateTab` tells the
container which, over the `riseChrome` bridge. Add a screen and give it a status
bar style there.

## Touch targets

Apple's minimum is 44x44pt and this app is used standing in a river with cold
wet hands. The shared minimum lives in one block at the end of the stylesheet:
each control's own rule still owns its colour, border and radius, and only the
tappable size is set there, with `min-height` and centring so a control that is
already big enough is untouched. The DOM suite measures every button, link,
select, input and summary on all six screens at 320, 390, 430 and 768pt, with
Pro on so the gated controls are measured too, and fails on anything under 44pt.
A control whose visual size must stay small extends its hit area with an
absolutely positioned `::after`, as `.toggle` and the water card's
**Use location** button do. The sweep seeds a journal first, with one Delete
armed: an empty Log screen has only example cards, which have no buttons, and
that is how a 49x31 Edit and a 64x31 Delete went unmeasured.

## Landing on what changed

The Today hero is taller than a phone screen, so switching to Today is not the
same as showing something appended to the body below it: the post-purchase
welcome panel sat 1,371px down an 844px screen and the buyer saw the screen they
were already looking at. Anything that has to be seen after an action calls
`scrollAppTo(selector)`, which measures the target against `<main>` — the
scroller — rather than reading `offsetTop`, because the screens and several of
their panels establish their own containing blocks. The DOM suite asserts on
viewport position, not on the element existing.

## The journal pages, it does not truncate

`LOG_PAGE_SIZE` cards are in the DOM at a time and **Show more** adds a page.
Nothing is ever dropped: the counts, the entry indices used by Edit and Delete,
and the CSV export all run over the whole journal — a card's index is still its
index in `getLogs()`, and it must stay that way or Delete removes a stranger.
Catch photos are read off the main thread in `RisePhotoSchemeHandler`, which
tracks its live tasks so a cancelled load is dropped instead of calling back
into a task WebKit has finished with.

An open new-entry form is kept through repaints so a draft, and its chosen
photo, survive them. **Log Catch** names a water, so it must not inherit a
form opened for another one (`retargetKeptLogForm`): an untouched kept form is
dropped and a fresh one is built for the requested water; a form with a draft
in it keeps everything the angler typed and moves to the requested water,
taking that water's default fly only if the fly field still held the old
default. The form's water decides the catch's `waterId` and its readings.

- **Delete takes two taps.** The first turns that card's button into "Tap
  again to delete"; a tap anywhere else, leaving the Log screen, or five
  seconds puts it back. The armed catch is held by identity
  (`logDeleteConfirm`), never by index, and arming or disarming patches the
  buttons already on screen (`syncLogDeleteButtons`) instead of repainting
  the list, so an open form keeps its draft and the keyboard.
- **Only the Save button saves.** Return in a single-line field of the catch
  form moves to the next field ("next" on the keyboard; "done" on Time puts
  the keyboard away). Count is saved as a whole number from 1 to 99 and length
  as 1 to 60 inches or blank (`normalizeCatchCount`, `normalizeCatchLength`);
  every total counts an older entry with an impossible count as one catch
  (`fishInEntry`). A catch with no time keeps none through an edit and prints
  its date alone.
- **Update lands on the catch.** After an edit the page holding that card
  stays rendered and the list scrolls to it (`scrollAppTo`).

## Snap a bug is photo-assisted, not photo recognition

Snap a bug (Bugs screen, Pro) takes a photo with `<input type="file"
capture="environment">`, but there is no image classifier, no labelled photo
set and no server, so the app never identifies a bug from a photo and must
never say it does. The photo is a reference: the angler taps the bug's body to
sample a colour, picks a size against actual-size silhouettes (about right on an
iPhone, approximate elsewhere), and answers wing-shape and tail questions. Only
those confirmed answers are scored.

- The photo goes through `readPhotoCanvas`, the same decode and 1600px bound
  as catch photos, and stays in memory. It is stored only if the angler taps
  **Attach photo to a catch**, and then by the normal `storePhoto` path when
  the catch is saved. Closing the form, or switching it to an edit, drops it.
- On screen the photo is one `blob:` URL, made when it loads and revoked on
  Clear or replace; the JPEG data URL is kept only for the attach path.
  Inlining the data URL in the workspace and every result card put megabytes
  of HTML into each repaint of a trait tap.
- A `blob:` URL that is made but does not *load* (unverified in WKWebView
  under `loadFileURL`) falls back to the data URL: one delegated `error`
  listener, on the capture phase because image errors do not bubble, swaps
  the snap photo images in place (`snapPhotoLoadFailed`) and the rest of the
  session uses data URLs. It is registered once in `bindDelegatedEvents`,
  never on the `<img>`.
- A tap is mapped to the photo by its fraction of the displayed image, so CSS
  scaling and `devicePixelRatio` both cancel out; a ~3pt patch is averaged.
- `classifyBugColour` is a short HSL rule list, documented where it is
  defined. The angler can overrule it.
- Every bug in `bugs` needs a row in `BUG_SNAP_TRAITS` (colours, shapes, tail
  counts; size comes from `bug.sizes`). The behaviour suite fails on a bug
  without one, and on a trait value no option can select.
- Season (`hatchSeasonFit`) and the selected water's `predictedHatches` only
  reorder bugs the traits already support, and each result says why. A result
  must match at least half the traits set; otherwise there is no result.

## Escaping

`esc()` escapes text between tags, `attr()` escapes a value inside a quoted
attribute, and `safeText()` sanitizes text arriving off the network where it
enters the app. Everything the user typed and everything a remote body sent goes
through one of them before it reaches `innerHTML`. The release checks name the
catch-log fields specifically.

## Local reports

Only the two public ODFW Central Zone pages are fetched and parsed. The fly
shops, the guide service and the conservation group in `referenceLinks` are
links for the angler; reselling their read inside a paid subscription is their
terms of service and Apple 5.2. Adding any of them back to `localIntelSources`
needs written permission from that business first, and the release checks fail
until then.

A source that could not be read contributes nothing and is named nowhere. There
is no fallback prose, and there must never be again: the app used to run keyword
extraction over its own placeholder text and credit the result to organizations
the device never contacted.

`passagesByWater` decides which text is about which water. A water named in a
paragraph owns the rest of that paragraph, up to the next water named in it. A
water named in a heading-like line - short, no full stop, no verb:
`<h3>Crooked River</h3>`, or a bold `CROOKED RIVER: redband trout` lead-in -
owns the blocks under it until a block names another water or the next
heading-like line starts something else. The waters of a list ("Lake Billy
Chinook, Haystack Reservoir, and Ochoco Reservoir are good options") share what
is said of the list. Being named is still not a report: a passage with no
fishing content yields nothing. `scripts/fixtures/odfw-central-zone-report-2026-11-28.html`
is a trimmed copy of the weekly page as ODFW served it that day - a short
bulleted summary, no per-water headings - and the behaviour suite parses it, so
a change to the parser is checked against the real page as well as against
invented markup. Refresh the fixture when the page's layout changes.

## Plan the week

The Today screen's **Plan the week** panel scores the next seven days for a
bounded set of waters — home, today's top pick, and saved waters, eight at most —
and marks each water's best day with a one-line reason ("Sat 8.4 - overcast, BWO
season, light wind").

- **What a day score is.** The water's baseline, what is in season that month
  (`seasonFitFor(water, month)`), and the NWS daytime forecast for that date:
  wind, cloud, thunder/snow/heavy rain, and freezing or very hot highs, on the
  same weights `fishScore` uses, clamped 1-10. Nobody forecasts flow or water
  temperature for these waters, so the planner does not either, and the panel
  says so. That is also why today's planner score is not today's live score.
- **Request volume.** The forecast is fetched when the angler taps *Plan the
  week*, never on a plain open; the DOM suite asserts that a launch makes no
  planner request. The daily forecast URL is the cached hourly grid URL minus
  `/hourly`, so no new `/points` lookup is needed for a water already synced,
  waters on one grid share one request, and a forecast is reused for six hours.
  The one automatic fetch is after the daily sync, and only for waters with a
  great-day alert turned on.
- **Typical closures.** `SEASONAL_ACCESS_CLOSURES` lists the Cascade Lakes
  Highway (OR-46) beyond Mt. Bachelor, roughly mid-November to late May; Paulina
  Lake Road (Forest Road 21) into the Newberry Caldera - East Lake, Paulina Lake
  and Paulina Creek - gated at the 10 Mile Sno-Park from about mid-November to
  Memorial Day weekend (Deschutes County Road Department's seasonal-closure
  notices); and the high Santiam Pass, Three Creek, Olallie and Willamette Pass
  hike-in lakes, roughly mid-November to late June. A day inside a window reads
  "Typically snowed in - check ODOT TripCheck / USFS", is never scored and is
  never the best day. These are typical dates, worded as typical; snow sets the
  real ones. A water with another way in is listed in `partialAccess` (Crane
  Prairie: OR-46 cuts only its north access): its days are scored and say
  "north access typically closed", and it is never called snowed in.
- **Snowed in today, everywhere.** `seasonalClosureFor` is not only the
  planner's. A water typically snowed in today ranks after every water that
  can be reached and before the closed-season ones, is never Today's top pick
  while anything else can be fished, and carries "Typically snowed in" on its
  rank card, saved and recent chips, why-card, Trip hero and Today hero the way
  a closed season carries "Closed season (ODFW)" (`waterClosedLabel`). Neither
  shows a prime window or countdown - on the cards, in the why-card's first
  line, in Fish This Plan, or on On the water (`onWaterWindow`).
- **Best day.** Today stops being offered as the best day once the Pacific
  hour is past the water's prime window, or 5 PM when it has none. A water
  with no best day says why: "Closed season (ODFW) all week", "Typically
  snowed in all week", "Closed or snowed in all week" - or, when today is
  open and scored but its window is over and nothing after it is open,
  "Today's window has passed - closed season (ODFW) the rest of the week"
  ("typically snowed in", or "closed or snowed in", by what closes the rest).
- **Offline or no forecast** says so and shows no day. Nothing is invented.

## Fishing regulations

Every water's Regulations block (the expanded Waters card, Trip, and a short
version on On the water - status, gear, the summary note and the ODFW links,
placed under the controls so it never pushes **Fish on!** down) is a summary of ODFW's published rules for that water,
not the law, and says so: "Summary only. Regulations change and in-season rules
apply - check ODFW before you fish."

- **Provenance.** `ODFW_REGULATIONS` in the app holds, per water id, the
  booklet year, the date checked, zone, season, summary bullets, gear,
  harvest, notes, a source link and `confidence`. It was read water by water
  from the 2026 Oregon Sport Fishing Regulations on eRegulations (ODFW's
  booklet) on 2026-11-18. The audit trail, water -> facts -> source line, is
  [`docs/odfw-regulations-2026.md`](docs/odfw-regulations-2026.md). Nothing
  is filled in from memory: a water the source does not settle is `verify`,
  with `uncertain` saying what is unconfirmed, and the block tells the angler
  to verify with ODFW. Sources must be on `myodfw.com` or `eregulations.com`.
  Temporary in-season changes are never encoded; the block links to ODFW's
  regulation-updates page.
- **Season gating.** `regulationSeasonStatus(water, date)` is open, closed,
  partial (some sections open) or unknown, on Oregon's calendar. A `verify`
  entry is always unknown - not closed, but labelled "Season not confirmed".
  A closed water ranks after every other water, is never Today's top pick,
  reads "Closed season (ODFW)", gets an "ODFW season" row in the rating
  breakdown, and a closed day in the week planner is not scored.
- **The March 1 check.** The app cannot update the rules itself, and must
  not. On the first open on or after March 1 (Pacific) each year,
  `runRegulationsAnnualCheck` fetches ODFW's regulation-updates page on
  myodfw.com - one request, a host the container already allows - and stores
  the newest "20XX Oregon Sport Fishing Regulations" it names in
  `riseRegsCheck.v1`. It is marked done only when it read a year; a failed or
  offline attempt retries on a later open, at most once a day. If ODFW names a
  newer booklet, every Regulations block says the summary may be out of date -
  from Jan 1 (Pacific) of that booklet's year. ODFW publishes next year's
  booklet before the year starts, and until it does the bundled rules are the
  ones in force: the block then only adds "ODFW's 2027 regulations take
  effect Jan 1. Until then the 2026 rules summarized here apply."
  (`regulationsUpcomingNotice`), and no entry or label is downgraded.
  A new booklet takes effect Jan 1, so from Jan 1 of any later Pacific year the
  calendar alone says so ("ODFW's 2027 regulations took effect Jan 1. This
  summary is from 2026 - check ODFW before you fish.") whether or not a check
  got through; the network check itself still waits for March 1. Either way the
  block treats the water as one to verify and the season labels read "(2026
  rules)". The gate keeps running on the bundled rules.
- **Annual re-verification.** When ODFW publishes a new booklet (usually
  before the new year), re-read every water against it, update
  `ODFW_REGULATIONS`, its `year` and `checked`, and write a new
  `docs/odfw-regulations-<year>.md`, then ship an app update. That is the only
  way the rules change.
- **Release check.** `verify-release-readiness.py` fails if any water lacks an
  entry, if a source is not on ODFW's or eRegulations' site, if the March 1
  check or its storage key is missing, or if the oldest `checked` date is more
  than 13 months old: stale regulations block a release until re-verified.

## Alerts for saved waters

Free, opt-in, local notifications; there is no server. Each saved water has an
**Alerts** editor in its expanded card on Waters, and the planner lists every
saved water's alerts with a *Set alerts* button.

- **Flow in my range** — gauged waters only (`hasGauge`). The starting range is
  the band the score treats as near reference; the angler edits min and max.
- **Great day ahead** — when a planner day scores at or above a threshold
  (default 8), a notification arrives about 6 PM Pacific the evening before.

Rules are kept in localStorage (`riseAlertRules.v1`) and sent to the container
over the `riseAlerts` handler: `setRules` (site id, water name, min/max,
threshold; `requestPermission` only when an alert was just turned on),
`scheduleGreatDays` (each alert water's qualifying days from the planner), and
`status`. The container answers with `window.riseAlertsResult` and, if WebKit
evicted the page's storage, hands its copy back with `window.riseAlertsRestore`.
Unsaving a water removes its alert.

- **Permission.** An angler's edit asks for permission (`requestPermission`)
  whenever it leaves a rule the container can act on and iOS has not answered
  yet, so a toggle turned on over an invalid range still asks once the range
  is fixed. The page asks for `status` again whenever it becomes visible, and
  a reply that turns permission on - at the prompt or later in iOS Settings -
  re-sends the great-day schedule. A reply that changes nothing repaints
  nothing; one that does, while an alert field has focus, patches the status
  line in place so the keyboard stays up.
- **Editing a range repaints nothing either**, so `setAlertField` patches the
  line under the range in place (`alertFlowNote`): a minimum at or above the
  maximum sends the container no flow rule, and the editor says "Set a
  minimum below the maximum, or this alert stays off." at once, and stops
  saying it when the range is fixed.
- **Order.** The container runs alert messages one after another on one
  chained task, so a schedule never reads rules that `setRules` has not
  written yet. Great-day notifications fire on a time interval to the 6 PM
  Pacific instant, so a phone that changes time zone still fires at that
  instant, and a new plan withdraws only the days it no longer holds.
- **Hidden waters.** Hiding a saved water pauses its alerts: its rules are
  kept, but it is not sent to the container (which withdraws what it held),
  not scheduled and not fetched for - including when an alert is turned on
  while it is hidden. The planner lists it as "(hidden - alerts paused)", and
  showing it again resumes them: the rules are sent, its forecast is loaded,
  and iOS is asked for permission if it has not answered yet (an alert turned
  on while hidden sent no rule, so that is the first chance to ask).
  *Set alerts* on a hidden water draws that one card on Waters
  (`revealHiddenWaterId`) without un-hiding anything: it is rendered outside
  the ranking, never a top pick, and goes away when the card is collapsed,
  the water is shown, or the angler leaves Waters.

Natively, `RiseAlerts.swift` (Foundation-only, tested by
`scripts/test-rise-store.sh`) validates the rules, stores them as JSON in
Application Support (not UserDefaults, so no required-reason API), parses the
USGS response, and makes every decision: a flow alert fires when the flow moves
into the range, at most once per water per Pacific day; great-day notifications
are named `greatday.<water>.<date>` so a newer plan replaces an older one.
`RiseNotifications.swift` carries them out with UNUserNotificationCenter and a
`BGAppRefreshTask` (`com.mattbrown.therise.flowcheck`, registered in
`AppDelegate` before launch finishes). A check reads every alert gauge in one
USGS request (`sites=a,b,c`, 10-second timeout), so a slow first gauge cannot
use up the background budget before the later waters are read. iOS decides
when a background refresh runs, and does not run it at all with Background App
Refresh off, so flow alerts are best-effort and the editor says so.

## Data honesty

Only 14 waters have a live feed and only 6 have a USGS gauge. Every reading is
labelled `measured` or `reference` in the UI, and waters with no feed carry an
explicit notice. Do not add a water to `waterSeed` and present its numbers as
current unless it also has an entry in `liveSources`.

Coordinates live in `waterCoordinates` only. `liveSources` must never hold a
second copy; the release checks fail if it does.

## Your water

The "Your <water>" card (Trip, the expanded Waters card, Today's top pick) is
a profile built from the angler's own journal entries on that water:
catches, the flow and water-temperature band they caught fish in, the best 2-3
hour band of the day on Oregon's clock, top flies by fish, and best months. It
replaced the old "Your local memory" card; the worked/ignored and last-catch
lines live on at its foot. It is free and is not in `PRO_FEATURES`.

A save, edit or delete on the Log screen marks every screen the journal feeds
stale (`renderScreens`), so the card, the bonus and the proven-fly order never
lag the journal.

Nothing is stated below its sample. Under 3 catches the card says how many
more it needs. A flow or temperature band counts only entries whose
`flowSource`/`tempSource` is `measured` or `stale`: a reference value is the
app's own seed number, and averaging it would describe the seed data back to
the angler as their history.

The score bonus (`personalScoreBonus`) is +0.2 when today's flow is a current
`measured` reading inside the band, +0.1 inside the best time band, never more
than +0.3 and never negative. The "Your history" row of the rating breakdown
says exactly what it added and why, including "adds nothing". Flies with two or
more fish on a water rise in that water's picks through `applyFlyFeedback` -
the same ordering the Worked/Ignore buttons drive - and an explicit Ignore still
wins. A typed fly name is only offered as a pick if it has no markup
characters, and every fly view escapes it.

## On the water

Trip > **On the water** is the field view: 64pt-plus targets, black on white
for sun, a live prime-window countdown (its start and end are built from
Oregon's wall clock by `pacificInstant`, so it is right on the two days a year
the clocks change), one-tap **Fish on!** with Undo and Add
details directly under it, "Next fly to try" with **Not working - next fly**,
readings with provenance, **Which water am I on?**, and a short Regulations
block last. The DOM suite holds **Fish on!** wholly above the tab bar at
390x844 with the notch and home-indicator insets.

- **Next fly.** The fly list is frozen when the view opens (per water, for
  the session), so "N of M" counts up and no fly slides in mid-walk.
  **Not working** marks the fly ignored in the existing fly feedback, except a
  fly marked Worked or proven on that water in the journal: that one is only
  skipped for the session, never overwritten.
- **Which water am I on?** asks for a fresh fix (`maximumAge` 0), takes the
  nearest mapped water within 2 miles, and says it could not tell when there
  is none or the fix is rougher than about a mile (`coords.accuracy` over
  1600 m). An answer that arrives after Exit, or after a newer request, is
  dropped.
- **Undo** keeps its cell, disabled, when it expires after 8 seconds, so Add
  details never moves under a thumb aimed at Undo.
- **A closed or snowed-in water has no countdown.** `onWaterWindow` wraps
  `primeWindowCountdown`: when `waterClosedLabel` is set for today the top
  card carries that label ("Closed season (ODFW)", "Typically snowed in")
  with state `closed`, and the Live Activity is sent
  `primeWindowState: "closed"` and the label in `closedLabel`. Fish on! stays:
  the app does not know the gate is shut, only that it typically is.
- **A quick log for another water ends the session** rather than moving it:
  the view, its timer and the Live Activity must never disagree about which
  water the next Fish on! lands on. Picking the water from All Waters, or
  Which water am I on?, does move it.

- **Fish on!** stamps exactly what `writeLogEntry` stamps, prepends through
  `setLogs` (fails closed, error on screen), ignores a second tap inside two
  seconds, and shifts an open edit form's index with the insert. Undo and Add
  details find the entry by identity, never by position; an Update from Add
  details re-points the Logged card at the edited catch. Species is left blank
  rather than guessed, and editing a catch with no species or fly keeps them
  blank ("Species not set") until the angler picks one.
- **One timer, owned in one place.** `syncOnWaterLifecycle()` is the only code
  that starts or stops the countdown interval and the screen wake lock. It is
  idempotent and runs on render, on `activateTab` and on `visibilitychange`
  (registered once at startup), so the timer runs only while the view is on
  screen and visible. The DOM suite counts live intervals to hold it to that.
- **Live Activity, web half only.** The page posts to
  `window.webkit.messageHandlers.riseLiveActivity` only if that handler
  exists, which it will not until the widget extension is added in Xcode. The
  plan, message contract and uncompiled Swift sources are in
  [`docs/on-the-water-native.md`](docs/on-the-water-native.md) and
  `ios/pending/LiveActivity/`. Nothing there is in `project.pbxproj`.

## Apple Watch

For anglers who leave the phone in the truck. The page builds a **trip pack**
(home, saved and top-pick waters: score and its source label, prime-window
hours, flow and temperature with provenance and age, flies, hatches, planner
days) and posts it over the `riseWatch` handler only when it changed;
`RiseWatchBridge.swift` sends it with `updateApplicationContext` and the Watch
keeps it on disk, so it works with no phone and no signal. **Fish on!** on the
Watch writes the catch to a queue file there and sends it with
`transferUserInfo`; the iPhone writes it to Application Support before handing
it to `window.riseWatchCatches`, and deletes it only when the page answers
`catchesSaved` - which it does only after `setLogs` returned true. The merge is
idempotent on `watchId`, keeps the journal's index semantics, and re-dates each
catch with the journal's own Pacific formatters. Both the iPhone
(`watch-acked-ids.json`) and the page (`riseWatchAcked.v1`) remember which ids
were acknowledged, so a catch the angler deleted on the phone is acknowledged
again, never re-inserted, when the Watch resends it. The page's ack list holds
500 ids, so deleting a Watch catch in the journal also records a tombstone
(`riseWatchDeleted.v1`, the newest 2,000): the catch stays deleted after its
acknowledgement has rolled out of that list. An acknowledgement the
iPhone could not send yet is kept and sent at the next activation; the Watch
resends a catch the iPhone has not confirmed for a day. A file that only failed
to *read* is never set aside or overwritten.

The pack carries each water's ODFW season (`regulation`: status and label for
the pack's date plus the season windows from `ODFW_REGULATIONS`) and typical
snow closure (`access`). The Watch decides both again on the day, on Oregon's
calendar, so a pack built Oct 30 does not read fishable on Nov 2: a closed
water shows "Closed season (ODFW)" in place of its score and no countdown
(Fish on! stays, with the label beside it). No pack is posted mid-sync.

The Watch re-applies the provenance rules at catch time (`measured` becomes
`stale` past 12 hours; nothing is ever upgraded). Those rules, Oregon's clock,
the queue, nearest water and USGS parsing are in `RiseWatchModels.swift`, which
is Foundation-only, compiled into both targets and tested by
`scripts/test-rise-store.sh`. The Watch target is **not** in `project.pbxproj`:
its sources are in `ios/TheRiseWatch/TheRiseWatch Watch App/` and
[`docs/watch-app.md`](docs/watch-app.md) has the Xcode steps, the message
contract and the device test checklist. None of the Swift has been compiled.

## What Pro unlocks

`proAccessActive` gates flow history, the rating breakdown, the staged fish
plan, and the hatch ID assistant. The breakdown has a row for everything the
paywall names - season, time of day, flow, temperature, wind and forecast - on
rivers and lakes alike, and the wind and forecast rows state the adjustment
`fishScore` made ("Over 18 mph: -0.25", "Cloud cover: +0.2") or that an
unmeasured value moved nothing. The paywall copy, the App Store description,
and the subscription product descriptions must not claim anything beyond what is
gated. The week planner and alerts for saved waters are free, so the release
checks fail on the word "alert" in the store description or a subscription
description, and on any mention of alerts or the planner in `PRO_FEATURES`.

The App Store Connect metadata, in-app purchase submission steps, reviewer notes,
and rejection-response copy for version 1.0 build 5 are in
[`docs/app-store-review.md`](docs/app-store-review.md).

## RevenueCat setup

The RevenueCat entitlement identifier is intentionally:

```text
The Rise Pro
```

RevenueCat will not allow renaming the original entitlement identifier, so keep the app code matched to that exact value. The product identifiers are:

```text
therise_pro_monthly
therise_pro_annual
```

The expected current offering identifier is:

```text
default
```
