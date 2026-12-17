#!/usr/bin/env python3
"""Deterministic pre-build checks for The Rise App Store review fixes."""

from __future__ import annotations

import argparse
import hashlib
import json
import plistlib
import re
import struct
import subprocess
import sys
import urllib.request
from datetime import date, datetime
from pathlib import Path
from zoneinfo import ZoneInfo

ROOT = Path(__file__).resolve().parents[1]
WEB = ROOT / "the-rise-app.html"
BUNDLED_WEB = ROOT / "ios/TheRise/TheRise/Web/the-rise-app.html"
PLIST = ROOT / "ios/TheRise/TheRise/Info.plist"
PROJECT = ROOT / "ios/TheRise/TheRise.xcodeproj/project.pbxproj"
SWIFT = ROOT / "ios/TheRise/TheRise/RiseViewController.swift"
SUBSCRIPTIONS = ROOT / "ios/TheRise/TheRise/SubscriptionConfig.swift"
REVIEW_DOC = ROOT / "docs/app-store-review.md"
METADATA_DIR = ROOT / "app-store-metadata/en-US"
APP_DESCRIPTION = METADATA_DIR / "description.txt"
REVIEW_NOTES = METADATA_DIR / "review-notes.txt"
PRIVACY_METADATA = METADATA_DIR / "privacy-url.txt"
SUBSCRIPTION_METADATA = ROOT / "app-store-metadata/subscriptions.json"
METADATA_SYNC_SCRIPT = ROOT / "scripts/sync-app-store-metadata.rb"
SCREENSHOT_SCRIPT = ROOT / "scripts/create-app-store-screenshots.mjs"
SCREENSHOT_MANIFEST = ROOT / "app-store-screenshots/subscription-review-manifest.json"
APP_LOGIC_TESTS = ROOT / "scripts/test-app-logic.mjs"
APP_DOM_TESTS = ROOT / "scripts/test-app-dom.mjs"
TIME_TRAVEL_TESTS = ROOT / "scripts/test-time-travel.sh"
STORE_TESTS = ROOT / "scripts/test-rise-store.sh"
LAUNCH_TESTS = ROOT / "scripts/test-native-launch.py"
STORE_SWIFT = ROOT / "ios/TheRise/TheRise/RiseStore.swift"

PRIVACY_URL = "https://mattbrown0406.github.io/TheRise/privacy.html"
EULA_URL = "https://www.apple.com/legal/internet-services/itunes/dev/stdeula/"


def require(condition: bool, message: str) -> None:
    if not condition:
        raise AssertionError(message)


def check_online(url: str) -> None:
    request = urllib.request.Request(url, headers={"User-Agent": "TheRiseReleaseCheck/1.0"})
    with urllib.request.urlopen(request, timeout=20) as response:
        require(response.status == 200, f"{url} returned HTTP {response.status}")


def png_dimensions(path: Path) -> tuple[int, int]:
    data = path.read_bytes()[:24]
    require(data[:8] == b"\x89PNG\r\n\x1a\n" and data[12:16] == b"IHDR", f"invalid PNG: {path}")
    return struct.unpack(">II", data[16:24])


def sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def js_function(web: str, signature: str) -> str:
    """A top-level app function, from its signature to its closing brace.

    Rules used to ask whether a string appeared anywhere in 15,000 lines, and
    the string usually did: in the function's own definition, in a comment, in
    an example card. A rule about what a function does reads that function.
    Top-level functions in the app are indented four spaces, so the body ends
    at the first closing brace at that indent.
    """
    start = web.find(f"    {signature}")
    require(start >= 0, f"the app no longer has `{signature}`; a release rule reads its body")
    end = web.find("\n    }\n", start)
    require(end > start, f"could not find the end of `{signature}`")
    return web[start:end + len("\n    }\n")]


def without_comments(code: str) -> str:
    """Code with /* */ and // comments removed, so a rule cannot be satisfied by prose."""
    code = re.sub(r"/\*.*?\*/", "", code, flags=re.DOTALL)
    return re.sub(r"(^|[\s;{}])//[^\n]*", r"\1", code)


def without_calls(code: str, names: tuple[str, ...]) -> str:
    """`code` with every balanced call to one of `names` removed (esc(...), attr(...))."""
    out = []
    index = 0
    pattern = re.compile(r"\b(?:" + "|".join(re.escape(name) for name in names) + r")\(")
    while True:
        match = pattern.search(code, index)
        if not match:
            out.append(code[index:])
            return "".join(out)
        out.append(code[index:match.start()])
        depth = 1
        cursor = match.end()
        while cursor < len(code) and depth:
            if code[cursor] == "(":
                depth += 1
            elif code[cursor] == ")":
                depth -= 1
            cursor += 1
        index = cursor


# Claims the App Store listing must not make, in one place. Each is something
# the app does not do; a listing that says it does is a 2.3.1 rejection and,
# worse, a promise to a paying angler. Checked against the description, any
# promotional text, and every subscription name and description.
#   pattern, flags, what the app actually does
UNDELIVERED_CLAIMS = (
    (r"\bpush\b", re.IGNORECASE, "there is no server, so nothing is pushed; alerts are local notifications"),
    (r"\bAI\b|\bA\.I\.|artificial intelligence|machine learning", 0,
     "nothing in the app is a model; scores are fixed weights and Snap a bug is a rule list"),
    (r"recogni|\bidentif(?:y|ies|ied|ication) (?:bugs?|insects?|flies|hatches) (?:from|in|by) (?:a |your )?(?:photo|picture|image|camera)",
     re.IGNORECASE, "Snap a bug is photo-assisted: the angler answers the questions, nothing recognises a photo"),
    (r"\bradar\b", re.IGNORECASE, "there is no weather radar; the app reads NWS point forecasts"),
    (r"\bguide(?:s'|'s)? reports?\b|\bfly[- ]shop reports?\b", re.IGNORECASE,
     "only ODFW's public pages are read; shops and guides are links"),
)
# Alerts are a real, free feature, so the listing may describe them. A
# subscription's own name or description may not: that would sell a Pro buyer
# something every user already has.
SUBSCRIPTION_ONLY_CLAIMS = (
    (r"\balerts?\b|\bnotifications?\b|\bplanner\b|plan the week|\bregulations?\b", re.IGNORECASE,
     "this is a free feature; a subscription may not be sold on it"),
)
# Allowed only once the Watch target is in the Xcode project (docs/watch-app.md).
WATCH_CLAIM = r"apple watch|\bwatch app\b|watchos|\bon your wrist\b"


