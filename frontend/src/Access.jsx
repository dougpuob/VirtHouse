import { useEffect, useState } from "react";
import { Alert, Button, Card, Empty, Form, Input, Modal, Popconfirm, Spin, Tag, Typography } from "antd";
import { KeyOutlined, LockOutlined, PlusOutlined, ReloadOutlined, UserOutlined } from "@ant-design/icons";
import "./access.css";

export async function auth(path, method = "GET", body) {
  const response = await fetch("/api/v1/auth/" + path, {
    method, cache: "no-store",
    headers: body ? { "Content-Type": "application/json" } : {},
    body: body ? JSON.stringify(body) : undefined,
  });
  if (response.status === 204) return;
  const result = await response.json();
  if (response.status === 404 && path === "session") return { legacy: true };
  if (!response.ok) throw Error(typeof result.detail === "string" ? result.detail : "Request failed.");
  return result;
}

function PasswordForm({ onSession, login = false }) {
  const [form] = Form.useForm();
  const [pending, setPending] = useState(false);
  const [error, setError] = useState("");
  const [saved, setSaved] = useState(false);
  async function submit({ username, password, new_password }) {
    setPending(true);
    setError("");
    setSaved(false);
    try {
      const session = login ? await auth("login", "POST", { username, password }) :
        await auth("password", "PUT", { current_password: password, new_password });
      form.resetFields();
      onSession(session);
      setSaved(true);
    } catch (e) {
      setError(e.message);
    } finally { setPending(false); }
  }
  return <Form form={form} layout="vertical" size="large" onFinish={submit} initialValues={{ username: "admin" }}>
    {login && <Form.Item name="username" label="Username" rules={[{ required: true }]}>
      <Input autoComplete="username" prefix={<UserOutlined />} />
    </Form.Item>}
    <Form.Item name="password" label={login ? "Password" : "Current password"} rules={[{ required: true }]}>
      <Input.Password autoComplete="current-password" prefix={<LockOutlined />} />
    </Form.Item>
    {!login && <>
      <Form.Item name="new_password" label="New password" rules={[{ required: true, message: "Enter a password." }]}>
        <Input.Password autoComplete="new-password" />
      </Form.Item>
      <Form.Item name="confirm" label="Confirm new password" dependencies={["new_password"]}
        rules={[{ required: true }, ({ getFieldValue }) => ({
          validator: (_, value) => value === getFieldValue("new_password") ? Promise.resolve() : Promise.reject(Error("Passwords do not match.")),
        })]}>
        <Input.Password autoComplete="new-password" />
      </Form.Item>
    </>}
    {error && <Alert type="error" showIcon message={error} />}
    {saved && !login && <Alert type="success" showIcon message="Password changed. Other sessions have been signed out." />}
    <Button type="primary" block htmlType="submit" loading={pending}>{login ? "Sign in" : "Change password"}</Button>
  </Form>;
}

export function AccessGate({ children }) {
  const [session, setSession] = useState(null);
  const [error, setError] = useState("");
  function check() {
    setError("");
    auth("session").then(setSession).catch(e => setError(e.message));
  }
  useEffect(check, []);
  async function logout() {
    try { setSession(await auth("logout", "POST")); }
    catch (e) { setError(e.message); }
  }
  if (session?.legacy || (session?.username && !session.must_change && !error)) {
    return children({ session, setSession, logout, expired: () => setSession({}) });
  }
  return <div className="vh-signin">
    <Card>
      <h1>VirtHouse</h1>
      {error ? <Alert type="error" message={error} action={<Button onClick={check}>Retry</Button>} /> :
        !session ? <Spin /> : session.must_change ? <>
          <h2>Set a password for admin</h2>
          <p>Enter the current password, then choose any non-empty password. You can keep the current one.</p>
          <PasswordForm key="change" onSession={setSession} />
          <Button type="link" block onClick={logout}>Sign out</Button>
        </> : <PasswordForm key="login" login onSession={setSession} />}
    </Card>
  </div>;
}

export function Users({ setSession }) {
  return <section className="vh-access">
    <h2>Users</h2>
    <Card className="vh-admin">
      <div className="vh-access-row"><h3><UserOutlined /> admin</h3><Tag color="blue">Administrator</Tag></div>
      <p>Changing your password signs out other browser sessions. API tokens stay active.</p>
      <PasswordForm onSession={setSession} />
    </Card>
  </section>;
}

function stamp(value) {
  return value ? new Date(value).toLocaleString() : "Never";
}

