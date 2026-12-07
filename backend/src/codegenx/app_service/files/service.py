"""files 子模块 service：项目代码文件管理 + 脚本运行 + 项目 schema 表列表。

按 用户/项目 两级目录隔离：.data/{userId}/{appId}/code；所有路径做目录穿越校验。
无持久化表、无复杂 HTTP 入参，故不建 repository/request/vo。
"""

from __future__ import annotations

import asyncio
import json
import os
import shutil
import tempfile
from collections.abc import AsyncGenerator
from pathlib import Path

from sqlalchemy.ext.asyncio import AsyncSession

from codegenx.app_service import access
from codegenx.app_service.app.service import get_existing_app
from codegenx.app_service.project_db import service as project_db_service
from codegenx.gateway.middleware.jwt_auth import JWTUser
from db.postgres.tables.platform import App
from shared import log
from shared.constants import MAX_DOWNLOAD_FILE_SIZE, MAX_UPLOAD_FILE_SIZE, PYTHON_ENV, get_code_dir
from shared.exceptions.error_code import ErrorCode
from shared.exceptions.throw_utils import ThrowUtils


async def _participant_app(db: AsyncSession, app_id: str, login_user: JWTUser) -> App:
    app = await get_existing_app(db, app_id)
    await access.require_participant(db, app, login_user)
    return app


def _resolve_in_code_dir(code_dir: Path, file_path: str) -> Path:
    """路径穿越校验：目标必须位于 code_dir 内。"""
    root = code_dir.resolve()
    target = (root / file_path).resolve()
    root_str = str(root)
    ThrowUtils.throw_if(
        not (str(target) == root_str or str(target).startswith(root_str + os.sep)),
        ErrorCode.PARAMS_ERROR,
        "路径无效",
    )
    return target


async def download_app_code(db: AsyncSession, app_id: str, login_user: JWTUser) -> Path:
    app = await _participant_app(db, app_id, login_user)
    source_dir = get_code_dir(login_user.user_id, app.id)
    ThrowUtils.throw_if(not source_dir.exists(), ErrorCode.NOT_FOUND_ERROR, "应用代码不存在，请先生成代码")
    temp_dir = Path(tempfile.mkdtemp(prefix=f"app-download-{app.id}-"))
    archive_base = temp_dir / str(app.id)
    return Path(shutil.make_archive(str(archive_base), "zip", root_dir=source_dir))


async def get_code_tree(db: AsyncSession, app_id: str, login_user: JWTUser) -> list:
    app = await _participant_app(db, app_id, login_user)
    code_dir = get_code_dir(login_user.user_id, app.id)
    if not code_dir.exists():
        return []
    return _build_file_tree(code_dir, code_dir)


async def get_code_file(db: AsyncSession, app_id: str, file_path: str, login_user: JWTUser) -> str:
    app = await _participant_app(db, app_id, login_user)
    code_dir = get_code_dir(login_user.user_id, app.id)
    target = _resolve_in_code_dir(code_dir, file_path)
    ThrowUtils.throw_if(not target.exists() or not target.is_file(), ErrorCode.NOT_FOUND_ERROR, "文件不存在")

    max_size = 500 * 1024
    max_lines = 50
    if target.stat().st_size > max_size:
        content: list[str] = []
        with target.open("r", encoding="utf-8", errors="replace") as f:
            for idx, line in enumerate(f):
                if idx >= max_lines:
                    break
                content.append(line)
        return "".join(content) + "[文件超过500KB，仅展示前50行]"
    return target.read_text(encoding="utf-8", errors="replace")


async def download_code_file(db: AsyncSession, app_id: str, file_path: str, login_user: JWTUser) -> Path:
    """下载单个源码文件：校验路径、存在性与大小上限，返回文件绝对路径。"""
    app = await _participant_app(db, app_id, login_user)
    code_dir = get_code_dir(login_user.user_id, app.id)
    target = _resolve_in_code_dir(code_dir, file_path)
    ThrowUtils.throw_if(not target.exists() or not target.is_file(), ErrorCode.NOT_FOUND_ERROR, "文件不存在")
    ThrowUtils.throw_if(
        target.stat().st_size > MAX_DOWNLOAD_FILE_SIZE,
        ErrorCode.PARAMS_ERROR,
        "文件大小超过20MB，请缩减文件大小后重试",
    )
    return target


