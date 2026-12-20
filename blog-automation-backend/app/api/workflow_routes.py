"""Authenticated REST API for the n8n-style Live Workflow Dashboard (/admin/workflow)."""
import asyncio
import logging
from typing import List, Optional

import httpx
from fastapi import APIRouter, Depends, Header, HTTPException, Request, status
from fastapi.responses import StreamingResponse

from app.config.settings import settings
from app.publishing.github_dev_client import github_dev_client
from app.schemas.workflow import (
    GitHubVerifyCallbackPayload,
    NodeActionRequest,
    NodeRetryRequest,
    WorkflowRunDetail,
    WorkflowRunRecord,
)
from app.storage.repositories import JobRepository
from app.telegram.handlers_dev import (
    discard_dev_from_run,
    execute_dev_implementation,
    handle_github_ci_result,
    merge_dev_pr_from_run,
    retrigger_dev_node,
)
from app.workers.job_processor import job_processor
from app.workers.workflow_events import format_sse, workflow_event_bus
from app.workers.workflow_tracker import workflow_tracker

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/api/workflow", tags=["Workflow Dashboard"])
job_repo = JobRepository()


async def require_admin_user(authorization: Optional[str] = Header(None)) -> str:
    """Validates Supabase Google/GitHub OAuth Bearer JWT and checks ADMIN_EMAILS allowlist."""
    if not authorization or not authorization.lower().startswith("bearer "):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Missing Supabase Bearer token. Please sign in on /admin/workflow.",
        )

    token = authorization.split(" ", 1)[1].strip()
    if not token:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Empty Bearer token.")

    supabase_url = settings.SUPABASE_URL.rstrip("/")
    service_key = settings.SUPABASE_SERVICE_KEY
    if not supabase_url or not service_key:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Supabase authentication is not configured on backend.",
        )

    async with httpx.AsyncClient(timeout=10.0) as client:
        try:
            resp = await client.get(
                f"{supabase_url}/auth/v1/user",
                headers={
                    "apikey": service_key,
                    "Authorization": f"Bearer {token}",
                },
            )
        except Exception as e:
            logger.error(f"Error validating Supabase JWT: {e}")
            raise HTTPException(status_code=status.HTTP_502_BAD_GATEWAY, detail="Auth check failed.")

    if resp.status_code != 200:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Session expired or invalid token. Please sign in again.",
        )

    user_data = resp.json()
    email = (user_data.get("email") or "").strip().lower()
    allowed = [e.strip().lower() for e in settings.ADMIN_EMAILS if e.strip()]
    if allowed and email not in allowed:
        logger.warning(f"Unauthorized dashboard API access attempt by '{email}'")
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=f"Email '{email}' is not on the DevScrolls admin allowlist.",
        )
    return email


