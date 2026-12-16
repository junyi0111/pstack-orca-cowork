# CLAUDE_DEPLOY_RUNBOOK.md — Orca Multi-Agent 自動化部署操作手冊

> **執行對象**：Claude（Claude Code / CLI / Computer-Use 代理）
> **任務目標**：將 `pstack x Orca Multi-Agent Cowork` 架構完整部署至目標專案與 Orca 平台，完成三個 Bot 與群組綁定，並以實測證據驗收。
> **核心原則**：先查證、不臆測路徑、不破壞既有檔案、凡事附真實執行輸出（`Prove It Works`）。

---

## 0. 安全護欄與停止條件（執行前必讀）

在整個部署過程中，你**必須**嚴格遵守以下邊界：
1. **禁止未確認覆蓋**：呼叫 `deploy_bootstrap.py` 前，必先執行 `--dry-run` 檢查衝突；若目標專案已存在自訂 `CLAUDE.md` 或 `.pstack/`，未獲人類確認禁止傳入 `--force`。
2. **禁止提交機密**：絕不可將 `.env`、API Key 或 OAuth Token 寫入 Git Commit 或聊天室輸出。
3. **禁止直推主分支**：若需將部署檔案提交至 Git，請先確認目前分支或建立 `chore/setup-pstack-orca` 分支，嚴禁 `git push --force`。
4. **人工介入停止點（HITL）**：凡遇到 Orca 視窗彈出 **Google / GitHub OAuth 登入授權卡片**，或需要人類選擇專案路徑／帳號時，**立即暫停並請人類完成授權**，不得嘗試繞過或輸入憑證。
5. **不臆造不存在的 CLI**：Orca 平台主要以桌面 UI / Bot 對話初始化為準。若本機磁碟上未偵測到 Orca Bot 設定目錄，切換至 **Phase 2 Mode B（UI / 對話初始化引導）**，禁止憑空捏造 `orca` CLI 指令。

---

## Phase 1：環境前檢與 Repo 基礎建設部署（全自動執行）

### Step 1.1：確認目標 Repo 與工具鏈
在終端機執行並記錄輸出：
```bash
python --version
git status --short --branch
```
* **驗收條件**：Python 版本 >= 3.10；確認「套件解壓目錄（`KIT_DIR`）」與「目標專案根目錄（`TARGET_REPO`）」。若兩者相同則跳過複製，直接進行驗證。

### Step 1.2：預覽部署計畫（Dry-Run）
從套件目錄執行（請將 `<TARGET_REPO>` 替換為實際目標專案路徑）：
```bash
python .pstack/scripts/deploy_bootstrap.py \
  --kit-dir . \
  --target-repo "<TARGET_REPO>" \
  --dry-run
```
* 檢查輸出的檔案清單與衝突狀態：
  * 若無衝突（`conflicts: 0`），直接進入 Step 1.3。
  * 若有既有檔案衝突（例如目標專案已有 `CLAUDE.md`），先檢視差異並詢問人類是否要合併或加 `--backup --force`。

### Step 1.3：執行部署並進行自動化驗證
```bash
python .pstack/scripts/deploy_bootstrap.py \
  --kit-dir . \
  --target-repo "<TARGET_REPO>" \
  --backup
```
接著切換至 `<TARGET_REPO>` 執行獨立驗證：
```bash
cd "<TARGET_REPO>"
python .pstack/scripts/deploy_bootstrap.py --target-repo . --verify-only --markdown
python -m unittest discover -s .pstack/scripts/tests -v
python .pstack/scripts/verify_gate.py --allow-main \
  --test-cmd "python -m unittest discover -s .pstack/scripts/tests" --markdown
```
* **驗收條件**：上述三條指令回傳碼皆為 `0`，所有 JSON Config 通過 Schema 驗證，且所有單元測試全數 PASS。

### Step 1.4：保護 `.env` 不被 Git 追蹤
檢查 `<TARGET_REPO>/.gitignore` 是否已包含 `.env` 與 `sandbox/`：
* 若尚未包含，在 `.gitignore` 尾端追加：
  ```gitignore
  # pstack & Orca local secrets / throwaway prototypes
  .env
  sandbox/
  ```

---

## Phase 2：Orca Bots 與 Group 部署設定

