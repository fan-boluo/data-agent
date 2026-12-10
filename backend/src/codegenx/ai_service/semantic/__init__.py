"""语义层公共 API。

跨域调用方（指标查询编译链路）只从这里导入 service 用例，禁止直接 import 子包 repo。
子包：metrics（指标卡）、catalog（表/列/关系边）、collection（采集）、
retrieval（混合召回与上下文组装）、snapshot（编译期元数据快照）。
"""

from __future__ import annotations

from codegenx.ai_service.semantic.retrieval.retrieval_service import resolve_datasource
from codegenx.ai_service.semantic.snapshot.snapshot_service import load_meta

__all__ = [
    "resolve_datasource",
    "load_meta",
]
