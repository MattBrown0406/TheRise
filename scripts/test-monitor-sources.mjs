#!/usr/bin/env node
import assert from "node:assert/strict";
import {loadFeeds, monitor} from "./monitor-sources.mjs";

// Exercise the production parsers with no network and no date-dependent booklet.
const app = loadFeeds();
const date = app.pacificDateKey();
const year = Number(date.slice(0,4));
const hourly = "https://api.weather.gov/gridpoints/PDT/50,60/forecast/hourly";
const waters = app.waters.slice(0,2);
const liveSources = {"lower-deschutes":app.liveSources["lower-deschutes"]};
const fixtures = {...app, waters, liveSources, offlineMap:{checked:date},
  ODFW_REGULATIONS_META:{year,booklet:String(year)}, regulationFor:() => ({year,checked:date})};
let mode = "good";
async function source(url) {
  if (url === app.REGS_CHECK_URL) return mode === "missing" ? "" : `<p>${mode === "new" ? year+1 : year} Oregon Sport Fishing Regulations</p>`;
  if (url.includes("usgs.gov")) return {value:{timeSeries: mode === "retired" ? [] : [{
    variable:{variableCode:[{value:"00060"}]},
    values:[{value:[{value:"3200",dateTime:new Date(Date.now() - (mode === "stale" ? 14 : 0)*3600000).toISOString()}]}]
  }]}};
  if (url.includes("/points/")) return {properties:{forecastHourly:mode === "broken" ? null : hourly}};
  if (mode === "404" && url === hourly) throw Error("404");
  const period = {isDaytime:true, temperature:52, shortForecast:"Cloudy", startTime:new Date(Date.now() + (mode === "future" ? 72 : -1)*3600000).toISOString(),
    endTime:new Date(Date.now() + (mode === "expired" ? -3600000 : 3600000)).toISOString()};
  return {properties:{periods:[period]}};
}
const good = await monitor(fixtures,source,0);
assert.equal(good.length,8, "two points share a single hourly and daily pair");
assert.ok(good.every(r => r.ok));
const log = console.error;
try {
  console.error = () => {};
  for (const [fault,key,count] of [["missing","ODFW",1],["new","ODFW",1],["retired","USGS",1],
    ["stale","USGS",1],["broken","NWS point",2],["404","NWS hourly",1],["expired","NWS",2],["future","NWS",2]]) {
    mode = fault;
    const failed = (await monitor(fixtures,source,0)).filter(row => !row.ok);
    assert.equal(failed.length,count,fault);
    assert.ok(failed.every(r => r.source.startsWith(key)),fault);
  }
  mode = "good";
  const old = {...fixtures, regulationFor:() => ({year:year-1,checked:date}), offlineMap:{checked:"invalid"}};
  assert.equal((await monitor(old,source,0)).filter(r => !r.ok).length,2);
} finally {
  console.error = log;
}
console.log("10/10 source monitor scenarios passed");
