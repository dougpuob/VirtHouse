const taskArgs = [
  ["-w, --workdir <DIR>", "執行程式的工作目錄。預設值「.」在 VM 代表工作區根目錄，在本機代表目前目錄。"],
  ["--timeout <TIME>", "程式執行時限。可填正整數秒數，或加上 s、m、h，例如 30s、10m、2h。預設不限時，逾時回傳 124。"],
  ["-- <COMMAND> [ARGS…]", "必填。把程式名稱和引數放在 -- 之後。vh 不會自動啟動 shell，也不會配置互動式終端機。需要管線或重新導向時，請明確指定 shell。"],
];

export const commands = [
  {
    name: "vh vm list",
    title: "列出 RVM",
    summary: "列出目標主機上所有 VM 的 ID、名稱與狀態。遠端查詢需在 SYSTEM → API Token 啟用 Allow listing all VMs。權限不足時結束碼為 125。查詢成功但主機沒有 VM 時結束碼為 0。",
    usage: "vh vm list",
    args: [],
    examples: [
      ["依目前的環境設定查詢 VM", "vh vm list"],
      ["在主機上查詢本機 VM，保留目前的環境設定", "env -u VH_HOST -u VH_TOKEN vh vm list"],
    ],
  },
  {
    name: "vh exec",
    title: "在現有 RVM 或本機執行程式",
    summary: "執行一個程式並回傳結束碼。指令結束後，原本的 VM 會繼續運行。",
    usage: "vh exec -t <TARGET> [OPTIONS] -- <COMMAND> [ARGS…]",
    args: [
      ["-t, --target <TARGET>", "必填。填入 VM ID、名稱或 vm:名稱。使用 local 在主機上執行。若 VM 名稱是 local，請用 vm:local。"],
      ...taskArgs,
    ],
    examples: [
      ["查看 Ubuntu VM 的核心版本", "vh exec -t ubuntu2404 -- uname -a"],
      ["在 VM 的 project 目錄執行測試，最多等 10 分鐘", "vh exec -t ubuntu2404 -w project --timeout 10m -- python3 -m unittest"],
      ["在本機查看工作目錄", "vh exec -t local -- pwd"],
    ],
  },
  {
    name: "vh cp",
    title: "在主機與 RVM 之間複製檔案",
    summary: "一端是主機路徑，另一端用 VM:路徑 指定。VM 可以是名稱或 ID。客端路徑以 virthouse 使用者的 workspace 為根目錄，請勿使用 .. 或符號連結。",
    usage: "vh cp [-r] [-p] <SOURCE> <DESTINATION>",
    args: [
      ["<SOURCE>", "必填。要複製的檔案或目錄。來源目錄加上結尾的 / 表示只複製裡面的內容。"],
      ["<DESTINATION>", "必填。目標檔名或目錄。路徑以 / 結尾時當作目錄處理。已有的同名檔案會被覆寫。"],
      ["-r, --recursive", "遞迴複製整個目錄及子目錄。複製目錄時必填。"],
      ["-p, --preserve", "保留檔案修改時間，在 Unix 上也保留一般檔案權限。"],
    ],
    examples: [
      ["將本機檔案上傳到 VM", "vh cp ./README.md ubuntu2404:README.md"],
      ["複製專案內容並保留檔案權限", "vh cp -r -p ./project/ ubuntu2404:project/"],
      ["將 VM 的報告下載到本機", "vh cp ubuntu2404:project/report.txt ./report.txt"],
    ],
  },
  {
    name: "vh device",
    title: "查詢與預約直通裝置",
    summary: "在 SYSTEM → Devices 授權 Runner Token。透過 VH_HOST 查詢入口主機和已授權的直連 Host。",
    usage: "vh device list [--available] [--model <MODEL>] [--json]\nvh device lock <DEVICE> [--host <HOST>]\nvh device unlock <LEASE>",
    args: [
      ["list", "自動查詢入口及已授權的直連主機，無須指定 Host。可依型號、名稱或可用性篩選，或輸出 JSON。"],
      ["lock", "預約指定裝置並輸出預約 ID。有效時間由裝置所在主機的 SYSTEM → Settings 決定。省略 --host 時只會預約入口主機的裝置。選其他主機時，用 --host 指定名稱或清單中的 Host ID。"],
      ["unlock", "用相同的入口與 Token 提前歸還尚未使用的預約。"],
    ],
    examples: [
      ["列出可用的 HTX301", "vh device list --available --model HTX301"],
      ["預約入口主機上的裝置", "vh device lock 0000:04:00.0"],
      ["在 peer 預約裝置", "vh device lock 0000:04:00.0 --host peer"],
    ],
  },
  {
    name: "vh run",
    title: "啟動臨時 RVM 執行任務",
    summary: "遠端模式預設在入口主機啟動 VM。加上 --lease 後由預約決定目標，不用再指定主機。",
    warning: "任務結束後會刪除臨時 VM。請用 --download 保留結果。若要讓 VM 持續運行，請從 VM Images 啟動。",
    usage: "vh run --image <IMAGE> [OPTIONS] -- <COMMAND> [ARGS…]",
    args: [
      ["--image <IMAGE>", "必填。指定狀態為 usable 的映像檔名稱、顯示名稱或檔名。有重名時請使用完整檔名。"],
      ["--lease <LEASE>", "在預約到期前交給 RVM。使用相同的入口與 Token，從裝置所在的 Host 選擇映像檔，執行結束自動歸還裝置。"],
      ["--cpus <N>", "分配的虛擬 CPU 數量。預設沿用映像檔設定，未設定時使用 2 顆。"],
      ["--memory <SIZE>", "記憶體容量。使用整數加上 MiB 或 GiB，例如 4096MiB 或 8GiB。預設沿用映像檔設定，未設定時使用 4096MiB。"],
      ["--upload <LOCAL=GUEST>", "執行前從主機上傳檔案或目錄。可重複使用。客端路徑相對於工作區根目錄。"],
      ["--download <GUEST=LOCAL>", "執行後從 VM 下載檔案或目錄。可重複使用。即使指定了 -w，客端路徑仍從工作區根目錄開始。"],
      ["--boot-timeout <SECONDS>", "等候 VM 可連線的秒數，預設為 180。程式執行時限由 --timeout 另外設定。"],
      ...taskArgs,
    ],
    examples: [
      ["分配 4 顆 vCPU 和 8 GiB 記憶體，查看核心版本", "vh run --image ubuntu2404-q35-2.qcow2 --cpus 4 --memory 8GiB -- uname -a"],
      ["上傳文字檔，統計行數後下載結果", "vh run --image ubuntu2404-q35-2.qcow2 --upload ./README.md=input.txt --download result.txt=./result.txt --timeout 30s -- sh -c 'wc -l input.txt > result.txt'"],
    ],
  },
  {
    name: "vh help",
    title: "查詢說明與版本",
    summary: "在終端機查詢已安裝的 vh 支援哪些指令和選項。",
    usage: "vh help [COMMAND…]",
    args: [
      ["[COMMAND…]", "選填。省略時列出所有公開指令。可以指定子指令，例如 vm list。"],
      ["-h, --help", "顯示使用說明。可放在 vh 或子指令之後，例如 vh run --help。"],
      ["-V, --version", "顯示本機 vh 版本。請直接接在 vh 後面。"],
    ],
    examples: [
      ["列出可用指令", "vh --help"],
      ["查看臨時 VM 的選項", "vh help run"],
      ["確認 CLI 版本", "vh --version"],
    ],
  },
];

export function searchCommands(query) {
  const terms = query.toLowerCase().trim().split(/\s+/);
  return commands.filter(command => {
    const text = [command.name, command.title, command.summary, command.warning, command.usage,
      ...command.args.flat(), ...command.examples.flat()].join(" ").toLowerCase();
    return terms.every(term => text.includes(term));
  });
}
