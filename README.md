<p align="center">
  <b>简体中文</b> · <a href="./README.en.md">English</a> · <a href="./README.zh-TW.md">繁體中文</a> · <a href="./README.ja.md">日本語</a> · <a href="./README.ko.md">한국어</a>
</p>

# GitStore · 开源一键装

把 GitHub 变成像 App Store 一样简单好用的开源软件商店：支持全站搜索、日/周/月热门排行榜、多语言自动翻译、智能识别安装方式、独立目录/虚拟环境一键安装、应用统一管理、安利海报生成与原生桌面客户端（可打包为免装 Python 的 Windows `.exe`）。

## 核心功能

### 1. 发现、榜单与精选库
- **68 款官方验证精选应用 × 10 大分类**：AI 大模型（8）、效率办公（8）、自托管服务（7）、影音媒体（7）、设计图像（6）、开发神器（12）、系统工具（6）、网络下载（5）、浏览器插件（4）、隐私安全（5）。
- **五大实时榜单**：官方精选一键装、今日飙升日榜、本周热门周榜、本月趋势月榜、GitHub 历史总榜，支持分页与按 Star / 更新时间 / Fork 排序。
- **8 套场景装机合集**：开箱即用的一站式推荐组合，支持一键收藏或加入批量安装队列。
- **中文场景搜索与链接直达**：输入中文意图（如“AI绘图”、“截图”、“远程”、“视频下载”）即可自动匹配全球仓库；也可直接粘贴任意 `https://github.com/owner/repo` 链接秒级解析安装方案。

### 2. 全类型智能识别与向导式安装
- **Release 预编译包（OS + CPU 架构硬过滤）**：按当前操作系统与 CPU 架构（`AMD64` / `x86_64` / `ARM64`）及词边界规则打分过滤，杜绝 `AMD64` 电脑误下 `ARM64` 包（如 `PowerToysUserSetup` 与 `suse` 子串误伤问题），优先选择完整 `.zip` 包而非缺失资源目录的裸 `.exe`。
- **多形态自动适配**：
  - 绿色免装软件 / 官方安装器 / Winget
  - Python 源码与包（独立 `.venv` 虚拟环境，绝不污染系统全局环境）
  - Node.js 应用与 **MCP / CLI 工具**：自动识别 `mcp.json` / `mcpName` / `bin` 等特征，**优先直接安装已发布的官方预编译 npm 包**（`--ignore-scripts`，避开源码 `.nvmrc` 版本锁死与 `prebuild-install` 卡死），并支持一键编译构建（`POST /api/installed/build`）；已安装卡片内自动生成可直接复制的 `mcp.json` 接入配置（适配 Cursor / Claude Code / Antigravity 等）与终端命令新手教程
  - Docker 与 Docker Compose
  - 浏览器扩展（自动定位 `manifest.json`、支持 `--load-extension` 独立试用窗口与官方商店直达）
  - VS Code 扩展（`.vsix` 自动调用 `code --install-extension` 装入编辑器）
  - 油猴脚本（`.user.js`）
- **SSE 实时流式安装终端**：实时进度条、步骤状态、日志输出与中途取消；一键导出开箱即用的 Windows `.bat` / macOS & Linux `.sh` 傻瓜安装脚本。

### 3. 安全与可靠性设计
- **官方直连 SHA256 校验**：使用国内加速镜像下载完成后，优先比对 GitHub 官方直连校验值，发现篡改或不一致时自动删除文件并中止安装。
- **本地防跨站 CSRF 保护与无感令牌刷新**：每次启动随机生成 `SESSION_TOKEN` 并注入页面，所有 `POST` 写接口强校验 `X-GitStore-Token` 与同源 `Origin` / `Referer`，静态与 API 响应均附带 `X-Frame-Options: DENY` 和 `X-Content-Type-Options: nosniff`；后端重启后旧页面遇到 `403` 会自动从同源刷新令牌并无感重试。
- **智能容错、多版本接管与跨平台路径自愈**：
  - 默认安装根目录自动适配当前系统用户目录（`~/GitStoreApps`），自动修复跨电脑/无效盘符路径；
  - 多路径自动探测并选择本机最高版本 Node.js / `npm`（自动绕过排在 `PATH` 前面的旧版 `nvm` 并在子进程中注入最新版 `PATH`）；刷新环境时自动同步 Windows 注册表 `PATH` 无需重启软件；
  - 识别微软 Winget「已是最新版」返回码（如 `2316632107`）为成功并给出大白话提示；
  - Web 应用自动检测端口冲突并切换至空闲端口；
  - 国内镜像源（GitHub 代理、PyPI 清华源、npm 淘宝源）支持一键切换，失败时自动回退官方直连；
  - GitHub 匿名 API 触发限流（403）时，自动启用无频率限制的 Releases 页面解析回退。
