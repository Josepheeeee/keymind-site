#!/bin/zsh
# 只启动本机页面。密钥由 Python 在终端内读取，不写入脚本。
set -eu
cd "${0:A:h}"
python_bin="$(command -v python3.12 || command -v python3)"
exec "$python_bin" -B server.py --mode deepseek --port 8766
