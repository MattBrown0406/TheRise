#!/usr/bin/env node
// Run the production feed parsers in an empty app context. No stored user
// data, web view launch, subscription requests or notification delivery.
import vm from "node:vm";
import { readFileSync, writeFileSync, appendFileSync } from "node:fs";
import { pathToFileURL } from "node:url";
import { setTimeout as wait } from "node:timers/promises";
import { headlessApp } from "./lib/headless-app.mjs";

export function loadFeeds() {
  const html = readFileSync(new URL("../the-rise-app.html", import.meta.url), "utf8");
  const start = html.indexOf("<script>");
  const end = html.indexOf("// Bound once, for the life of the document.");
  if (start < 0 || end <= start) throw Error("Could not locate app definitions");
  const {context} = headlessApp();
  return vm.runInNewContext(html.slice(start + 8, end) + `
    ({waters, waterCoordinates, unmappedWaterIds, liveSources, gaugeSite, fetchGaugeReport,
      dailyForecastUrlFrom, nwsGridKey, plannerDaysFromForecast, READING_FRESH_HOURS,
      ODFW_REGULATIONS_META, regulationFor, REGS_CHECK_URL, extractPublishedRegulationsYear,
      pacificDateKey, offlineMap, setNetwork(fn) {
        fetchTextWithTimeout = url => fn(url, false);
        fetchJsonWithTimeout = url => fn(url, true);
      }})`, context);
}

async function request(url, json) {
  for (let attempt = 0; ; attempt++) {
    try {
      const response = await fetch(url, {
        headers: {"User-Agent":"TheRise-FeedMonitor/1.0 (https://github.com/MattBrown0406/TheRise)"},
        signal: AbortSignal.timeout(20000)
      });
      if (!response.ok) {
        const error = Error(`HTTP ${response.status} at ${url}`);
        error.permanent = response.status === 404 || response.status === 410;
        throw error;
      }
      return await (json ? response.json() : response.text());
    } catch (e) {
      if (attempt === 2 || e.permanent) throw e;
      await wait(3000 * (attempt + 1));
    }
  }
}

export async function monitor(app, network = request, pause = 500) {
  const results = [];
  app.setNetwork(network);
  const today = app.pacificDateKey();
  const year = Number(today.slice(0,4));
  async function check(source, fn) {
    try {
      const detail = await fn();
      results.push({source, ok:true, detail});
    } catch (e) {
      results.push({source, ok:false, detail:e.message});
      console.error(source, e.message);
    }
  }
  const meta = app.ODFW_REGULATIONS_META;
  await check("ODFW bundled rules", () => {
    const outdated = app.waters.filter(w => {
      const rule = app.regulationFor(w);
      const age = Date.parse(today) - Date.parse(rule?.checked);
      return rule?.year !== year || !(age >= 0 && age <= 397 * 86400000);
    });
    if (outdated.length) throw Error("Review rules for " + outdated.map(w => w.id).join(", "));
    return meta.booklet;
  });
  await check("ODFW published booklet", async () => {
    const published = app.extractPublishedRegulationsYear(await network(app.REGS_CHECK_URL,false));
    if (!published) throw Error("Booklet year missing. Check ODFW link and parser.");
    if (published > meta.year) throw Error(`Review newly published ${published} booklet before the season changes.`);
    if (published < year) throw Error(`Source still lists ${published}. Verify this year's link.`);
    return published;
  });
  await check("OSMB ramp snapshot", () => {
    const days = (Date.parse(today) - Date.parse(app.offlineMap.checked)) / 86400000;
    if (!(days >= 0 && days <= 30)) throw Error("Refresh ramp notices with scripts/refresh-map.py");
    return app.offlineMap.checked;
  });
  for (const [id,source] of Object.entries(app.liveSources)) {
    if (!app.gaugeSite(source)) continue;
    await check(`${source.usgs ? "USGS" : "OWRD"} ${app.gaugeSite(source)} · ${id}`, async () => {
      const reading = await app.fetchGaugeReport(source);
      const age = (Date.now() - Date.parse(reading?.flowObservedAt)) / 3600000;
      if (!reading?.flow || !(age >= -1 && age < app.READING_FRESH_HOURS)) {
        throw Error("Missing or stale flow. Check station operation and parser.");
      }
      return reading.flowObservedAt;
    });
  }
  // NWS points can migrate to new grids. Check each lookup, then each
  // distinct hourly and daily URL once, including grids shared by waters.
  const grids = new Map();
  for (const {id} of app.waters) {
    if (app.unmappedWaterIds.has(id)) continue;
    await check("NWS point · " + id, async () => {
      const {lat,lon} = app.waterCoordinates[id];
      if (!Number.isFinite(lat) || !Number.isFinite(lon)) throw Error("Missing forecast coordinates");
      if (pause) await wait(pause);
      const point = await network("https://api.weather.gov/points/" + app.nwsGridKey(lat,lon), true);
      const hourly = point?.properties?.forecastHourly;
      const daily = app.dailyForecastUrlFrom(hourly);
      if (!daily || daily === hourly) throw Error("Hourly forecast grid missing");
      if (!grids.has(daily)) grids.set(daily, []);
      grids.get(daily).push(id);
      return daily;
    });
  }
  for (const [daily,ids] of grids) {
    for (const hourly of [true,false]) {
      const url = daily + (hourly ? "/hourly" : "");
      await check(`NWS ${hourly ? "hourly" : "daily"} · ${ids.join(", ")} · ${url}`, async () => {
        if (pause) await wait(pause);
        const feed = await network(url,true);
        const period = feed?.properties?.periods?.[0];
        const start = Date.parse(period?.startTime);
        const end = Date.parse(period?.endTime);
        if (!(start <= Date.now() + 3600000 && end > Date.now() && end > start) || !Number.isFinite(period.temperature) ||
            !period.shortForecast || (!hourly && !app.plannerDaysFromForecast(feed).some(d => d.date >= today && d.highF !== null))) {
          throw Error("Missing, malformed or expired forecast periods");
        }
        return period.endTime;
      });
    }
  }
  return results;
}

if (process.argv[1] && import.meta.url === pathToFileURL(process.argv[1]).href) {
  const results = await monitor(loadFeeds());
  const failed = results.filter(row => !row.ok);
  const summary = `${results.length - failed.length}/${results.length} source checks passed`;
  console.log(summary);
  if (process.argv[2]) writeFileSync(process.argv[2], JSON.stringify({checkedAt:new Date(),results},null,2));
  if (process.env.GITHUB_STEP_SUMMARY) appendFileSync(process.env.GITHUB_STEP_SUMMARY,
    "## " + summary + "\n" + failed.map(row => "- " + row.source + " — " + row.detail).join("\n"));
  if (failed.length) process.exitCode = 1;
}
