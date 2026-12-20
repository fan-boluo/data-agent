"""查询会话上下文：从 RuntimeSessionState 直接读取，不依赖 tools 包。

QuerySession 是契约链路各用例（编译 / 执行 / 落库）共享的会话投影，每次请求在入口
解析一次后向下传递。此前 metric_query 通过 tools.base.ToolSession.from_state 取会话信息，
形成"服务层反向依赖工具层"的倒挂（函数内 import 避免循环依赖）。
QuerySession 以 duck-typing 直接读 session_state 属性，斩断该依赖：

- 会话身份（session_id / request_id / app_id / user_id）直接取属性；
- 数据源唯一来源 session_state.current_ds（线格式 db.schema），经
  dataset_catalog.resolve 解析为 full_name——与路由层 Stage1 登记探测
  同口径；工具入参不携带数据源（agent 无从填写，也无需填写）。
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from db.postgres import dataset_catalog


@dataclass(frozen=True)
class QuerySession:
    """契约链路可读的会话上下文投影（只读，不携带业务参数）。"""

    session_id: str = ""
    request_id: str = ""
    app_id: str = "main"
    user_id: str = ""
    current_ds: str | None = None  # 线格式 db.schema

    @classmethod
    def from_state(cls, state: Any) -> QuerySession:
        """直接从会话状态对象构造（state 在手，不按 session_id 二次解析）。"""
        if state is None:
            return cls()
        current = dataset_catalog.resolve(getattr(state, "current_ds", None))
        return cls(
            session_id=str(getattr(state, "session_id", "") or ""),
            request_id=str(getattr(state, "request_id", "") or ""),
            app_id=str(getattr(state, "app_id", "") or "main"),
            user_id=str(getattr(state, "user_id", "") or ""),
            current_ds=current.full_name if current else None,
        )

    @property
    def db_name(self) -> str:
        return (self.current_ds or "").partition(".")[0]

    @property
    def db_schema(self) -> str:
        return (self.current_ds or "").partition(".")[2]
