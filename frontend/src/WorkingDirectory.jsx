import { useEffect, useState } from "react";
import { Alert, Button, Select, Space, Table, Typography } from "antd";
import { ReloadOutlined } from "@ant-design/icons";

function fileSize(bytes) {
  if (bytes == null) return "-";
  const units = ["B", "KiB", "MiB", "GiB", "TiB"];
  let index = 0;
  while (bytes >= 1024 && index < units.length - 1) { bytes /= 1024; index++; }
  return `${bytes.toFixed(index ? 1 : 0)} ${units[index]}`;
}

export default function WorkingDirectory({ id }) {
  const [scope, setScope] = useState("home");
  const [revision, setRevision] = useState(0);
  const [data, setData] = useState(null);
  const [error, setError] = useState("");
  const [loading, setLoading] = useState(true);
  useEffect(() => {
    const controller = new AbortController();
    async function load() {
      setLoading(true);
      setError("");
      try {
        const res = await fetch(`/api/v1/vms/${encodeURIComponent(id)}/directory?runtime=${scope === "runtime"}`, { signal: controller.signal });
        const result = await res.json();
        if (!res.ok) throw new Error(result.detail || "Cannot list files.");
        if (!controller.signal.aborted) setData(result);
      } catch (err) {
        if (!controller.signal.aborted) setError(err.message);
      } finally {
        if (!controller.signal.aborted) setLoading(false);
      }
    }
    load();
    return () => controller.abort();
  }, [id, scope, revision]);

  return (
    <Space direction="vertical" style={{ width: "100%" }}>
      <Space wrap>
        <Select aria-label="Directory location" size="small" style={{ width: 160 }} value={scope}
          options={[{ value: "home", label: "Guest home" }, { value: "runtime", label: "VM runtime files" }]}
          onChange={next => { setData(null); setScope(next); }} />
        <Button size="small" icon={<ReloadOutlined />} loading={loading} onClick={() => setRevision(n => n + 1)}>Refresh</Button>
      </Space>
      {error && <Alert type="warning" showIcon message={error} />}
      {data && <Typography.Text type="secondary">{data.path} ({data.entries.length})</Typography.Text>}
      {data && <Table size="small" rowKey="name" dataSource={data.entries} scroll={{ x: 530 }}
        pagination={{ pageSize: 25, hideOnSinglePage: true, showSizeChanger: false, simple: true }} columns={[
          { title: "Name", dataIndex: "name", defaultSortOrder: "ascend", sorter: (a, b) => a.name.localeCompare(b.name),
            render: name => <span style={{ overflowWrap: "anywhere" }}>{name}</span> },
          { title: "Type", dataIndex: "kind", sorter: (a, b) => a.kind.localeCompare(b.kind) },
          { title: "Size", dataIndex: "size", align: "right", render: fileSize, sorter: (a, b) => (a.size ?? -1) - (b.size ?? -1) },
          { title: "Modified", dataIndex: "modified", render: value => new Date(value * 1000).toLocaleString(), sorter: (a, b) => a.modified - b.modified },
        ]} />}
    </Space>
  );
}
