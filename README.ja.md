<p align="center">
  <a href="./README.md">简体中文</a> · <a href="./README.en.md">English</a> · <a href="./README.zh-TW.md">繁體中文</a> · <b>日本語</b> · <a href="./README.ko.md">한국어</a>
</p>

# GitStore · オープンソース ワンクリックストア

GitHub を App Store のように手軽に使えるオープンソースアプリストアに変えるツールです。サイト全体検索、日次／週次／月次ランキング、多言語自動翻訳、インストール方式の自動判定、独立フォルダ・仮想環境へのワンクリック導入、アプリ統合管理、紹介ポスター作成、そしてネイティブデスクトップクライアント（Python 不要の Windows `.exe` パッケージ化対応）を備えています。

## 主な機能

### 1. 発見・ランキング・厳選ライブラリ
- **68 本の検証済み厳選アプリ × 10 カテゴリ**：AI・LLM（8）、生産性（8）、セルフホスト（7）、メディア（7）、デザイン（6）、開発ツール（12）、システム（6）、ネットワーク（5）、ブラウザ拡張（4）、プライバシー・セキュリティ（5）。
- **5 つのランキング**：公式厳選、今日の急上昇、週間人気、月間トレンド、累計スター。ページングおよび Star / 更新日 / Fork でのソートに対応。
- **8 つのスターターコレクション**：用途別セットを一括お気に入り登録またはバッチインストールキューに追加可能。
- **スマート検索 & URL 直リンク**：自然言語検索や、任意の `https://github.com/owner/repo` URL の貼り付けによる即時解析に対応。

### 2. 自動方式判定とガイド付きインストール
- **Release バイナリ（OS + CPU アーキテクチャ厳密フィルタ）**：トークン境界判定により非互換アーキテクチャを除外（`AMD64`/`x86_64` PC で `ARM64` が誤選択される問題や `PowerToysUserSetup` 内の `suse` 誤判定を解消）。リソースフォルダ欠落を防ぐため単体 `.exe` より完全な `.zip` を優先します。
- **多様な導入戦略に自動対応**：
  - ポータブル版 / 公式インストーラー / Winget
  - Python プロジェクト（システム環境を汚さない独立 `.venv`）
  - Node.js アプリ & **MCP / CLI ツール**：`mcp.json` / `mcpName` / `bin` を自動検出し、**公開済みのビルド済み npm パッケージを優先導入**（`--ignore-scripts` で `.nvmrc` 固定や `prebuild-install` のハングを回避）。ワンクリックビルド（`POST /api/installed/build`）、Cursor / Claude Code / Antigravity 向け `mcp.json` コピー、ターミナル手順ガイドをカード内に表示
  - Docker / Docker Compose
  - ブラウザ拡張（`manifest.json` 自動検出、`--load-extension` 独立お試しウィンドウ・公式ストアリンク）
  - VS Code 拡張（`.vsix` を `code --install-extension` で自動導入）
  - Tampermonkey ユーザースクリプト（`.user.js`）
- **SSE リアルタイムログ & スクリプト出力**：進捗バー、ログ表示、途中キャンセルに対応。Windows `.bat` / macOS・Linux `.sh` インストールスクリプトを書き出し可能。

### 3. セキュリティと信頼性
- **GitHub 直結 SHA-256 検証**：ミラー経由ダウンロード後に公式チェックサムと照合し、不一致時は自動削除して中止します。
- **ローカル CSRF 保護 & トークン自動更新**：起動ごとにランダムな `SESSION_TOKEN` を発行し、すべての `POST` に `X-GitStore-Token` と同一オリジン検証、`X-Frame-Options: DENY` / `X-Content-Type-Options: nosniff` を適用。サーバー再起動後は開いたままのタブでも `403` 時に自動更新・再試行します。
- **耐障害性・複数バージョン自動切替・パス自動修復**：
  - クロスプラットフォーム対応の既定フォルダ（`~/GitStoreApps`）と無効ドライブ自動修復；
  - 複数パスから最新バージョンの Node.js / `npm` を自動選択（古い `nvm` をバイパスし子プロセスへ `PATH` を注入）、再起動なしで Windows レジストリ `PATH` を再読込；
  - Winget の「最新バージョン導入済み」終了コード（`2316632107`）を成功として分かりやすく案内；
  - Web アプリのポート競合自動回避、ミラー切替と公式直結フォールバック、GitHub API レート制限（403）時の Releases ページ解析フォールバック。
