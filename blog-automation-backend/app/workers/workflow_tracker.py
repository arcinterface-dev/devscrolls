"""Workflow Tracker Helper for n8n-Style Execution Visibility.
Provides safe, non-fatal database logging of workflow runs and per-node payloads.
"""
import logging
from typing import Any, Dict, List, Optional, Tuple
from uuid import UUID

from app.config.settings import settings
from app.schemas.workflow import WorkflowRunRecord, WorkflowRunStatus, WorkflowStepStatus
from app.storage.repositories.workflow_repo import WorkflowRepository
from app.workers.workflow_events import workflow_event_bus

logger = logging.getLogger(__name__)

DEV_TASK_NODES: List[Tuple[str, str]] = [
    ("repo_scan", "1. Scan Repository Tree"),
    ("plan_draft", "2. Draft Implementation Plan"),
    ("author_approval", "3. Author Approval Gate"),
    ("fetch_files", "4. Fetch Target Files"),
    ("generate_patch", "5. Generate Code Patch"),
    ("github_verify", "6. GitHub Branch & Astro Build CI"),
    ("merge_deploy", "7. Merge & Deploy to Production"),
]

BLOG_PIPELINE_NODES: List[Tuple[str, str]] = [
    ("input_confirmed", "1. Verified Idea / Transcript"),
    ("perspective_analysis", "2. Agent 1: Perspective Analyst"),
    ("research", "3. Agent 2: Tavily Research"),
    ("fact_check", "4. Agent 3: Fact Checker"),
    ("writing", "5. Agent 4: Blog Writer"),
    ("editorial_review", "6. Editorial Quality Check"),
    ("user_review", "7. Author Draft Approval"),
    ("publishing", "8. GitHub & Deploy"),
]


def _node_meta(run_type: str, node_key: str) -> Tuple[int, str]:
    nodes = DEV_TASK_NODES if run_type == "dev_task" else BLOG_PIPELINE_NODES
    for idx, (key, label) in enumerate(nodes, start=1):
        if key == node_key:
            return idx, label
    return len(nodes) + 1, node_key.replace("_", " ").title()


class WorkflowTracker:
    """High-level helper wrapping WorkflowRepository with non-fatal error boundaries."""

    def __init__(self, repo: Optional[WorkflowRepository] = None):
        self.repo = repo or WorkflowRepository()

    def build_dashboard_url(self, short_id: str) -> str:
        base = settings.FRONTEND_ADMIN_WORKFLOW_URL.rstrip("/")
        return f"{base}?run={short_id}"

    async def start_dev_run(
        self,
        short_id: str,
        title: str,
        user_id: int,
        chat_id: int,
        conversation_id: Optional[UUID | str] = None,
    ) -> Optional[WorkflowRunRecord]:
        try:
            run = await self.repo.create_run(
                short_id=short_id,
                run_type="dev_task",
                title=title,
                telegram_user_id=user_id,
                telegram_chat_id=chat_id,
                conversation_id=conversation_id,
                current_node="repo_scan",
                status="running",
            )
            await self.repo.seed_steps(run.id, DEV_TASK_NODES)
            workflow_event_bus.publish("run_created", {"run": run.model_dump(mode="json")})
            return run
        except Exception as e:
            logger.warning(f"WorkflowTracker.start_dev_run skipped (non-fatal): {e}")
            return None

    async def ensure_blog_run(
        self,
        job_id: UUID | str,
        title: str,
        user_id: int,
        chat_id: int,
        conversation_id: Optional[UUID | str] = None,
        transcript_preview: str = "",
    ) -> Optional[WorkflowRunRecord]:
        try:
            existing = await self.repo.get_run_by_job_id(job_id)
            if existing:
                return existing

            short_id = f"blog-{str(job_id)[:8]}"
            run = await self.repo.create_run(
                short_id=short_id,
                run_type="blog_pipeline",
                title=title or "Blog Generation Pipeline",
                telegram_user_id=user_id,
                telegram_chat_id=chat_id,
                conversation_id=conversation_id,
                generation_job_id=job_id,
                current_node="perspective_analysis",
                status="running",
            )
            await self.repo.seed_steps(run.id, BLOG_PIPELINE_NODES)
            if transcript_preview:
                await self.repo.upsert_step(
                    run_id=run.id,
                    step_order=1,
                    node_key="input_confirmed",
                    node_label="1. Verified Idea / Transcript",
                    status="success",
                    output_payload={"transcript_preview": transcript_preview[:1500]},
                )
            workflow_event_bus.publish("run_created", {"run": run.model_dump(mode="json")})
            return run
        except Exception as e:
            logger.warning(f"WorkflowTracker.ensure_blog_run skipped (non-fatal): {e}")
            return None

    async def mark_node(
        self,
        run_id: Optional[UUID | str],
        run_type: str,
        node_key: str,
        status: WorkflowStepStatus,
        input_payload: Optional[Dict[str, Any]] = None,
        output_payload: Optional[Dict[str, Any]] = None,
        extra_prompt: Optional[str] = None,
        error_log: Optional[str] = None,
        tokens_used: Optional[int] = None,
        run_status: Optional[WorkflowRunStatus] = None,
        run_updates: Optional[Dict[str, Any]] = None,
        increment_attempt: bool = False,
    ) -> None:
        if not run_id:
            return
        try:
            order, label = _node_meta(run_type, node_key)
            step_record = await self.repo.upsert_step(
                run_id=run_id,
                step_order=order,
                node_key=node_key,
                node_label=label,
                status=status,
                input_payload=input_payload,
                output_payload=output_payload,
                extra_prompt=extra_prompt,
                error_log=error_log,
                tokens_used=tokens_used,
                increment_attempt=increment_attempt,
            )

            updates: Dict[str, Any] = {"current_node": node_key}
            if run_status:
                updates["status"] = run_status
            if error_log and status == "failed":
                updates["error_message"] = error_log[:500]
            elif status == "running":
                updates["error_message"] = None
            if run_updates:
                updates.update(run_updates)

            updated_run = await self.repo.update_run(run_id, updates)
            workflow_event_bus.publish(
                "step_updated",
                {
                    "run_id": str(run_id),
                    "short_id": updated_run.short_id if updated_run else None,
                    "run": updated_run.model_dump(mode="json") if updated_run else None,
                    "step": step_record.model_dump(mode="json") if step_record else None,
                },
            )
        except Exception as e:
            logger.warning(f"WorkflowTracker.mark_node skipped (non-fatal): {e}")


workflow_tracker = WorkflowTracker()
