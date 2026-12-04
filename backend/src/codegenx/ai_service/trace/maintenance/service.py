"""telemetry 保留期清理用例，由调度器或管理端触发。"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

from codegenx.ai_service.component import BaseComponent, ComponentType, SystemApp
from codegenx.ai_service.trace.schema import MonitorCleanupSummary, MonitorCleanupTableResult
from shared import log

from .repository import MonitorMaintenanceRepository


class MonitorMaintenanceService(BaseComponent):
    name = ComponentType.TRACE_MAINTENANCE

    def __init__(self, system_app: SystemApp | None = None) -> None:
        BaseComponent.__init__(self, system_app)
        self._repository = MonitorMaintenanceRepository()

    def init_app(self, system_app: SystemApp) -> None:
        self.system_app = system_app

    async def cleanup_history(self, *, retention_days: int = 7, dry_run: bool = False) -> MonitorCleanupSummary:
        """逐类清理并保留 partial 状态；单类失败不掩盖另一类结果。"""
        retention_days = max(retention_days, 1)
        cutoff_at = datetime.now(UTC) - timedelta(days=retention_days)
        table_results: list[MonitorCleanupTableResult] = []
        total_affected = 0
        overall_status = "success"
        try:
            expired, spans_deleted, traces_deleted = await self._repository.cleanup_expired(cutoff_at, dry_run)
            total_affected += expired
            table_results.append(
                MonitorCleanupTableResult(
                    table_name="telemetry.traces",
                    status="success",
                    affectedRows=expired,
                    cutoffAt=cutoff_at,
                )
            )
            if spans_deleted or traces_deleted:
                log.info("telemetry cleanup: {} {}", spans_deleted, traces_deleted)
        except Exception as exc:
            overall_status = "partial"
            table_results.append(
                MonitorCleanupTableResult(
                    table_name="telemetry.traces",
                    status="error",
                    affectedRows=0,
                    cutoffAt=cutoff_at,
                    errorMessage=str(exc),
                )
            )
        try:
            orphan = await self._repository.cleanup_orphans(dry_run)
            total_affected += orphan
            table_results.append(
                MonitorCleanupTableResult(
                    table_name="telemetry.trace_spans (orphan)",
                    status="success",
                    affectedRows=orphan,
                    cutoffAt=cutoff_at,
                )
            )
        except Exception as exc:
            overall_status = "partial"
            table_results.append(
                MonitorCleanupTableResult(
                    table_name="telemetry.trace_spans (orphan)",
                    status="error",
                    affectedRows=0,
                    cutoffAt=cutoff_at,
                    errorMessage=str(exc),
                )
            )
        return MonitorCleanupSummary(
            retention_days=retention_days,
            dryRun=dry_run,
            status=overall_status,
            deletedRows=total_affected,
            executedAt=datetime.now(UTC),
            tableResults=table_results,
        )


def get_monitor_maintenance_service() -> MonitorMaintenanceService:
    from codegenx.ai_service.system_app import get_app

    return MonitorMaintenanceService.get_instance(get_app())


def initialize_trace_maintenance(system_app: SystemApp) -> MonitorMaintenanceService:
    return system_app.register(MonitorMaintenanceService)
