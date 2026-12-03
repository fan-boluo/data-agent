# 贡献指南

## 环境准备

- Python 3.12（`backend/.python-version`），依赖由 uv 管理
- Node.js（前端）
- Docker Desktop（本地起前后端/监控栈时使用）

```powershell
# 同步后端开发依赖（含 ruff / pytest / mypy / bandit / codespell）
uv --directory backend sync --group dev

# 安装 git 钩子（需系统已安装 lefthook）
just hooks
```

## 目录与分层约定

代码按**业务域优先**组织：`backend/src/codegenx/<域>/` 下固定分层
`models / schemas / repository / service`，路由集中在 `router.py`。

- `router.py` 只做路由与基础入参校验，不写业务逻辑；
- `repository` 只做数据 CRUD；
- `service` 承载业务逻辑；
- 跨域公共能力放 `backend/src/shared/`，数据库会话/ORM 放 `backend/src/db/`；
- 模块间依赖方向由 `tach.toml` 约束：`codegenx → db → shared`，不允许反向。

## 提交前检查

```powershell
just lint          # ruff check
just format        # ruff format（落盘）
just format-check  # 仅校验
just typecheck     # mypy
just test          # pytest（默认排除 live/slow）
```

只改局部文件时也可直接：

```powershell
uv --directory backend run ruff check src/codegenx/<域>
uv --directory backend run ruff format src/codegenx/<域>
```

## 测试

- 测试统一放 `backend/tests/`；
- 每个模块对应一个测试文件夹，子文件夹名与子包名相同；
- 需要外部服务（MySQL/PostgreSQL/Redis/LLM）的用例打 `@pytest.mark.live`，
  耗时较长的打 `@pytest.mark.slow`，默认不执行。

## 提交信息

采用 Conventional Commits，主题小写：

```
<type>(<scope>): <subject>
```

`type` 取值：`feat` `fix` `refactor` `perf` `docs` `test` `chore` `build` `ci`。

## 分支与合并

- 推荐功能分支开发后提 PR，主干分支不直接提交（按团队约定执行）；
- PR 请填写模板中的自检清单；
- 涉及表结构变更时，同步更新 `init/*.sql` 与迁移脚本（`backend/migrations/`）。

## 安全

- 不要提交 `.env`、`config.json`、私钥、口令；
- 漏洞请按 [SECURITY.md](./SECURITY.md) 的方式私下报告。
