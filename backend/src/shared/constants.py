import os
from pathlib import Path

# ----------------------页面展示------------------------------
DEFAULT_PAGE_NUM = 1
DEFAULT_PAGE_SIZE = 10
MAX_PAGE_SIZE = 100


# Safety settings TODO 前端添加
MAX_PROMPT_LENGTH = 10000
MAX_CODE_LENGTH = 50000

# 源码文件下载大小上限：20MB，超过则提示用户缩减文件大小
MAX_DOWNLOAD_FILE_SIZE = 20 * 1024 * 1024

# 源码文件上传/保存大小上限：20MB，防止超大文件全量读入内存
MAX_UPLOAD_FILE_SIZE = 20 * 1024 * 1024

# ---------------------------------------------------------
# 用户数据位置，日志位置
# ---------------------------------------------------------
# 日志
# 项目根目录：容器部署时源码扁平在 /app/src，需由 PROJECT_ROOT_DIR 显式指定；
# 默认按仓库布局（backend/src/shared/constants.py → 上跳 3 级为仓库根）
ROOT_DIR = Path(os.getenv("PROJECT_ROOT_DIR") or Path(__file__).resolve().parents[3])
LOG_DIR = ROOT_DIR / "logs"  # 存放项目日志目录的绝对路径
LOG_DIR.mkdir(parents=True, exist_ok=True)
LOG_FILE = LOG_DIR / "app.log"  # 存储日志的文件

"""
用户数据按 用户/项目 两级隔离存储（同一项目的成员各自只能看到自己的文件）：
-- frontend
-- backend
-- .data
  {userId}
    {appId}
      -- code    源代码
      -- memory
      -- context
      -- session
"""

DATA_ROOT_DIR = ROOT_DIR / ".data"

# 系统产物目录名（工作区内可见的专用目录）：图表/报告统一落此目录，
# 避免与用户自建的 output/ 同名冲突（code/ 是用户自己的工作区，由用户管理）
SYSTEM_OUTPUT_DIR = "agent_output"


def get_runtime_app_dir(user_id: str | int, app_id: str | int) -> Path:
    # 用户/项目 两级目录：.data/{userId}/{appId}
    return DATA_ROOT_DIR / str(user_id) / str(app_id)


def get_code_dir(user_id: str | int, app_id: str | int) -> Path:
    return get_runtime_app_dir(user_id, app_id) / "code"


def get_output_dir(user_id: str | int, app_id: str | int, *parts: str) -> Path:
    """系统产物目录（图表/报告），位于用户工作区内的专用子目录（文件树可见）。"""
    return get_code_dir(user_id, app_id).joinpath(SYSTEM_OUTPUT_DIR, *parts)


def get_context_dir(user_id: str | int, app_id: str | int) -> Path:
    return get_runtime_app_dir(user_id, app_id) / "context"


def get_memory_dir(user_id: str | int, app_id: str | int) -> Path:
    return get_runtime_app_dir(user_id, app_id) / "memory"


def get_session_dir(user_id: str | int, app_id: str | int) -> Path:
    return get_runtime_app_dir(user_id, app_id) / "session"


def get_current_session_dir(user_id: str | int, app_id: str | int, session_id: str) -> Path:
    return get_session_dir(user_id, app_id) / session_id


# ------------------------监控---------------------------
# 是否开启
TELEMETRY_OPEN = False

# ----------------------python虚拟环境--------------------
PYTHON_ENV = {"model": r"D:\CondaEnvs\model\python.exe"}

# 评测专用租户 id（内部端点重放时 userId=0）：chat_messages 不落库、记忆漏斗不提取，
# 避免评测流量污染真实用户的会话历史与长期记忆
EVAL_TENANT_USER_ID = "0"


# ----------------------评测错误分类（docs/标准题集设计.md §4.6）----------------------
# 自动判定项：程序可直接采信，无需人工复核
EVAL_ERROR_AUTO = (
    "response_type_error",  # 未按 answer_type 要求返回 SQL 或文本
    "syntax_error",  # SQL 语法错误
    "execution_error",  # 执行报错（字段不存在、类型错误等）
    "wrong_columns",  # 列数不符、缺列、列类型无法兼容
    "timeout",  # 执行超时
)
# 人工复核项：程序打标，由人工确认或修正标签
EVAL_ERROR_HUMAN = (
    "wrong_tables",  # 用错了表
    "wrong_join",  # JOIN 条件错误或漏 JOIN
    "wrong_filter",  # 过滤条件错误
    "wrong_aggregation",  # 聚合逻辑错误
    "business_misunderstood",  # SQL 能跑通但业务口径错误，或文本回答未覆盖必要业务判断要点
)
EVAL_ERROR_TYPES = EVAL_ERROR_AUTO + EVAL_ERROR_HUMAN
