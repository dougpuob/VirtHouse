import assert from "node:assert/strict";
import { test } from "node:test";
import { buildRequest, compatible, defaultsFor, matches, validateSettings } from "../src/install.mjs";

const linux = {
  id: "ubuntu", os: "Linux", default_name: "base", revision: "test",
  defaults: { cpus: "4", memory: "4096", disk_size: "61440M", firmware: "uefi", timeout: "60m" },
};
const media = [
  { name: "other.iso", recipe_id: "debian", os: "Linux" },
  { name: "ubuntu.iso", recipe_id: "original", recipe_ids: ["original", "ubuntu"], os: "Linux" },
];
const defaults = defaultsFor(linux, media);

test("shared ISO matches are preferred to OS-only matches", () => {
  assert.equal(defaults.iso, "ubuntu.iso");
  assert.ok(matches(media[1], linux));
  assert.equal(defaultsFor(linux, [media[0]]).iso, "");
  assert.ok(compatible({ name: "manual.iso" }, linux));
  assert.ok(!compatible({ recipe_id: "win", os: "Windows" }, linux));
});

test("send changed fields only, with the reviewed revision", () => {
  const draft = { ...defaults, cpus: 8, name: "lab", iso: "other.iso" };
  assert.equal(validateSettings(linux, defaults, draft), undefined);
  assert.deepEqual(buildRequest(linux, defaults, draft), {
    name: "lab", iso: "other.iso", template: linux.id,
    overrides: { cpus: 8 }, template_revision: "test",
  });
  assert.equal(defaults.cpus, 4);
});

test("YAML cannot override template scripts or invalid values", () => {
  for (const edit of [{ cpus: -1 }, { timeout: "10" }, { name: "../demo" }, { user_data: "demo" }, { iso: [] }]) {
    assert.ok(validateSettings(linux, defaults, { ...defaults, ...edit }));
  }
});

test("Windows drivers are selected separately from the installer", () => {
  const windows = { ...linux, needs_virtio_win: true, driver_isos: ["a.iso", "b.iso"] };
  const original = defaultsFor(windows, []);
  assert.equal(original.driver_iso, "a.iso");
  assert.ok(validateSettings(windows, original, { ...original, firmware: "bios" }));
  const draft = { ...original, driver_iso: "b.iso" };
  assert.equal(buildRequest(windows, original, draft).driver_iso, "b.iso");
});
