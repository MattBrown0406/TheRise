/**
 * Generates the App Store screenshots and the subscription review screenshots
 * from the real app, in headless Chrome or Chromium, on macOS or Linux.
 *
 *   node scripts/create-app-store-screenshots.mjs
 *
 * Writes 10 iPhone and 10 iPad screenshots, four subscription review
 * screenshots (iPhone and iPad, monthly and annual), and a manifest with the
 * hash of every one. Nothing else under app-store-screenshots/ is touched.
 * See README, "App Store screenshots". Fonts differ between machines, so the
 * set submitted to Apple is generated on the owner's Mac.
 */
import { execFileSync } from "node:child_process";
import { createHash } from "node:crypto";
import { cpSync, existsSync, mkdirSync, readFileSync, readdirSync, rmSync, writeFileSync } from "node:fs";
import { dirname, relative, resolve } from "node:path";
import { fileURLToPath, pathToFileURL } from "node:url";

const generatorPath = fileURLToPath(import.meta.url);
const root = resolve(dirname(generatorPath), "..");
const sourceHtml = resolve(root, "the-rise-app.html");
// Chrome writes the harness and raw frames here. Snap-packaged Chromium on
// Linux runs confined: it has a private /tmp, and its home interface does not
// cover dot-directories, so it can read neither /tmp nor a checkout under a
// hidden path. Point RISE_SCREENSHOT_WORKDIR at a plain directory inside $HOME
// (see README); the finished PNGs always land back in the repo.
// A workdir Chrome cannot read fails as `overflow=missing`, because the harness
// never loads and so never reports its layout.
const workRoot = process.env.RISE_SCREENSHOT_WORKDIR
  ? resolve(process.env.RISE_SCREENSHOT_WORKDIR)
  : resolve(root, "app-store-screenshots");
const tmpDir = resolve(workRoot, "tmp");
const rawDir = resolve(workRoot, "raw");
const iphoneDir = resolve(root, "app-store-screenshots/iphone");
const ipadDir = resolve(root, "app-store-screenshots/ipad");
const metadataDir = resolve(root, "app-store-screenshots/metadata");
const subscriptionManifestPath = resolve(root, "app-store-screenshots/subscription-review-manifest.json");
const harnessPath = resolve(tmpDir, "the-rise-screenshot-harness.html");

// Resolved at run time instead of hardcoded to one machine's layout.
// Override with RISE_CHROME / RISE_MAGICK.
const chromeCandidates = [
  process.env.RISE_CHROME,
  "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
  "/Applications/Chromium.app/Contents/MacOS/Chromium",
  "/usr/bin/google-chrome",
  "/usr/bin/google-chrome-stable",
  "/usr/bin/chromium",
  "/usr/bin/chromium-browser",
  "/snap/bin/chromium"
].filter(Boolean);

const magickCandidates = [
  process.env.RISE_MAGICK,
  "/opt/homebrew/bin/magick",
  "/usr/local/bin/magick",
  "/usr/bin/magick",
  "/usr/bin/convert"
].filter(Boolean);

function resolveBinary(candidates, label, envVar) {
  const found = candidates.find((candidate) => existsSync(candidate));
  if (!found) {
    throw new Error(`${label} not found. Tried:\n  ${candidates.join("\n  ")}\nSet ${envVar} to override.`);
  }
  return found;
}

const chrome = resolveBinary(chromeCandidates, "Chrome or Chromium", "RISE_CHROME");

// Chromium refuses to start as root without --no-sandbox. CI images and
// containers routinely run as root; developer machines do not and keep the
// sandbox.
const needsNoSandbox = process.platform === "linux" && typeof process.getuid === "function" && process.getuid() === 0;

const baseChromeFlags = [
  "--headless=new",
  "--disable-gpu",
  "--hide-scrollbars",
  "--no-first-run",
  "--no-default-browser-check",
  "--disable-background-networking",
  "--disable-sync",
  "--disable-extensions",
  ...(needsNoSandbox ? ["--no-sandbox", "--disable-dev-shm-usage"] : [])
];
const magick = resolveBinary(magickCandidates, "ImageMagick", "RISE_MAGICK");

