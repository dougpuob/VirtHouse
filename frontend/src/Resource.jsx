import { useState } from "react";
import { Button, Card, Checkbox, Descriptions, Input, List, Space, Table, Typography } from "antd";
import { formatBytes, mediaOf } from "./iso.js";
import { isoPath } from "./packer.js";
import { defaultPassName, ensurePassDesigns, guestAttach, savePass, slotOk, usbPlace } from "./pass.js";

const { Paragraph, Text, Title } = Typography;

export default function Resource({ mode, config, shelf, onOpen, onTemplate }) {
  const [selectedIso, setSelectedIso] = useState(shelf.isos[0] ? shelf.isos[0].name : null);
  const [designs, setDesigns] = useState(() => ensurePassDesigns(shelf.devices));
  const iso = shelf.isos.find((item) => item.name === selectedIso) || shelf.isos[0];
  const media = iso ? mediaOf(iso) : null;

  if (mode === "resource") {
    const allowed = shelf.devices.filter((device) => designs[device.id] && designs[device.id].allowed).length;
    return (
      <div>
        <Title level={4} style={{ marginTop: 0 }}>Resource</Title>
        <Paragraph>ISO image and pass-through device each have their own page for choosing and setting that resource.</Paragraph>
        <Table
          pagination={false}
          rowKey="key"
          dataSource={[
            { key: "iso", page: "ISO image", count: shelf.isos.length, detail: "Operating system install images" },
            { key: "passthrough", page: "Pass-through device", count: shelf.devices.length, detail: `${allowed} a guest can take` },
          ]}
          columns={[
            { title: "Page", dataIndex: "page", render: (label, row) => <Button type="link" style={{ padding: 0 }} onClick={() => onOpen(row.key)}>{label}</Button> },
            { title: "Count", dataIndex: "count" },
            { title: "Detail", dataIndex: "detail" },
          ]}
        />
      </div>
    );
  }

  if (mode === "iso") {
    return (
      <div>
        <Title level={4} style={{ marginTop: 0 }}>ISO image</Title>
        <Paragraph>These are the ISO images in the ISO directory. Choose one and install an operating system from it in the Builder.</Paragraph>
        <div style={{ display: "grid", gridTemplateColumns: "280px minmax(0, 1fr)", gap: 16, alignItems: "start" }}>
          <Card title="Library" size="small">
            <List
              dataSource={shelf.isos}
              locale={{ emptyText: "No ISO images are in the ISO directory." }}
              renderItem={(item) => {
                const info = mediaOf(item);
                return (
                  <List.Item style={{ cursor: "pointer", background: iso && iso.name === item.name ? "#e6f4ff" : undefined }} onClick={() => setSelectedIso(item.name)}>
                    <List.Item.Meta title={info.title} description={`${item.name} · ${formatBytes(item.bytes)}`} />
                  </List.Item>
                );
              }}
            />
          </Card>
          <Card title="ISO image" size="small">
            {iso && media ? (
              <Space direction="vertical" style={{ width: "100%" }} size="middle">
                <Descriptions size="small" column={1} items={[
                  { key: "title", label: "Title", children: iso.title || media.title },
                  { key: "file", label: "File", children: iso.name },
                  { key: "size", label: "Size", children: formatBytes(iso.bytes) },
                  { key: "url", label: "Path", children: isoPath(config, iso.name) },
                  { key: "os", label: "Detected OS", children: iso.recipe_title || "Not detected (choose it in the Builder)" },
                ]} />
                <Button type="primary" onClick={() => onTemplate({ iso: iso.name })}>
                  Install from this ISO
                </Button>
              </Space>
            ) : <Text type="secondary">Select an ISO file.</Text>}
          </Card>
        </div>
      </div>
    );
  }

  const saved = designs;
  return (
    <div>
      <Title level={4} style={{ marginTop: 0 }}>Pass-through device</Title>
      <Paragraph>Each row is a device on this host. Allow it, then set the name a guest uses and what that guest receives. Until you allow it, the device stays on the host and no guest can take it. One guest holds an allowed device at a time.</Paragraph>
      <Table
        size="small"
        pagination={false}
        rowKey="id"
        dataSource={shelf.devices}
        locale={{ emptyText: "No devices are listed." }}
        columns={[
          {
            title: "Allow",
            width: 72,
            render: (_, device) => (
              <Checkbox
                checked={Boolean(saved[device.id] && saved[device.id].allowed)}
                onChange={(event) => {
                  if (!event.target.checked) {
                    setDesigns(savePass(device.id, { allowed: false }));
                    return;
                  }
                  const current = saved[device.id] || {};
                  const patch = { allowed: true, restore: current.restore !== false };
                  if (typeof current.name !== "string" || !current.name.trim()) patch.name = defaultPassName(device);
                  if (device.kind === "pci" && !String(current.guestSlot || "").trim()) {
                    const used = new Set();
                    for (const other of shelf.devices) {
                      const item = saved[other.id];
                      if (other.id !== device.id && item && item.allowed && item.guestSlot) used.add(String(item.guestSlot).toLowerCase());
                    }
                    for (let slot = 6; slot < 32; slot += 1) {
                      const text = `${slot.toString(16).padStart(2, "0")}.0`;
                      if (!used.has(text)) {
                        patch.guestSlot = text;
                        break;
                      }
                    }
                  }
                  setDesigns(savePass(device.id, patch));
                }}
              />
            ),
          },
          {
            title: "Name",
            width: 200,
            render: (_, device) => {
              const item = saved[device.id] || {};
              const allowed = Boolean(item.allowed);
              return (
                <Space direction="vertical" size={2}>
                  <Input
                    disabled={!allowed}
                    value={typeof item.name === "string" ? item.name : ""}
                    placeholder="Name a guest uses"
                    onChange={(event) => setDesigns(savePass(device.id, { name: event.target.value }))}
                  />
                  {allowed && !(item.name || "").trim() ? <Text type="danger">A guest requests this device by this name.</Text> : null}
                </Space>
              );
            },
          },
          {
            title: "On this host",
            render: (_, device) => {
              const place = device.kind === "usb" ? usbPlace(device) : null;
              const mates = shelf.devices.filter((other) => other.id !== device.id && device.iommu_group != null && other.iommu_group === device.iommu_group);
              return (
                <Space direction="vertical" size={0}>
                  <Text strong>{device.name}</Text>
                  <Text type="secondary">{place ? `Bus ${place.bus}, port ${place.port}` : device.id}</Text>
                  <Text type="secondary">{device.driver ? `Host driver ${device.driver}` : "No host driver"}</Text>
                  {device.iommu_group != null ? <Text type="secondary">{mates.length ? `IOMMU group ${device.iommu_group} also has ${mates.map((other) => other.id).join(", ")}.` : `IOMMU group ${device.iommu_group} contains only this device.`}</Text> : null}
                  {device.host_input ? <Text type="danger">This keyboard is attached to the host. A guest that takes it uses this keyboard.</Text> : null}
                </Space>
              );
            },
          },
          {
            title: "Guest receives",
            render: (_, device) => {
              const item = saved[device.id] || {};
              if (!item.allowed) return "—";
              const attach = guestAttach(device, item, shelf.devices, saved);
              return (
                <Space direction="vertical" size={4}>
                  <Text code>{attach || "The guest attachment is not set."}</Text>
                  {device.kind === "pci" ? (
                    <Space>
                      <Text type="secondary">Guest PCI slot</Text>
                      <Input
                        style={{ width: 72 }}
                        value={item.guestSlot || ""}
                        onChange={(event) => setDesigns(savePass(device.id, { guestSlot: event.target.value }))}
                      />
                    </Space>
                  ) : null}
                  {device.kind === "pci" && !slotOk(item.guestSlot) ? <Text type="danger">Use a slot like 06.0.</Text> : null}
                  {device.kind === "pci" && slotOk(item.guestSlot) && !attach ? <Text type="danger">Guest slot {String(item.guestSlot).trim().toLowerCase()} is already used.</Text> : null}
                  <Checkbox
                    checked={item.restore !== false}
                    onChange={(event) => setDesigns(savePass(device.id, { restore: event.checked }))}
                  >
                    {item.restore !== false ? `When the guest stops, give it back to ${device.driver || "the host"}.` : "When the guest stops, leave it off the host driver."}
                  </Checkbox>
                </Space>
              );
            },
          },
          {
            title: "Can a guest take it",
            width: 160,
            render: (_, device) => {
              const allowed = Boolean(saved[device.id] && saved[device.id].allowed);
              return (
                <Space direction="vertical" size={0}>
                  <Text strong>{allowed ? "Yes" : "No"}</Text>
                  <Text type="secondary">{allowed ? "No guest holds it." : "It stays on the host."}</Text>
                </Space>
              );
            },
          },
        ]}
      />
    </div>
  );
}