export function Tokens() {
  const [tokens, setTokens] = useState(null);
  const [creating, setCreating] = useState(false);
  const [name, setName] = useState("");
  const [issued, setIssued] = useState(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  async function refresh() {
    setBusy(true);
    setError("");
    try { setTokens(await auth("tokens")); }
    catch (e) { setError(e.message); }
    finally { setBusy(false); }
  }
  useEffect(() => { refresh(); }, []);
  async function create() {
    if (!name.trim() || busy) return;
    setBusy(true);
    setError("");
    try {
      const result = await auth("tokens", "POST", { name: name.trim() });
      setIssued(result);
      setCreating(false);
      setName("");
      await refresh();
    } catch (e) { setError(e.message); }
    finally { setBusy(false); }
  }
  async function setVmList(token) {
    setBusy(true);
    setError("");
    try {
      await auth("tokens/" + token.id + "/vm-list", "PUT", { enabled: !token.list_all_vms });
      await refresh();
    } catch (e) { setError(e.message); }
    finally { setBusy(false); }
  }
  async function revoke(id) {
    setBusy(true);
    setError("");
    try {
      await auth("tokens/" + id, "DELETE");
      setTokens(list => list.filter(t => t.id !== id));
    } catch (e) { setError(e.message); }
    finally { setBusy(false); }
  }
  return <section className="vh-access">
    <div className="vh-access-row">
      <h2>API Token</h2>
      <div>
        <Button aria-label="Refresh tokens" icon={<ReloadOutlined />} disabled={busy} onClick={refresh} />
        <Button aria-label="New token" type="primary" size="large" icon={<PlusOutlined />} disabled={busy}
          onClick={() => { setError(""); setCreating(true); }}>New token</Button>
      </div>
    </div>
    <p>Each token can operate only its own temporary VMs. Allow a token to list all VMs on this host to share their IDs, names and status.</p>
    {!!tokens?.length && <Alert type="info" showIcon message="Device reservations need a separate grant."
      action={<Button href="#devices/access">Manage device access</Button>} />}
    {!creating && error && <Alert type="error" showIcon message={error} />}
    <Card loading={tokens === null && busy}>
      {!tokens?.length ? <Empty description="No API tokens" image={Empty.PRESENTED_IMAGE_SIMPLE} /> :
        tokens.map(t => <div className="vh-token" key={t.id}>
          <div>
            <strong><KeyOutlined /> {t.name}</strong><small>ID · {t.id}</small>
            <Popconfirm title={t.list_all_vms ? "Disable VM listing for this token?" : "Allow " + t.name + " to list all VMs?"}
              description="This only changes visibility of VM IDs, names and status."
              okText={t.list_all_vms ? "Disable" : "Allow"} onConfirm={() => setVmList(t)}>
              <Button size="small" disabled={busy}>{t.list_all_vms ? "Disable VM listing" : "Allow listing all VMs"}</Button>
            </Popconfirm>
          </div>
          <div><small>Created</small>{stamp(t.created_at)}</div>
          <div><small>Last used</small>{stamp(t.last_used_at)}</div>
          <Popconfirm title={"Revoke " + t.name + "?"} description="This also stops its temporary VMs."
            okText="Revoke" okButtonProps={{ danger: true }} onConfirm={() => revoke(t.id)}>
            <Button danger disabled={busy}>Revoke</Button>
          </Popconfirm>
        </div>)}
    </Card>
    <Card title="Connect with vh">
      <p>Save VH_TOKEN as a CI secret. Set VH_HOST to the HTTPS address of this host on the runner. To use <code>vh vm list</code>, enable <strong>Allow listing all VMs</strong> for the token.</p>
      <pre>{'export VH_HOST=' + (location.protocol === 'https:' ? location.origin : 'https://your-host.example.com') + '\nvh vm list'}</pre>
      <a href="#doc/vh-cli">Open vh-cli examples</a>
    </Card>
    <Modal title="New API token" open={creating} okText="Create token" confirmLoading={busy}
      okButtonProps={{ disabled: !name.trim() }} onOk={create}
      onCancel={() => { if (!busy) { setCreating(false); setName(""); setError(""); } }}>
      <label>Token name<Input autoFocus placeholder="gitlab-runner-01" value={name} maxLength={64}
        onChange={e => setName(e.target.value)} onPressEnter={create} /></label>
      {error && <Alert type="error" showIcon message={error} />}
    </Modal>
    {issued && <Modal open title={"Token created · " + issued.name} maskClosable={false} keyboard={false}
      closable={false} footer={<>
        <Button href="#devices/access">Manage device access</Button>
        <Button type="primary" onClick={() => setIssued(null)}>Done</Button>
      </>}>
      <Alert showIcon type="warning" message="Copy this token now. It will not be shown again." />
      <Typography.Paragraph className="vh-secret" copyable={{ text: issued.token }}>{issued.token}</Typography.Paragraph>
      Save it as VH_TOKEN in your runner’s secret store.
    </Modal>}
  </section>;
}
