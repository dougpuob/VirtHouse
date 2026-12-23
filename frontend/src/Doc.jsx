import { useRef, useState } from "react";
import { Button, Empty, Input, Typography } from "antd";
import { CodeOutlined, SearchOutlined, WarningOutlined } from "@ant-design/icons";
import { commands, searchCommands } from "./vhCli.mjs";
import "./doc.css";

function Command({ command }) {
  return <article className="cli-command">
    <h3><code>{command.name}</code>{command.title}</h3>
    <p>{command.summary}</p>
    {command.warning && <p className="cli-warning"><WarningOutlined />{command.warning}</p>}
    {command.args.length > 0 && <>
      <pre className="cli-usage">{command.usage}</pre>
      <dl>
        {command.args.map(([flag, text]) => <div key={flag}>
          <dt><code>{flag}</code></dt>
          <dd>{text}</dd>
        </div>)}
      </dl>
    </>}
    <h4>範例</h4>
    {command.examples.map(([caption, text]) => <div className="cli-example" key={text}>
      <p>{caption}</p>
      <Typography.Paragraph copyable={{ text, tooltips: ["複製指令", "已複製"] }}>
        <span>{text}</span>
      </Typography.Paragraph>
    </div>)}
  </article>;
}

export default function Doc() {
  const top = useRef(null);
  const [query, setQuery] = useState("");
  const [selected, setSelected] = useState("");
  const results = selected ? commands.filter(c => c.name === selected) : searchCommands(query);

  function select(name, search = "") {
    top.current.scrollIntoView({ block: "nearest" });
    setSelected(name);
    setQuery(search);
  }

  return <section className="cli-doc" lang="zh-Hant" aria-label="vh-cli">
    <div ref={top}>
      <h2><CodeOutlined />vh-cli</h2>
      <p>在 VirtHouse 的 Linux 主機終端機執行下列指令。範例中的 ubuntu2404 和映像檔名請換成實際名稱。</p>
      <p>操作客端前，請確認該映像檔已啟用受管理的 SSH，且 Guest Agent 已就緒。</p>
    </div>
    <div className="cli-remote">
      <strong>什麼時候要指定 Host？</strong>
      <p><code>VH_HOST</code> 是入口網址，搭配該入口核發的 <code>VH_TOKEN</code>。兩者都沒設定時，VM 指令操作本機，裝置指令需要設定兩者。</p>
      <p>查詢裝置時若收到 403，請檢查 Runner 授權。若清單只有表頭，請到裝置頁準備並啟用硬體。</p>
      <div style={{ display: "flex", gap: 8, flexWrap: "wrap" }}>
        <Button href="#api-token">管理 Token</Button>
        <Button href="#devices/access">設定 Runner 授權</Button>
        <Button href="#devices">管理裝置</Button>
      </div>
      <p>例如入口是 demo，<code>vh device list</code> 會一起查詢 demo 和已授權的直連主機。預約 demo 的裝置可省略 <code>--host</code>，預約 peer 的裝置才加 <code>--host peer</code>。</p>
      <pre className="cli-usage">{'lease=$(vh device lock 0000:04:00.0 --host peer) || exit 1\nvh run --lease "$lease" --image ubuntu2404-q35-2.qcow2 -- uname -a'}</pre>
      <p>取得預約後，維持相同入口與 Token。<code>vh run --lease</code> 和 <code>vh device unlock</code> 都會自動找到 peer。一般 <code>vh run</code> 在入口開機，<code>vh exec -t local</code> 則永遠在執行指令的電腦上執行。</p>
    </div>
    <details className="cli-remote">
      <summary>從另一台 Linux 主機或 CI Runner 連線</summary>
      <p>到 SYSTEM → API Token 建立專用 Token，存入 CI 的 VH_TOKEN 秘密變數。安裝支援遠端模式的 vh 和 curl，將 VH_HOST 設為 VirtHouse 的 HTTPS 網址。</p>
      <pre className="cli-usage">{"export VH_HOST=" + (location.protocol === "https:" ? location.origin : "https://your-host.example.com") + "\nvh vm list\nvh run --image ubuntu2404-q35-2.qcow2 -- uname -a"}</pre>
      <p><code>vh vm list</code> 列出目標主機的所有 VM。遠端查詢需先在 SYSTEM → API Token 選擇 Allow listing all VMs。未授權時會顯示權限錯誤。操作權限仍限自己建立的臨時 VM。執行上限為一小時，每次傳輸上限為 256 MiB。遠端模式會在指令結束後回傳輸出，不支援互動輸入。-t local 一律在 Runner 本機執行。</p>
    </details>
    <div className="cli-tools">
      <div role="group" aria-label="選擇指令">
        {["", ...commands.map(c => c.name)].map(name =>
          <Button key={name} type={selected === name && !query ? "primary" : "text"}
            aria-pressed={selected === name && !query} onClick={() => select(name)}>{name || "全部"}</Button>)}
      </div>
      <Input allowClear prefix={<SearchOutlined />} placeholder="搜尋指令、引數或範例" aria-label="搜尋指令、引數或範例"
        value={query} onChange={e => select("", e.target.value)} />
    </div>
    {results.map(command => <Command key={command.name} command={command} />)}
    {!results.length && <Empty description="找不到符合的指令"><Button onClick={() => select("")}>顯示全部</Button></Empty>}
  </section>;
}
