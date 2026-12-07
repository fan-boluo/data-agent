"""敏感口令保护：Fernet 对称加密，密文可写入代码/配置，密钥只放环境变量。

口令字段三种写法：
  - ``enc:<token>``：密文，用环境变量 DB_SECRET_KEY 解密（推荐写入 PUBLIC_DATASETS）
  - ``env:<VAR>``：运行时从该环境变量读取（连密文都不想入库时用）
  - 其他：按明文使用（本地调试）

生成密钥与密文：
  python -m shared.utils.secret key
  python -m shared.utils.secret encrypt '真实口令'
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

from cryptography.fernet import Fernet, InvalidToken
from dotenv import load_dotenv

# 与 shared/config/config.py 一致：按 backend/.env 定位，不依赖 cwd
load_dotenv(Path(__file__).resolve().parents[3] / ".env", override=False)

KEY_ENV = "DB_SECRET_KEY"
_ENC_PREFIX = "enc:"
_ENV_PREFIX = "env:"


def _fernet() -> Fernet:
    key = os.getenv(KEY_ENV, "").strip()
    if not key:
        raise RuntimeError(f"缺少环境变量 {KEY_ENV}（生成：python -m shared.utils.secret key）")
    return Fernet(key.encode())


def encrypt_secret(plain: str) -> str:
    """明文 → 'enc:...'（含随机 IV，同一口令每次密文不同）。"""
    return _ENC_PREFIX + _fernet().encrypt(plain.encode()).decode()


def decrypt_secret(value: str, _depth: int = 0) -> str:
    """解析口令字段：enc: 解密 / env: 取环境变量 / 其他原样返回。

    env: 取到的变量值本身仍可能是 enc: 密文（.env 存密文 + 配置存 env: 引用的
    组合用法），故递归解析；_depth 限制层数防环，明文原样返回。
    """
    raw = str(value or "")
    if not raw or _depth >= 3:
        return raw
    if raw.startswith(_ENC_PREFIX):
        try:
            return _fernet().decrypt(raw[len(_ENC_PREFIX) :].encode()).decode()
        except InvalidToken as exc:
            raise RuntimeError(f"口令解密失败：请检查 {KEY_ENV} 是否与加密时一致") from exc
    if raw.startswith(_ENV_PREFIX):
        return decrypt_secret(os.getenv(raw[len(_ENV_PREFIX) :], ""), _depth + 1)
    return raw


def main() -> int:
    """轻量命令行：key 生成密钥；encrypt 生成密文。"""
    args = sys.argv[1:]
    if args[:1] == ["key"]:
        print(Fernet.generate_key().decode())
        return 0
    if args[:1] == ["encrypt"] and len(args) > 1:
        print(encrypt_secret(args[1]))
        return 0
    print(__doc__)
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
