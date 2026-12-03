# 引导层（Level 1）：只保证 just + uv 存在，其余工作交给 just（Level 2）
# 安装提示：just -> winget install -e --id Casey.Just ；uv -> winget install -e --id astral-sh.uv
.DEFAULT_GOAL := help

help:
	@just --list

bootstrap:
	@just --version
	@uv --version
	@echo "bootstrap ok: just + uv"

setup:
	@just setup

check:
	@just check

lint:
	@just lint

format:
	@just format

typecheck:
	@just typecheck

test:
	@just test

.PHONY: help bootstrap setup check lint format typecheck test