// A snap-confined Chromium cold-starts far slower than a Homebrew one, and each
// capture uses its own user-data-dir, so every launch is a cold start. The old
// 3s DOM-dump budget was a machine-specific assumption that failed here.
// Override with RISE_CHROME_TIMEOUT_MS.
const chromeTimeoutMs = Number(process.env.RISE_CHROME_TIMEOUT_MS) || 60000;

const shots = [
  ["01-today-command-center", "today"],
  ["02-rating-breakdown", "today-score"],
  ["03-ranked-waters", "waters"],
  ["04-water-detail-fly-picks", "waters-detail"],
  ["05-trip-mode", "trip"],
  ["06-pack-my-fly-box", "pack"],
  ["07-bug-life-stages", "bugs"],
  ["08-fly-imitation-library", "bugs-barr"],
  ["09-catch-log", "log"],
  ["10-pro-upgrade", "pro"]
];

const screenshotCss = `
<style id="app-store-screenshot-css">
  /* Screens fade in on render. Chrome captures as soon as the harness signals
     ready, which raced the animation and produced washed-out frames. Freeze all
     motion so every capture is deterministic. */
  html.screenshot-mode,
  html.screenshot-mode body,
  html.screenshot-mode *,
  html.screenshot-mode *::before,
  html.screenshot-mode *::after {
    animation: none !important;
    transition: none !important;
    scroll-behavior: auto !important;
  }

  html.screenshot-mode,
  html.screenshot-mode body {
    width: 100%;
    min-height: 100%;
    margin: 0;
    padding: 0 !important;
    display: block !important;
    place-items: initial !important;
    overflow: hidden;
    background: #f8f5ed !important;
  }
  html.screenshot-mode .app-shell {
    width: 100vw !important;
    height: 100vh !important;
    min-height: 0 !important;
    border-radius: 0 !important;
    box-shadow: none !important;
    overflow: hidden !important;
    background: #f8f5ed !important;
  }
  /* Height only. The bottom padding that clears the tab bar is the app's own
     (88px phone, 104px tablet) and must not be restated here. */
  html.screenshot-mode main {
    height: 100vh !important;
    overflow-y: auto !important;
  }
  html.screenshot-mode .footer-tabs {
    position: fixed !important;
    left: 0 !important;
    right: 0 !important;
    bottom: 0 !important;
  }
  /* There is deliberately no html.screenshot-ipad layout here.

     This harness used to inject an entire iPad layout at capture time -
     full-bleed shell, three-up command grid, four-up pack box, two-column
     water cards - none of which existed in the app. The screenshots submitted
     to Apple showed a layout no device could render. That layout now lives in
     the-rise-app.html behind @media (min-width: 700px), and the harness only
     freezes animation and pins the clock. If a capture looks wrong, the app
     is wrong. */
</style>`;

const screenshotClock = `
<script id="app-store-screenshot-clock">
  // The app now scores on the real month and hour, so screenshots would change
  // depending on when they were generated. Pin the clock to a June morning so
  // captures are deterministic. Mid-June the Lower Deschutes has caddis and PMD
  // in season, which puts its prime window at 8-11 AM, so 9:15 AM shows the
  // window open. The offset is explicit: a bare local time moved with the
  // timezone of whichever machine ran the generator.
  (function () {
    var FIXED = new Date("2026-06-15T09:15:00-07:00").getTime();
    var RealDate = Date;
    function PinnedDate() {
      if (arguments.length === 0) return new RealDate(FIXED);
      return new (Function.prototype.bind.apply(RealDate, [null].concat(Array.prototype.slice.call(arguments))))();
    }
    PinnedDate.prototype = RealDate.prototype;
    PinnedDate.now = function () { return FIXED; };
    PinnedDate.parse = RealDate.parse;
    PinnedDate.UTC = RealDate.UTC;
    window.Date = PinnedDate;
  })();
  /* The March 1 regulations check, as a device that ran it. With the clock on
     June 15 the check is due; the harness has no network, so it failed, and
     the Trip capture raced it: the iPad Trip screenshot sent to Apple read
     "Couldn't check for new ODFW regulations yet - will retry". The launch
     call is removed in prepareHarness() and the record a successful check
     writes is stored here, through the app's own key, before the app starts.
     The block then reads "Checked for new ODFW regulations Mar 1, 2026". */
  try {
    localStorage.setItem("riseRegsCheck.v1", JSON.stringify({
      year: 2026, ok: true, checkedAt: "2026-03-01T09:00:00-08:00", attemptedOn: "2026-03-01", publishedYear: 2026
    }));
  } catch (error) { /* storage unavailable: the capture shows it */ }
</script>`;

