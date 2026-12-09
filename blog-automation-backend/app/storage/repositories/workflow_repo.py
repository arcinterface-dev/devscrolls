"""Repository for persisting live workflow runs and node steps in Supabase."""
import logging
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional
from uuid import UUID

from app.schemas.workflow import (
    WorkflowRunRecord,
    WorkflowRunStatus,
    WorkflowRunType,
    WorkflowStepRecord,
    WorkflowStepStatus,
)
from app.storage.repositories.base_repo import BaseRepository

logger = logging.getLogger(__name__)


class WorkflowRepository(BaseRepository):
    """Manages automation.workflow_runs and automation.workflow_steps."""

    def __init__(self):
        super().__init__("workflow_runs")

    def _steps_table(self):
        return self._get_client().schema("automation").from_("workflow_steps")

    async def create_run(
        self,
        short_id: str,
        run_type: WorkflowRunType,
        title: str,
        telegram_user_id: int,
        telegram_chat_id: int,
        current_node: str,
        conversation_id: Optional[UUID | str] = None,
        generation_job_id: Optional[UUID | str] = None,
        context_data: Optional[Dict[str, Any]] = None,
        status: WorkflowRunStatus = "running",
    ) -> WorkflowRunRecord:
        payload = self._clean_payload({
            "short_id": short_id,
            "run_type": run_type,
            "title": title[:300],
            "telegram_user_id": telegram_user_id,
            "telegram_chat_id": telegram_chat_id,
            "conversation_id": conversation_id,
            "generation_job_id": generation_job_id,
            "status": status,
            "current_node": current_node,
            "context_data": context_data or {},
        })
        resp = self._table().insert(payload).execute()
        if not resp.data:
            raise RuntimeError("Failed to insert workflow_run row.")
        return WorkflowRunRecord.model_validate(resp.data[0])

    async def get_run(self, run_or_short_id: str | UUID) -> Optional[WorkflowRunRecord]:
        val = str(run_or_short_id).strip()
        try:
            UUID(val)
            resp = self._table().select("*").eq("id", val).execute()
        except ValueError:
            resp = self._table().select("*").eq("short_id", val).execute()
        if resp.data:
            return WorkflowRunRecord.model_validate(resp.data[0])
        return None

    async def get_run_by_job_id(self, job_id: str | UUID) -> Optional[WorkflowRunRecord]:
        resp = self._table().select("*").eq("generation_job_id", str(job_id)).limit(1).execute()
        if resp.data:
            return WorkflowRunRecord.model_validate(resp.data[0])
        return None

    async def get_run_by_branch(self, branch_name: str) -> Optional[WorkflowRunRecord]:
        resp = self._table().select("*").eq("branch_name", branch_name).order("created_at", desc=True).limit(1).execute()
        if resp.data:
            return WorkflowRunRecord.model_validate(resp.data[0])
        return None

    async def list_recent_runs(self, limit: int = 25) -> List[WorkflowRunRecord]:
        resp = self._table().select("*").order("created_at", desc=True).limit(limit).execute()
        return [WorkflowRunRecord.model_validate(r) for r in (resp.data or [])]

    async def update_run(self, run_id: str | UUID, updates: Dict[str, Any]) -> Optional[WorkflowRunRecord]:
        payload = self._clean_payload(updates)
        resp = self._table().update(payload).eq("id", str(run_id)).execute()
        if resp.data:
            return WorkflowRunRecord.model_validate(resp.data[0])
        return None

    async def seed_steps(self, run_id: str | UUID, nodes: List[tuple[str, str]]) -> List[WorkflowStepRecord]:
        """Inserts initial ordered node definitions for an n8n-style run."""
        rows = [
            self._clean_payload({
                "run_id": run_id,
                "step_order": idx,
                "node_key": node_key,
                "node_label": node_label,
                "status": "pending",
                "attempt": 1,
            })
            for idx, (node_key, node_label) in enumerate(nodes, start=1)
        ]
        if not rows:
            return []
        resp = self._steps_table().upsert(rows, on_conflict="run_id,node_key").execute()
        return [WorkflowStepRecord.model_validate(r) for r in (resp.data or [])]

    async def get_steps(self, run_id: str | UUID) -> List[WorkflowStepRecord]:
        resp = self._steps_table().select("*").eq("run_id", str(run_id)).order("step_order", desc=False).execute()
        return [WorkflowStepRecord.model_validate(r) for r in (resp.data or [])]

    async def get_step(self, run_id: str | UUID, node_key: str) -> Optional[WorkflowStepRecord]:
        resp = (
            self._steps_table()
            .select("*")
            .eq("run_id", str(run_id))
            .eq("node_key", node_key)
            .limit(1)
            .execute()
        )
        if resp.data:
            return WorkflowStepRecord.model_validate(resp.data[0])
        return None

    async def upsert_step(
        self,
        run_id: str | UUID,
        step_order: int,
        node_key: str,
        node_label: str,
        status: WorkflowStepStatus,
        input_payload: Optional[Dict[str, Any]] = None,
        output_payload: Optional[Dict[str, Any]] = None,
        extra_prompt: Optional[str] = None,
        error_log: Optional[str] = None,
        tokens_used: Optional[int] = None,
        increment_attempt: bool = False,
    ) -> Optional[WorkflowStepRecord]:
        existing = await self.get_step(run_id, node_key)
        now = datetime.now(timezone.utc)
        payload: Dict[str, Any] = {
            "run_id": str(run_id),
            "step_order": step_order,
            "node_key": node_key,
            "node_label": node_label,
            "status": status,
        }

        if existing:
            payload["attempt"] = existing.attempt + 1 if increment_attempt else existing.attempt
        else:
            payload["attempt"] = 1

        if input_payload is not None:
            payload["input_payload"] = input_payload
        if output_payload is not None:
            payload["output_payload"] = output_payload
        if extra_prompt is not None:
            payload["extra_prompt"] = extra_prompt
        if error_log is not None:
            payload["error_log"] = error_log
        elif status in ("running", "success"):
            payload["error_log"] = None
        if tokens_used is not None:
            payload["tokens_used"] = tokens_used

        if status == "running":
            payload["started_at"] = now
            payload["finished_at"] = None
            payload["duration_ms"] = None
        elif status in ("success", "failed", "paused", "skipped"):
            payload["finished_at"] = now
            if existing and existing.started_at:
                start_dt = existing.started_at
                if start_dt.tzinfo is None:
                    start_dt = start_dt.replace(tzinfo=timezone.utc)
                payload["duration_ms"] = max(0, int((now - start_dt).total_seconds() * 1000))

        clean = self._clean_payload(payload)
        resp = self._steps_table().upsert(clean, on_conflict="run_id,node_key").execute()
        if resp.data:
            return WorkflowStepRecord.model_validate(resp.data[0])
        return None