- **真实隔离边界说明**：绿色压缩包与 Python `.venv` 严格隔离在独立目录中；Winget 与系统级安装器会按系统标准路径安装，卸载时自动调用对应的 `winget uninstall` / `docker rm -f` / `docker compose down` 清理。

### 4. 多语言自动翻译
- 支持 **简体中文、繁体中文、English、日本語、한국어** 实时切换。
- 内置批量翻译（Google Translate + MyMemory 回退，可选配置 OpenAI 兼容大模型）与 SQLite 永久缓存，支持一键翻译长文 README。

### 5. 小白与资深玩家兼顾的效率工具
- **「仅看本机可直接安装」过滤 & 硬件环境体检仪**：自动识别 OS、CPU 架构、内存、物理 GPU/显存（过滤虚拟显卡）、Chrome/Edge 及 `git` / `python` / `node` / `docker` / `winget` / `vscode` / `ffmpeg` 状态，缺失依赖支持通过 Winget 一键补齐。
- **横向 PK 对比 / 快捷收藏 / 最近浏览**：多项目并排对比星标、健康度、安装方式与兼容性。
- **装机清单 JSON 导入导出 & 批量安装队列**：服务端持久化批量任务队列，支持失败自动重试与中途取消。
- **已安装应用统一管理**：一键启动 / 停止 / 全部停止、进程 PID 跨重启找回、一键检查新版更新、创建桌面快捷方式、打开预激活专属终端、可视化打开 `.env` 配置。
- **秒开首屏与流畅加载过渡**：后台异步体检本机环境（`get_environment_fast` + 并发加锁去重），首屏精选列表冷启动从 ~12s 降至 <1s；内置顶部渐变流动进度条、深浅主题自适应呼吸骨架屏与卡片淡入动画，切换榜单/分类/搜索均提供分场景中文提示。
- **GBK / UTF-8 自动解码日志与精准报错诊断**：兼容 Windows 中文系统原生报错编码，修复 `git_node` / `git_python_venv` 启动工作目录误覆盖及年份数字误报问题；自动识别架构不匹配、端口占用、缺模块、Node 版本过旧、`.nvmrc` 锁死、源码未编译、`package.json` 缺失、Winget 已装最新版、网络超时、缺 VC++ 运行库及缺配套资源文件夹等问题并给出修复建议。
- **推广与体验**：HTML5 Canvas 高清安利海报生成器（3:4 竖版 / 16:9 横版）、深色 / 浅色主题切换、全局快捷键（`/` 搜索、`Esc` 关闭）。

---

## 快速启动

### 方式一：桌面客户端模式（推荐，原生窗口无黑框）
1. 首次运行先安装桌面依赖：
   ```bash
   pip install -r requirements-desktop.txt
   ```
2. **Windows 用户**双击 `start_gui.bat`，或命令行运行：
   ```bash
   python desktop.py
   ```
   - 使用 `pywebview`（Windows Edge WebView2）渲染原生窗口，自动选择空闲端口并持久化 WebView 数据；
   - 外部链接自动交由系统默认浏览器打开，关闭窗口自动停止后台服务；
   - 如未安装 `pywebview`，会自动回退到默认浏览器模式。

### 方式二：打包为独立 Windows `.exe`（分发免装 Python）
- 双击运行 `build_exe.bat`，打包完成后生成 `dist\GitStore\GitStore.exe`（可整目录压缩分发给他人，对方无需安装 Python）。
- 打包版采用只读资源与可写数据分离设计：静态资源与 `recipes.json` 来自安装包，运行时数据库、缓存与 WebView 存储自动保存在 `%LOCALAPPDATA%\GitStore`。

### 方式三：零依赖浏览器模式
后端仅依赖 Python 3 标准库，前端零构建：
- **Windows**：双击 `start.bat`，或运行：
  ```bash
  python server.py --port 8765 --open
  ```