const screenshotJs = `
<script id="app-store-screenshot-js">
  document.documentElement.classList.add("screenshot-mode", "screenshot-" + (new URLSearchParams(location.search).get("device") || "iphone"));
  const fixturePrices = { monthly: "$6.99", annual: "$49.99" };
  const subscriptionOverflow = () => {
    const viewportWidth = document.documentElement.clientWidth;
    const selectors = ["#pro", ".pro-layout", ".pro-hero", ".pro-actions", ".subscription-disclosure", ".subscription-disclosure p"];
    const offenders = selectors.filter((selector) => {
      const element = document.querySelector(selector);
      if (!element) return false;
      const rect = element.getBoundingClientRect();
      return rect.left < -1 || rect.right > viewportWidth + 1 || element.scrollWidth > element.clientWidth + 1;
    });
    if (document.documentElement.scrollWidth > viewportWidth + 1) offenders.push("html");
    return offenders.length ? offenders.join(",") : "none";
  };
  window.addEventListener("load", () => {
    const params = new URLSearchParams(location.search);
    const shot = params.get("shot") || "today";
    // Shots that exist to show a Pro feature are captured with Pro active,
    // otherwise the store listing would advertise a locked panel.
    const proShots = ["today-score", "waters-detail", "trip", "bugs", "bugs-barr"];
    if (proShots.includes(shot)) {
      try { proAccessActive = true; } catch (error) { /* older builds */ }
    }
    /* The Today screen opens with the three-step setup panel until a device has
       readings, a location and a catch in it. That is the right thing for a new
       install and for App Review, and the wrong thing for a store listing, where
       it would cover the screen a shot exists to show. Dismissing it is a stored
       preference set through the app's own key - state, not styling. Remove this
       and the captures are of a device that has never been set up. */
    try {
      localStorage.setItem("riseOnboarding.v1", "true");
      onboardingDismissed = true;
    } catch (error) { /* older builds */ }
    /* A device in use. Without this every capture was of an app that had never
       synced and never logged a fish - "Not cached yet 0/62", every number
       tagged REFERENCE, "Need 3+ catches ... you have 0" - which is the truth
       about a fresh install and not what the listing is for.

       Everything goes in through the app's own functions, so the cache, the
       flow history and the journal are in exactly the format the app writes:
       cacheReport() for the readings a daily sync would hold (the six gauged
       rivers, and the forecast for three saved lakes), recordFlowSample() for
       the days before, setLogs() for the journal. The readings are fixtures -
       plausible mid-June numbers near each water's reference - dated relative
       to the pinned clock. This is state, not styling: nothing here adds or
       hides an element, and the provenance tags are whatever the app decides
       those readings deserve. */
    const seedSyncedDevice = () => {
      const now = Date.now();
      const iso = (msAgo) => new Date(now - msAgo).toISOString();
      const HOUR = 3600000;
      const DAY = 24 * HOUR;
      // [water, flow today, water temp, air, wind, forecast, flow on the six days before]
      const rivers = [
        ["lower-deschutes", 4210, 55, 64, "6 mph W", "Mostly Cloudy", [4320, 4290, 4260, 4250, 4230, 4220]],
        ["middle-deschutes", 1050, 56, 62, "5 mph NW", "Partly Sunny", [1090, 1080, 1070, 1060, 1060, 1050]],
        ["upper-deschutes", 695, 56, 58, "4 mph SW", "Sunny", [700, 700, 698, 697, 696, 695]],
        ["metolius", 1480, 47, 57, "3 mph W", "Mostly Sunny", [1490, 1488, 1486, 1484, 1482, 1481]],
        ["crooked", 238, 54, 63, "5 mph N", "Mostly Cloudy", [251, 247, 244, 242, 240, 239]],
        ["fall-river", 118, 49, 58, "4 mph SW", "Sunny", [120, 120, 119, 119, 118, 118]]
      ];
      const lakes = [
        ["hosmer", 56, "6 mph W", "Partly Sunny"],
        ["east-lake", 52, "8 mph W", "Sunny"],
        ["crane-prairie", 57, "7 mph SW", "Partly Sunny"]
      ];
      const need = (id) => {
        const water = waterById(id);
        if (!water) throw new Error("screenshot seed: no water " + id);
        return water;
      };
      const forecastAt = iso(15 * 60000); // the NWS period that began 9:00 AM
      rivers.forEach(([id, flow, waterTemp, air, wind, forecast, earlier]) => {
        const water = need(id);
        earlier.forEach((value, index) => {
          recordFlowSample(id, { usgs: { flow: value.toLocaleString("en-US") + " cfs", observedAt: iso((earlier.length - index) * DAY) } });
        });
        cacheReport(id, {
          status: "ready",
          meta: liveMetaFor(water),
          updatedAt: zonedTimeLabel(new Date(now - 20 * 60000)),
          usgs: { site: gaugeSite(liveMetaFor(water)), flow: flow.toLocaleString("en-US") + " cfs", waterTemp: liveMetaFor(water).owrd ? null : waterTemp + " F", observedAt: iso(30 * 60000), url: "" },
          nws: { air: air + " F", wind, forecast, observedAt: forecastAt, url: "" },
          errors: []
        }, "daily-open", { cachedAt: iso(20 * 60000) });
      });
      lakes.forEach(([id, air, wind, forecast]) => {
        const water = need(id);
        cacheReport(id, {
          status: "ready",
          meta: liveMetaFor(water),
          updatedAt: zonedTimeLabel(new Date(now - 20 * 60000)),
          usgs: null,
          nws: { air: air + " F", wind, forecast, observedAt: forecastAt, url: "" },
          errors: []
        }, "daily-open", { cachedAt: iso(20 * 60000), recordFlow: false });
      });
      ["crooked", "metolius", "hosmer"].forEach((id) => {
        need(id);
        if (!savedWaterIds.includes(id)) toggleSavedWater(id);
      });
      /* The journal. Offsets are explicit: a bare "2026-06-14T07:30:00" is the
         local time of whichever machine ran the generator, and on a machine in
         Tokyo these were catches from the day before. The date and time shown
         are formatted from loggedAt by the app's own Oregon-clock formatters,
         exactly as writeLogEntry stamps them. All are before the pinned clock:
         the old seed dated two catches after it. */
      const catchAt = (loggedAt, waterId, fly, fish, length, notes, flow, temp) => {
        const water = need(waterId);
        const at = new Date(loggedAt);
        const measured = hasGauge(water);
        return {
          loggedAt: at.toISOString(), date: zonedDateLabel(at), time: zonedTimeLabel(at),
          waterName: water.name, waterId, fly, fish, length, count: "1", notes,
          flow, flowSource: measured ? "measured" : "reference", temp, tempSource: measured ? "measured" : "reference",
          photoId: "", photo: ""
        };
      };
      const journal = [
        catchAt("2026-06-13T09:40:00-07:00", "lower-deschutes", "Elk Hair Caddis #14", "Redband Trout", "17", "Soft inside seam below the riffle.", "4,230 cfs", "55 F"),
        catchAt("2026-06-11T18:50:00-07:00", "hosmer", "Callibaetis #14", "Brook Trout", "15", "Cruising the channel edge.", "Stillwater", "62 F"),
        catchAt("2026-06-09T08:55:00-07:00", "lower-deschutes", "PMD Sparkle Dun #16", "Redband Trout", "15", "Rose twice before it ate.", "4,260 cfs", "54 F"),
        catchAt("2026-06-06T07:30:00-07:00", "crooked", "Zebra Midge #18", "Redband Trout", "14", "Ate on the first overcast push.", "244 cfs", "53 F"),
        catchAt("2026-06-02T10:10:00-07:00", "lower-deschutes", "Elk Hair Caddis #14", "Redband Trout", "16", "Tight to the grass in the shade.", "4,320 cfs", "54 F"),
        catchAt("2026-05-30T09:05:00-07:00", "lower-deschutes", "Yellow Sally Nymph #14", "Mountain Whitefish", "13", "Deep in the riffle before the hatch.", "4,180 cfs", "53 F")
      ];
      if (!setLogs(journal)) throw new Error("screenshot seed: the journal could not be written");
    };
    seedSyncedDevice();
    const setTab = (tab) => {
      if (typeof activateTab === "function") activateTab(tab);
    };
    const rerender = () => {
      if (typeof renderAll === "function") renderAll();
    };
    try {
      if (shot === "today-score") {
        scoreBreakdownOpen = true;
        rerender();
        setTab("today");
      } else if (shot === "waters") {
        expandedWaterId = null;
        if (typeof saveActiveWater === "function") saveActiveWater("lower-deschutes");
        rerender();
        setTab("waters");
      } else if (shot === "waters-detail") {
        if (typeof saveActiveWater === "function") saveActiveWater("lower-deschutes");
        expandedWaterId = "lower-deschutes";
        rerender();
        setTab("waters");
      } else if (shot === "trip") {
        if (typeof saveActiveWater === "function") saveActiveWater("lower-deschutes");
        rerender();
        setTab("trip");
      } else if (shot === "pack") {
        scoreBreakdownOpen = false;
        rerender();
        setTab("today");
        // Scrolled in the ready handler below, after activateTab's own scroll.
      } else if (shot === "bugs") {
        activeBug = "pmd";
        activeBugStage = null;
        activeFlyName = null;
        rerender();
        setTab("bugs");
      } else if (shot === "bugs-barr") {
        activeBug = "pmd";
        activeBugStage = "Emerger";
        activeFlyName = "Barr PMD Emerger #16";
        rerender();
        setTab("bugs");
      } else if (shot === "log") {
        /* The app ships no demo catches - a fresh install has an empty
           journal, which is the truth but a poor store listing. The journal
           seedSyncedDevice() wrote through setLogs() is rendered by the real
           code path, provenance labels and all. */
        logFormOpen = false;
        editingLogIndex = null;
        rerender();
        setTab("log");
      } else if (shot === "pro") {
        subscriptionPrices = fixturePrices;
        subscriptionLoading = false;
        // What the app itself shows a non-subscriber once the store answers.
        // The review screenshot is checked against the device, so it must not
        // carry a line the reviewer will never see.
        subscriptionMessage = "The Rise Pro is not active yet.";
        billing = params.get("billing") === "monthly" ? "monthly" : "annual";
        if (typeof renderPro === "function") renderPro();
        setTab("pro");
      } else {
        scoreBreakdownOpen = false;
        rerender();
        setTab("today");
      }
      // Nothing to re-bind: handlers are delegated once from the document.
      // Chrome captures shortly after first paint, so anything that must appear
      // in the frame has to happen synchronously here rather than on a timer.
      // The app scrolls <main>, not the window: main is height:100% with
      // overflow-y:auto. Scrolling the window here did nothing.
      const scroller = document.querySelector("main");
      /* What each capture is named for has to be what is in the frame. Three
         were not: 07 and 08 both sat at the top of Bugs and were the same
         image, byte for byte, of the Hatch ID assistant; 03 showed one card of
         the "ranked" list and 04 the same screen with the detail it is named
         for below the fold; and 06 put its heading 8px from the top of the
         scroller, under the status-bar scrim. These land on the element the
         shot is named for with the app's own scrollAppTo(), which measures
         against <main> and clears the safe-area inset and the scrim. */
      const landOn = {
        waters: "#waters .waters-main-list",
        "waters-detail": '#waters .waters-main-list [data-water="lower-deschutes"]',
        pack: "#today .pack-box",
        bugs: "#bugs .bug-card.active",
        "bugs-barr": "#bugs .bug-card.active .fly-library"
      };
      // The heading above the target belongs in the frame with it.
      const headingFor = (target) => {
        const previous = target.previousElementSibling;
        return previous && previous.matches(".section-title, .waters-list-head") ? previous : target;
      };
      const applyScroll = () => {
        if (!scroller) return;
        scroller.scrollTop = 0;
        const selector = landOn[shot];
        if (!selector) return;
        const target = document.querySelector(selector);
        if (!target) throw new Error(shot + " shot: " + selector + " not found");
        const top = headingFor(target);
        top.dataset.screenshotTarget = "";
        scrollAppTo("[data-screenshot-target]");
        delete top.dataset.screenshotTarget;
        // scrollAppTo leaves 12px under the inset; the scrim is at least 20px
        // tall with no inset at all, so clear whichever is taller.
        const scrim = document.querySelector(".status-bar-scrim");
        const scrimBottom = scrim ? scrim.getBoundingClientRect().bottom : 0;
        const overlap = scrimBottom + 12 - top.getBoundingClientRect().top;
        if (overlap > 0) scroller.scrollTop = Math.max(0, scroller.scrollTop - overlap);
      };
      applyScroll();
      if (shot === "pro") document.documentElement.dataset.screenshotOverflow = subscriptionOverflow();
      // Re-apply once late images have settled, then report the final position.
      setTimeout(() => {
        applyScroll();
        document.documentElement.dataset.screenshotScroll = String(Math.round(scroller ? scroller.scrollTop : 0));
        document.documentElement.dataset.screenshotReady = "true";
      }, 450);
    } catch (error) {
      document.body.insertAdjacentHTML("afterbegin", "<pre style='position:fixed;z-index:9999;background:white;color:red'>" + error.message + "</pre>");
      document.documentElement.dataset.screenshotReady = "error";
    }
  });
</script>`;

