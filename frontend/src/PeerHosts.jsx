import { useEffect, useRef, useState } from "react";
import { Alert, Button, Card, Empty, Form, Input, Modal, Popconfirm, Space, Spin, Tag, Typography } from "antd";
import { ClusterOutlined, LinkOutlined, PlusOutlined, ReloadOutlined } from "@ant-design/icons";
import { auth } from "./Access.jsx";
import "./peerHosts.css";

function Identity({ host }) {
  return <div className="peer-identity">
    <strong>{host.name}</strong>
    <details><summary>Host fingerprint</summary><code>SHA-256 · {host.id}</code></details>
  </div>;
}

function Pairing({ session, issued, busy, decide, local }) {
  const { phase, remote, address, remaining, attempts } = session;
  const inviting = phase === "inviting";
  const review = phase === "review";
  const finishing = phase === "finishing";
  const title = {
    inviting: "Pairing code", review: "Incoming pairing request", connecting: "Connecting to peer",
    waiting: "Waiting for approval", finishing: "Saving peer identity",
  }[phase];
  return <Card className="peer-pair" title={title}
    extra={<Tag color="blue">{Math.floor(remaining / 60)}:{String(remaining % 60).padStart(2, "0")} left</Tag>}>
    {inviting && (issued?.id === session.id ? <>
      <Typography.Paragraph className="peer-code" copyable={{ text: issued.code }}>
        {issued.code.slice(0, 4)} {issued.code.slice(4)}
      </Typography.Paragraph>
      <p>On the other host, choose <b>Add peer host</b>. Enter an address it can reach for {local.name} and this code.
        Share the code privately. {attempts} {attempts === 1 ? "attempt" : "attempts"} left.</p>
    </> : <p>The code is only visible in the tab that generated it. Cancel to generate another.</p>)}
    {address && <p>{address}</p>}
    {remote && <Identity host={remote} />}
    {review && <p>Confirm this is the host you invited. Compare its fingerprint on the other host’s Peer Hosts page before approving.</p>}
    {phase === "waiting" && <p>Approve this request on {remote.name} in SYSTEM → Peer Hosts.</p>}
    <Space wrap>
      {(!inviting && !review) && <Spin size="small" />}
      {review && <Button type="primary" disabled={busy} onClick={() => decide("approve")}>Approve pairing</Button>}
      {!finishing && <Button danger={review} disabled={busy} onClick={() => decide("cancel")}>
        {review ? "Decline" : "Cancel pairing"}</Button>}
    </Space>
  </Card>;
}

