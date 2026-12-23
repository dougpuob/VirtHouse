import { useState } from "react";
import { Button, Card, Descriptions, List, Space, Table, Typography } from "antd";
import { formatBytes, mediaOf } from "./iso.js";
import { isoPath } from "./packer.js";

const { Paragraph, Text, Title } = Typography;

export default function Resource({ mode, config, shelf, onOpen, onTemplate }) {
  const [selectedIso, setSelectedIso] = useState(shelf.isos[0] ? shelf.isos[0].name : null);
  const iso = shelf.isos.find((item) => item.name === selectedIso) || shelf.isos[0];
  const media = iso ? mediaOf(iso) : null;

  if (mode === "resource") {
    return (
      <div>
        <Title level={4} style={{ marginTop: 0 }}>Resource</Title>
        <Paragraph>ISO image and pass-through device each have their own page for choosing and setting that resource.</Paragraph>
        <Table
          pagination={false}
          rowKey="key"
          dataSource={[
            { key: "iso", page: "ISO image", count: shelf.isos.length, detail: "Operating system install images" },
            { key: "devices", page: "Devices", count: "Live", detail: "Passthrough status and reservations" },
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

  return null;
}