function ensureTools() {
  // resolveBinary already threw if either tool was missing.
  console.log(`Using browser: ${chrome}`);
  console.log(`Using ImageMagick: ${magick}`);
  if (workRoot !== resolve(root, "app-store-screenshots")) {
    console.log(`Using work directory: ${workRoot}`);
  }
}

const harnessAssetDirs = ["bug-plates", "fly-plates"];

function stageHarnessAssets() {
  for (const dir of harnessAssetDirs) {
    const source = resolve(root, dir);
    if (!existsSync(source)) throw new Error(`Missing asset directory: ${source}`);
    cpSync(source, resolve(tmpDir, dir), { recursive: true });
  }
}

function prepareHarness() {
  mkdirSync(tmpDir, { recursive: true });
  stageHarnessAssets();
  let html = readFileSync(sourceHtml, "utf8");
  // Base href points at the harness directory, which now holds the artwork, so
  // the document and every subresource live in one tree.
  html = html.replace("<head>", `<head>\n<base href="${pathToFileURL(`${tmpDir}/`).href}">`);
  /* No network in a capture: the launch sync, the March 1 regulations check
     and the watcher that re-runs both when the page becomes visible are taken
     out of the launch sequence. All three, as one block, and loudly: a plain
     .replace() of each call silently did nothing if the app's launch sequence
     changed, and the first "checkRegulationsAnnual();" in the file is not the
     launch call at all. */
  const launchCalls = "    runInitialDataSync();\n    checkRegulationsAnnual();\n    startDailyOpenSyncWatcher();\n";
  if (html.split(launchCalls).length !== 2) {
    throw new Error("The app's launch sequence changed: expected runInitialDataSync(), checkRegulationsAnnual() and startDailyOpenSyncWatcher() together, once. Update prepareHarness().");
  }
  html = html.replace(launchCalls, "    /* screenshot harness: launch sync, regulations check and sync watcher disabled */\n");
  for (const [anchor, insert] of [["</head>", `${screenshotClock}\n${screenshotCss}\n</head>`], ["</body>", `${screenshotJs}\n</body>`]]) {
    if (html.split(anchor).length !== 2) throw new Error(`Expected exactly one ${anchor} in the app HTML.`);
    html = html.replace(anchor, insert);
  }
  writeFileSync(harnessPath, html);
}

