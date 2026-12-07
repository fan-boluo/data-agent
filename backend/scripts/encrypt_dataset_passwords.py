"""把 backend/.env 里的 DS_PWD_* 明文口令加密为 enc: 密文并写回 PUBLIC_DATASETS。

为什么用 enc: 而不是 env:
  - enc: 密文用 Fernet + DB_SECRET_KEY 加密，密文可安全提交进代码库（密钥不进代码库）；
  - env: 明文留在 .env，虽被 .gitignore 忽略，但本机落盘仍是明文。

用法（backend 目录）：
  1. 在 backend/.env 填好 DS_PWD_CAR_BIZ / DS_PWD_DVD / DS_PWD_TPCDS 三个明文口令
  2. .venv/Scripts/python.exe scripts/encrypt_dataset_passwords.py
  3. 脚本自动：加密 → 写回 src/db/postgres/business_client.py → 注释掉 .env 中的明文行

加 --dry-run 只预览不写入。脚本可重复执行（已加密的会跳过，幂等）。
"""

from __future__ import annotations

import sys
from pathlib import Path

_BACKEND = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(_BACKEND / "src"))

from shared.utils.secret import encrypt_secret  # noqa: E402

ENV_FILE = _BACKEND / ".env"
CONSTANTS_FILE = _BACKEND / "src" / "db" / "postgres" / "business_client.py"

# 环境变量名 → constants.py 中 password 的 env: 占位文本
PASSWORD_FIELDS: dict[str, str] = {
    "DS_PWD_CAR_BIZ": "env:DS_PWD_CAR_BIZ",
    "DS_PWD_DVD": "env:DS_PWD_DVD",
    "DS_PWD_TPCDS": "env:DS_PWD_TPCDS",
}


def read_env_value(text: str, key: str) -> str:
    """从 .env 文本读取 key 的值（跳过注释行）。"""
    for line in text.splitlines():
        line = line.strip()
        if line.startswith(f"{key}="):
            return line.split("=", 1)[1].strip().strip('"').strip("'")
    return ""


def main(argv: list[str] | None = None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    dry_run = "--dry-run" in argv

    env_text = ENV_FILE.read_text(encoding="utf-8")
    constants_text = CONSTANTS_FILE.read_text(encoding="utf-8")

    encrypted_keys: set[str] = set()
    for env_key, placeholder in PASSWORD_FIELDS.items():
        plain = read_env_value(env_text, env_key)
        if not plain:
            print(f"[跳过] {env_key} 未填写")
            continue
        old = f'"password": "{placeholder}"'
        if old not in constants_text:
            print(f"[跳过] constants.py 中未找到 {placeholder}（可能已加密）")
            continue
        # encrypt_secret 返回已含 enc: 前缀的密文，直接用
        token = encrypt_secret(plain)
        constants_text = constants_text.replace(old, f'"password": "{token}"', 1)
        encrypted_keys.add(env_key)
        print(f"[加密] {env_key} -> {token[:24]}...")

    if dry_run:
        print("[dry-run] 未写入文件")
        return 0

    if not encrypted_keys:
        print("没有需要写入的口令（.env 明文为空或 constants.py 已加密）")
        return 0

    # 注释掉已加密的明文行（未填写/未成功的保留，方便分次配置）
    lines = []
    for line in env_text.splitlines(keepends=True):
        stripped = line.strip()
        if any(stripped.startswith(f"{k}=") for k in encrypted_keys):
            lines.append("# [已加密] 口令已写入 constants.py，明文已移除\n")
        else:
            lines.append(line)

    CONSTANTS_FILE.write_text(constants_text, encoding="utf-8")
    ENV_FILE.write_text("".join(lines), encoding="utf-8")
    print(f"已写入 {CONSTANTS_FILE.name}，并从 .env 移除 {len(encrypted_keys)} 处明文")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
