import assert from "node:assert/strict";
import { test } from "node:test";
import { localVfioCommand } from "../src/vfio.mjs";

const card = {
  host: { local: true, name: "demo" }, name: "HTX301", kind: "PCIe", id: "0000:06:00.0", model: "20f8:2029",
  group: "18", driver: "", state: "blocked", reason: "Requires vfio-pci", configured: false, orphan: false,
};

test("a running older host can prepare the accelerator without restarting VMs", () => {
  const local = { host: "demo", path: "/srv/Virt House/host/vfio.py" };
  assert.equal(localVfioCommand(card, local),
    "/usr/bin/sudo /usr/bin/python3 -I '/srv/Virt House/host/vfio.py' 0000:06:00.0 20f8:2029 18");
  assert.equal(localVfioCommand(card, { ...local, path: "/srv/it's/vfio.py" }),
    "/usr/bin/sudo /usr/bin/python3 -I '/srv/it'\\''s/vfio.py' 0000:06:00.0 20f8:2029 18");
  assert.match(localVfioCommand(card, { ...local, host: "other" }), /WorkingDirectory/);
  assert.match(localVfioCommand(card, null), /WorkingDirectory/);
  for (const change of [{ host: { local: false } }, { driver: "host" }, { state: "locked" },
    { configured: true }, { orphan: true }, { kind: "USB" }, { reason: "Shared IOMMU group" },
    { can_prepare_vfio: false }, { can_prepare_vfio: true }, { group: "18;id" }, { id: "../foo" },
    { model: "20f8:2029\ncommand" }]) {
    assert.equal(localVfioCommand({ ...card, ...change }), "");
  }
});