// Every file this script writes, and nothing else, is in this list: it is what
// cleanOutputs() removes, what the manifest hashes and what the release check
// expects to find. The subscription review screenshots are the Pro screen at
// each price; App Review uses an iPad, so both devices are generated.
const subscriptionShots = [
  { device: "iphone", plan: "monthly", price: "6.99", viewport: { width: 500, height: 1082 }, size: { width: 1242, height: 2688 } },
  { device: "iphone", plan: "annual", price: "49.99", viewport: { width: 500, height: 1082 }, size: { width: 1242, height: 2688 } },
  { device: "ipad", plan: "monthly", price: "6.99", viewport: { width: 768, height: 1024 }, size: { width: 2064, height: 2752 } },
  { device: "ipad", plan: "annual", price: "49.99", viewport: { width: 768, height: 1024 }, size: { width: 2064, height: 2752 } }
];
const subscriptionShotPath = (shot) => resolve(metadataDir, `${shot.device}-${shot.plan}-subscription-${shot.price}.png`);

function outputPaths() {
  return [
    ...shots.map(([shotId]) => resolve(iphoneDir, `${shotId}.png`)),
    ...shots.map(([shotId]) => resolve(ipadDir, `${shotId}.png`)),
    ...subscriptionShots.map(subscriptionShotPath)
  ];
}