- **macOS / Linux**：运行 `./start.sh`，或：
  ```bash
  python3 server.py --port 8765 --open
  ```
启动后访问 `http://127.0.0.1:8765` 即可使用。

---

## 项目结构

```text
.
├── desktop.py                 # 原生桌面 GUI 启动器（pywebview + 自动空闲端口 + --smoke-test 自检）
├── server.py                  # 零依赖 Python HTTP/SSE 后端服务与防 CSRF 鉴权
├── backend/
│   ├── paths.py               # 源码/PyInstaller 打包双模式路径与本机 Python 探测
│   ├── db.py                  # SQLite 持久化、跨平台安装根目录自愈
│   ├── github_client.py       # 榜单、搜索、OS/CPU 架构硬过滤选包与智能分类
│   ├── installer.py           # 多策略安装、SHA256 校验、批量队列、进程与日志管理、报错诊断
│   ├── system_env.py          # 硬件与开发工具体检、本机兼容性评估
│   └── translator.py          # 多语言自动批量翻译与缓存
├── static/                    # 零构建前端 SPA（index.html / css / js）
├── data/
│   └── recipes.json           # 68 款官方验证精选应用配方
├── scripts/make_icon.py       # 生成多尺寸应用图标
├── assets/gitstore.ico        # Windows 应用图标
├── tests/test_core.py         # 核心单元测试
├── requirements-desktop.txt   # 桌面端与打包依赖（pywebview / pyinstaller）
├── gitstore.spec              # PyInstaller 打包配置
├── build_exe.bat              # 一键打包独立 Windows .exe
├── start_gui.bat              # Windows 桌面客户端无黑框启动
├── start.bat                  # Windows 浏览器模式启动
└── start.sh                   # macOS / Linux 浏览器模式启动
```

---

## 开发与测试

```bash
# 运行核心单元测试（16 项：CSRF、路径自愈、打包路径隔离、架构硬过滤、GBK/UTF-8 解码、Node 多版本自动接管、Winget 已装识别、启动 cwd 保护、MCP/CLI 识别与构建诊断、SHA256、端口探测等）
python -m unittest discover -s tests -v

# 桌面端无界面自检（打包后同样支持 GitStore.exe --smoke-test --smoke-out report.json）
python desktop.py --smoke-test
```

---

## 更新日志

### 2026-12-31
- **多语言文档上线**：新增 `English` / `繁體中文` / `日本語` / `한국어` 完整 README，并在全部 5 份文档顶部添加一键语言切换栏。
- **首屏加载提速与过渡动画**：新增 `get_environment_fast()` 后台异步环境体检与并发锁去重，首页冷启动响应从 ~12s 降至 <1s；增加顶部渐变流动加载条、深浅双主题呼吸骨架屏及分场景提示。
- **MCP / CLI 工具识别与预编译 npm 优先安装**：安装前如实标注无独立窗口；优先直接安装官方预编译 npm 发行包（`--ignore-scripts` 防 `prebuild-install` 卡死），遇到 `.nvmrc` 锁死版本时自动兜底切换；已安装卡片内新增【一键编译构建】（`POST /api/installed/build`）、可直接复制的 `mcp.json` 配置、终端示例命令与 4 步新手使用说明。
- **Node.js 多版本自动接管 & Winget 优化**：自动扫描并选用本机最高版本 Node/npm（自动绕过旧版 `nvm`），刷新环境同步 Windows 注册表 `PATH`；将 Winget「已是最新版」（`2316632107`）识别为成功提示。
- **稳定性与体验修复**：后端重启后前端自动无感刷新 CSRF 令牌；修复 `start_installed_app` 工作目录误覆盖、`diagnose_log` 年份 `2026` 误报、弹窗报错卡在 10% 及桌面端外链 `apiPost` 调用错误。
- **测试扩展**：核心单元测试从 10 项扩充至 16 项，全部通过。

---

## 免责声明

GitStore 为开源软件发现与本地辅助安装工具，所有软件与源码均来源于第三方 GitHub 仓库。尽管已内置官方直连 SHA256 校验（若仓库提供校验文件）与本地防 CSRF 保护，但在运行任何第三方软件或系统级安装程序前，请自行确认项目来源与安全风险。