先讀取 `config/orca_team_config.json` 確認三個 Bot 與群組規格：

| 順序 | Bot 稱呼 | 指派模型 | 思考等級 | 運行環境 | 權限模式 | 對應 `soul.md` |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| 1 | `@Poteto_Lead` | Claude Opus 5.5 | `high` | `local` | `Full Access` | `orca_souls/01_poteto_lead_soul.md` |
| 2 | `@Core_Builder` | Gemini 4 Neon | `high` | `local` | `Full Access` | `orca_souls/02_core_builder_soul.md` |
| 3 | `@Probe_Verifier` | Qwen4-30B | `medium` | `local` | `Scoped`（唯讀/測試/sandbox） | `orca_souls/03_probe_verifier_soul.md` |

> **環境注意**：Orca Bot 無法跨 workstation 調用工具，三個 Bot 必須建立在同一台 `local` 機器（或同一個目標 workstation），且工作目錄指向同一個 `<TARGET_REPO>`。

### 判斷執行模式
* **若你有 GUI / Computer-Use 權限操作 Orca 桌面介面**：依序執行以下 **Step 2.1 ~ 2.4**。
* **若你僅有終端機權限（例如純 CLI 模式）**：
  1. 確認使用者是否已有既有 Bot 目錄路徑；若有且經人類確認，先備份後同步 `orca_souls/*.md`。
  2. 否則，直接輸出下方 **Step 2.2 ~ 2.4 的標準化派發提示詞** 給人類貼入 Orca 對應視窗完成綁定。

### Step 2.1：建立或確認三個 Bot
在 Orca 左側邊欄點擊 `+` → `New Bot` → `Start from scratch`，依上表建立（或檢查已存在的）三個 Bot，分別選好對應的 **Agent / Model / Thinking Level / Environment (`local`) / Permission**。

### Step 2.2：初始化三個 Bot 的 `soul.md` 與 Connectors
逐一進入三個 Bot 的 **`Home` 對話視窗**（或右側 `Files` 面板），將對應的 `orca_souls/*.md` 完整內容寫入並發送以下初始化指令：

* **發給 `@Poteto_Lead`（Claude Opus 5.5）**：
  > 請將 `orca_souls/01_poteto_lead_soul.md` 的內容寫入你的 `soul.md` 作為核心行為準則。你的工作專案根目錄是 `<TARGET_REPO>`。每次啟動任務前必讀 `.pstack/principles.md` 與 `.pstack/playbooks/`，並協助我綁定 GitHub Connector（如需授權請彈出卡片）。

* **發給 `@Core_Builder`（Gemini 4 Neon）**：
  > 請將 `orca_souls/02_core_builder_soul.md` 的內容寫入你的 `soul.md` 作為核心行為準則。你的工作專案根目錄是 `<TARGET_REPO>`。你負責所有耦合程式碼的單一所有權實作與 Fail-First TDD，每次交接前必須執行 `python .pstack/scripts/verify_gate.py --markdown` 並貼上原始輸出。

* **發給 `@Probe_Verifier`（Qwen4-30B）**：
  > 請將 `orca_souls/03_probe_verifier_soul.md` 的內容寫入你的 `soul.md` 作為核心行為準則。你的工作專案根目錄是 `<TARGET_REPO>`。你負責唯讀 `/how` `/why` 調查、獨立執行 `verify_gate.py` 驗證、以及 `sandbox/` 內的拋棄式實驗；嚴禁直接修改正式開發分支的業務邏輯。

*(若 Orca 彈出 GitHub / Google 授權卡片，暫停並請人類完成登入授權。)*

### Step 2.3：建立／整理群組 `pstack-cowork-rnd`
1. 若群組尚未建立：點擊 Orca 左側 `+` → `New Group`，命名為 `pstack-cowork-rnd`，勾選上述三個 Bot 並點擊 `Create`。
2. 若群組已存在：確認三個 Bot 皆在同一個群組內。