/* Removes what this script is about to write. It used to delete the three
   output directories outright, and with them the two iPad subscription
   screenshots that were committed, that the review checklist recommends, and
   that nothing here regenerated. */
function cleanOutputs() {
  rmSync(rawDir, { recursive: true, force: true });
  [rawDir, iphoneDir, ipadDir, metadataDir].forEach((dir) => mkdirSync(dir, { recursive: true }));
  outputPaths().forEach((path) => rmSync(path, { force: true }));
}

function runChromeScreenshot(device, shotId, shotKey, viewport) {
  const rawPath = resolve(rawDir, `${device}-${shotId}.png`);
  const url = `${pathToFileURL(harnessPath).href}?device=${device}&shot=${encodeURIComponent(shotKey)}`;
  try {
    execFileSync(chrome, [
      ...baseChromeFlags,
      `--user-data-dir=${resolve(tmpDir, `chrome-${device}-${shotId}`)}`,
      `--window-size=${viewport.width},${viewport.height}`,
      "--force-device-scale-factor=1",
      "--run-all-compositor-stages-before-draw",
      "--timeout=5000",
      `--screenshot=${rawPath}`,
      url
    ], { stdio: "ignore", timeout: chromeTimeoutMs });
  } catch (error) {
    if (!existsSync(rawPath)) throw error;
  }
  return rawPath;
}

