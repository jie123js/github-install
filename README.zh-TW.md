<p align="center">
  <a href="./README.md">简体中文</a> · <a href="./README.en.md">English</a> · <b>繁體中文</b> · <a href="./README.ja.md">日本語</a> · <a href="./README.ko.md">한국어</a>
</p>

# GitStore · 開源一鍵裝

把 GitHub 變成像 App Store 一樣簡單好用的開源軟體商店：支援全站搜尋、日/週/月熱門排行榜、多語言自動翻譯、智慧辨識安裝方式、獨立目錄/虛擬環境一鍵安裝、應用統一管理、推薦海報生成與原生桌面用戶端（可打包為免裝 Python 的 Windows `.exe`）。

## 核心功能

### 1. 探索、榜單與精選庫
- **68 款官方驗證精選應用 × 10 大分類**：AI 大模型（8）、效率辦公（8）、自託管服務（7）、影音媒體（7）、設計圖像（6）、開發神器（12）、系統工具（6）、網路下載（5）、瀏覽器擴充功能（4）、隱私安全（5）。
- **五大即時榜單**：官方精選一鍵裝、今日飆升日榜、本週熱門週榜、本月趨勢月榜、GitHub 歷史總榜，支援分頁與依 Star / 更新時間 / Fork 排序。
- **8 套場景裝機合集**：開箱即用的推薦組合，支援一鍵收藏或加入批次安裝佇列。
- **智慧搜尋與連結直達**：支援中文意圖搜尋及直接貼上任意 `https://github.com/owner/repo` 連結秒級解析安裝方案。

### 2. 全類型智慧辨識與引導式安裝
- **Release 預編譯包（OS + CPU 架構硬過濾）**：依系統與 CPU 架構（`AMD64` / `x86_64` / `ARM64`）及詞邊界規則評分過濾，避免 `AMD64` 電腦誤載 `ARM64` 檔案（如修正 `PowerToysUserSetup` 與 `suse` 子字串誤判），優先選擇完整 `.zip` 壓縮包。
- **多形態自動適配**：
  - 綠色免裝軟體 / 官方安裝程式 / Winget
  - Python 原始碼與套件（獨立 `.venv` 虛擬環境，不污染系統環境）
  - Node.js 應用與 **MCP / CLI 工具**：自動辨識 `mcp.json` / `mcpName` / `bin` 特徵，**優先安裝官方已發佈的預編譯 npm 套件**（`--ignore-scripts`，避開原始碼 `.nvmrc` 版本鎖定與 `prebuild-install` 卡住問題），支援一鍵編譯建置（`POST /api/installed/build`），並於卡片內生成可直接複製的 `mcp.json` 設定與終端機新手教學
  - Docker 與 Docker Compose
  - 瀏覽器擴充功能（自動定位 `manifest.json`、支援 `--load-extension` 獨立試用視窗與商店直達）
  - VS Code 擴充功能（`.vsix` 自動呼叫 `code --install-extension` 安裝）
  - 油猴腳本（`.user.js`）
- **SSE 即時串流終端機與腳本匯出**：即時進度條、步驟與日誌輸出，並可一鍵匯出 Windows `.bat` / macOS & Linux `.sh` 安裝腳本。

### 3. 安全與可靠性設計
- **GitHub 官方直連 SHA-256 校驗**：透過加速鏡像下載後比對官方校驗值，若不一致自動刪除檔案並中止安裝。
- **本地防跨站 CSRF 與無感權杖更新**：每次啟動產生隨機 `SESSION_TOKEN` 並注入頁面，所有 `POST` 寫入介面強制驗證 `X-GitStore-Token` 與同源 `Origin`/`Referer`，並附帶 `X-Frame-Options: DENY` 與 `X-Content-Type-Options: nosniff`；後端重啟後舊分頁遇到 `403` 會自動同源更新權杖並重試。
- **智慧容錯、多版本接管與路徑自癒**：
  - 跨平台預設安裝目錄（`~/GitStoreApps`），自動修正跨電腦/無效磁碟機路徑；
  - 多路徑自動偵測並選用最高版本 Node.js / `npm`（自動繞過舊版 `nvm` 並於子行程前置最新 `PATH`）；重新整理環境時自動同步 Windows 登錄檔 `PATH`，免重啟；
  - 將 Winget「已是最新版」（如 `2316632107`）識別為成功提示；
  - Web 應用自動避開連接埠衝突；支援鏡像切換與官方直連回退；GitHub REST API 限流（403）時自動切換無頻率限制的 Releases 解析。
- **真實隔離邊界說明**：綠色壓縮包與 Python `.venv` 嚴格隔離在獨立資料夾；Winget 與系統級安裝程式依系統標準路徑安裝，解除安裝時自動呼叫對應移除指令（`winget uninstall` / `docker rm -f` / `docker compose down`）。

