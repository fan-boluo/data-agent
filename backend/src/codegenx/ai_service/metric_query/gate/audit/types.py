"""执行门禁报告类型：GateVerdict / GatekeeperReport。"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any


@dataclass(frozen=True)
class GateVerdict:
    """单道闸判定结果。"""

    gate: str  # T1 / T2 / T3
    ok: bool
    violations: tuple[str, ...] = ()
    annotations: tuple[str, ...] = ()


@dataclass(frozen=True)
class GatekeeperReport:
    """三道闸汇总报告：ok = 全部通过；annotations 为可见降级说明。"""

    verdicts: tuple[GateVerdict, ...] = field(default_factory=tuple)

    @property
    def ok(self) -> bool:
        return all(v.ok for v in self.verdicts)

    @property
    def violations(self) -> tuple[str, ...]:
        return tuple(f"{v.gate}: {m}" for v in self.verdicts for m in v.violations)

    @property
    def annotations(self) -> tuple[str, ...]:
        return tuple(f"{v.gate}: {m}" for v in self.verdicts for m in v.annotations)

    def to_list(self) -> list[dict[str, Any]]:
        return [
            {"gate": v.gate, "ok": v.ok, "violations": list(v.violations), "annotations": list(v.annotations)}
            for v in self.verdicts
        ]
