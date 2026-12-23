# Windows Server 2025 Packer 建置計畫

目標：在 VirtHouse 新增 `windows-server-2025`，從本機英文 ISO 無人值守安裝 Standard Evaluation (Desktop Experience)，產出獨立 QCOW2，並以新 VM 實測。依 Windows 11 範本的套件與版本規則，不鎖定 `windows-q35-2` 的歷史版本。不含 Core、Datacenter、正式授權或新增伺服器角色。

## 實作順序

1. **檢查環境**：核對 `~/virthouse/isos/26100.32230.260111-0550.lt_release_svc_refresh_SERVER_EVAL_x64FRE_en-us.iso` 與旁附 SHA256，讀取 WIM 中的實際 Edition、名稱與索引；確認 `virtio-win.iso` 的 Server 2025 x64 驅動、輔助程式及兩個 MSI。規劃階段未能讀取 ISO 內部，不能猜索引。確認 KVM、OVMF、Packer QEMU 外掛、磁碟空間、下載來源與網路隔離，缺必要條件就停止並回報。
2. **範本與辨識**：新增 `config/packer-templates/windows-server-2025.yaml`，以 `include: windows-11-dev.yaml` 共用 provisioners、重啟與關機流程，覆寫 ID、名稱、輸出 `windows-server-2025-q35.qcow2` 及安裝媒體。沿用 q35、UEFI、SATA、e1000e、4 vCPU、4096 MiB、80 GiB。匹配現有 26100 SERVER_EVAL 與明確 Server 2025 檔名；調整兩個 Win11 範本，避免優先攔截 Server 2025。不可將所有 SERVER_EVAL 判為 2025。
3. **無人值守安裝**：使用同一份 Server 專用 `Autounattend.xml` 覆寫 floppy/CD，按已確認的 WIM 項目選 Standard 桌面版，不帶 Win11 金鑰或硬體繞過設定。只分割新 VM 目標磁碟。處理內建 Administrator 首次密碼要求，不留可重用的內建管理員密碼；建立一次 `virthouse` 本機管理員，使用符合 Server 政策的建置密碼，確保自動登入、網路及 WinRM 可在重啟後繼續運作。
4. **共用安裝與驗證**：在 `windows-11-dev.yaml` 依 ProductType 區別 Server 與桌面，不只看 build number。Server 安裝及驗證使用媒體確認的 `2k25` 對應路徑與必要清單，避免空清單誤判成功。保留 Win10/11 行為。驗證 VirtIO、QEMU Guest Agent、Balloon、WinFsp 與 VirtioFS，未提供共享裝置時 VirtioFS 保持手動。
5. **工具一致性**：沿用 WinGet、Git、Python 3.15（含 `python3`）、uv、PowerShell 7.6.0 MSI 及校驗、Microsoft.OpenSSH.Preview、WinFsp。確認 WinGet 在互動登入及 WinRM 重連後皆可用；若 Server 內建 OpenSSH，核對服務執行檔與版本，避免雙重註冊。驗證 sshd、ssh-agent、TCP 22 及預設 shell 為 pwsh。若指定套件不相容或來源不可用，保留失敗階段與日誌，不能靜默跳過或換版。
6. **隔離實驗室限定**：依使用者選擇沿用 Win11 固定弱密碼、永久自動登入及 SSH。完成後還原密碼複雜度政策、停用建置用 WinRM，確認沒有對外暴露的建置通道。映像含可讀取的管理員登入資訊，僅限隔離網路，SSH 測試只經本機轉送；無法隔離則停止，不發布至共用或正式環境。

## 驗收與回復

1. 在 `tests/test_plan.py`、`tests/test_packer_templates.py` 覆蓋實際 ISO、一般 Server 2025、其他年份、Win10/11、手選範本、缺 VirtIO 媒體、選項清單、XML 解析及共用安裝階段。比較修改前後測試結果，驗證 VirtHouse 產生的 Packer 設定。
2. 經 VirtHouse 正常建置流程執行完整 Packer build，記錄重啟、工具版本、驅動、服務與正常關機結果。使用全新名稱，不覆蓋既有映像，不手動修改 `config/images.yaml` 偽造狀態。
3. 不掛安裝 ISO，以成品為唯讀基底建立隔離測試 VM，確認 Standard Evaluation 桌面版、自動登入、VirtIO 磁碟與網路、Guest Agent 回應、SSH 登入、預設 shell、工具版本及 WinRM 已停用。再重開機確認設定持續有效；全部通過才視為可交付，回報映像位置、版本清單及評估版限制。
4. 失敗時保留去敏日誌，停止本次 VM，清理本次暫存資源，隔離失敗映像並避免列為可用；需要回復時只撤回本次範本與共用腳本變更，不動既有 Windows 11 映像或其他工作。