@router.get("/stream")
async def stream_workflow_events(
    request: Request,
    run_id: Optional[str] = None,
    _admin_email: str = Depends(require_admin_user),
):
    """Server-Sent Events stream pushing workflow run & step updates in real time."""
    target = (run_id or "").strip()

    async def event_generator():
        yield format_sse("connected", {"status": "ok", "run_id": target or None})
        async with workflow_event_bus.subscribe() as queue:
            while True:
                if await request.is_disconnected():
                    break
                try:
                    item = await asyncio.wait_for(queue.get(), timeout=15.0)
                    data = item.get("data", {})
                    if target and item.get("event") == "step_updated":
                        matches = target in {str(data.get("run_id") or ""), str(data.get("short_id") or "")}
                        # Still forward run summaries or matching run step updates
                        if not matches and data.get("run"):
                            yield format_sse("run_updated", {"run": data["run"]})
                            continue
                    yield format_sse(item.get("event", "message"), data)
                except asyncio.TimeoutError:
                    yield format_sse("heartbeat", {"ok": True})

    return StreamingResponse(
        event_generator(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache, no-transform",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )


@router.get("/runs", response_model=List[WorkflowRunRecord])
async def list_workflow_runs(
    limit: int = 25,
    _admin_email: str = Depends(require_admin_user),
):
    """Returns recent workflow sessions (/new and /newblog) for the dashboard sidebar."""
    try:
        return await workflow_tracker.repo.list_recent_runs(limit=min(max(limit, 1), 50))
    except Exception as e:
        logger.error(f"Failed listing workflow runs: {e}")
        raise HTTPException(
            status_code=500,
            detail=f"Could not query workflow_runs (have you executed migration 002_workflow_sessions.sql?): {e}",
        )


@router.get("/runs/{run_id}", response_model=WorkflowRunDetail)
async def get_workflow_run_detail(
    run_id: str,
    _admin_email: str = Depends(require_admin_user),
):
    """Returns full node-by-node graph state, inputs, outputs, and errors for one run."""
    run = await workflow_tracker.repo.get_run(run_id)
    if not run:
        raise HTTPException(status_code=404, detail=f"Workflow run '{run_id}' not found.")
    steps = await workflow_tracker.repo.get_steps(run.id)
    return WorkflowRunDetail(run=run, steps=steps)


@router.post("/runs/{run_id}/retry")
async def retry_workflow_node(
    run_id: str,
    req: NodeRetryRequest,
    _admin_email: str = Depends(require_admin_user),
):
    """Re-triggers execution from a failed/paused node, optionally injecting extra author guidance."""
    run = await workflow_tracker.repo.get_run(run_id)
    if not run:
        raise HTTPException(status_code=404, detail=f"Workflow run '{run_id}' not found.")

    if run.run_type == "dev_task":
        msg = await retrigger_dev_node(run, req.node_key, req.extra_prompt)
        refreshed = await workflow_tracker.repo.get_run(run.id)
        steps = await workflow_tracker.repo.get_steps(run.id)
        return {"status": "triggered", "message": msg, "detail": WorkflowRunDetail(run=refreshed, steps=steps)}

    # Blog pipeline node retry
    if not run.generation_job_id:
        raise HTTPException(status_code=400, detail="Blog workflow run is missing generation_job_id.")

    target_stage = req.node_key or run.current_node or "perspective_analysis"
    valid_stages = {"perspective_analysis", "research", "fact_check", "writing", "publishing"}
    if target_stage not in valid_stages:
        if target_stage in ("input_confirmed", "user_review", "editorial_review"):
            target_stage = "perspective_analysis" if target_stage == "input_confirmed" else "writing"
        else:
            raise HTTPException(status_code=400, detail=f"Cannot replay node '{target_stage}'.")

    if req.extra_prompt and req.extra_prompt.strip():
        await workflow_tracker.repo.update_run(run.id, {"extra_prompt": req.extra_prompt.strip()})

    job_repo._table().update({
        "current_stage": target_stage,
        "status": "queued",
        "error_message": None,
    }).eq("id", str(run.generation_job_id)).execute()

    await workflow_tracker.mark_node(
        run.id,
        "blog_pipeline",
        target_stage,
        "running",
        extra_prompt=req.extra_prompt,
        run_status="running",
        increment_attempt=True,
    )
    asyncio.create_task(job_processor.run_worker_cycle())

    refreshed = await workflow_tracker.repo.get_run(run.id)
    steps = await workflow_tracker.repo.get_steps(run.id)
    return {
        "status": "triggered",
        "message": f"Re-queued blog pipeline from '{target_stage}'.",
        "detail": WorkflowRunDetail(run=refreshed, steps=steps),
    }


@router.post("/runs/{run_id}/action")
async def trigger_workflow_gate_action(
    run_id: str,
    req: NodeActionRequest,
    _admin_email: str = Depends(require_admin_user),
):
    """Handles explicit human approval gates (approve plan, merge PR, discard, refresh CI)."""
    run = await workflow_tracker.repo.get_run(run_id)
    if not run:
        raise HTTPException(status_code=404, detail=f"Workflow run '{run_id}' not found.")

    if req.action == "approve_plan":
        asyncio.create_task(
            execute_dev_implementation(
                task_id=run.short_id,
                chat_id=run.telegram_chat_id,
                user_id=run.telegram_user_id,
                extra_prompt=req.extra_prompt,
            )
        )
        msg = "Plan approved. Generating code & pushing branch..."
    elif req.action == "merge_pr":
        ok, msg = await merge_dev_pr_from_run(run.short_id)
        if not ok:
            raise HTTPException(status_code=400, detail=msg)
    elif req.action == "discard":
        _, msg = await discard_dev_from_run(run.short_id)
    elif req.action == "refresh_build":
        if not run.branch_name:
            raise HTTPException(status_code=400, detail="No GitHub branch associated with this run yet.")
        ci = await github_dev_client.get_latest_workflow_run(run.branch_name)
        if not ci:
            msg = "No GitHub Actions CI run found yet for branch."
        else:
            conclusion = ci.get("conclusion")
            ci_status = ci.get("status")
            if ci_status == "completed" and conclusion == "success":
                await handle_github_ci_result(
                    GitHubVerifyCallbackPayload(
                        branch_name=run.branch_name,
                        task_short_id=run.short_id,
                        commit_sha=ci.get("head_sha"),
                        status="success",
                        run_url=ci.get("html_url"),
                        astro_check_output="Verified via GitHub Actions status poll.",
                        build_output="Passed.",
                    )
                )
                msg = "GitHub Actions build passed! Ready to merge."
            elif ci_status == "completed" and conclusion in ("failure", "cancelled", "timed_out"):
                await handle_github_ci_result(
                    GitHubVerifyCallbackPayload(
                        branch_name=run.branch_name,
                        task_short_id=run.short_id,
                        commit_sha=ci.get("head_sha"),
                        status="failed",
                        run_url=ci.get("html_url"),
                        astro_check_output=f"GitHub Actions concluded with '{conclusion}'. Inspect CI logs at {ci.get('html_url')}.",
                        build_output="",
                    )
                )
                msg = f"GitHub Actions build failed ({conclusion})."
            else:
                msg = f"GitHub Actions status: {ci_status}."
    else:
        raise HTTPException(status_code=400, detail=f"Unsupported action: {req.action}")

    refreshed = await workflow_tracker.repo.get_run(run.id)
    steps = await workflow_tracker.repo.get_steps(run.id)
    return {"status": "ok", "message": msg, "detail": WorkflowRunDetail(run=refreshed, steps=steps)}


@router.post("/github-verify-callback")
async def github_verify_callback(
    payload: GitHubVerifyCallbackPayload,
    x_internal_secret: Optional[str] = Header(None),
):
    """Receives astro check & build verification results from .github/workflows/bot-verify.yml."""
    expected = settings.INTERNAL_API_SECRET
    secret_valid = bool(expected and x_internal_secret == expected)

    if not secret_valid:
        # Fallback verification: confirm via GitHub API that this branch/run genuinely exists
        ci = await github_dev_client.get_latest_workflow_run(payload.branch_name)
        if not ci:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Unauthorized webhook callback and no matching GitHub Actions run found.",
            )

    run = await handle_github_ci_result(payload)
    return {
        "status": "processed",
        "run_short_id": run.short_id if run else None,
        "workflow_status": run.status if run else None,
    }