### 4. 多語言自動翻譯
- 支援 **简体中文、繁體中文、English、日本語、한국어** 即時切換。
- 內建批次翻譯（Google Translate + MyMemory 回退，可選 OpenAI 相容大模型）與 SQLite 永久快取，並支援一鍵翻譯長文 README。

### 5. 新手與進階玩家效率工具
- **「僅看本機可直接安裝」篩選 & 硬體環境健檢**：自動偵測 OS、CPU 架構、記憶體、實體 GPU/顯存、Chrome/Edge 及 `git` / `python` / `node` / `docker` / `winget` / `vscode` / `ffmpeg`，缺漏相依套件可透過 Winget 一鍵補齊。
- **橫向 PK 比較 / 快速收藏 / 最近瀏覽 / 裝機清單 JSON 匯入匯出與批次安裝佇列**。
- **已安裝應用統一管理**：一鍵啟動 / 停止 / 全部停止、PID 跨重啟找回、更新檢查、建立桌面捷徑、開啟預啟動專屬終端機、編輯 `.env`。
- **秒開首屏與流暢載入動畫**：後台非同步環境體檢（`get_environment_fast()` + 併發鎖去重）將首頁冷啟動從 ~12s 降至 <1s，搭配頂部流動進度條、深淺雙主題骨架屏與卡片淡入動畫。
- **GBK / UTF-8 日誌自動解碼與精準錯誤診斷**：相容 Windows 中文系統原生錯誤編碼，精準辨識架構不符、連接埠衝突、缺模組、Node 版本過舊、`.nvmrc` 鎖定、原始碼未編譯、缺 `package.json`、Winget 已是最新版、連線逾時與缺 VC++ 執行庫等問題。
- **其他**：HTML5 Canvas 推薦海報生成器（3:4 / 16:9）、深淺主題切換與快捷鍵（`/` 搜尋、`Esc` 關閉）。

---

## 快速啟動

### 方式一：桌面用戶端模式（推薦，無終端黑窗）
1. 安裝桌面相依套件：
   ```bash
   pip install -r requirements-desktop.txt
   ```
2. **Windows** 雙擊 `start_gui.bat`，或執行 `python desktop.py`。

### 方式二：打包獨立 Windows `.exe`（免裝 Python）
- 雙擊執行 `build_exe.bat`，完成後生成 `dist\GitStore\GitStore.exe`（可整資料夾壓縮分享）。
- 打包版將資料庫、快取與 WebView 資料儲存於 `%LOCALAPPDATA%\GitStore`。

### 方式三：零相依瀏覽器模式
- **Windows**：雙擊 `start.bat`，或執行 `python server.py --port 8765 --open`。
- **macOS / Linux**：執行 `./start.sh`，或 `python3 server.py --port 8765 --open`。

啟動後開啟 `http://127.0.0.1:8765` 即可使用。

---

## 開發與測試

```bash
# 執行核心單元測試（16 項）
python -m unittest discover -s tests -v

# 桌面端無介面自檢（打包後亦支援 GitStore.exe --smoke-test --smoke-out report.json）
python desktop.py --smoke-test
```

---

## 更新日誌

### 2026-12-31
- **多語言文件上線**：新增 `English` / `繁體中文` / `日本語` / `한국어` 完整 README 與頂部一鍵語言切換欄。
- **首屏載入提速與過渡動畫**：新增 `get_environment_fast()` 後台非同步體檢，冷啟動降至 <1s，加入頂部漸層進度條與深淺雙主題骨架屏。
- **MCP / CLI 辨識與預編譯 npm 優先**：優先安裝官方預編譯 npm 發行包（`--ignore-scripts`），遇到 `.nvmrc` 鎖定自動切換；卡片內新增【一鍵編譯建置】、可複製的 `mcp.json` 設定與 4 步新手教學。
- **Node.js 多版本自動接管 & Winget 優化**：自動挑選最高版本 Node/npm 並同步 Windows 登錄檔 `PATH`；將 Winget「已是最新版」（`2316632107`）識別為成功提示。
- **穩定性與安全性修正**：重啟後自動無感更新 CSRF 權杖、修正啟動工作目錄誤覆蓋與 `2026` 年份誤判、修正彈窗卡在 10% 與桌面外鏈 `apiPost` 錯誤；單元測試擴充至 16 項全數通過。

---

## 免責聲明

GitStore 為開源軟體探索與本地輔助安裝工具，所有軟體與原始碼皆來自第三方 GitHub 儲存庫。雖已內建官方直連 SHA-256 校驗（若專案提供校驗檔）與本地 CSRF 防護，執行任何第三方軟體或安裝程式前仍請自行確認來源與安全風險。
