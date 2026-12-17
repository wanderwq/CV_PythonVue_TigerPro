#!/bin/bash
set -eu
cd "$(dirname "$0")"
python3 ai_platform.py setup
echo '已核验权限，配置完成。现在可以将原始 ZIP 上传到 WorkBuddy。'
echo '其他支持 MCP 的桌面工具可以使用以下配置，请保留当前目录。'
python3 ai_platform.py mcp-config
