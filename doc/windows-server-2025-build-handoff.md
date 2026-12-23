# Windows Server 2025 QCOW2 建置交接

任務：取得使用者的建置授權後，使用 VirtHouse 既有 Packer 流程，在隔離實驗室建立並驗收一份 Windows Server 2025 Standard Evaluation (Desktop Experience) 獨立 QCOW2。這份文件本身不是執行授權。不要發布到共用或正式環境。

## 目前狀態

- 範本 `config/packer-templates/windows-server-2025.yaml`，ID `windows-server-2025`。透過 `include` 沿用 `windows-11-dev.yaml` 安裝階段。若在另一個 worktree 執行，先確認包含上述變更以及 `backend/virthouse/build/plan.py` 的選單配對修正。
- 已確認本機 ISO 檔名配對、VirtIO 2k25 媒體清單、XML 結構、API 測試、使用測試媒體路徑產生的 HCL 與 `packer validate`。未執行 Windows Setup、PowerShell、Packer build 或開機驗收。不能把靜態驗證視為建置成功。
- 前次環境預檢未通過網路隔離。尚未確認已解決。建置期使用 WinRM，成品沿用實驗室固定管理員密碼、永久自動登入與 SSH。答案檔、HCL、日誌和磁碟可能包含明文密碼，限制存取，回報時遮蔽。

## 建置前必查

1. 確認建置及驗收 VM 皆在專用隔離環境。禁止橋接到共用網路；管理介面、VNC、WinRM 和 SSH 僅可從本機存取。確認主機轉送與防火牆的實際設定，不可只依賴 VNC 的 loopback 設定。僅允許必要的套件下載。無法證實隔離就停止並回報，不可關閉主機安全措施。
2. 使用獨立的 VirtHouse 測試實例與私有 `config/images.yaml`、work、bases、history 和 VM 暫存目錄。後端 `backend/virthouse/api/v1/builds.py` 會在 done 時嘗試自動複製至 bases 並標為 usable。不要重啟正在管理其他 VM 的服務，不要覆寫現有映像或手改目錄清單偽造狀態。
3. 核對 `~/virthouse/isos/26100.32230.260111-0550.lt_release_svc_refresh_SERVER_EVAL_x64FRE_en-us.iso` 的 SHA256：`7b052573ba7894c9924e3e87ba732ccd354d18cb75a883efa9b900ea125bfd51`。核對 `sources/install.wim` Index 2 是 Standard Evaluation Desktop Experience。其他媒體不要假設索引相同。確認 `virtio-win.iso` 有 `2k25/amd64` 驅動、輔助程式、`virtio-win-gt-x64.msi` 與 `guest-agent/qemu-ga-x86_64.msi`。
4. 確認 KVM 權限、QEMU、OVMF、Packer QEMU plugin、xorriso、可用空間及 WinGet、GitHub 和 Microsoft 下載來源。預留 ISO 快取、80 GiB 虛擬磁碟、成品副本和驗收 overlay 空間。僅掛載新建的空白目標磁碟，Setup 會清除 Disk 0。
5. 在安裝專案 dev 相依套件的環境執行 `python -m pytest tests/test_plan.py tests/test_packer_templates.py tests/test_library.py -q`。缺少必要條件、配對錯誤或驗證失敗時先停止。

## 建置

1. 在隔離實例 Workbench 選上述 ISO 和 `Windows Server 2025 Standard Evaluation (Desktop Experience)`。確認 VirtIO 可用，選未佔用的名稱，例如 `windows-server-2025-q35-r1`。維持 q35、UEFI、SATA、e1000e、4 vCPU、4096 MiB、80 GiB。不要直接把 YAML 或使用 preview.iso 的預覽 HCL 交給 Packer。
2. 使用 Workbench 啟動一次建置，或在同一實例使用下列 `POST /api/v1/builds` 請求，兩者擇一。記錄傳回的 build ID 與實際名稱。以 `GET /api/v1/builds/{build_id}` 追蹤。

```json
{
  "iso": "26100.32230.260111-0550.lt_release_svc_refresh_SERVER_EVAL_x64FRE_en-us.iso",
  "template": "windows-server-2025",
  "name": "windows-server-2025-q35-r1",
  "overwrite": false
}
```

3. 觀察無人值守安裝、首次登入、WinRM、兩次重開機及正常關機。若未連上 WinRM，先檢查 Setup 畫面、Panther 日誌、EditionID、InstallationType 和首次登入命令。若套件失敗，記錄階段、退出碼、來源與去敏日誌，特別注意 App Installer 互動註冊、移除內建 OpenSSH 後的 Preview 安裝。不得靜默略過或更換版本。
4. 完成後確認私有 bases 的 `<實際名稱>.qcow2` 存在，關機狀態下執行 `qemu-img info --backing-chain` 和 `qemu-img check`，分別帶入該檔案。確認格式為 qcow2、無 backing file、無錯誤，記錄 SHA256。僅有 done 狀態不算驗收通過。

## 驗收與回報

1. 不掛安裝光碟，以產物為唯讀基底、另建可丟棄 overlay 開機。確認 Standard Evaluation 桌面版、評估期限、正常自動登入、內建 Administrator 已停用、密碼複雜度已還原、WinRM 已停用且無建置通道對外開放。
2. 核對 `C:\Program Files\VirtHouse\VirtIO\verification.log`，檢查 VirtIO 磁碟與網路、QEMU Guest Agent 實際回應、Balloon、WinFsp，無共享裝置時 VirtioFS 應為手動啟動。
3. 在互動登入與本機轉送的 SSH 工作階段確認 WinGet、Git、Python 3.15 的 `python` 和 `python3`、uv、PowerShell 7.6.0、Microsoft.OpenSSH.Preview。核對 sshd 和 ssh-agent 服務路徑、版本、TCP 22、預設 shell 為 pwsh。再重開機重測登入、網路、服務與工具。
4. 回報建置 ID、實際路徑、大小、雜湊、版本、各驗收結果與評估版限制。失敗時僅停止本次工作與 VM，隔離未驗收產物，保留去敏診斷與失敗階段；不要清除其他工作或將失敗映像列為可用。
