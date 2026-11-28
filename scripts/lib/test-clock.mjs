/**
 * A shifted clock for the test suites.
 *
 * Both suites assert on text that depends on the calendar: "Closed season
 * (ODFW)" becomes "Closed season (2026 rules)" on Jan 1, 2027, and the Crooked
 * River recommends four flies in June and one in January. An assertion that
 * forgets to pin its date passes until the day it does not - the DOM suite was
 * due to go red at midnight Pacific on Dec 1, 2026 with the app unchanged.
 *
 *   RISE_TEST_NOW=2027-01-15T20:00:00Z node scripts/test-app-logic.mjs
 *   RISE_TEST_NOW=2027-01-15T20:00:00Z node scripts/test-app-dom.mjs
 *   scripts/test-time-travel.sh            # the logic suite on a list of dates
 *
 * The clock is offset, not frozen: time keeps moving from the instant given,
 * so debounces, "3 minutes ago" and timeouts behave as they do for real.
 * `new Date()`, `Date.now()` and an Intl.DateTimeFormat asked to format "now"
 * all read the shifted clock; a Date built from explicit arguments is untouched.
 */

/* Self-contained on purpose: the DOM suite sends this function's source into
   the page with evaluateOnNewDocument, so it may not close over anything. */
export function installShiftedClock(targetIso, realBaseMs) {
  const scope = globalThis;
  const RealDate = scope.__riseRealDate || scope.Date;
  const target = RealDate.parse(targetIso);
  if (Number.isNaN(target)) throw new Error(`test clock: cannot read "${targetIso}" as a date. Use an ISO instant such as 2027-01-15T20:00:00Z.`);
  const offset = target - realBaseMs;
  const shiftedNow = () => RealDate.now() + offset;
  // A function, not a subclass: Date() without `new` must still return a
  // string, and instances must stay plain Dates for `instanceof` and structured clone.
  function ShiftedDate(...args) {
    if (!new.target) return new RealDate(shiftedNow()).toString();
    return Reflect.construct(RealDate, args.length ? args : [shiftedNow()], new.target);
  }
  ShiftedDate.prototype = RealDate.prototype;
  ShiftedDate.now = shiftedNow;
  ShiftedDate.parse = RealDate.parse;
  ShiftedDate.UTC = RealDate.UTC;
  scope.__riseRealDate = RealDate;
  scope.Date = ShiftedDate;

  // Intl.DateTimeFormat reads the real clock when given no date.
  const proto = scope.Intl.DateTimeFormat.prototype;
  if (!scope.__riseRealIntl) {
    scope.__riseRealIntl = {
      format: Object.getOwnPropertyDescriptor(proto, "format"),
      formatToParts: proto.formatToParts
    };
  }
  const real = scope.__riseRealIntl;
  Object.defineProperty(proto, "format", {
    configurable: true,
    get() {
      const format = real.format.get.call(this);
      return (date) => format(date === undefined ? new scope.Date() : date);
    }
  });
  proto.formatToParts = function formatToParts(date) {
    return real.formatToParts.call(this, date === undefined ? new scope.Date() : date);
  };
  return offset;
}

/** The instant the suite was asked to run at, or "" for the real clock. */
export const testNow = process.env.RISE_TEST_NOW || "";

/* The real instant every shifted clock in one run is measured from, so Node and
   every page (and every reload of a page) agree on what time it is. */
const RealDate = Date;
const realStart = RealDate.now();

/** The real time, whatever this process's clock has been shifted to. */
export const realNowMs = () => RealDate.now();

/** Shifts this Node process's clock when RISE_TEST_NOW is set. Call it first. */
export function shiftNodeClock() {
  if (!testNow) return false;
  installShiftedClock(testNow, realStart);
  return true;
}

/** Source for evaluateOnNewDocument: the page's clock, shifted to `iso`. */
export function pageClockScript(iso, baseMs = realStart) {
  return `(${installShiftedClock.toString()})(${JSON.stringify(iso)}, ${Number(baseMs)});`;
}
