import assert from "node:assert/strict";
import { test } from "node:test";
import { canPrepare, needsSetup, setupAdvice } from "../src/deviceSetup.mjs";

const local = { host: { local: true }, state: "blocked", reason: "Shared IOMMU group" };

test("candidates are actionable on this host only", () => {
  assert.equal(needsSetup(local), false);
  assert.equal(needsSetup({ ...local, state: "disabled" }), true);
  assert.equal(needsSetup({ ...local, can_prepare_vfio: true }), true);
  assert.equal(needsSetup({ ...local, state: "available" }), false);
  const remote = { ...local, host: { local: false }, can_prepare_vfio: true };
  assert.equal(canPrepare(remote), false);
  assert.equal(needsSetup({ ...remote, state: "disabled" }), false);
});

test("blocked devices explain the host action and changed hardware needs review", () => {
  assert.match(setupAdvice(local), /isolated/);
  assert.match(setupAdvice({ reason: "Missing USB serial number" }), /unique serial/);
  assert.match(setupAdvice({ reason: "Hardware identity changed" }), /Disable the old entry/);
});
