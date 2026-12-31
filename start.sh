#!/usr/bin/env bash
cd "$(dirname "$0")"
echo "正在启动 GitStore 开源一键装平台..."
python3 server.py --port 8765 --open