function runSubscriptionScreenshot(device, plan, viewport) {
  const rawPath = resolve(rawDir, `metadata-${device}-${plan}.png`);
  const url = `${pathToFileURL(harnessPath).href}?device=${device}&shot=pro&billing=${plan}`;
  try {
    execFileSync(chrome, [
      ...baseChromeFlags,
      `--user-data-dir=${resolve(tmpDir, `chrome-metadata-${device}-${plan}`)}`,
      `--window-size=${viewport.width},${viewport.height}`,
      "--force-device-scale-factor=1",
      "--run-all-compositor-stages-before-draw",
      "--timeout=5000",
      `--screenshot=${rawPath}`,
      url
    ], { stdio: "ignore", timeout: chromeTimeoutMs });
  } catch (error) {
    if (!existsSync(rawPath)) throw error;
  }
  return rawPath;
}

function verifySubscriptionLayout(device, plan, viewport) {
  const url = `${pathToFileURL(harnessPath).href}?device=${device}&shot=pro&billing=${plan}`;
  let html = "";
  try {
    html = execFileSync(chrome, [
      ...baseChromeFlags,
      `--user-data-dir=${resolve(tmpDir, `chrome-layout-${device}-${plan}`)}`,
      `--window-size=${viewport.width},${viewport.height}`,
      "--force-device-scale-factor=1",
      "--dump-dom",
      url
    ], { encoding: "utf8", timeout: chromeTimeoutMs });
  } catch (error) {
    html = String(error.stdout || "");
    if (!html.includes("data-screenshot-overflow=")) throw error;
  }
  const overflow = html.match(/data-screenshot-overflow="([^"]+)"/)?.[1];
  if (overflow !== "none") {
    throw new Error(`Subscription screenshot layout failed for ${device} ${plan}: overflow=${overflow || "missing"}`);
  }
}

