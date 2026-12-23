import assert from "node:assert/strict";
import { test } from "node:test";
import { formatUptime, withVmStarts } from "../src/vmUptime.mjs";

test("uptime pads hours and rolls minutes and seconds without wrapping days", () => {
  assert.equal(formatUptime(-1000), "00:00:00");
  assert.equal(formatUptime(59999), "00:00:59");
  assert.equal(formatUptime(60000), "00:01:00");
  assert.equal(formatUptime(3599999), "00:59:59");
  assert.equal(formatUptime(3600000), "01:00:00");
  assert.equal(formatUptime(100 * 3600000 + 123000), "100:02:03");
});

const first = "2026-01-15T14:00:00Z";
const reset = "2026-01-15T15:00:00Z";
const event = { subject_kind: "vm", subject_id: "one", level: "information", action: "vm.start", at: first, generation: 1 };
const vms = [{ id: "one", pid: 11 }, { id: "two", pid: 12 }];

test("each VM uses its current boot, preferring the runtime record over history", () => {
  const events = [
    { ...event, action: "vm.reset", at: reset, generation: 2 },
    event,
    { ...event, subject_id: "two", level: "error" },
    { ...event, subject_id: "two", action: "vm.ready" },
  ];
  const result = withVmStarts(vms, events, []);
  assert.equal(result[0].started_at, reset);
  assert.equal(result[1].started_at, undefined);
  assert.equal(withVmStarts(result, [event], [])[0].started_at, reset);
});

test("a failed history poll retains the start only for the same VM process", () => {
  const previous = withVmStarts(vms, [event], []);
  assert.equal(withVmStarts(vms, [], previous)[0].started_at, first);
  assert.equal(withVmStarts([{id:"one", pid:14}], [], previous)[0].started_at, undefined);
});
