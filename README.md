# GitStore · 开源一键装

把 GitHub 变成像 App Store 一样简单好用的开源软件商店：支持全站搜索、日/周/月热门排行榜、智能分析任意仓库安装方式、独立沙箱一键傻瓜式安装、可视化配置、一键彻底卸载与高清安利海报生成。

## 核心亮点

- **零依赖秒启动**：纯 Python 3 标准库后端 + 零构建现代 Web 界面，无需安装复杂 Node 打包环境。
- **五大实时榜单 + 全站搜索**：官方精选一键装、今日飙升日榜、本周热门周榜、本月趋势月榜、GitHub 历史总榜；支持中文场景搜索（如“AI绘图”、“PDF”、“网盘”）以及直接粘贴任意 `https://github.com/owner/repo` 链接秒级解析。
- **独立沙箱一键安装**：自动创建隔离的 Python `.venv` / 独立目录，绝不污染系统全局环境；支持 SSE 实时流式安装终端、进度条和中途取消。
- **一键导出傻瓜脚本**：任意仓库均可下载开箱即用的 Windows `.bat` / macOS & Linux `.sh` 安装脚本，方便发给朋友双击安装。
- **内置国内加速开关**：一键开启/关闭 GitHub 代理镜像、PyPI 清华源、npm 淘宝源，失败时自动回退官方直连。
- **本机硬件与环境体检仪**：自动识别 OS、CPU、内存、GPU/显存与 Git/Python/Node/Docker/Winget 状态，并在每个项目卡片上给出本机兼容性提示。
- **推广运营利器**：内置 HTML5 Canvas 高清安利海报生成器（支持小红书 3:4 竖版与 16:9 横版、4 套渐变主题）、装机专题合集、安装成功率打卡与官方配方催更榜。

## 快速启动

### 方式一：桌面客户端模式（推荐，原生窗口无黑框）
- **Windows 用户**：双击 `start_gui.bat`，或命令行运行：
  ```bash
  python desktop.py
  ```
- **打包为独立 Windows `.exe`（分发给他人免装 Python）**：双击运行 `build_exe.bat`，打包完成后直接运行 `dist\GitStore\GitStore.exe`（打包版运行时数据自动保存在 `%LOCALAPPDATA%\GitStore`，不会写入安装目录）。

### 方式二：浏览器模式
- **Windows 用户**：直接双击 `start.bat`，或命令行运行：
  ```bash
  python server.py --port 8765 --open
  ```
- **macOS / Linux 用户**：运行 `./start.sh` 或：
  ```bash
  python3 server.py --port 8765 --open
  ```

启动后访问 `http://127.0.0.1:8765` 即可使用。
