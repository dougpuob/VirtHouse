import { useEffect, useState } from "react";
import { Alert, Input, Select, Space, Table, Tag, Typography } from "antd";

const { Text } = Typography;

export function useGuestStats(vm, network, processes, period) {
  const [sample, setSample] = useState(null);
  const id = vm?.id;
  const running = ["ready", "booting"].includes(vm?.status);
  const key = `${id}:${vm?.pid}:${running}:${network}:${processes}`;
  useEffect(() => {
    if (!running || (!network && !processes)) return;
    const controller = new AbortController();
    let timer;
    async function poll() {
      const started = performance.now();
      if (!document.hidden) {
        try {
          const url = `/api/v1/vms/${encodeURIComponent(id)}/monitor?network=${network}&processes=${processes}`;
          const response = await fetch(url, { signal: controller.signal, cache: "no-store" });
          const data = await response.json();
          if (!response.ok) throw new Error(data.detail || "Guest query failed");
          if (!controller.signal.aborted) setSample({ key, data });
        } catch (error) {
          if (!controller.signal.aborted) setSample(previous => {
            const last = previous?.key === key ? previous.data : null;
            if (last?.error === error.message) return previous;
            return { key, data: { ...last, error: error.message } };
          });
        }
      }
      if (!controller.signal.aborted) {
        const elapsed = performance.now() - started;
        timer = setTimeout(poll, Math.max(0, period * 1000 - elapsed));
      }
    }
    poll();
    return () => { controller.abort(); clearTimeout(timer); };
  }, [id, key, running, network, processes, period]);
  if (!running) return { error: "VM is not running." };
  return sample?.key === key ? sample.data : null;
}

function GuestNotice({ guest }) {
  return guest?.error ? <Alert type="warning" showIcon message={guest.error} /> : <Text type="secondary">Waiting for guest data...</Text>;
}

function bytes(value) {
  if (value == null) return "N/A";
  const units = ["B", "KiB", "MiB", "GiB", "TiB"];
  let i = 0;
  while (value >= 1024 && i < units.length - 1) { value /= 1024; i++; }
  return `${value.toFixed(i ? 1 : 0)} ${units[i]}`;
}

function Flow({ label, time, value, color }) {
  const [samples, setSamples] = useState([]);
  useEffect(() => {
    setSamples(prev => {
      if (value == null || time == null) return [];
      const last = prev.at(-1);
      if (!last || last.value > value || time < last.time) return [{ time, value }];
      if (time === last.time) return prev;
      return [...prev.slice(-30), { time, value, rate: (value - last.value) / (time - last.time) }];
    });
  }, [time, value]);
  const rates = samples.slice(1).map(s => s.rate);
  const peak = Math.max(1, ...rates);
  const points = rates.map((rate, i) => `${(30 - rates.length + i) * 4},${25 - rate / peak * 23}`).join(" ");
  return (
    <div style={{ flex: "1 1 155px", fontVariantNumeric: "tabular-nums" }}>
      <Text style={{ color }}>{label}</Text>{" "}
      <Text strong>{rates.length ? `${bytes(rates.at(-1))}/s` : value == null ? "N/A" : "Sampling..."}</Text>
      <svg width="100%" height="28" viewBox="0 0 116 28" preserveAspectRatio="none" style={{ display: "block", background: "#fafafa" }}>
        <title>{`Recent ${label} rates, peak ${bytes(Math.max(0, ...rates))}/s`}</title>
        <polyline points={points} stroke={color} strokeWidth="2" vectorEffect="non-scaling-stroke" fill="none" />
      </svg>
      <Text type="secondary">{bytes(value)} total</Text>
    </div>
  );
}

const flows = { display: "flex", flexWrap: "wrap", gap: 12 };

export function Monitor({ vm, guest, qmp }) {
  return (
    <Space direction="vertical" style={{ width: "100%" }}>
      <Space wrap><Text strong>Network</Text><Text>{vm.guest_ip}</Text></Space>
      {guest?.rx == null ? <GuestNotice guest={guest} /> : <>
        <Space wrap><Tag>{guest.connections} established TCP</Tag><Tag>{guest.peers} peer IPs</Tag>
          {guest.error && <Tag color="warning" title={guest.error}>Last sample · retrying</Tag>}
        </Space>
        <div style={flows}>
          <Flow label="Receive" time={guest.sampled_at} value={guest.rx} color="#0958d9" />
          <Flow label="Send" time={guest.sampled_at} value={guest.tx} color="#006d75" />
        </div>
      </>}
      <Text type="secondary">Subnet {vm.subnet} / Gateway {vm.gateway}</Text>
      {!qmp?.blocks?.length && <Text type="secondary">{qmp?.error || (qmp ? "No disks reported." : "Waiting for QEMU...")}</Text>}
      {qmp?.blocks?.map(disk => (
        <div key={disk.device} style={{ borderTop: "1px solid #eee", paddingTop: 8 }}>
          <Space wrap><Text strong>Disk {disk.device}</Text><Tag>{bytes(disk.virtual_mb == null ? null : disk.virtual_mb * 1048576)} virtual</Tag></Space>
          <div style={flows}>
            <Flow label="Read" time={qmp.sampled_at} value={disk.read_bytes} color="#0958d9" />
            <Flow label="Write" time={qmp.sampled_at} value={disk.written_bytes} color="#006d75" />
          </div>
        </div>
      ))}
    </Space>
  );
}

export function GuestProcesses({ guest, period, onPeriodChange }) {
  const [query, setQuery] = useState("");
  const refresh = (
    <Space size={6}>
      <Text type="secondary">Refresh every</Text>
      <Select size="small" aria-label="Process refresh interval" style={{ width: 76 }}
        value={period} onChange={onPeriodChange}
        options={[1, 2, 3, 5, 10].map(value => ({ value, label: `${value} s` }))} />
    </Space>
  );
  if (!guest?.processes) return <Space direction="vertical">{refresh}<GuestNotice guest={guest} /></Space>;
  const rows = guest.processes;
  const counts = new Map();
  for (const { state } of rows) counts.set(state, (counts.get(state) || 0) + 1);
  const visible = rows.filter(row => `${row.pid} ${row.name} ${row.state}`.toLowerCase().includes(query.toLowerCase().trim()));
  return (
    <Space direction="vertical" style={{ width: "100%" }}>
      <Space wrap size={4}>
        <Text strong>{rows.length} processes</Text>
        {guest.error && <Tag color="warning" title={guest.error}>Last sample · retrying</Tag>}
        {Array.from(counts, ([state, count]) => <Tag key={state}>{state} {count}</Tag>)}
      </Space>
      <div style={{ display: "flex", flexWrap: "wrap", gap: 8 }}>
        <Input size="small" style={{ flex: "1 1 180px" }} allowClear placeholder="Filter by PID, name or state" value={query} onChange={event => setQuery(event.target.value)} />
        {refresh}
      </div>
      <Table size="small" rowKey="pid" dataSource={visible} pagination={{ pageSize: 25, showSizeChanger: false, simple: true }} scroll={{ x: 400 }} columns={[
        { title: "PID", dataIndex: "pid", sorter: (a, b) => a.pid - b.pid },
        { title: "Name", dataIndex: "name", sorter: (a, b) => a.name.localeCompare(b.name) },
        { title: "State", dataIndex: "state", sorter: (a, b) => a.state.localeCompare(b.state) },
        { title: "Memory", dataIndex: "memory", render: bytes, sorter: (a, b) => a.memory - b.memory, defaultSortOrder: "descend" },
      ]} />
    </Space>
  );
}