### Step 2.4：在群組寫入共享協作規則與 `@名稱` 映射
在 Orca Group 聊天室發送以下訊息，讓三個 Bot 同步寫入各自 Memory（若實際 Bot 名稱與預設不同，請替換括號內文字）：
```markdown
[團隊系統初始化 — 請寫入 Memory]
本群組採用 pstack Multi-Agent Cowork 架構，專案根目錄：`<TARGET_REPO>`
角色映射：
- Lead / Router / Cross-Vendor Reviewer: @Poteto_Lead (Claude Opus 5.5)
- Single-Owner Builder: @Core_Builder (Gemini 4 Neon)
- Independent Probe / Verifier / Anti-Slop: @Probe_Verifier (Qwen4-30B)

共享規範：
1. 所有規則以 repo 內 `.pstack/principles.md` 與 `.pstack/playbooks/*.md` 為唯一事實來源。
2. 任何完成回報必須附上 `python .pstack/scripts/verify_gate.py --markdown` 原始輸出。
3. 未經人類合併 PR 前，禁止改動 `main` / `master`。
請三位各自簡短回覆「已載入 soul.md 與群組角色映射」以完成點名。
```
* **驗收條件**：三個 Bot 皆正確回覆點名，且確認各自清楚交接對象。

---

## Phase 3：選配 — 啟用 System 1 (`jev_guard.py`) 安全護欄

先在本機驗證確定性黑名單與離線路由運作正常（無需 API Key 即可測試）：
```bash
python .pstack/scripts/jev_guard.py safety "git push origin main --force"
# 預期：exit code 1，輸出 action="deny", source="deterministic_rule"

python .pstack/scripts/jev_guard.py safety "git status"
# 預期：exit code 0，輸出 action="allow"

python .pstack/scripts/jev_guard.py route "fix crash when config file is empty"
# 預期：exit code 0，輸出 action="bugfix"
```
若使用者已備妥 Jev API 憑證，請引導使用者將 `.env.example` 複製為 `.env` 並自行填入 `JEV_API_URL` 與 `JEV_API_KEY`（Claude 不得把金鑰寫死在任何程式碼或設定檔中）。

---

## Phase 4：端到端 Smoke Test（唯讀安全驗收）

為了在不汙染正式程式碼的前提下驗證三個 Bot 協作與 `pstack` 紀律，在 Orca Group 發出以下**唯讀調查測試**：
```markdown
@Poteto_Lead 請啟動一次 Smoke Test：
目標：調查 `.pstack/scripts/verify_gate.py` 如何決定要跑哪一套測試工具與 Linter。
限制：這是唯讀測試，請選用正確的 Playbook，不要建立分支、不要修改程式碼、不要開 PR。
```

**檢核以下 4 項是否全部達標**：
- [ ] `@Poteto_Lead` 選擇了 `.pstack/playbooks/investigation.md`，並**逐字**將步驟抄入 Todo List。
- [ ] `@Poteto_Lead` 在委派前寫出 4 項 Throughput Checkpoint，並將唯讀 `/how` 任務分派給 `@Probe_Verifier`。
- [ ] `@Probe_Verifier` 實際讀取 `.pstack/scripts/verify_gate.py`，回報具體函式名稱與 `file:line` 行號（非憑空猜測）。
- [ ] `@Poteto_Lead` 彙整證據並點名引用相關原則（如 `Prove It Works`、`Laziness Protocol`）後結案，且 `git status` 維持乾淨。

---

## Phase 5：產出部署驗收報告（給人類審核）

部署完成後，Claude 必須依照以下格式回報結果（每項狀態皆須附真實指令輸出摘要）：

```markdown
## Orca pstack Cowork 部署驗收報告
- **目標專案路徑**: `<TARGET_REPO>`
- **Phase 1（Repo 檔案與腳本部署）**: PASS / FAIL
  - `deploy_bootstrap.py --verify-only`: [貼上摘要]
  - `unittest` 結果: [貼上 Ran X tests / OK]
  - `verify_gate.py --allow-main`: [貼上 PASS/FAIL]
- **Phase 2（Orca Bots & Group 設定）**: DONE / PENDING_USER_UI
  - `@Poteto_Lead` / `@Core_Builder` / `@Probe_Verifier` 點名狀態: [...]
  - Connectors 授權狀態: [...]
- **Phase 3（jev_guard.py 乾跑）**: PASS / FAIL
- **Phase 4（唯讀 Smoke Test）**: PASS / PENDING
- **待人類確認或處理項目**: [列出需人工授權或決策事項，若無則寫「無」]
```