export default function PeerHosts() {
  const [state, setState] = useState(null);
  const [issued, setIssued] = useState(null);
  const [adding, setAdding] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [loadError, setLoadError] = useState("");
  const [checks, setChecks] = useState({});
  const generation = useRef(0);
  const [form] = Form.useForm();

  async function refresh() {
    const current = ++generation.current;
    try {
      const next = await auth("peers");
      if (generation.current !== current) return;
      setState(next);
      setIssued(previous => next.session?.id === previous?.id ? previous : null);
      setLoadError("");
    } catch (e) {
      if (generation.current === current) {
        setLoadError(e.message);
        setIssued(null);
      }
    }
  }
  const active = Boolean(state?.session);
  useEffect(() => {
    if (busy) return;
    let stopped = false, timer;
    async function poll() {
      await refresh();
      if (!stopped) timer = setTimeout(poll, active ? 1000 : 8000);
    }
    poll();
    return () => { stopped = true; clearTimeout(timer); generation.current++; };
  }, [busy, active]);

  async function perform(action) {
    if (busy) return;
    generation.current++;
    setBusy(true);
    setError("");
    try { await action(); }
    catch (e) { setError(e.message); }
    finally { setBusy(false); }
  }

  function join(values) {
    perform(async () => {
      await auth("peers/join", "POST", values);
      form.resetFields();
      setAdding(false);
    });
  }

  function check(peer) {
    perform(async () => {
      setChecks(prev => ({ ...prev, [peer.id]: null }));
      const result = await auth("peers/" + peer.id + "/check", "POST");
      setChecks(prev => ({ ...prev, [peer.id]: { time: result.verified_at, paired: peer.paired_at } }));
    });
  }

  return <section className="vh-access vh-peers">
    <div className="vh-access-row">
      <h2>Peer Hosts</h2>
      <div>
        <Button aria-label="Refresh peer hosts" icon={<ReloadOutlined />} disabled={busy} onClick={refresh} />
        <Button icon={<LinkOutlined />} disabled={!state || active || busy || !!loadError}
          onClick={() => perform(async () => setIssued(await auth("peers/invite", "POST")))}>Generate pairing code</Button>
        <Button type="primary" icon={<PlusOutlined />} disabled={!state || active || busy || !!loadError}
          onClick={() => { setError(""); setAdding(true); }}>Add peer host</Button>
      </div>
    </div>
    <p>Pair two hosts to verify their identities. Pairing grants no access to VMs, devices or administrator sessions.</p>
    {loadError && <Alert showIcon type="error" message={loadError} />}
    {!adding && error && <Alert showIcon type="error" message={error} />}
    {!state && !loadError && <Spin />}
    {state && <>
      <Card size="small">
        <div className="peer-local"><ClusterOutlined /><span>This host</span><Identity host={state.host} /></div>
      </Card>
      {state.notice && <Alert showIcon type="warning" message={state.notice} />}
      {active && !loadError && <Pairing session={state.session} issued={issued} busy={busy} local={state.host}
        decide={action => perform(() => auth("peers/sessions/" + state.session.id + "/" + action, "POST"))} />}
      <Card title={"Paired hosts (" + state.peers.length + ")"}>
        {!!state.peers.length && <Alert type="info" showIcon message="Set device permissions and return addresses for paired hosts."
          action={<Button href="#devices/access">Manage device access</Button>} />}
        {!state.peers.length && <Empty image={Empty.PRESENTED_IMAGE_SIMPLE}
          description={active ? "No paired hosts yet" : "Generate a code here or enter one from another host."} />}
        {state.peers.map(peer => <div className="peer-record" key={peer.id}>
          <Identity host={peer} />
          <div>{peer.address || "Incoming pairing"}<small>Paired {new Date(peer.paired_at).toLocaleString()}</small>
            {checks[peer.id]?.paired === peer.paired_at &&
              <small>Verified {new Date(checks[peer.id].time).toLocaleString()}</small>}</div>
          <Space wrap>
            {peer.address && <Button disabled={busy} onClick={() => check(peer)}>Verify connection</Button>}
            <Popconfirm title={"Revoke trust for " + peer.name + "?"} okText="Revoke" okButtonProps={{ danger: true }}
              description="This removes local trust. Remove the record on the other host separately."
              onConfirm={() => perform(() => auth("peers/" + peer.id, "DELETE"))}>
              <Button disabled={busy} danger>Revoke</Button>
            </Popconfirm>
          </Space>
        </div>)}
      </Card>
    </>}
    <Modal open={adding} title="Add peer host" okText="Request pairing" confirmLoading={busy}
      onOk={() => form.submit()} onCancel={() => { if (!busy) { form.resetFields(); setAdding(false); setError(""); } }}>
      <p>Generate a pairing code on the other host in SYSTEM → Peer Hosts.</p>
      <Form form={form} layout="vertical" onFinish={join}>
        <Form.Item name="address" label="Peer address" rules={[{ required: true }]}
          extra="Enter a hostname, IP, host:port or HTTPS origin. The default port for a bare host is 8080.">
          <Input placeholder="192.0.2.10:8080" maxLength={300} autoComplete="off" />
        </Form.Item>
        <Form.Item name="code" label="Pairing code" rules={[{ required: true, pattern: /^\d{4}[ -]?\d{4}$/, message: "Enter eight digits." }]}>
          <Input placeholder="0000 0000" inputMode="numeric" autoComplete="one-time-code" maxLength={9} onPressEnter={() => form.submit()} />
        </Form.Item>
      </Form>
      {error && <Alert type="error" message={error} showIcon />}
    </Modal>
  </section>;
}