async def save_code_file(
    db: AsyncSession, app_id: str, file_path: str, content: str, login_user: JWTUser
) -> bool:
    app = await _participant_app(db, app_id, login_user)
    ThrowUtils.throw_if(
        len(content.encode("utf-8")) > MAX_UPLOAD_FILE_SIZE,
        ErrorCode.PARAMS_ERROR,
        "文件内容超过20MB，请缩减后重试",
    )
    code_dir = get_code_dir(login_user.user_id, app.id)
    target = _resolve_in_code_dir(code_dir, file_path)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(content, encoding="utf-8")
    return True


async def create_file(db: AsyncSession, app_id: str, file_path: str, login_user: JWTUser) -> bool:
    app = await _participant_app(db, app_id, login_user)
    code_dir = get_code_dir(login_user.user_id, app.id)
    target = _resolve_in_code_dir(code_dir, file_path)
    ThrowUtils.throw_if(not file_path.strip(), ErrorCode.PARAMS_ERROR, "文件名不能为空")
    target.parent.mkdir(parents=True, exist_ok=True)
    target.touch(exist_ok=False)
    return True


async def create_folder(db: AsyncSession, app_id: str, dir_path: str, login_user: JWTUser) -> bool:
    app = await _participant_app(db, app_id, login_user)
    code_dir = get_code_dir(login_user.user_id, app.id)
    target = _resolve_in_code_dir(code_dir, dir_path)
    ThrowUtils.throw_if(not dir_path.strip(), ErrorCode.PARAMS_ERROR, "文件夹名不能为空")
    target.mkdir(parents=True, exist_ok=False)
    return True


async def upload_file(
    db: AsyncSession, app_id: str, file_path: str, content: bytes, login_user: JWTUser
) -> bool:
    app = await _participant_app(db, app_id, login_user)
    ThrowUtils.throw_if(
        len(content) > MAX_UPLOAD_FILE_SIZE,
        ErrorCode.PARAMS_ERROR,
        "上传文件超过20MB，请缩减后重试",
    )
    code_dir = get_code_dir(login_user.user_id, app.id)
    target = _resolve_in_code_dir(code_dir, file_path)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes(content)
    return True


async def delete_node(db: AsyncSession, app_id: str, node_path: str, login_user: JWTUser) -> bool:
    app = await _participant_app(db, app_id, login_user)
    code_dir = get_code_dir(login_user.user_id, app.id)
    target = _resolve_in_code_dir(code_dir, node_path)
    if not target.exists():
        ThrowUtils.throw_if(True, ErrorCode.NOT_FOUND_ERROR, "文件/文件夹不存在")
    if target.is_dir():
        shutil.rmtree(target)
    else:
        target.unlink()
    return True


async def rename_node(
    db: AsyncSession, app_id: str, old_path: str, new_path: str, login_user: JWTUser
) -> bool:
    app = await _participant_app(db, app_id, login_user)
    code_dir = get_code_dir(login_user.user_id, app.id)
    old_target = _resolve_in_code_dir(code_dir, old_path)
    new_target = _resolve_in_code_dir(code_dir, new_path)
    ThrowUtils.throw_if(not old_target.exists(), ErrorCode.NOT_FOUND_ERROR, "源文件/文件夹不存在")
    ThrowUtils.throw_if(new_target.exists(), ErrorCode.PARAMS_ERROR, "目标已存在")
    new_target.parent.mkdir(parents=True, exist_ok=True)
    old_target.rename(new_target)
    return True


# 脚本运行总时长上限（秒）：超时终止子进程并推 error/done 事件
SCRIPT_RUN_TIMEOUT = 300