function resizeForStore(rawPath, outPath, size) {
  execFileSync(magick, [
    rawPath,
    "-resize",
    `${size.width}x${size.height}!`,
    "-strip",
    outPath
  ], { stdio: "ignore" });
}

function generateDevice(device, viewport, size, outDir) {
  for (const [shotId, shotKey] of shots) {
    const rawPath = runChromeScreenshot(device, shotId, shotKey, viewport);
    const outPath = resolve(outDir, `${shotId}.png`);
    resizeForStore(rawPath, outPath, size);
  }
}

function generateSubscriptionMetadata() {
  for (const shot of subscriptionShots) {
    const rawPath = runSubscriptionScreenshot(shot.device, shot.plan, shot.viewport);
    resizeForStore(rawPath, subscriptionShotPath(shot), shot.size);
  }
}

function sha256(path) {
  return createHash("sha256").update(readFileSync(path)).digest("hex");
}

/* The hash of every screenshot, with the hashes of the app and of this script.
   It listed four of the twenty-two, so eighteen could be stale, hand-edited or
   left over from another build with the freshness check passing. The file is
   still called subscription-review-manifest.json: the release check and the
   review checklist know it by that name. */
function writeSubscriptionManifest() {
  const outputs = outputPaths();
  const missing = outputs.filter((path) => !existsSync(path));
  if (missing.length) throw new Error(`Screenshots were not written:\n  ${missing.join("\n  ")}`);
  // Anything else in the output directories is not ours and is not hashed -
  // but it would be uploaded with the rest, so say so.
  const expected = new Set(outputs);
  for (const dir of [iphoneDir, ipadDir, metadataDir]) {
    for (const name of readdirSync(dir)) {
      if (name.endsWith(".png") && !expected.has(resolve(dir, name))) {
        console.warn(`Warning: ${relative(root, resolve(dir, name))} is not produced by this script and is not in the manifest.`);
      }
    }
  }
  const manifest = {
    version: 2,
    sourceSha256: sha256(sourceHtml),
    generatorSha256: sha256(generatorPath),
    outputs: Object.fromEntries(outputs.map((path) => [relative(root, path).replaceAll("\\", "/"), sha256(path)]))
  };
  writeFileSync(subscriptionManifestPath, `${JSON.stringify(manifest, null, 2)}\n`);
}

ensureTools();
prepareHarness();
cleanOutputs();
for (const shot of subscriptionShots) verifySubscriptionLayout(shot.device, shot.plan, shot.viewport);
generateDevice("iphone", { width: 500, height: 1082 }, { width: 1242, height: 2688 }, iphoneDir);
generateDevice("ipad", { width: 768, height: 1024 }, { width: 2064, height: 2752 }, ipadDir);
generateSubscriptionMetadata();
writeSubscriptionManifest();
console.log(`Created ${shots.length} iPhone screenshots in ${iphoneDir}`);
console.log(`Created ${shots.length} iPad screenshots in ${ipadDir}`);
console.log(`Created ${subscriptionShots.length} subscription review screenshots (iPhone and iPad, monthly and annual) in ${metadataDir}`);
console.log(`Wrote the hash of all ${outputPaths().length} screenshots to ${relative(root, subscriptionManifestPath)}`);
