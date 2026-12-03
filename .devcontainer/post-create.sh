#!/usr/bin/env bash
# 容器创建后同步后端开发依赖
set -euo pipefail
cd "$(dirname "$0")/.."
uv --directory backend sync --group dev
