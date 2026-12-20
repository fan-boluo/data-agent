"""检索子包：混合召回、JOIN 路径、卡片渲染与 prompt 上下文组装。

两层职责，依赖单向：
  - 检索读侧（本层平铺模块）：dto / retrieval_repo / retrieval_service，
    负责名称型富读、混合召回与语义上下文组装，不感知消歧；
  - disambiguate 子包：B1 指标消歧用例，消费本层召回结果，
    对外唯一入口 semantic.retrieval.disambiguate.resolve_metrics。
"""