def pacific_today() -> date:
    """Today on Oregon's calendar, the one the app's regulation rules run on."""
    return datetime.now(ZoneInfo("America/Los_Angeles")).date()


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--online", action="store_true", help="also verify public legal URLs")
    parser.add_argument(
        "--skip-native",
        action="store_true",
        help="allow the native storage tests to be skipped when no Swift toolchain is installed",
    )
    parser.add_argument(
        "--skip-screenshots",
        action="store_true",
        help="skip the App Store screenshot freshness checks: the screenshots are then unverified against this build "
        "and must be regenerated (scripts/create-app-store-screenshots.mjs, macOS or Linux) before they are submitted",
    )
    parser.add_argument(
        "--allow-stale-regulations",
        action="store_true",
        help="allow a release whose bundled ODFW regulations are for an earlier year than today's (every Regulations "
        "block in that build tells the angler the summary is out of date); the 13-month rule still applies",
    )
    args = parser.parse_args()

    web_bytes = WEB.read_bytes()
    bundled_bytes = BUNDLED_WEB.read_bytes()
    require(web_bytes == bundled_bytes, "canonical and iOS-bundled HTML differ")
    web = web_bytes.decode("utf-8")

    with PLIST.open("rb") as handle:
        plist = plistlib.load(handle)
    # A purpose string has to name every use. "The camera only when you choose
    # to add a catch photo" was true until Snap a bug opened the camera too,
    # and "only when you ask to rank nearby waters" until "Which water am I
    # on?" asked for a fix; a string that says "only" and is wrong is a 5.1.1
    # rejection. Each use below is looked for in the app first, so the rule
    # follows the features rather than a list of words.
    #   key: (word the string must contain, [(evidence in the app, phrase the string must contain, what it is)])
    required_usage_descriptions = {
        "NSCameraUsageDescription": ("camera", [
            ('<input name="photo" type="file" accept="image/*">', "catch", "a catch photo"),
            ('capture="environment" data-snap-photo', "snap a bug", "Snap a bug"),
        ]),
        "NSPhotoLibraryUsageDescription": ("library", [
            ('<input name="photo" type="file" accept="image/*">', "catch", "a catch photo"),
            ("Choose a bug photo from your library", "snap a bug", "Snap a bug"),
        ]),
        "NSLocationWhenInUseUsageDescription": ("location", [
            ("data-use-location", "use location", "Use Location, to rank nearby waters"),
            ("Which water am I on?", "which water am i on", '"Which water am I on?"'),
        ]),
    }
    for key, (word, uses) in required_usage_descriptions.items():
        value = plist.get(key)
        require(isinstance(value, str) and word in value.lower(), f"missing or invalid {key}")
        require(
            re.search(r"\bonly\b", value, re.IGNORECASE) is None,
            f"{key} says \"only\"; say what the app uses it for, every use, and leave the promise out",
        )
        for evidence, phrase, what in uses:
            require(evidence in web, f"the app no longer has the feature {key} is checked against ({what}); update this rule")
            require(phrase in value.lower(), f"{key} does not mention {what}, which uses it: \"{value}\"")

    # The privacy policy has to cover what the app does with a camera, a
    # location and the network in the background - and may not describe the
    # Watch app as part of a build it is not in.
    privacy_page = re.sub(r"\s+", " ", (ROOT / "docs/privacy.html").read_text(encoding="utf-8"))
    for evidence, phrase, what in (
        ('capture="environment" data-snap-photo', "Snap a bug", "Snap a bug photos"),
        ("Which water am I on?", "Which water am I on?", 'the "Which water am I on?" location fix'),
        ("LOCATION_EXPIRY_HOURS", "saved on your device", "the location kept on the device"),
        ('postAlertsMessage({ action: "setRules"', "while the app is closed", "the background USGS read for flow alerts"),
    ):
        require(evidence in web, f"the app no longer has the feature the privacy policy is checked against ({what}); update this rule")
        require(phrase in privacy_page, f"docs/privacy.html does not cover {what}")
    if "Apple Watch" in privacy_page and not re.search(
        r"SDKROOT = watchos|WATCHOS_DEPLOYMENT_TARGET|product-type\.application\.watchapp", PROJECT.read_text(encoding="utf-8")
    ):
        require(
            "when the Apple Watch app is installed" in privacy_page,
            "docs/privacy.html describes the Apple Watch app as if it shipped; the Watch target is not in the project yet",
        )

    # The catch form's own input. `type="file"` anywhere used to satisfy this,
    # and Snap a bug has two file inputs of its own.
    render_log = js_function(web, "function renderLog() {")
    log_form = re.search(r'<form class="log-form-panel" id="logForm"[^>]*>.*?</form>', render_log, re.DOTALL)
    require(log_form is not None, "the catch form is missing from renderLog")
    require(
        '<input name="photo" type="file" accept="image/*">' in log_form.group(0),
        "catch-photo file input is missing from the catch form",
    )
    require("navigator.geolocation" in web, "location feature contract unexpectedly missing")
    require("const maxDimension = 1600" in web, "catch photos are not bounded before local persistence")
    require('canvas.toDataURL("image/jpeg", .82)' in web, "catch photos are not compressed")
    require("if (!setLogs(nextLogs))" in web, "catch-log storage failures are not handled")

    pro_start = web.index("function renderPro()")
    pro_end = web.index("function hasSubscriptionBridge()", pro_start)
    pro = web[pro_start:pro_end]
    require(
        'let subscriptionPrices = { monthly: null, annual: null };' in web,
        "subscription prices must fail closed until StoreKit supplies localized values",
    )
    for token in (
        "The Rise Pro — ${planLabel}",
        "per ${renewalPeriod}",
        "auto-renewable subscription",
        "renews automatically",
        "Restore Purchases",
        PRIVACY_URL,
        EULA_URL,
        '!priceReady || subscriptionLoading || proAccessActive',
    ):
        require(token in pro, f"subscription screen is missing: {token}")
    require("grid-template-columns: minmax(0, 1fr)" in web, "mobile Pro grid can overflow the viewport")
    require("overflow-wrap: anywhere" in web, "subscription disclosure can overflow horizontally")

    swift = SWIFT.read_text(encoding="utf-8")
    require("localizedPriceString" in swift, "native bridge does not return localized StoreKit prices")
    require("navigationAction.navigationType == .linkActivated" in swift, "external legal links are not handled")
    require("UIApplication.shared.open(url)" in swift, "external legal links do not open")

    config = SUBSCRIPTIONS.read_text(encoding="utf-8")
    for product_id in ("therise_pro_monthly", "therise_pro_annual"):
        require(product_id in config, f"missing RevenueCat product identifier: {product_id}")

    project = PROJECT.read_text(encoding="utf-8")
    build_numbers = re.findall(r"CURRENT_PROJECT_VERSION = ([^;]+);", project)
    versions = re.findall(r"MARKETING_VERSION = ([^;]+);", project)
    require(bool(build_numbers) and set(build_numbers) == {"19"}, f"expected build 19, found {build_numbers}")
    require(bool(versions) and set(versions) == {"1.0"}, f"expected version 1.0, found {versions}")

    review_doc = REVIEW_DOC.read_text(encoding="utf-8")
    for token in (
        "Privacy Policy URL field",
        "App Description addition",
        PRIVACY_URL,
        EULA_URL,
        "therise_pro_monthly",
        "therise_pro_annual",
        "Ready to Submit",
        "App Review screenshot",
    ):
        require(token in review_doc, f"App Store review documentation is missing: {token}")

    description = APP_DESCRIPTION.read_text(encoding="utf-8")
    notes = REVIEW_NOTES.read_text(encoding="utf-8")
    privacy_metadata = PRIVACY_METADATA.read_text(encoding="utf-8").strip()
    subscription_metadata = json.loads(SUBSCRIPTION_METADATA.read_text(encoding="utf-8"))
    require(EULA_URL in description, "App Store description metadata is missing the Standard EULA link")
    require(len(description.strip()) <= 4000, "App Store description exceeds the 4,000-character limit")
    require(len(notes.strip()) <= 4000, "App Review notes exceed the 4,000-character limit")
    for name, limit in (("promotional-text.txt", 170), ("whats-new.txt", 4000), ("testflight-what-to-test.txt", 4000)):
        path = METADATA_DIR / name
        require(path.is_file(), f"app-store-metadata/en-US/{name} is missing")
        require(len(path.read_text(encoding="utf-8").strip()) <= limit, f"{name} exceeds its {limit:,}-character limit")
    require(PRIVACY_URL == privacy_metadata, "Privacy Policy metadata URL is incorrect")
    for token in (
        "Version 1.0 build 19",
        "The Rise Pro Monthly",
        "The Rise Pro Annual",
        "therise_pro_monthly",
        "therise_pro_annual",
        PRIVACY_URL,
        EULA_URL,
    ):
        require(token in notes, f"App Review notes are missing: {token}")
    require(
        "once products are configured" not in notes.lower(),
        "App Review notes still describe subscriptions as unconfigured",
    )
    products = subscription_metadata.get("products", [])
    require(
        {product.get("productId") for product in products} == {"therise_pro_monthly", "therise_pro_annual"},
        "subscription metadata manifest does not contain both products",
    )
    for product in products:
        require(product.get("reviewScreenshot"), f"missing review screenshot mapping for {product.get('productId')}")
        require(product.get("reviewNote"), f"missing review note for {product.get('productId')}")
        require(product.get("displayName"), f"missing display name for {product.get('productId')}")
        require(product.get("description"), f"missing description for {product.get('productId')}")
        require(len(product["displayName"]) <= 30, f"display name exceeds App Store limit for {product.get('productId')}")
        require(len(product["description"]) <= 45, f"description exceeds App Store limit for {product.get('productId')}")
        require(product.get("duration") in {"ONE_MONTH", "ONE_YEAR"}, f"invalid duration for {product.get('productId')}")
        require((ROOT / product["reviewScreenshot"]).is_file(), f"missing review screenshot for {product.get('productId')}")
    metadata_sync = METADATA_SYNC_SCRIPT.read_text(encoding="utf-8")
    for token in (
        "--apply",
        "subscriptionGroupLocalizations",
        "appStoreVersionLocalizations",
        "appStoreReviewDetails",
        "subscriptionLocalizations",
        "MISSING_METADATA",
    ):
        require(token in metadata_sync, f"App Store metadata sync script is missing: {token}")

    screenshot_script = SCREENSHOT_SCRIPT.read_text(encoding="utf-8")
    for token in (
        "generateSubscriptionMetadata",
        "billing=${plan}",
        "metadataDir",
        "subscriptionPrices = fixturePrices",
        "verifySubscriptionLayout",
        "data-screenshot-overflow",
    ):
        require(token in screenshot_script, f"subscription screenshot generator is missing: {token}")
    # The harness has no network: the launch sync, the regulations check and
    # the sync watcher come out together, and the check's record is seeded, or
    # a capture races a failed fetch ("Couldn't check for new ODFW regulations
    # yet - will retry" was in the iPad Trip screenshot).
    require(
        '"    runInitialDataSync();\\n    checkRegulationsAnnual();\\n    startDailyOpenSyncWatcher();\\n"' in screenshot_script
        and 'localStorage.setItem("riseRegsCheck.v1"' in screenshot_script,
        "the screenshot harness no longer disables the March 1 regulations check and seeds a completed one",
    )
    # Every screenshot the generator writes: ten per device and the Pro screen
    # at each price on each device. All of them are sized here and hashed in
    # the manifest; it used to cover four of them.
    shot_names = sorted(set(re.findall(r'\["(\d\d-[a-z-]+)", "[a-z-]+"\]', screenshot_script)))
    require(len(shot_names) == 10, f"expected ten App Store shots in the generator, found {len(shot_names)}")
    device_sizes = {"iphone": (1242, 2688), "ipad": (2064, 2752)}
    expected_screenshots = {
        ROOT / f"app-store-screenshots/{device}/{name}.png": size
        for device, size in device_sizes.items()
        for name in shot_names
    }
    for device, size in device_sizes.items():
        for plan, price in (("monthly", "6.99"), ("annual", "49.99")):
            expected_screenshots[ROOT / f"app-store-screenshots/metadata/{device}-{plan}-subscription-{price}.png"] = size
    for path, expected in expected_screenshots.items():
        require(path.is_file(), f"missing screenshot: {path.relative_to(ROOT).as_posix()}")
        require(png_dimensions(path) == expected, f"unexpected screenshot dimensions: {path.relative_to(ROOT).as_posix()}")
    for product in products:
        require(
            ROOT / product["reviewScreenshot"] in expected_screenshots,
            f"the review screenshot for {product.get('productId')} is not one the generator produces",
        )
    require(SCREENSHOT_MANIFEST.is_file(), "screenshot freshness manifest is missing")
    manifest = json.loads(SCREENSHOT_MANIFEST.read_text(encoding="utf-8"))
    output_hashes = manifest.get("outputs", {})
    expected_names = {path.relative_to(ROOT).as_posix() for path in expected_screenshots}
    require(
        set(output_hashes) == expected_names,
        "the screenshot manifest does not list exactly the screenshots the generator produces: "
        f"missing {sorted(expected_names - set(output_hashes))[:4]}, unexpected {sorted(set(output_hashes) - expected_names)[:4]}",
    )
    if args.skip_screenshots:
        print("SKIP: screenshot freshness - the screenshots are NOT verified against this build; regenerate them with "
              "scripts/create-app-store-screenshots.mjs (macOS or Linux) before submitting")
    else:
        require(manifest.get("sourceSha256") == sha256(WEB), "the screenshots are stale relative to the app HTML")
        require(manifest.get("generatorSha256") == sha256(SCREENSHOT_SCRIPT), "the screenshots are stale relative to the generator")
        for path in expected_screenshots:
            relative = path.relative_to(ROOT).as_posix()
            require(output_hashes.get(relative) == sha256(path), f"stale or modified screenshot: {relative}")
        # Two shots that are the same image are one screenshot submitted twice
        # (07 and 08 were, byte for byte). The Pro shot is the annual review
        # screenshot by design.
        by_hash: dict[str, list[str]] = {}
        for relative, digest in output_hashes.items():
            if "/metadata/" not in relative:
                by_hash.setdefault(digest, []).append(relative)
        duplicates = [sorted(names) for names in by_hash.values() if len(names) > 1]
        require(not duplicates, f"App Store screenshots are identical images: {duplicates}")
        strays = sorted(
            path.relative_to(ROOT).as_posix()
            for directory in ("iphone", "ipad", "metadata")
            for path in (ROOT / "app-store-screenshots" / directory).glob("*.png")
            if path not in expected_screenshots
        )
        require(not strays, f"screenshots the generator does not produce would be uploaded with the rest: {', '.join(strays)}")

    # --- Catch-log durability -------------------------------------------------
    # The journal is the only irreplaceable data in the app. It must not be
    # capped, must not carry photo payloads in localStorage, and must be
    # mirrored outside WebKit's evictable storage.
    require(
        not re.search(r"(nextLogs|logs)\s*=\s*[^;]*\.slice\(0, 8\)", web),
        "the catch log is still truncated to eight entries",
    )
    require('postStoreMessage({ action: "saveLog"' in web, "the catch log is not mirrored to the app container")
    require('action: "savePhoto"' in web, "catch photos are not written to the app container")
    require("window.riseLogRestore" in web, "the catch log cannot be restored after a storage eviction")
    require("loggedAt: now.toISOString()" in web, "catch-log entries do not record a full timestamp")
    require("function exportLog()" in web, "the catch log cannot be exported")

    store_swift = STORE_SWIFT.read_text(encoding="utf-8")
    for token in ("applicationSupportDirectory", "isValidPhotoIdentifier", "func saveLog", "func loadLog"):
        require(token in store_swift, f"native catch-log storage is missing: {token}")
    require(
        "import UIKit" not in store_swift and "import WebKit" not in store_swift,
        "RiseStore must stay Foundation-only so it can be compiled and tested off-device",
    )
    scheme_swift = (ROOT / "ios/TheRise/TheRise/RisePhotoSchemeHandler.swift").read_text(encoding="utf-8")
    require("WKURLSchemeHandler" in scheme_swift, "the catch-photo scheme handler is missing")
    require("RisePhotoSchemeHandler.swift" in project, "RisePhotoSchemeHandler.swift is not in the Xcode target")
    # Every script message handler: registered once on the weak proxy, removed
    # once in deinit, and dispatched. "riseStore" anywhere in the file used to
    # pass with the registration line deleted.
    for handler in ("riseSubscription", "riseData", "riseStore", "riseChrome", "riseAlerts", "riseWatch", "riseLiveActivity"):
        require(
            swift.count(f'configuration.userContentController.add(messageProxy, name: "{handler}")') == 1,
            f"the {handler} message handler is not registered exactly once on the weak proxy",
        )
        require(
            swift.count(f'removeScriptMessageHandler(forName: "{handler}")') == 1,
            f"the {handler} message handler is not removed exactly once, so the controller leaks",
        )
    for handler in ("riseData", "riseStore", "riseChrome", "riseAlerts", "riseWatch", "riseLiveActivity"):
        require(f'message.name == "{handler}"' in swift, f"messages to {handler} are registered but never handled")
    require("RisePhotoSchemeHandler.scheme" in swift, "the catch-photo scheme handler is not registered")
    require("RiseStore.swift" in project, "RiseStore.swift is not in the Xcode target")

    # --- Subscription honesty -------------------------------------------------
    # Everything the paywall and the store listing claim has to exist in the app.
    require("let proAccessActive = false;" in web, "Pro access does not start locked")
    # Each gated panel is named. Counting `if (!proAccessActive)` anywhere let
    # one panel be un-gated as long as four others were not.
    pro_gates = {
        "flow history": "function flowHistoryPanel(water) {",
        "the rating breakdown": "function scoreBreakdownPanel(water) {",
        "Fish this plan": "function fishPlanPanel(water, compact = false) {",
        "the hatch ID assistant": "function hatchIdAssistantPanel() {",
        "Snap a bug": "function snapBugPanel() {",
    }
    for feature, signature in pro_gates.items():
        panel = without_comments(js_function(web, signature))
        gate = re.search(r"if \(!proAccessActive\) \{\s*return `", panel)
        require(gate is not None, f"{feature} is not gated on proAccessActive: {signature[9:-2]} has no locked return")
        require(
            "return `" not in panel[:gate.start()],
            f"{feature} returns its panel before it checks proAccessActive",
        )
    require(
        "if (!file || !proAccessActive) return;" in js_function(web, "async function loadSnapPhoto(file) {"),
        "Snap a bug loads a photo without Pro",
    )
    require(
        not re.search(r"stocking alerts|hatch alerts", web, re.IGNORECASE),
        "the app still advertises alerts it cannot send",
    )
    # What the listing says. The description and any other listing text, and
    # every subscription's names and description, against UNDELIVERED_CLAIMS.
    listing_texts = {"the App Store description": description}
    # testflight-what-to-test.txt is a note to testers, not the listing: it may
    # say what a build does not include yet. Only its length is checked.
    for extra in ("promotional-text.txt", "subtitle.txt", "keywords.txt", "whats-new.txt", "release-notes.txt",
                  "promo-options.md"):
        if (METADATA_DIR / extra).is_file():
            listing_texts[f"app-store-metadata/en-US/{extra}"] = (METADATA_DIR / extra).read_text(encoding="utf-8")
    group_name = subscription_metadata.get("subscriptionGroupLocalization", {}).get("name", "")
    listing_texts["the subscription group name"] = group_name
    subscription_labels = {"the subscription group name"}
    for product in products:
        for field in ("displayName", "description"):
            listing_texts[f"the {field} of {product.get('productId')}"] = product.get(field, "")
            subscription_labels.add(f"the {field} of {product.get('productId')}")
    watch_target_in_project = re.search(
        r"SDKROOT = watchos|WATCHOS_DEPLOYMENT_TARGET|product-type\.application\.watchapp", project
    ) is not None
    for label, text in listing_texts.items():
        claims = UNDELIVERED_CLAIMS + (SUBSCRIPTION_ONLY_CLAIMS if label in subscription_labels else ())
        for pattern, flags, why in claims:
            found = re.search(pattern, text, flags)
            require(found is None, f"{label} claims \"{found.group(0) if found else ''}\": {why}")
        watch_claim = re.search(WATCH_CLAIM, text, re.IGNORECASE)
        require(
            watch_claim is None or watch_target_in_project,
            f"{label} mentions \"{watch_claim.group(0) if watch_claim else ''}\" but the Watch target is not in "
            "TheRise.xcodeproj; the listing may name the Watch app only once it ships (docs/watch-app.md)",
        )

    # --- Alerts are free, local, and only what the app can deliver -------------
    # The store listing and the subscription descriptions above still must not
    # mention alerts: alerts are a free feature, so naming them in a Pro
    # description would sell something the angler already has. What the app
    # does claim has to exist natively: a registered bridge, a background task
    # iOS will actually run, and decision logic that can be tested off-device.
    pro_features_start = web.index("const PRO_FEATURES = [")
    pro_features_block = web[pro_features_start:web.index("];", pro_features_start)]
    require(
        not re.search(r"\balert|notif|planner|plan the week", pro_features_block, re.IGNORECASE),
        "the planner or alerts are listed as Pro features; both are free",
    )
    alerts_swift_path = ROOT / "ios/TheRise/TheRise/RiseAlerts.swift"
    require(alerts_swift_path.is_file(), "RiseAlerts.swift is missing")
    alerts_swift = alerts_swift_path.read_text(encoding="utf-8")
    require(
        "import UIKit" not in alerts_swift and "import UserNotifications" not in alerts_swift
        and "import BackgroundTasks" not in alerts_swift,
        "RiseAlerts must stay Foundation-only so its decisions can be tested off-device",
    )
    for name in ("RiseAlerts.swift", "RiseNotifications.swift"):
        require(f"{name} in Sources" in project, f"{name} is not in the target's Sources build phase")
    require(
        'add(messageProxy, name: "riseAlerts")' in swift
        and swift.count('removeScriptMessageHandler(forName: "riseAlerts")') == 1,
        "the riseAlerts handler is not registered and removed like the others",
    )
    flow_task = "com.mattbrown.therise.flowcheck"
    require(
        flow_task in plist.get("BGTaskSchedulerPermittedIdentifiers", []) and flow_task in alerts_swift,
        "the background flow check is not a permitted BGTaskScheduler identifier",
    )
    require("fetch" in plist.get("UIBackgroundModes", []), "background fetch is not enabled for the flow check")
    require(
        "RiseNotifications.registerBackgroundTasks()"
        in (ROOT / "ios/TheRise/TheRise/AppDelegate.swift").read_text(encoding="utf-8"),
        "the flow check is not registered at launch, so iOS will never run it",
    )
    require(
        'postAlertsMessage({ action: "setRules"' in web and "window.riseAlertsRestore" in web,
        "the page does not hand its alert rules to the container, or cannot take them back",
    )
    notifications_swift = (ROOT / "ios/TheRise/TheRise/RiseNotifications.swift").read_text(encoding="utf-8")
    require(
        "UNTimeIntervalNotificationTrigger" in notifications_swift
        and "UNCalendarNotificationTrigger" not in notifications_swift,
        "great-day notifications must fire on an instant (a time interval), not on calendar components that float with the device's time zone",
    )
    require(
        "alertsWork = Task" in swift and swift.count("await previous?.value") >= 3,
        "riseAlerts messages must run one after another on one serial task, or a schedule can read rules before setRules wrote them",
    )
    require(
        "The Rise does not send notifications" not in web,
        "the Pro screen still says the app sends no notifications",
    )

    # --- Apple Watch: useful with the phone left in the truck -----------------
    for artifact in ("TheRiseWatch.app in Embed Watch Content", "RiseOnWater.appex in Embed App Extensions",
                     "RiseWatchApp.swift in Sources", "RiseOnWaterLiveActivity.swift in Sources",
                     "RiseLiveActivityController.swift in Sources"):
        require(artifact in project, f"Missing native component {artifact}")
    require("RiseLiveActivityController.shared.handle(message.body)" in swift, "Missing Live Activity dispatch")
    watch_models_path = ROOT / "ios/TheRise/TheRise/RiseWatchModels.swift"
    require(watch_models_path.is_file(), "RiseWatchModels.swift is missing")
    watch_models = watch_models_path.read_text(encoding="utf-8")
    watch_model_imports = set(re.findall(r"^\s*import\s+(\w+)", watch_models, re.MULTILINE))
    require(
        watch_model_imports == {"Foundation"},
        f"RiseWatchModels must stay Foundation-only: it is compiled into the Watch target and the native tests (imports {sorted(watch_model_imports)})",
    )
    for name in ("RiseWatchModels.swift", "RiseWatchBridge.swift"):
        require(f"{name} in Sources" in project, f"{name} is not in the target's Sources build phase")
    require(
        'add(messageProxy, name: "riseWatch")' in swift
        and swift.count('removeScriptMessageHandler(forName: "riseWatch")') == 1,
        "the riseWatch handler is not registered and removed like the others",
    )
    require(
        "RiseWatchBridge.shared.activate()" in (ROOT / "ios/TheRise/TheRise/AppDelegate.swift").read_text(encoding="utf-8"),
        "WatchConnectivity is not activated at launch, so a Watch catch delivered before the page loads has nowhere to land",
    )
    require(
        "RiseWatchBridge.shared.pageDidFinishLoading(self)" in swift,
        "held Watch catches are not handed to the page when it loads",
    )
    watch_bridge = (ROOT / "ios/TheRise/TheRise/RiseWatchBridge.swift").read_text(encoding="utf-8")
    require(
        "queue.sync" in watch_bridge and "persistIncoming(incoming)" in watch_bridge and "confirmSaved" in watch_bridge,
        "the iPhone does not write a Watch catch to disk before handing it on, or deletes it without the page's acknowledgement",
    )
    require(
        "RiseWatchModels.swift" in STORE_TESTS.read_text(encoding="utf-8"),
        "the native tests do not compile RiseWatchModels.swift",
    )
    watch_dir = ROOT / "ios/TheRiseWatch/TheRiseWatch Watch App"
    for name in (
        "RiseWatchApp.swift",
        "RiseWatchModel.swift",
        "RiseWatchConnector.swift",
        "RiseWatchLocator.swift",
        "RiseWatchLiveFetch.swift",
        "RiseWatchViews.swift",
        "Info.plist",
        "PrivacyInfo.xcprivacy",
        "Assets.xcassets/AppIcon.appiconset/Contents.json",
    ):
        require((watch_dir / name).is_file(), f"Watch app source is missing: {name}")
    with (watch_dir / "Info.plist").open("rb") as handle:
        watch_plist = plistlib.load(handle)
    require(
        watch_plist.get("WKCompanionAppBundleIdentifier") == "com.mattbrown.therise",
        "the Watch app does not name the iPhone app as its companion",
    )
    watch_location_purpose = str(watch_plist.get("NSLocationWhenInUseUsageDescription", ""))
    require(
        "location" in watch_location_purpose.lower() and "which water am i on" in watch_location_purpose.lower(),
        "the Watch app asks for location without a usage description that names \"Which water am I on?\"",
    )
    # The Watch string does say "only", and may while it is true: one caller.
    watch_model_swift = (watch_dir / "RiseWatchModel.swift").read_text(encoding="utf-8")
    watch_sources = "".join(path.read_text(encoding="utf-8") for path in sorted(watch_dir.glob("*.swift")))
    require(
        re.search(r"\bonly\b", watch_location_purpose, re.IGNORECASE) is None
        or (watch_sources.count("locator.currentLocation()") == 1 and "func locate() async {" in watch_model_swift),
        "the Watch app's location purpose string says \"only\" but location is now read in more than one place",
    )
    require((ROOT / "docs/watch-app.md").is_file(), "docs/watch-app.md, the Xcode steps for the Watch target, is missing")
    require(
        "window.riseWatchCatches" in web and 'postWatchMessage({ action: "catchesSaved", ids })' in web,
        "the page cannot take Watch catches, or never acknowledges them",
    )
    require(
        "if (added.length && !setLogs(next))" in web,
        "Watch catches can be acknowledged without a confirmed journal write",
    )
    require(
        "rememberWatchAckedIds(ids)" in web and "acked.has(entry.watchId)" in web
        and '"watch-acked-ids.json"' in watch_bridge and "RiseWatchInbox.split(incoming" in watch_bridge,
        "a Watch catch deleted on the phone can come back when it is delivered again",
    )
    require(
        "regulation: watchPackRegulation(water, now)" in web and "access: watchPackAccess(water, now)" in web
        and "if (watchPackSyncing()) return false;" in web,
        "the Watch pack does not carry the ODFW season and snow access, or is posted mid-sync",
    )
    watch_views = (watch_dir / "RiseWatchViews.swift").read_text(encoding="utf-8")
    details_view = watch_views[watch_views.index("struct RiseCatchDetailsView"):]
    require(
        "onDismiss:" in watch_views and ".onDisappear" not in details_view,
        "the Watch details sheet seals its catch from onDisappear, which fires when Next swaps the steps",
    )
    require(
        "RiseWatchBridge.shared.appDidBecomeActive()" in (ROOT / "ios/TheRise/TheRise/AppDelegate.swift").read_text(encoding="utf-8"),
        "held Watch catches are not offered again when the app returns to the foreground",
    )

    # --- The planner is forecast and season, never invented water ------------
    planner_start = web.index("function plannerDayScore(")
    planner_score = web[planner_start:web.index("function plannerWindPhrase(", planner_start)]
    require(
        "usableReport" not in planner_score and "usgs" not in planner_score and "liveReports" not in planner_score,
        "a future day is scored on today's gauge reading",
    )
    require(
        "SEASONAL_ACCESS_CLOSURES" in web and "https://www.tripcheck.com/" in web
        and "Typically snowed in - check ODOT TripCheck / USFS" in web,
        "typically snowed-in days are scored as fishable or no longer point at TripCheck",
    )

    # Snap a bug has no image classifier and no server. The photo is a
    # reference the angler samples and compares against, and the panel has to
    # say so; every bug needs a row in the trait table or it can never match.
    require(
        "does not recognise bugs from a photo" in web,
        "Snap a bug no longer says the photo is not recognised",
    )
    require(
        "const BUG_SNAP_TRAITS = {" in web and "function bugsMissingSnapTraits()" in web,
        "Snap a bug has lost its per-bug trait table or its coverage check",
    )

    # --- Data honesty ---------------------------------------------------------
    require("demo cache" not in web, "fabricated cache timestamps are still shown as live data")
    require("function valueProvenance(" in web, "displayed readings do not report their origin")
    js_function(web, "function waterDataNotice(water) {")
    water_detail = without_comments(js_function(web, "function waterAccordionDetail(water) {"))
    require(
        "const notice = waterDataNotice(water);" in water_detail
        and '${notice ? `<div class="data-provenance-notice">${notice}</div>` : ""}' in water_detail,
        "waters without a live feed are not labelled: the water card no longer renders waterDataNotice",
    )

    # --- Recommendation inputs ------------------------------------------------
    # Read in fishScore itself. "flowScoreAdjustment(water)" anywhere matched
    # the function's own definition, and the season and time-of-day terms could
    # be deleted from the score with every rule here still passing.
    require("function parseSeasonMonths(" in web, "hatch seasons are still decorative text")
    fish_score = without_comments(js_function(web, "function fishScore(water) {"))
    for term, message in (
        (r"score \+= \(seasonFitFor\(water\) - \.5\) \* [\d.]+;", "the score ignores what is in season"),
        (r"score \+= \(timeOfDayFit\(water\) - \.5\) \* [\d.]+;", "the score ignores the time of day"),
        (r"score \+= flowScoreAdjustment\(water\);", "the score ignores flow"),
    ):
        require(re.search(term, fish_score) is not None, f"{message}: fishScore has no such term")
    require(
        "hatchSeasonFit(hatch, month)" in without_comments(js_function(web, "function seasonFitFor(water, month = currentMonth()) {")),
        "seasonFitFor no longer reads each hatch's season for the month",
    )
    require(
        "const hour = currentHour();" in without_comments(js_function(web, "function timeOfDayFit(water) {")),
        "timeOfDayFit no longer reads the hour on Oregon's clock",
    )

    # --- Single source of truth for coordinates -------------------------------
    live_sources_block = web[web.index("const liveSources = {"):web.index("const waterCoordinates = {")]
    require(
        "lat:" not in live_sources_block and "lon:" not in live_sources_block,
        "liveSources holds a second copy of the coordinates it must read from waterCoordinates",
    )

    # --- Shipping language ----------------------------------------------------
    # An app that calls itself a prototype or a demo is a guideline 2.2
    # rejection, and every water's Regulations line used to read "Demo only".
    for label, text in (("app HTML", web), ("bundled app HTML", BUNDLED_WEB.read_text(encoding="utf-8"))):
        require("prototype" not in text.lower(), f"{label} still calls the app a prototype")
        require("demo" not in text.lower(), f"{label} still calls the app a demo")
    require(
        "<title>The Rise - Central Oregon Fly Fishing</title>" in web,
        "the window title is not a shipping title",
    )

    # --- ODFW regulations ------------------------------------------------------
    # Every water carries a sourced ODFW summary with the date it was checked.
    # A wrong regulation can get an angler ticketed, so a summary more than
    # about 13 months old blocks a release until every water is re-verified
    # against the current booklet (README, "Fishing regulations").
    seed_block = web[web.index("const waterSeed = ["):web.index("const waters = waterSeed.map")]
    seed_ids = re.findall(r'^\s*\["([a-z0-9-]+)", ', seed_block, re.MULTILINE)
    require(len(seed_ids) > 0, "could not read the water ids from waterSeed")
    regs_start = web.index("const ODFW_REGULATIONS = {")
    regs_block = web[regs_start:web.index("\n    };\n", regs_start)]
    regs_ids = re.findall(r'^      "?([a-z0-9-]+)"?: odfw', regs_block, re.MULTILINE)
    missing_regs = sorted(set(seed_ids) - set(regs_ids))
    require(not missing_regs, f"waters with no ODFW_REGULATIONS entry: {', '.join(missing_regs)}")
    require(len(regs_ids) == len(set(regs_ids)), "ODFW_REGULATIONS lists a water twice")
    meta_block = web[web.index("const ODFW_REGULATIONS_META = {"):regs_start]
    year_match = re.search(r"^      year: (\d{4}),$", meta_block, re.MULTILINE)
    checked_dates = re.findall(r'checked: "(\d{4}-\d{2}-\d{2})"', meta_block + regs_block)
    require(year_match is not None, "ODFW_REGULATIONS_META has no regulation year")
    require(bool(checked_dates), "ODFW_REGULATIONS_META has no checked date")
    oldest_checked = min(date.fromisoformat(value) for value in checked_dates)
    today = pacific_today()
    regs_age_days = (today - oldest_checked).days
    require(
        regs_age_days <= 396,
        f"ODFW regulations were last checked {oldest_checked.isoformat()} ({regs_age_days} days ago, over 13 months). "
        "Stale regulations block a release: re-verify every water in ODFW_REGULATIONS against the current ODFW booklet, "
        "update docs/odfw-regulations-<year>.md, and set the new year and checked date.",
    )
    # The 13-month rule alone let a build ship from Jan 1 to mid-December of the
    # next year while regulationsStaleness() told every user, on every water,
    # that its summary was out of date. A new booklet takes effect Jan 1.
    regs_year = int(year_match.group(1))
    regs_year_stale = today.year > regs_year
    require(
        not regs_year_stale or args.allow_stale_regulations,
        f"regulations summary is for {regs_year}; re-verify ODFW_REGULATIONS for {today.year} "
        f"(read every water against the {today.year} booklet, write docs/odfw-regulations-{today.year}.md, set the new "
        "year and checked date). A build shipped now would tell every angler its regulations are out of date. "
        "Pass --allow-stale-regulations to accept that.",
    )
    for source in re.findall(r'source: "([^"]+)"', regs_block):
        require(
            re.match(r"^https://(www\.)?(myodfw\.com|eregulations\.com)/", source) is not None,
            f"ODFW regulation source is not on myodfw.com or eregulations.com: {source}",
        )
    require("async function runRegulationsAnnualCheck(" in web, "the March 1 ODFW regulations check is missing")
    require('const REGS_CHECK_KEY = "riseRegsCheck.v1";' in web, "the regulations check has no storage key")
    require(
        re.search(r'const REGS_CHECK_URL = "https://(www\.)?myodfw\.com/', web) is not None,
        "the regulations check must fetch a myodfw.com page (already on the native allow-list)",
    )
    require("checkRegulationsAnnual();" in web, "the regulations check is never triggered")
    require((ROOT / "docs/odfw-regulations-2026.md").is_file() or any((ROOT / "docs").glob("odfw-regulations-*.md")),
            "the ODFW regulations research notes are missing from docs/")

    # --- Event binding --------------------------------------------------------
    # bindDynamic() attached a listener to every matching element on every
    # render, so one Delete tap deleted several catches. Handlers are delegated
    # once now, and nothing may reintroduce per-render binding.
    require(
        not re.search(r"^\s*bindDynamic\(\);", web, re.MULTILINE),
        "bindDynamic() is back; handlers must be delegated once, not bound per render",
    )
    require("function bindDelegatedEvents()" in web, "the delegated event binder is missing")
    require(
        len(re.findall(r"bindDelegatedEvents\(\);", web)) == 1,
        "the delegated event binder must be called exactly once",
    )

    # --- Escaping -------------------------------------------------------------
    # Catch-log text reached innerHTML raw: a quote truncated a fly name, a "<"
    # swallowed a note, and script in a note ran inside the WebView.
    require("function esc(value)" in web, "the HTML escaping helper is missing")
    require("function safeText(value" in web, "the network-text sanitiser is missing")
    # The real journal card: the template renderLog maps the angler's entries
    # through. `esc(entry.notes)` anywhere in the file was satisfied by the
    # example cards and the regulations block with the real card unescaped.
    card_start = render_log.find("logs.slice(0, logVisibleCount).map((entry, index) => `")
    require(card_start >= 0, "could not find the journal card template in renderLog")
    card_end = render_log.find('`).join("")', card_start)
    require(card_end > card_start, "could not find the end of the journal card template")
    journal_card = render_log[card_start:card_end]
    for field, escaped in (
        ("fish", r"esc\(entry\.fish\b[^)]*\)"),
        ("waterName", r"esc\(entry\.waterName\)"),
        ("fly", r"esc\(entry\.fly\)"),
        ("length", r"esc\(entry\.length\)"),
        ("notes", r"esc\(entry\.notes\)"),
        ("date", r"esc\(formatLogDate\(entry\)\)"),
        ("time", r"esc\(entry\.time\b[^)]*\)"),
    ):
        require(
            re.search(escaped, journal_card) is not None,
            f"the journal card does not escape the catch's {field} before it reaches innerHTML",
        )
    # And nothing the angler typed is written out beside the escaped copy.
    raw_card = without_calls(journal_card, ("esc", "attr"))
    raw_output = re.search(r"\$\{\s*(?:entry\.\w+|formatLogDate\(entry\))\s*(?:\|\|[^}?]*)?\}", raw_card)
    require(
        raw_output is None,
        f"the journal card writes {raw_output.group(0) if raw_output else ''} into innerHTML without esc() or attr()",
    )
    require(
        re.search(r"forecast: safeText\(period\?\.shortForecast, \d+\)", web) is not None,
        "the NWS forecast string reaches the app unsanitised",
    )

    # --- Third-party reports --------------------------------------------------
    # Reselling a fly shop's read inside a paid subscription is their terms of
    # service and Apple 5.2. The shops are linked, never fetched.
    intel_block = web[web.index("const localIntelSources = ["): web.index("const referenceLinks = [")]
    for host in ("confluenceflyshop", "flyfishersplace", "deschutescamp", "deschutesriveralliance"):
        require(
            host not in intel_block,
            f"{host} is being scraped again; commercial and third-party reports are link-only",
        )
    require("fallback:" not in intel_block, "fallback prose is back; an unreadable source must contribute nothing")
    require(
        "if (!source.readable) return null;" in web,
        "extraction no longer refuses unreadable sources",
    )
    allowed_hosts_block = SWIFT.read_text(encoding="utf-8")
    # The guard expression, to its `else`. `allowedFetchHosts` anywhere passed
    # with `|| true` appended to the test, and with a host added to the list.
    hosts_literal = re.search(r"private static let allowedFetchHosts: Set<String> = \[(.*?)\]", allowed_hosts_block, re.DOTALL)
    require(hosts_literal is not None, "the native fetch bridge has no host allowlist")
    allowed_fetch_hosts = set(re.findall(r'"([^"]+)"', hosts_literal.group(1)))
    require(
        allowed_fetch_hosts == {"waterservices.usgs.gov", "apps.wrd.state.or.us", "api.weather.gov", "myodfw.com", "www.myodfw.com"},
        f"the native fetch allowlist changed ({sorted(allowed_fetch_hosts)}); a new host is a new data source and needs "
        "the privacy policy, the README and this rule updated with it",
    )
    require(
        re.search(
            r"let url = URL\(string: urlString\),\s*RiseWatchValidation\.isAllowedFetchURL\(url, hosts: Self\.allowedFetchHosts\) else \{",
            allowed_hosts_block,
        ) is not None,
        "the native fetch bridge does not refuse a URL off its allowlist (the guard must end at isAllowedFetchURL(...) else)",
    )
    require(
        re.search(
            r"let allowed = RiseWatchValidation\.isAllowedFetchURL\(request\.url, hosts: allowedHosts\)\n\s*completionHandler\(allowed \? request : nil\)",
            allowed_hosts_block,
        ) is not None,
        "the redirect guard does not refuse a redirect off the allowlist",
    )
    watch_models_swift = (ROOT / "ios/TheRise/TheRise/RiseWatchModels.swift").read_text(encoding="utf-8")
    watch_fetch_swift = (ROOT / "ios/TheRiseWatch/TheRiseWatch Watch App/RiseWatchLiveFetch.swift").read_text(encoding="utf-8")
    require(
        "willPerformHTTPRedirection" in allowed_hosts_block
        and "data(for: request, delegate: redirectGuard)" in allowed_hosts_block
        and "isAllowedFetchURL(request.url, hosts: allowedHosts)" in allowed_hosts_block,
        "the native fetch bridge follows redirects off its allowlist: every bridge request needs the redirect guard",
    )
    require(
        "willPerformHTTPRedirection" in watch_fetch_swift
        and "delegate: RiseWatchRedirectGuard()" in watch_fetch_swift,
        "the Watch's USGS read follows redirects to any host",
    )
    require(
        "url.port == nil || url.port == 443" in watch_models_swift and "url.user == nil" in watch_models_swift,
        "the native fetch rule no longer refuses another port or credentials in the URL",
    )
    fetch_rule = re.search(r"static func isAllowedFetchURL\(_ url: URL\?, hosts: Set<String>\) -> Bool \{.*?\n    \}\n", watch_models_swift, re.DOTALL)
    require(fetch_rule is not None, "RiseWatchValidation.isAllowedFetchURL is missing")
    require(
        re.search(
            r'guard let url = url,\s*url\.scheme\?\.lowercased\(\) == "https",\s*url\.user == nil, url\.password == nil,\s*'
            r"url\.port == nil \|\| url\.port == 443,\s*let host = url\.host\?\.lowercased\(\),\s*hosts\.contains\(host\) else \{\s*return false\s*\}\s*return true",
            fetch_rule.group(0),
        ) is not None,
        "the native fetch rule changed: it must require https, no credentials, the default port and a listed host, and nothing else may let a URL through",
    )
    require(
        "RiseScriptMessageProxy" in allowed_hosts_block,
        "script message handlers are registered without the weak proxy; deinit will never run",
    )

    # --- Request volume -------------------------------------------------------
    require("NWS_GRID_CACHE_KEY" in web, "the NWS grid lookup is not cached")
    require("nwsRequestChain" in web, "weather requests are not serialised")
    require("function watersForBulkSync()" in web, "a sync still covers every water")

    # --- iPad layout ----------------------------------------------------------
    # The app ships to iPad. It used to draw a simulated 430px phone at every
    # viewport wider than 600px, and the screenshot harness overrode the shell
    # only for captures, so Apple reviewed a layout no device could render.
    require(
        "@media (min-width: 700px)" in web,
        "the tablet layout is gone; iPad would fall back to the phone layout",
    )
    require(
        "0 0 0 10px #0d0d0c" not in web,
        "the simulated device bezel is back in a shipping build",
    )
    screenshot_generator = SCREENSHOT_SCRIPT.read_text(encoding="utf-8")
    # The harness's stylesheet, rule by rule. Looking for "screenshot-ipad ."
    # missed `html.screenshot-ipad body {`, `html.screenshot-ipad>.app-shell {`
    # and any layout hung on html.screenshot-mode instead.
    require(
        screenshot_generator.count("<style") == 1
        and not re.search(r'createElement\("style"\)|insertRule|adoptedStyleSheets|\.cssText', screenshot_generator),
        "the screenshot harness adds styles outside its one <style> block",
    )
    harness_css = re.search(r'<style id="app-store-screenshot-css">(.*?)</style>', screenshot_generator, re.DOTALL)
    require(harness_css is not None, "the screenshot harness stylesheet is missing")
    harness_rules = re.findall(r"([^{}]+)\{([^{}]*)\}", re.sub(r"/\*.*?\*/", "", harness_css.group(1), flags=re.DOTALL))
    require(bool(harness_rules), "the screenshot harness stylesheet has no rules; this check is reading nothing")
    # Everything the harness may style: stop motion, drop the page chrome a
    # browser window adds, and make <main> the scroller at the capture size.
    # No grid, flex, column, font or spacing rule: layout is the app's.
    motion = {"animation", "transition", "scroll-behavior"}
    allowed_harness_styles = {
        "html.screenshot-mode": motion | {"width", "min-height", "margin", "padding", "display", "place-items", "overflow", "background"},
        "html.screenshot-mode body": motion | {"width", "min-height", "margin", "padding", "display", "place-items", "overflow", "background"},
        "html.screenshot-mode *": motion,
        "html.screenshot-mode *::before": motion,
        "html.screenshot-mode *::after": motion,
        "html.screenshot-mode .app-shell": {"width", "height", "min-height", "border-radius", "box-shadow", "overflow", "background"},
        "html.screenshot-mode main": {"height", "overflow-y"},
        "html.screenshot-mode .footer-tabs": {"position", "left", "right", "bottom"},
    }
    for selectors, declarations in harness_rules:
        properties = {item.split(":", 1)[0].strip() for item in declarations.split(";") if item.strip()}
        for selector in (" ".join(part.split()) for part in selectors.split(",")):
            require(
                "screenshot-ipad" not in selector and "screenshot-iphone" not in selector,
                f"the screenshot harness is injecting a device layout again ({selector}); the app must own its own layout",
            )
            require(
                selector in allowed_harness_styles,
                f"the screenshot harness styles `{selector}`, which is not on the allow-list; if a capture looks wrong, fix the app",
            )
            extra = sorted(properties - allowed_harness_styles[selector])
            require(
                not extra,
                f"the screenshot harness sets {', '.join(extra)} on `{selector}`; the harness may stop motion and size the "
                "scroller, never lay the app out",
            )
    require(
        re.search(r"\.screenshot-ipad[^{};\n]*\{", re.sub(r"/\*.*?\*/", "", screenshot_generator, flags=re.DOTALL)) is None,
        "the screenshot harness is injecting an iPad layout again; the app must own its own layout",
    )

    # --- No invented history --------------------------------------------------
    # A fresh install used to report 34 fish over 11 trips from three demo
    # catches, then persist those catches the first time anything was saved.
    require(
        "const exampleLogs = [" in web and "sampleLogs" not in web,
        "demo catches are back in the journal's data path",
    )
    require(
        "logCache = readLogsFromStorage() || [];" in web,
        "getLogs() no longer returns the user's own journal and only that",
    )
    require(
        not re.search(r"saved \? .*: (34|11)\b", web),
        "the catch journal is showing hardcoded fish or trip counts again",
    )

    # --- A failed sync must report failure -------------------------------------
    require(
        "if (!usgs && !nws) {" in web,
        "a report with no payload can be cached as ready again",
    )
    require(
        "if (mode === \"daily-open\" && anySucceeded) markDailyOpenSyncComplete();" in web,
        "a failed daily-open sync can mark the day complete again and block every retry",
    )

    # --- Alias table ----------------------------------------------------------
    # Three keys were written with spaces where the ids use hyphens, which
    # switched local-report matching off on the Deschutes.
    alias_block = web[web.index("const waterAliasMap = {"): web.index("const waterAliasExclusions = {")]
    require(
        not re.search(r'^\s*"[a-z]+ [a-z]', alias_block, re.MULTILINE),
        "an alias key contains a space; water ids are hyphenated and the key would be dead code",
    )
    require(
        "function waterMentionSpans(" in web,
        "report attribution is back to first-substring-wins; a reservoir report can land on a tailwater",
    )
    require(
        "let boost = 0;" in web,
        "a source earns a score boost again just for naming the water",
    )

    # --- Journal integrity ----------------------------------------------------
    require(
        "current.length >= parsed.length" not in web,
        "the container backup compares row counts again and can delete real catches",
    )
    require(
        "function scrollAppToTop()" in web,
        "tab switching scrolls the document again, which is not the app's scroller",
    )
    require(
        "function loggedReadingLabel(" in web and '"Flow source"' in web,
        "logged readings are displayed and exported without saying where they came from",
    )

    # --- Readings age out -----------------------------------------------------
    # A cached report was hydrated "ready" forever and labelled "measured" at
    # any age, so a July gauge reading was a September measurement.
    require(
        "function reportFreshness(" in web and "READING_EXPIRY_HOURS" in web,
        "cached readings do not age; a months-old number can be shown as measured again",
    )
    require(
        'reportFreshness(report) === "expired"' in web,
        "an expired report is not excluded from the displayed reading",
    )
    location_expiry = re.search(r"const LOCATION_EXPIRY_HOURS = (\d+);", web)
    read_location = without_comments(js_function(web, "function readUserLocation() {"))
    require(
        location_expiry is not None and 1 <= int(location_expiry.group(1)) <= 24
        and re.search(
            # Further `||` reasons to discard are fine; an `&&` could keep an old one.
            r"if \(age === null \|\| age > LOCATION_EXPIRY_HOURS(?: \|\| [^&\n]*?)?\) \{\s*localStorage\.removeItem\(USER_LOCATION_KEY\);\s*return null;",
            read_location,
        ) is not None,
        "a saved location is used forever again, whatever its age: readUserLocation must drop one older than LOCATION_EXPIRY_HOURS",
    )

    # --- The journal records the moment, not the edit -------------------------
    require(
        "const preservedReadings = {}" in web,
        "editing a catch rewrites its flow and temperature with today's values again",
    )
    save_log_entry = without_comments(js_function(web, "async function saveLogEntry(logForm) {"))
    require(
        "let logSaveInFlight = false;" in web
        and re.search(r"async function saveLogEntry\(logForm\) \{\s*if \(logSaveInFlight\) return;\s*logSaveInFlight = true;", save_log_entry) is not None
        and re.search(r"finally \{\s*logSaveInFlight = false;", save_log_entry) is not None,
        "the save path is re-entrant again; a double-tap writes the catch twice (saveLogEntry must return while a save is in flight)",
    )
    require(
        "if (photoToDelete) deleteStoredPhoto(photoToDelete);" in web,
        "the old catch photo is deleted before the journal write succeeds again",
    )

    # --- Report parsing -------------------------------------------------------
    require(
        "function passageClauses(" in web and "NEGATION_TERMS" in web,
        "the report parser cannot read a negative again",
    )
    require(
        "WEATHER_MARKERS" in web,
        "forecast text is read as a water report again",
    )

    # --- Search field ---------------------------------------------------------
    require(
        'value="${attr(waterQuery)}"' in web,
        "the water search field interpolates the query unescaped again",
    )
    require(
        "function renderWaterResults(" in web,
        "typing rebuilds the whole Waters screen again, replacing the focused field",
    )

    app_delegate = (ROOT / "ios/TheRise/TheRise/AppDelegate.swift").read_text(encoding="utf-8")
    require(
        "#if DEBUG" in app_delegate and "Purchases.logLevel = .warn" in app_delegate,
        "a shipping build logs purchase traffic to the device console again",
    )

    # --- Screen reachability --------------------------------------------------
    # The knots screen shipped for eleven builds rendered on every launch with
    # nothing anywhere that could open it, while the review notes told Apple it
    # was there. A screen the reviewer cannot reach is a 2.1 rejection, so every
    # section must be openable from a tab or a jump, and the knots feature —
    # scrapped by Matt on 2026-09-01 — must be gone from the app and the
    # metadata rather than merely unreachable.
    sections = set(re.findall(r'<section id="([a-z-]+)" class="view', web))
    reachable = set(re.findall(r'data-tab="([a-z-]+)"', web)) | set(
        re.findall(r'data-tab-jump="([a-z-]+)"', web)
    )
    require(bool(sections), "no app screens found; the section markup changed shape")
    unreachable = sorted(sections - reachable)
    require(not unreachable, f"screens the user cannot open: {', '.join(unreachable)}")
    require(
        not (reachable - sections),
        f"tabs pointing at screens that do not exist: {', '.join(sorted(reachable - sections))}",
    )
    knot_sources = {
        "the-rise-app.html": web,
        "review-notes.txt": REVIEW_NOTES.read_text(encoding="utf-8"),
        "description.txt": APP_DESCRIPTION.read_text(encoding="utf-8"),
        "create-app-store-screenshots.mjs": SCREENSHOT_SCRIPT.read_text(encoding="utf-8"),
        "test-app-dom.mjs": APP_DOM_TESTS.read_text(encoding="utf-8"),
        "test-app-logic.mjs": APP_LOGIC_TESTS.read_text(encoding="utf-8"),
    }
    for name, text in knot_sources.items():
        require("knot" not in text.lower(), f"the scrapped knots feature is back in {name}")

    # --- Round five -----------------------------------------------------------
    # "Unavailable" and "Loading..." rendered in the 52px price face pushed the
    # Pro hero past the right edge of a 390pt iPhone and clipped Restore
    # Purchases and the subscription disclosure with it. Only a real localized
    # price gets the big face.
    require(
        ".price.price-pending strong" in web,
        "a non-price price state renders in the full-size price face again",
    )
    require(
        'class="price ${priceReady ? "" : "price-pending"}"' in web,
        "the Pro price no longer marks itself as pending when there is no price",
    )

    # Deriving the Waters list must not change the angler's selection. Typing a
    # search term used to reassign activeWater to the top result, moving a
    # planned trip onto a water the angler never picked.
    search_state_start = web.index("function watersSearchState(")
    search_state_end = web.index("function watersHeadlineMarkup(", search_state_start)
    require(
        "activeWater =" not in web[search_state_start:search_state_end],
        "rendering the Waters list reassigns the selected water again",
    )

    # "There is no caddis, mayfly, or stonefly activity" splits on the commas,
    # and only the first fragment carries the "no". The tail fragments inherit
    # the negation; a fragment with a verb of its own does not.
    require(
        "FINITE_VERB_MARKERS" in web and "isListContinuation" in web,
        "a negated list is only negated in its first item again",
    )

    # The in-memory journal must not advance past a write that failed. It used
    # to be assigned first, so a catch the app had just said it could not save
    # stayed on screen for the session and vanished at next launch.
    set_logs_start = web.index("function setLogs(")
    set_logs_end = web.index("function parseLogPayload(", set_logs_start)
    set_logs = web[set_logs_start:set_logs_end]
    require(
        "if (persisted) logCache = logs;" in set_logs,
        "the journal cache advances before the write is known to have landed",
    )
    require(
        set_logs.index("logCache = logs") > set_logs.index("localStorage.setItem"),
        "the journal cache is still assigned ahead of the write attempt",
    )
    require(
        "nextLogs = logs.map((item, itemIndex) =>" in web,
        "an edit is written into the live cache array again instead of a new one",
    )

    # --- Round six ------------------------------------------------------------
    # Season and time of day were read off the device clock, so the same
    # Central Oregon river at the same instant scored 9.2 on a phone in Bend and
    # 8.4 on a phone in Tokyo. Every water in the app is in one time zone and
    # everything the app says about "now" is measured on it.
    require(
        'const APP_TIME_ZONE = "America/Los_Angeles";' in web,
        "the app no longer pins its clock to the water's time zone",
    )
    for helper in ("zonedParts(", "zonedDateLabel(", "zonedTimeLabel("):
        require(helper in web, f"missing the water's-clock helper {helper}")
    require(
        "return zonedParts().month;" in web and "return zonedParts().hour;" in web,
        "season or time-of-day scoring reads the device clock again",
    )
    require(
        "new Date().getHours()" not in web and "new Date().getMonth()" not in web,
        "the device clock is being read for something the water's clock decides",
    )

    # A screen that renders past the right edge of the phone. 320pt is a real
    # supported width: an iPhone SE or mini with Display Zoom turned on.
    require(
        ".trip-hero > div:first-child" in web and "flex: 1 1 180px" in web,
        "the Trip hero cannot shrink to a 320pt screen again",
    )
    require(
        ".catch-card,\n    .catch-card * {" in web,
        "journal text can push the Log screen wider than the phone again",
    )

    # The rating breakdown is one of four advertised subscription unlocks and
    # the only affordance was an unlabelled score circle, while the review notes
    # sent the reviewer looking for the words "Why this rating".
    require(
        "<em>Why this rating?</em>" in web,
        "the rating breakdown has no visible label again",
    )
    require(
        "tap the rating circle" in notes,
        "the review notes point the reviewer at a control that is not labelled that way",
    )

    # Flow history held one point per day, so a subscriber on their first day -
    # which includes App Review - saw a panel that said it had nothing to show.
    require(
        "1 reading recorded on this device" in web,
        "a recorded gauge reading is reported as nothing to show again",
    )
    require(
        "One reading recorded so far." not in web,
        "the empty-sounding single-reading copy is back",
    )

    # A shipping build must not describe itself as a mockup, and must not ask
    # the device for a file that has never existed.
    for word in ("mockup", "prototype", "demo only"):
        require(word not in web.lower(), f"a shipping build calls itself a {word}")
    # Every artwork path the app names, in the repository and in the bundle.
    # The old pattern only matched url("....png"); the app has none - its 46
    # plates are `plate: "bug-plates/..."` strings - so the loop ran over
    # nothing and "every referenced asset exists" printed regardless.
    require(
        not re.search(r"[\"'(]the-rise-river\.png", web),
        "the app references an image that is not in the repository and is gitignored",
    )
    bundle_dir = BUNDLED_WEB.parent
    referenced = sorted(set(re.findall(r"""["'(]((?:bug|fly)-plates/[^"'()\s?#]+)""", web)))
    require(
        len(referenced) >= 10,
        f"found only {len(referenced)} bug-plates/ or fly-plates/ paths in the app; the artwork references changed shape "
        "and this check is reading nothing",
    )
    for asset in referenced:
        require(
            re.fullmatch(r"(?:bug|fly)-plates/[A-Za-z0-9._-]+\.png", asset) is not None,
            f"unexpected artwork path in the app: {asset}",
        )
        require((ROOT / asset).is_file(), f"the app references a missing asset: {asset}")
        require(
            (bundle_dir / asset).is_file(),
            f"the app references an asset that is not in the iOS bundle: {(bundle_dir / asset).relative_to(ROOT).as_posix()}",
        )
    other_images = sorted(set(re.findall(r"""url\(["']?(?!data:)([^"')]+\.(?:png|jpe?g|webp|svg|gif))""", web)) - set(referenced))
    require(
        not other_images,
        f"the app references images outside bug-plates/ and fly-plates/, which nothing bundles: {', '.join(other_images)}",
    )
    # The bundle carries its own copy of both directories. A plate redrawn in
    # one and not the other ships the old artwork, or none.
    for plates in ("bug-plates", "fly-plates"):
        def plate_hashes(directory: Path) -> dict[str, str]:
            return {path.name: sha256(path) for path in sorted(directory.iterdir()) if path.is_file() and not path.name.startswith(".")}
        require((ROOT / plates).is_dir() and (bundle_dir / plates).is_dir(), f"{plates}/ is missing from the repository or the iOS bundle")
        root_plates = plate_hashes(ROOT / plates)
        bundle_plates = plate_hashes(bundle_dir / plates)
        differing = sorted(
            name for name in set(root_plates) | set(bundle_plates) if root_plates.get(name) != bundle_plates.get(name)
        )
        require(
            not differing,
            f"{plates}/ differs between the repository root and ios/TheRise/TheRise/Web/: {', '.join(differing[:6])}"
            + (f" and {len(differing) - 6} more" if len(differing) > 6 else ""),
        )

    # A pre-filled length recorded a 17-inch fish nobody measured.
    require(
        'attr(editingEntry?.length || "")' in web,
        "the catch form pre-fills a length the angler never measured",
    )

    # A privacy manifest is required for App Store submission. The app target
    # tracks nothing, collects nothing, and calls no required-reason API, but
    # the declaration has to be in the bundle and in the Resources build phase
    # for App Store Connect to see it.
    privacy_manifest = ROOT / "ios/TheRise/TheRise/PrivacyInfo.xcprivacy"
    require(privacy_manifest.is_file(), "PrivacyInfo.xcprivacy is missing from the app target")
    with privacy_manifest.open("rb") as handle:
        manifest = plistlib.load(handle)
    require(manifest.get("NSPrivacyTracking") is False, "the privacy manifest does not declare tracking as false")
    for key in ("NSPrivacyTrackingDomains", "NSPrivacyCollectedDataTypes", "NSPrivacyAccessedAPITypes"):
        require(key in manifest, f"the privacy manifest is missing {key}")
    require(
        "PrivacyInfo.xcprivacy in Resources" in project,
        "the privacy manifest is not in the Resources build phase, so it will not ship",
    )

    # --- The app owns the whole window ---------------------------------------
    # The web view used to be pinned to the safe area with the window's cream
    # background behind it, which put a ~59pt cream band above a teal header on
    # every notched iPhone - and the launch screen is teal, so the app opened
    # teal, band, teal. The page now paints edge to edge and insets itself.
    viewport = re.search(r'<meta name="viewport"[^>]*>', web)
    require(
        bool(viewport) and "viewport-fit=cover" in viewport.group(0),
        "the viewport does not opt into the full screen, so the page cannot paint under the notch",
    )
    # The comment above those constraints names safeAreaLayoutGuide to say why
    # it is not used, so this looks for the constraint rather than the word.
    swift_code = "\n".join(
        line for line in swift.splitlines() if not line.lstrip().startswith("//")
    )
    require(
        "safeArea" not in swift_code,
        "the web view is pinned to the safe area again, which reopens the band under the notch",
    )
    for token in (
        "webView.topAnchor.constraint(equalTo: view.topAnchor)",
        "webView.bottomAnchor.constraint(equalTo: view.bottomAnchor)",
        "contentInsetAdjustmentBehavior = .never",
        "preferredStatusBarStyle",
        "riseChrome",
    ):
        require(token in swift, f"the full-window container is incomplete: {token}")
    require(
        swift.count('removeScriptMessageHandler(forName: "riseChrome")') == 1,
        "the riseChrome handler is registered without being removed, so the controller leaks",
    )
    # Every screen has to inset its own top block now, and the scroller has to
    # clear a tab bar that grew by the home-indicator inset.
    inset_top_rules = len(re.findall(r"env\(safe-area-inset-top\)", web))
    require(
        inset_top_rules >= 5,
        f"only {inset_top_rules} top blocks pad for the notch; every screen needs to",
    )
    require(
        "calc(88px + env(safe-area-inset-bottom))" in web,
        "the scroller does not clear a tab bar that now carries the home-indicator inset",
    )
    # The glyph colour is read off what is painted in the inset strip, not off
    # a list of screens: the simulator showed a white clock on cream as soon as
    # Today scrolled past its hero, and a list cannot survive a redesign. The
    # DOM suite compares the reported colour against the painted one at five
    # scroll positions; these guard the mechanism it measures.
    for token in (
        "safe-area-probe",
        "height: env(safe-area-inset-top)",
        "elementFromPoint",
        "startStatusBarChromeWatcher",
    ):
        require(token in web, f"the status bar no longer follows what is painted under it: {token}")
    require(
        re.search(r'scroller\.addEventListener\("scroll", \w+, \{ passive: true \}\)', web) is not None,
        "nothing watches the scroller, so the glyphs only change when the tab does",
    )
    require(
        not re.search(r"lightStatusBarScreens|darkTopBlocks", web),
        "the glyph colour is chosen from a list of screens again instead of being measured",
    )
    # A legible glyph colour is not the same as a legible status bar: the
    # scroller runs under it, and on the simulator the first frame of a fresh
    # install put the clock across a Pro card's body text. The scrim has to stay
    # unhittable or the sampler above reads the scrim instead of the screen.
    scrim = re.search(r"\.status-bar-scrim\s*\{[^}]*\}", web)
    require(scrim is not None, "nothing covers the status bar strip; scrolled content collides with the glyphs")
    for token in ("position: fixed", "pointer-events: none", "backdrop-filter: blur", "max(env(safe-area-inset-top)"):
        require(token in scrim.group(0), f"the status bar scrim no longer {token}")
    require(
        'class="status-bar-scrim"' in web,
        "the status bar scrim is styled but never rendered",
    )

    # --- Touch targets --------------------------------------------------------
    # 44x44pt is Apple's minimum, and this app is used standing in a river with
    # cold wet hands. The DOM suite measures every control on every screen at
    # four widths; these guard the shared rules it measures.
    for token in (
        ".skill-mode-selector button",
        ".save-water",
        ".hide-water",
        ".segmented button",
    ):
        require(token in web, f"a control that was undersized is gone: {token}")
    require(
        len(re.findall(r"min-height: 44px", web)) >= 4,
        "the shared 44pt minimum has been removed from the control rules",
    )

    # --- A purchase has to look like it bought something ----------------------
    # The app was rejected once under 2.1(b) because a completed purchase left
    # the buyer on the paywall with a disabled button. Only a purchase or a
    # restore opens the welcome panel; the startup status query must not.
    for token in ("subscriptionActionPending", "proWelcomePanel", "data-dismiss-pro-welcome"):
        require(token in web, f"the post-purchase landing is incomplete: {token}")
    require(
        'subscriptionActionPending = "purchase"' in web and 'subscriptionActionPending = "restore"' in web,
        "purchase and restore no longer mark themselves as the action in flight",
    )
    # On the code, not on the comment above it: the status query disarms the
    # welcome panel before it posts, and arms nothing.
    status_query = without_comments(js_function(web, "function syncSubscriptionStatus() {"))
    disarm = status_query.find("subscriptionActionPending = null;")
    require(
        disarm >= 0 and disarm < status_query.find('postSubscriptionMessage({ action: "status" });')
        and len(re.findall(r"subscriptionActionPending\s*=", status_query)) == 1,
        "the startup status query can arm the welcome panel for a returning subscriber",
    )
    require(
        'if (proAccessActive && (pendingAction === "purchase" || pendingAction === "restore")) {' in web,
        "the welcome panel opens for a reply that was not a purchase or a restore",
    )

    # The Today hero is taller than a phone screen, so landing on the right tab
    # is not the same as landing on something the buyer can see. Both panels
    # scroll themselves onto the screen.
    require(
        'scrollAppTo("#today .pro-welcome")' in web,
        "the welcome panel is rendered below a full-screen hero and never scrolled to",
    )
    require(
        "getBoundingClientRect().top - scroller.getBoundingClientRect().top" in web,
        "scrollAppTo is back on offsetTop, which is a distance to the wrong box",
    )

    # --- A fresh install is told what to set up -------------------------------
    for token in ("firstRunPanel", "ONBOARDING_KEY", "data-dismiss-onboarding", "data-use-location"):
        require(token in web, f"the first-run panel is incomplete: {token}")
    require(
        'scrollAppTo("#today .first-run")' in web,
        "a fresh install opens on a hero of seasonal reference data, not on the setup panel",
    )

    # --- A long journal renders a page at a time ------------------------------
    # Nothing is ever dropped: the counts, the indices and the CSV still run
    # over the whole journal, only the DOM is paged.
    require("LOG_PAGE_SIZE" in web and "logVisibleCount" in web, "the journal is not paged")
    require(
        "logs.slice(0, logVisibleCount).map" in web,
        "the journal list no longer pages, so a season of catches renders at once",
    )
    require(
        "data-show-more-log" in web,
        "a paged journal has no way to show the rest of the entries",
    )
    # And the photos behind those cards are read off the main thread.
    require(
        "readQueue.async" in scheme_swift and "DispatchQueue.main.async" in scheme_swift,
        "catch photos are read on the main thread again, which stutters journal scrolling",
    )
    require(
        "liveTasks" in scheme_swift,
        "an async scheme handler must track live tasks or WebKit traps on a cancelled load",
    )

    # --- Behaviour suite ------------------------------------------------------
    require(APP_LOGIC_TESTS.is_file(), "app behaviour tests are missing")
    result = subprocess.run(
        ["node", str(APP_LOGIC_TESTS)],
        capture_output=True,
        text=True,
        cwd=ROOT,
    )
    if result.returncode != 0:
        sys.stdout.write(result.stdout)
        sys.stderr.write(result.stderr)
    require(result.returncode == 0, "app behaviour tests failed")
    logic_summary = result.stdout.strip().splitlines()[-1] if result.stdout.strip() else "no output"

    # The same suite on a list of future dates and in other time zones. An
    # assertion that only holds today, or an app rule that breaks on a date,
    # fails the release check now instead of on the day (README, "Tests").
    require(TIME_TRAVEL_TESTS.is_file(), "the time-travel run of the behaviour tests is missing")
    travel_result = subprocess.run(
        ["bash", str(TIME_TRAVEL_TESTS)],
        capture_output=True,
        text=True,
        cwd=ROOT,
    )
    if travel_result.returncode != 0:
        sys.stdout.write(travel_result.stdout)
        sys.stderr.write(travel_result.stderr)
    require(travel_result.returncode == 0, "app behaviour tests fail on another date or in another time zone")
    travel_summary = travel_result.stdout.strip().splitlines()[-1] if travel_result.stdout.strip() else "no output"

    require(APP_DOM_TESTS.is_file(), "real-DOM tests are missing")
    dom_result = subprocess.run(
        ["node", str(APP_DOM_TESTS)],
        capture_output=True,
        text=True,
        cwd=ROOT,
    )
    if dom_result.returncode != 0:
        sys.stdout.write(dom_result.stdout)
        sys.stderr.write(dom_result.stderr)
    require(dom_result.returncode == 0, "real-DOM tests failed")
    dom_summary = dom_result.stdout.strip().splitlines()[-1] if dom_result.stdout.strip() else "no output"

    # The launch contract: the scene delegate the plist names exists and owns
    # the window, and the purpose strings are present. Plain Python over the
    # plist and AppDelegate.swift, so it runs anywhere - and it was run by
    # nothing: not npm test, not this check.
    require(LAUNCH_TESTS.is_file(), "launch-contract checks are missing")
    launch_result = subprocess.run(
        [sys.executable, str(LAUNCH_TESTS)],
        capture_output=True,
        text=True,
        cwd=ROOT,
    )
    if launch_result.returncode != 0:
        sys.stdout.write(launch_result.stdout)
        sys.stderr.write(launch_result.stderr)
    require(launch_result.returncode == 0, "launch-contract checks failed")
    launch_summary = launch_result.stdout.strip().splitlines()[-1] if launch_result.stdout.strip() else "no output"

    require(STORE_TESTS.is_file(), "native storage tests are missing")
    store_result = subprocess.run(
        ["bash", str(STORE_TESTS)],
        capture_output=True,
        text=True,
        cwd=ROOT,
    )
    if store_result.returncode != 0:
        sys.stdout.write(store_result.stdout)
        sys.stderr.write(store_result.stderr)
    require(store_result.returncode == 0, "native storage tests failed")
    store_summary = store_result.stdout.strip().splitlines()[-1] if store_result.stdout.strip() else "no output"
    # A skipped suite used to print "PASS: native storage tests (SKIP: ...)",
    # so a release could be signed off with RiseStore never having run.
    native_skipped = store_summary.startswith("SKIP")
    require(
        not native_skipped or args.skip_native,
        "native storage tests did not run (no swiftc); run on a Mac, or pass --skip-native to accept that",
    )

    # `npm test` runs every suite this check runs, through one script that
    # ends by saying which of them did not run.
    package = json.loads((ROOT / "package.json").read_text(encoding="utf-8"))
    test_all = (ROOT / "scripts/test-all.sh").read_text(encoding="utf-8") if (ROOT / "scripts/test-all.sh").is_file() else ""
    require(package.get("scripts", {}).get("test") == "bash scripts/test-all.sh", "npm test no longer runs scripts/test-all.sh")
    for script in (APP_LOGIC_TESTS, TIME_TRAVEL_TESTS, APP_DOM_TESTS, LAUNCH_TESTS, STORE_TESTS):
        require(f"scripts/{script.name}" in test_all, f"npm test does not run scripts/{script.name}")

    if args.online:
        check_online(PRIVACY_URL)
        check_online(EULA_URL)

    print("PASS: web bundle parity")
    print("PASS: protected-resource usage descriptions")
    print("PASS: bounded catch-photo compression and storage failure handling")
    print("PASS: subscription disclosure, legal links, and localized-price bridge")
    if not args.skip_screenshots:
        print(f"PASS: all {len(expected_screenshots)} App Store and subscription review screenshots match this build and the generator")
    print("PASS: version 1.0 build 19 and RevenueCat product identifiers")
    print("PASS: App Store metadata/IAP submission checklist")
    print("PASS: catch-log durability, export, and native container storage")
    print("PASS: subscription claims match shipped functionality")
    print("PASS: alerts are free, local, registered natively and testable off-device")
    print("PASS: Apple Watch bridge registered, shared models Foundation-only, Watch sources present")
    print("PASS: the week planner scores forecast and season, and marks typical closures")
    if regs_year_stale:
        print(f"ALLOWED: the bundled ODFW regulations are for {regs_year} and it is {today.year} (--allow-stale-regulations) - "
              "every Regulations block in this build says the summary is out of date")
    print(f"PASS: ODFW regulations cover every water, cite ODFW, and were checked within 13 months ({oldest_checked.isoformat()})")
    print("PASS: the March 1 check for new ODFW regulations is present, stored, and triggered")
    print("PASS: Snap a bug is photo-assisted, says so, and covers every bug")
    print("PASS: data provenance labelling and single-source coordinates")
    print("PASS: season, time-of-day, and flow inputs wired into the score")
    print("PASS: no prototype or demo language in a shipping build")
    print("PASS: delegated event binding, no per-render listener attachment")
    print("PASS: catch-log and network text escaped before rendering")
    print("PASS: agency-only report parsing, commercial reports link-only")
    print("PASS: bounded weather request volume and cached NWS grid lookups")
    print("PASS: real iPad layout in the app, no layout injected at capture time")
    print("PASS: a fresh install has no invented catch history")
    print("PASS: a sync that fetched nothing reports failure and retries")
    print("PASS: alias keys reachable, reports attributed to one water, no boost for being named")
    print("PASS: journal restore, tab scrolling, and logged-reading provenance")
    print("PASS: every screen is reachable from a tab, and the knots feature is gone")
    print("PASS: readings and saved locations expire instead of ageing into fiction")
    print("PASS: an edit keeps the conditions, one tap writes one catch, photos outlive a failed write")
    print("PASS: negation and forecast text are read correctly, search input escaped and stable")
    print("PASS: the Pro card fits every price state, search keeps the selection, a failed write changes nothing")
    print(f"PASS: Oregon time drives the score, nothing clips at 320pt, and all {len(referenced)} referenced plates exist in the repository and the bundle")
    print("PASS: the rating breakdown is labelled, flow history shows real readings, no mockup language")
    print("PASS: privacy manifest present, declared, and in the Resources build phase")
    print("PASS: the app paints the whole window and insets itself under the notch")
    print("PASS: every control carries the 44pt minimum touch target")
    print("PASS: a purchase lands the buyer on what it unlocked, a relaunch does not")
    print("PASS: a fresh install is told what to set up, and a long journal pages")
    print(f"PASS: app behaviour tests ({logic_summary})")
    print(f"PASS: app behaviour tests on other dates and in other time zones ({travel_summary})")
    print(f"PASS: real-DOM tests ({dom_summary})")
    print(f"PASS: launch-contract checks ({launch_summary})")
    if native_skipped:
        print(f"SKIPPED: native storage tests ({store_summary}) - NOT verified; run scripts/test-rise-store.sh on a Mac before submitting")
    else:
        print(f"PASS: native storage tests ({store_summary})")
    if args.online:
        print("PASS: public Privacy Policy and Apple Standard EULA URLs")
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except (AssertionError, OSError, ValueError) as error:
        print(f"FAIL: {error}", file=sys.stderr)
        raise SystemExit(1)