async def run_script(
    db: AsyncSession, app_id: str, file_path: str, env: str, login_user: JWTUser
) -> AsyncGenerator[str, None]:
    app = await _participant_app(db, app_id, login_user)
    code_dir = get_code_dir(login_user.user_id, app.id).resolve()
    target = _resolve_in_code_dir(code_dir, file_path)
    ThrowUtils.throw_if(not target.exists() or not target.is_file(), ErrorCode.NOT_FOUND_ERROR, "文件不存在")

    python_exe = PYTHON_ENV.get(env)
    if not python_exe:
        yield f"data: {json.dumps({'event_type': 'error', 'data': {'message': f'未知运行环境: {env}'}})}\n\n"
        return

    process = await asyncio.create_subprocess_exec(
        python_exe,
        str(target),
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
        cwd=str(code_dir),
    )

    # stdout/stderr 并发泵入同一队列：避免单路读流时另一路写满管道缓冲导致死锁
    queue: asyncio.Queue[tuple[str, str] | None] = asyncio.Queue()

    async def read_stream(pipe: asyncio.StreamReader | None, tag: str) -> None:
        if pipe is None:
            await queue.put(None)
            return
        while True:
            line = await pipe.readline()
            if not line:
                break
            text = line.decode("utf-8", errors="replace").rstrip("\n")
            await queue.put((tag, text))
        await queue.put(None)

    tasks = [
        asyncio.create_task(read_stream(process.stdout, "stdout")),
        asyncio.create_task(read_stream(process.stderr, "stderr")),
    ]
    loop = asyncio.get_running_loop()
    deadline = loop.time() + SCRIPT_RUN_TIMEOUT
    try:
        finished = 0
        while finished < len(tasks):
            remaining = deadline - loop.time()
            if remaining <= 0:
                raise TimeoutError
            item = await asyncio.wait_for(queue.get(), timeout=remaining)
            if item is None:
                finished += 1
                continue
            tag, text = item
            yield f"data: {json.dumps({'event_type': 'output', 'data': {'stream': tag, 'text': text}}, ensure_ascii=False)}\n\n"
        await asyncio.wait_for(process.wait(), timeout=5)
        yield f"data: {json.dumps({'event_type': 'done', 'data': {'code': process.returncode}}, ensure_ascii=False)}\n\n"
    except TimeoutError:
        log.warning(
            "run script timeout appId={} path={} timeout={}s",
            app_id,
            file_path,
            SCRIPT_RUN_TIMEOUT,
        )
        yield f"data: {json.dumps({'event_type': 'error', 'data': {'message': f'脚本运行超过 {SCRIPT_RUN_TIMEOUT} 秒，已终止'}}, ensure_ascii=False)}\n\n"
        yield f"data: {json.dumps({'event_type': 'done', 'data': {'code': None}}, ensure_ascii=False)}\n\n"
    finally:
        # 客户端断开（GeneratorExit）或异常退出时也要终止子进程，避免孤儿进程
        for task in tasks:
            task.cancel()
        if process.returncode is None:
            process.kill()
        await asyncio.gather(*tasks, return_exceptions=True)
        if process.returncode is None:
            await process.wait()


async def get_db_tables(db: AsyncSession, app_id: str, login_user: JWTUser) -> list:
    app = await _participant_app(db, app_id, login_user)
    if not app.schema_name:
        return []
    try:
        return await project_db_service.list_tables(db, str(app.id))
    except Exception as exc:
        # 展示类接口 fail-open：表列表查询失败只影响前端展示，不阻断主流程
        log.warning("get_db_tables failed appId={} schemaName={} error={}", app_id, app.schema_name, exc)
        return []


def _build_file_tree(base_dir: Path, current_dir: Path) -> list:
    result = []
    try:
        items = sorted(current_dir.iterdir(), key=lambda p: (p.is_file(), p.name.lower()))
        for item in items:
            rel = str(item.relative_to(base_dir)).replace("\\", "/")
            if item.is_dir():
                result.append(
                    {
                        "name": item.name,
                        "path": rel,
                        "type": "dir",
                        "children": _build_file_tree(base_dir, item),
                    }
                )
            else:
                result.append({"name": item.name, "path": rel, "type": "file"})
    except PermissionError:
        pass
    return result
