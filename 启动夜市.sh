#!/usr/bin/env bash
# 夜市街口 · 昼夜营业 —— 独立图形入口
# 双击或在终端运行本脚本，即打开“夜市街口”存档并启动图形界面。
set -euo pipefail
cd "$(dirname "$0")"
exec python3 -m nightmarket.webapp --save saves/night-market.json "$@"