- **隔離範囲の明示**：ポータブル `.zip` と Python `.venv` はアプリ専用フォルダ内に隔離。Winget・システムインストーラーは OS 標準位置に導入し、削除時は対応アンインストーラー（`winget uninstall` / `docker rm -f` / `docker compose down`）を呼び出します。

### 4. 多言語自動翻訳
- **简体中文 / 繁體中文 / English / 日本語 / 한국어** をリアルタイム切替。
- バッチ翻訳（Google Translate + MyMemory フォールバック、任意の OpenAI 互換 LLM）と SQLite 永久キャッシュ、README ワンクリック翻訳に対応。

### 5. 初心者にも上級者にも便利なツール
- **「この PC ですぐ使える項目のみ」フィルタ & 環境診断**：OS、CPU、メモリ、物理 GPU/VRAM、Chrome/Edge、`git` / `python` / `node` / `docker` / `winget` / `vscode` / `ffmpeg` を検出し、不足依存を Winget でワンクリック補完。
- **横並び比較、お気に入り、最近閲覧、スタック JSON 出力／取込、永続バッチインストールキュー**。
- **インストール済み管理**：起動・停止・全停止、再起動後の PID 復元、更新確認、デスクトップショートカット、専用ターミナル、`.env` 編集。
- **高速初期表示 & 滑らかなローディング演出**：バックグラウンド環境チェック（`get_environment_fast()` + ロック重複排除）で初回読み込みを約 12 秒から 1 秒未満へ短縮。上部グラデーションプログレスバー、ダーク／ライト対応スケルトンカード、フェードイン演出を実装。
- **GBK / UTF-8 自動デコード & 診断ルール**：アーキテクチャ不一致、ポート競合、モジュール不足、古い Node、`.nvmrc` 制限、未ビルドソース、`package.json` 欠落、Winget 最新済みなどを的確に診断。

---

## クイックスタート

### 方法 1：デスクトップクライアント（推奨・コンソール非表示）
```bash
pip install -r requirements-desktop.txt
python desktop.py
```
Windows では `start_gui.bat` をダブルクリックするだけでも起動できます。

### 方法 2：スタンドアロン Windows `.exe` 作成（Python 不要）
- `build_exe.bat` を実行すると `dist\GitStore\GitStore.exe` が生成されます。
- パッケージ版のデータ・キャッシュ・WebView ストレージは `%LOCALAPPDATA%\GitStore` に保存されます。

### 方法 3：ゼロ依存ブラウザモード
- **Windows**：`start.bat` をダブルクリック、または `python server.py --port 8765 --open`
- **macOS / Linux**：`./start.sh`、または `python3 server.py --port 8765 --open`

起動後、`http://127.0.0.1:8765` にアクセスしてください。

---

## 開発とテスト

```bash
# コアユニットテスト実行（16 テスト）
python -m unittest discover -s tests -v

# デスクトップ GUI なし自己診断（GitStore.exe --smoke-test --smoke-out report.json でも動作）
python desktop.py --smoke-test
```

---

## 更新履歴

### 2026-12-31
- **5 言語 README 対応**：`English` / `繁體中文` / `日本語` / `한국어` 版ドキュメントと上部の言語切替バーを追加。
- **初回表示の高速化 & アニメーション**：`get_environment_fast()` によりコールドロードを約 12s から <1s に短縮し、上部プログレスバー・スケルトンカードを追加。
- **MCP / CLI 判定 & ビルド済み npm 優先**：`--ignore-scripts` で公開済み npm パッケージを優先導入し `.nvmrc` 制限を自動回避。カード内にワンクリックビルド・`mcp.json` コピー・4 ステップガイドを追加。
- **Node.js 複数バージョン自動選択 & Winget 改善**：古い `nvm` を迂回して最新版を採用し、`2316632107` を成功案内へ改善。
- **安定性・セキュリティ修正**：再起動時の CSRF トークン自動更新、作業ディレクトリ誤上書き・`2026` 年誤判定・モーダル 10% 停止・デスクトップ外リンク `apiPost` を修正。ユニットテストを 16 件へ拡充。

---

## 免責事項

GitStore はオープンソース発見およびローカル導入補助ツールです。各ソフトウェアとソースコードはサードパーティの GitHub リポジトリから取得されます。提供されている場合は公式 SHA-256 検証およびローカル CSRF 保護を行いますが、実行前にプロジェクトの安全性をご自身でご確認ください。
