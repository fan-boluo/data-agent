# 开发命令入口（Level 2）。Python 相关命令统一在 backend/ 下执行
set windows-shell := ["powershell.exe", "-NoProfile", "-Command"]

# 列出全部命令
default:
    @just --list

# 同步开发依赖（PEP 735 dev group）
setup:
    uv --directory backend sync --group dev
    @echo "环境已同步；如已安装 lefthook，可执行 just hooks 接入 git 钩子"

# 安装 git 钩子（需系统已安装 lefthook）
hooks:
    lefthook install

# 静态检查
lint:
    uv --directory backend run ruff check src tests

# 静态检查并自动修复
lint-fix:
    uv --directory backend run ruff check --fix src tests

# 格式化
format:
    uv --directory backend run ruff format src tests

# 格式校验（不落盘）
format-check:
    uv --directory backend run ruff format --check src tests

# 类型检查
typecheck:
    uv --directory backend run mypy

# 测试（默认排除 live/slow 标记）
test:
    uv --directory backend run pytest

# 全量测试（含 live/slow）
test-all:
    uv --directory backend run pytest -m ""

# 覆盖率
cov:
    uv --directory backend run pytest --cov=src --cov-report=term-missing

# 拼写检查
spell:
    uv --directory backend run codespell src tests

# 安全扫描
audit:
    uv --directory backend run bandit -c pyproject.toml -r src

# 模块依赖边界
boundaries:
    uv --directory backend run tach check

# YAML 校验（GitHub 配置 + compose + infra）
yamllint:
    uv run --project backend yamllint -c .yamllint .github docker-compose.yml infra

# 一键质量流水线
check: lint format-check typecheck boundaries yamllint

# 输出环境信息，便于报错排查
debug-info:
    @uv --version
    uv --directory backend run python --version
    uv --directory backend pip list
