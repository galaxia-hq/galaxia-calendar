// The panel's pure parts, in Node: times in the user's zone, the grid's layout, quick add and repeat rules.
import assert from "node:assert/strict";
import { test } from "node:test";
import { addDays, dayOf, minutesOf, monthGrid, spanLabel, startOfWeek, zoned } from "../../panel/tz.js";
import { columns, lanes, snap } from "../../panel/layout.js";
import { parseQuick } from "../../panel/quickadd.js";
import { buildRule, describe, presetOf, presets } from "../../panel/rrule.js";

const NY = "America/New_York";

test("a wall time in the user's zone, whatever the browser's, across the clock change", () => {
  const t = zoned("2026-03-08", 9 * 60 + 30, NY);              // the day clocks go forward there
  assert.equal(new Date(t).toISOString(), "2026-03-08T13:30:00.000Z");
  assert.equal(dayOf(t, NY), "2026-03-08");
  assert.equal(minutesOf(t, NY), 570);
  assert.equal(new Date(zoned("2026-01-08", 570, NY)).toISOString(), "2026-01-08T14:30:00.000Z");
});

test("weeks, months and spans", () => {
  assert.equal(startOfWeek("2026-12-09", 0), "2026-12-06");
  assert.equal(startOfWeek("2026-12-09", 1), "2026-12-07");
  assert.deepEqual(monthGrid("2026-12-15", 0), ["2026-11-29", 35]);
  assert.equal(addDays("2026-12-31", 1), "2027-01-01");
  assert.equal(spanLabel(600, 660), "10 – 11am");
  assert.equal(spanLabel(630, 795), "10:30am – 1:15pm");
});

test("overlapping events side by side, the last stretching over free columns", () => {
  const got = columns([{ start: 600, end: 660 }, { start: 610, end: 720 }, { start: 690, end: 720 }, { start: 800, end: 860 }]);
  assert.deepEqual(got.map((x) => [x.col, x.cols, x.span]), [[0, 2, 1], [1, 2, 1], [0, 2, 1], [0, 1, 1]]);
  const cascade = columns([{ start: 780, end: 840 }, { start: 810, end: 855 }]);    // 1:30 starts half an hour after 1:00
  assert.deepEqual(cascade.map((x) => [x.col, x.span, x.z]), [[0, 2, 1], [1, 1, 2]]);
  const wide = columns([{ start: 600, end: 700 }, { start: 600, end: 630 }, { start: 640, end: 700 }]);
  assert.equal(wide.length, 3);
  assert.equal(snap(607), 600);
  const l = lanes([{ first: 0, last: 2 }, { first: 1, last: 1 }, { first: 3, last: 4 }]);
  assert.deepEqual(l.map((x) => x.lane), [0, 1, 0]);
});

test("quick add read at once", () => {
  const mon = "2026-12-07";
  const lunch = parseQuick("Lunch with Maya Fri 1pm at Nopa", mon, 600, 60);
  assert.deepEqual([lunch.title, lunch.day, lunch.start, lunch.end, lunch.location], ["Lunch with Maya", "2026-12-11", 780, 840, "Nopa"]);
  const standup = parseQuick("standup every weekday 9:30", mon, 600, 15);
  assert.deepEqual([standup.title, standup.start, standup.rrule], ["standup", 570, "FREQ=WEEKLY;BYDAY=MO,TU,WE,TH,FR"]);
  const off = parseQuick("Offsite Jan 5-6", mon);
  assert.deepEqual([off.allDay, off.day, off.endDay], [true, "2027-01-05", "2027-01-07"]);
  assert.deepEqual(parseQuick("Dentist tomorrow 3-4pm", mon).start, 900);
  assert.equal(parseQuick("Sync 11-1pm", mon).start, 660);
  assert.equal(parseQuick("Review next Tuesday 10am for 45 min", mon).end, 645);
});

test("what quick add leaves to the agent", () => {
  assert.equal(parseQuick("30 min with Maya and Leo next week, mornings", "2026-12-07"), null);
  assert.equal(parseQuick("Lunch with Maya", "2026-12-07"), null);
  assert.equal(parseQuick("", "2026-12-07"), null);
});

test("repeat choices and rules in words", () => {
  const p = presets("2026-12-08");                              // the second Tuesday
  assert.ok(p.some((x) => x.label === "Monthly on the second Tuesday" && x.rule === "FREQ=MONTHLY;BYDAY=2TU"));
  assert.equal(presetOf("RRULE:FREQ=WEEKLY;BYDAY=TU", "2026-12-08"), "weekly");
  assert.equal(presetOf("FREQ=WEEKLY;BYDAY=MO,WE", "2026-12-08"), "custom");
  assert.equal(buildRule({ freq: "WEEKLY", interval: 2, byday: [3, 1], ends: "after", count: 5 }), "FREQ=WEEKLY;INTERVAL=2;BYDAY=MO,WE;COUNT=5");
  assert.equal(describe("FREQ=WEEKLY;INTERVAL=2;BYDAY=MO,WE;COUNT=5"), "Every 2 weeks on Monday, Wednesday, 5 times");
  assert.equal(describe("FREQ=WEEKLY;BYDAY=MO,TU,WE,TH,FR"), "Every weekday");
});
