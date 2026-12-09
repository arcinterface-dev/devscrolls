"""Telegram & Workflow-Dashboard handlers for ScrollBot Software Developer Agent.
Supports deterministic /new command routing, Supabase-backed workflow state persistence,
and full node-level replay / guidance injection from /admin/workflow.
"""
import asyncio
import logging
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional
from uuid import uuid4

from app.ai.agents.dev_agent import dev_software_agent
from app.publishing.github_dev_client import github_dev_client
from app.schemas.dev_task import DevTaskPlan, DevTaskResult
from app.schemas.workflow import GitHubVerifyCallbackPayload, WorkflowRunRecord
from app.telegram.bot_client import bot_client
from app.telegram.keyboards_dev import (
    get_dev_deploy_keyboard,
    get_dev_failure_keyboard,
    get_dev_plan_keyboard,
    get_dev_workflow_link_keyboard,
)
from app.telegram.session_manager import session_manager
from app.workers.dev_verifier import dev_verifier
from app.workers.workflow_tracker import workflow_tracker

logger = logging.getLogger(__name__)

# Active in-flight caches (backed by Supabase automation.workflow_runs for restart durability)
active_dev_plans: Dict[str, DevTaskPlan] = {}
active_dev_results: Dict[str, DevTaskResult] = {}


async def _load_plan(task_id: str) -> Optional[DevTaskPlan]:
    if task_id in active_dev_plans:
        return active_dev_plans[task_id]
    try:
        run = await workflow_tracker.repo.get_run(task_id)
        if run and run.context_data.get("plan"):
            plan = DevTaskPlan.model_validate(run.context_data["plan"])
            active_dev_plans[task_id] = plan
            return plan
    except Exception as e:
        logger.warning(f"Could not hydrate dev plan from DB for {task_id}: {e}")
    return None


async def _load_result(task_id: str) -> Optional[DevTaskResult]:
    if task_id in active_dev_results:
        return active_dev_results[task_id]
    try:
        run = await workflow_tracker.repo.get_run(task_id)
        if run and run.context_data.get("result"):
            res = DevTaskResult.model_validate(run.context_data["result"])
            active_dev_results[task_id] = res
            return res
    except Exception as e:
        logger.warning(f"Could not hydrate dev result from DB for {task_id}: {e}")
    return None


async def handle_cmd_new(chat_id: int, user_id: int, text: str) -> None:
    """Entry point for /new command."""
    raw_prompt = text.strip()
    if len(raw_prompt) > 4 and raw_prompt[4:].strip():
        goal = raw_prompt[4:].strip()
        await start_dev_task_planning(chat_id, user_id, goal)
        return

    conv = await session_manager.get_or_create_active_conversation(user_id)
    await session_manager.set_conversation_stage(conv.id, "dev_task_input")

    msg = (
        "🛠️ <b>ScrollBot Software Developer Agent Activated</b>\n\n"
        "Please describe the feature, design tweak, or bugfix you'd like to implement on your blog:\n\n"
        "<b>Examples:</b>\n"
        "• <i>Hide the job newsletter signup banner on mobile screens</i>\n"
        "• <i>Change the header accent color from orange to emerald</i>\n"
        "• <i>Add a copy button to code blocks on article pages</i>\n\n"
        "You can send a 📝 <b>text message</b> or record a 🎙️ <b>voice note</b>.\n"
        "<i>(Type /cancel anytime to abort)</i>"
    )
    await bot_client.send_message(chat_id=chat_id, text=msg)


async def handle_dev_text_input(chat_id: int, user_id: int, text: str) -> None:
    """Processes task description sent after typing /new."""
    conv = await session_manager.get_or_create_active_conversation(user_id)
    await session_manager.set_conversation_stage(conv.id, "active")
    await start_dev_task_planning(chat_id, user_id, text.strip())


async def start_dev_task_planning(
    chat_id: int,
    user_id: int,
    goal: str,
    existing_task_id: Optional[str] = None,
    extra_prompt: Optional[str] = None,
) -> Optional[str]:
    """Creates workflow run, scans GitHub repo tree, drafts plan, and presents dashboard link."""
    task_id = existing_task_id or uuid4().hex[:8]
    workflow_url = workflow_tracker.build_dashboard_url(task_id)

    conv = await session_manager.get_or_create_active_conversation(user_id)
    run = await workflow_tracker.repo.get_run(task_id) if existing_task_id else None
    if not run:
        run = await workflow_tracker.start_dev_run(
            short_id=task_id,
            title=goal,
            user_id=user_id,
            chat_id=chat_id,
            conversation_id=conv.id,
        )
    run_id = run.id if run else None

    status_resp = await bot_client.send_message(
        chat_id=chat_id,
        text=(
            f"⏳ <b>Dev Workflow Started (<code>{task_id}</code>)</b>\n"
            f"<i>\"{goal}\"</i>\n\n"
            f"Scanning repository tree & drafting implementation plan..."
        ),
        reply_markup=get_dev_workflow_link_keyboard(task_id),
    )
    status_msg_id = (
        status_resp.get("result", {}).get("message_id")
        if isinstance(status_resp, dict)
        else None
    )

    try:
        # Node 1: Repo Tree Scan
        await workflow_tracker.mark_node(
            run_id, "dev_task", "repo_scan", "running",
            input_payload={"goal": goal, "branch": github_dev_client.base_branch},
            run_status="running",
            increment_attempt=bool(existing_task_id),
        )
        repo_files = await github_dev_client.list_repo_files(prefix_filter="src/", limit=100)
        await workflow_tracker.mark_node(
            run_id, "dev_task", "repo_scan", "success",
            output_payload={"file_count": len(repo_files), "sample_files": repo_files[:25]},
            run_updates={"context_data": {"repo_files": repo_files, "goal": goal}},
        )

        # Node 2: Draft Implementation Plan
        await workflow_tracker.mark_node(
            run_id, "dev_task", "plan_draft", "running",
            input_payload={"goal": goal, "files_indexed": len(repo_files)},
            extra_prompt=extra_prompt,
            increment_attempt=bool(existing_task_id),
        )
        plan, tokens_used = await dev_software_agent.generate_plan(
            task_id=task_id,
            user_id=user_id,
            chat_id=chat_id,
            goal=goal,
            repo_files=repo_files,
            extra_prompt=extra_prompt,
        )
        active_dev_plans[task_id] = plan

        await workflow_tracker.mark_node(
            run_id, "dev_task", "plan_draft", "success",
            output_payload={
                "target_files": plan.target_files,
                "action_summary": plan.action_summary,
                "risk_level": plan.risk_level,
                "diff_preview": plan.diff_preview[:800],
            },
            tokens_used=tokens_used,
            run_updates={
                "tokens_used": tokens_used,
                "context_data": {
                    "repo_files": repo_files,
                    "goal": goal,
                    "plan": plan.model_dump(mode="json"),
                },
            },
        )

        # Node 3: Pause at Author Approval Gate
        await workflow_tracker.mark_node(
            run_id, "dev_task", "author_approval", "paused",
            input_payload={"target_files": plan.target_files, "action_summary": plan.action_summary},
            run_status="awaiting_approval",
        )

        files_formatted = "\n".join([f"  • <code>{f}</code>" for f in plan.target_files]) or "  • <i>Auto-detected</i>"
        plan_text = (
            f"🛠️ <b>Dev Task Plan (ID: <code>{task_id}</code>)</b>\n\n"
            f"🎯 <b>Goal:</b> {plan.goal}\n\n"
            f"📂 <b>Target Files:</b>\n{files_formatted}\n\n"
            f"📋 <b>Action Summary:</b>\n{plan.action_summary}\n\n"
            f"⚠️ <b>Risk Level:</b> <code>{plan.risk_level}</code>  |  🪙 ~{plan.estimated_tokens} tok\n\n"
            f"<b>Proposed Diff Preview:</b>\n<pre>{plan.diff_preview[:500]}</pre>\n\n"
            f"🔗 <a href=\"{workflow_url}\">Open Live Workflow Node Graph</a>"
        )
        keyboard = get_dev_plan_keyboard(task_id)
        if status_msg_id:
            await bot_client.edit_message_text(
                chat_id=chat_id, message_id=status_msg_id, text=plan_text, reply_markup=keyboard
            )
        else:
            await bot_client.send_message(chat_id=chat_id, text=plan_text, reply_markup=keyboard)

        return task_id

    except Exception as e:
        logger.error(f"Dev task planning failed: {e}", exc_info=True)
        await workflow_tracker.mark_node(
            run_id, "dev_task", "plan_draft", "failed",
            error_log=str(e),
            run_status="failed",
        )
        err_msg = f"❌ <b>Planning failed (<code>{task_id}</code>):</b>\n<code>{str(e)[:200]}</code>"
        kb = get_dev_failure_keyboard(task_id)
        if status_msg_id:
            await bot_client.edit_message_text(chat_id=chat_id, message_id=status_msg_id, text=err_msg, reply_markup=kb)
        else:
            await bot_client.send_message(chat_id=chat_id, text=err_msg, reply_markup=kb)
        return task_id


async def execute_dev_implementation(
    task_id: str,
    chat_id: int,
    user_id: int,
    message_id: Optional[int] = None,
    extra_prompt: Optional[str] = None,
    start_from_node: str = "fetch_files",
) -> None:
    """Runs fetch_files -> generate_patch -> github_verify with full node telemetry."""
    plan = await _load_plan(task_id)
    run = await workflow_tracker.repo.get_run(task_id)
    run_id = run.id if run else None
    if not plan:
        await bot_client.send_message(chat_id=chat_id, text=f"⚠️ Dev task <code>{task_id}</code> not found in database.")
        return

    # Mark Gate 3 approved
    await workflow_tracker.mark_node(
        run_id, "dev_task", "author_approval", "success",
        output_payload={"approved": True, "extra_prompt": extra_prompt or ""},
        run_status="running",
    )

    progress_text = (
        f"⚙️ <b>Executing Workflow: <code>{task_id}</code></b>\n\n"
        "• Node 4: Fetching target source files from GitHub...\n"
        "• Node 5: Generating production patch via Gemini...\n"
        "• Node 6: Creating feature branch & triggering Astro CI build...\n\n"
        "<i>Follow every step live in the workflow dashboard.</i>"
    )
    kb_link = get_dev_workflow_link_keyboard(task_id)
    if message_id:
        await bot_client.edit_message_text(chat_id=chat_id, message_id=message_id, text=progress_text, reply_markup=kb_link)
    else:
        sent = await bot_client.send_message(chat_id=chat_id, text=progress_text, reply_markup=kb_link)
        message_id = sent.get("result", {}).get("message_id") if isinstance(sent, dict) else None

    timestamp = int(datetime.now(timezone.utc).timestamp())
    branch_name = (run.branch_name if run and run.branch_name else None) or f"feat/bot-{task_id}-{timestamp}"
    ctx = dict(run.context_data) if run else {}
    preloaded_files: Dict[str, str] = ctx.get("fetched_files", {}) if start_from_node == "generate_patch" else {}

    # Node 4: Fetch Target Files
    if start_from_node != "generate_patch" or not preloaded_files:
        try:
            await workflow_tracker.mark_node(
                run_id, "dev_task", "fetch_files", "running",
                input_payload={"target_files": plan.target_files},
                increment_attempt=start_from_node == "fetch_files",
            )
            preloaded_files = {}
            missing_files: List[str] = []
            for fpath in plan.target_files:
                clean = fpath.lstrip("/\\")
                local_content = dev_software_agent._read_local_file(clean)
                if local_content:
                    preloaded_files[fpath] = local_content
                else:
                    fetched = await github_dev_client.get_file_content(clean)
                    if fetched:
                        preloaded_files[fpath] = fetched[0]
                    else:
                        missing_files.append(fpath)

            if not preloaded_files:
                raise RuntimeError(
                    f"Target file(s) not found on GitHub '{github_dev_client.base_branch}': {missing_files}. "
                    "Add an extra prompt specifying the exact file path and re-run."
                )

            ctx["fetched_files"] = {k: v[:10000] for k, v in preloaded_files.items()}
            await workflow_tracker.mark_node(
                run_id, "dev_task", "fetch_files", "success",
                output_payload={
                    "fetched": {k: f"{len(v)} chars" for k, v in preloaded_files.items()},
                    "missing": missing_files,
                },
                run_updates={"context_data": ctx},
            )
        except Exception as e:
            logger.error(f"fetch_files failed for {task_id}: {e}")
            await workflow_tracker.mark_node(
                run_id, "dev_task", "fetch_files", "failed",
                error_log=str(e),
                run_status="failed",
            )
            await bot_client.send_message(
                chat_id=chat_id,
                text=f"❌ <b>Node 4 (Fetch Files) Failed</b>\n<code>{str(e)[:250]}</code>",
                reply_markup=get_dev_failure_keyboard(task_id),
            )
            return

    # Node 5: Generate Patch
    try:
        await workflow_tracker.mark_node(
            run_id, "dev_task", "generate_patch", "running",
            input_payload={"goal": plan.goal, "target_files": list(preloaded_files.keys())},
            extra_prompt=extra_prompt,
            increment_attempt=start_from_node in ("fetch_files", "generate_patch"),
        )
        modified_files, summary, code_tokens = await dev_software_agent.generate_code(
            goal=plan.goal,
            target_files=plan.target_files,
            remote_file_fetcher=github_dev_client.get_file_content,
            preloaded_files=preloaded_files,
            extra_prompt=extra_prompt,
        )
        ctx["modified_files"] = modified_files
        ctx["diff_summary"] = summary
        await workflow_tracker.mark_node(
            run_id, "dev_task", "generate_patch", "success",
            output_payload={
                "modified_files": list(modified_files.keys()),
                "summary": summary,
            },
            tokens_used=code_tokens,
            run_updates={"context_data": ctx, "tokens_used": (run.tokens_used if run else 0) + code_tokens},
        )
    except Exception as e:
        logger.error(f"generate_patch failed for {task_id}: {e}", exc_info=True)
        await workflow_tracker.mark_node(
            run_id, "dev_task", "generate_patch", "failed",
            error_log=str(e),
            run_status="failed",
        )
        await bot_client.send_message(
            chat_id=chat_id,
            text=f"❌ <b>Node 5 (Generate Patch) Failed</b>\n<code>{str(e)[:250]}</code>",
            reply_markup=get_dev_failure_keyboard(task_id),
        )
        return

    # Node 6: Push Branch & Verify Build (Local npm OR Cloud GitHub Actions)
    try:
        await workflow_tracker.mark_node(
            run_id, "dev_task", "github_verify", "running",
            input_payload={"branch_name": branch_name, "files": list(modified_files.keys())},
            run_updates={"branch_name": branch_name},
        )
        result = await dev_verifier.verify_and_deploy_branch(
            task_id=task_id,
            user_id=user_id,
            chat_id=chat_id,
            goal=plan.goal,
            branch_name=branch_name,
            modified_files=modified_files,
            diff_summary=summary,
        )
        result.tokens_used += code_tokens
        active_dev_results[task_id] = result
        ctx["result"] = result.model_dump(mode="json")

        if result.status == "failed":
            await workflow_tracker.mark_node(
                run_id, "dev_task", "github_verify", "failed",
                error_log=result.build_log[-2500:] if result.build_log else result.error_message,
                tokens_used=result.tokens_used,
                run_status="failed",
                run_updates={"context_data": ctx},
            )
            err_tail = "\n".join((result.build_log or "").strip().splitlines()[-12:])
            await bot_client.send_message(
                chat_id=chat_id,
                text=(
                    f"❌ <b>Build Verification Failed (<code>{task_id}</code>)</b>\n\n"
                    f"<pre>{err_tail}</pre>\n\n"
                    "Inspect the full log and inject extra guidance in the Live Workflow Dashboard."
                ),
                reply_markup=get_dev_failure_keyboard(task_id),
            )
            return

        if result.status == "ci_pending":
            await workflow_tracker.mark_node(
                run_id, "dev_task", "github_verify", "running",
                output_payload={
                    "branch": result.branch_name,
                    "pr_url": result.pull_request_url,
                    "preview_url": result.vercel_preview_url,
                    "note": "Waiting for GitHub Actions (astro check + npm run build)...",
                },
                run_status="running",
                run_updates={
                    "branch_name": result.branch_name,
                    "pr_number": result.pull_number,
                    "pr_url": result.pull_request_url,
                    "preview_url": result.vercel_preview_url,
                    "context_data": ctx,
                },
            )
            ci_text = (
                f"🧪 <b>Branch Pushed — GitHub Actions Verifying Build (<code>{task_id}</code>)</b>\n\n"
                f"🌿 <b>Branch:</b> <code>{result.branch_name}</code>\n"
                f"⏳ Running <code>astro check</code> &amp; <code>npm run build</code> in the cloud...\n\n"
                "You will get an alert once CI finishes, or tap below to watch the live node graph."
            )
            await bot_client.send_message(
                chat_id=chat_id,
                text=ci_text,
                reply_markup=get_dev_deploy_keyboard(task_id, result.vercel_preview_url, result.pull_request_url),
            )
            return

        # Local verified build succeeded immediately
        await workflow_tracker.mark_node(
            run_id, "dev_task", "github_verify", "success",
            output_payload={
                "branch": result.branch_name,
                "pr_url": result.pull_request_url,
                "auto_fix_attempted": result.auto_fix_attempted,
            },
            tokens_used=result.tokens_used,
            run_updates={
                "branch_name": result.branch_name,
                "pr_number": result.pull_number,
                "pr_url": result.pull_request_url,
                "preview_url": result.vercel_preview_url,
                "context_data": ctx,
            },
        )
        await workflow_tracker.mark_node(
            run_id, "dev_task", "merge_deploy", "paused",
            input_payload={"pr_number": result.pull_number, "pr_url": result.pull_request_url},
            run_status="awaiting_approval",
        )
        files_list = "\n".join([f"  • <code>{p}</code>" for p in modified_files.keys()])
        deploy_text = (
            f"🚀 <b>Code Ready &amp; Build Verified! (<code>{task_id}</code>)</b>\n\n"
            f"🎯 <b>Task:</b> {plan.goal}\n"
            f"🌿 <b>Branch:</b> <code>{branch_name}</code>\n"
            f"📂 <b>Modified Files:</b>\n{files_list}\n\n"
            f"🪙 <b>Tokens Spent:</b> {result.tokens_used}\n\n"
            "Tap below to preview or merge to production."
        )
        await bot_client.send_message(
            chat_id=chat_id,
            text=deploy_text,
            reply_markup=get_dev_deploy_keyboard(task_id, result.vercel_preview_url, result.pull_request_url),
        )
    except Exception as e:
        logger.error(f"github_verify failed for {task_id}: {e}", exc_info=True)
        await workflow_tracker.mark_node(
            run_id, "dev_task", "github_verify", "failed",
            error_log=str(e),
            run_status="failed",
        )
        await bot_client.send_message(
            chat_id=chat_id,
            text=f"❌ <b>Execution Error (<code>{task_id}</code>):</b>\n<code>{str(e)[:250]}</code>",
            reply_markup=get_dev_failure_keyboard(task_id),
        )


async def handle_github_ci_result(payload: GitHubVerifyCallbackPayload) -> Optional[WorkflowRunRecord]:
    """Processes GitHub Actions astro check + npm run build results for a bot branch."""
    run = None
    if payload.task_short_id:
        run = await workflow_tracker.repo.get_run(payload.task_short_id)
    if not run:
        run = await workflow_tracker.repo.get_run_by_branch(payload.branch_name)
    if not run:
        logger.warning(f"No workflow_run found for GitHub CI callback on branch '{payload.branch_name}'")
        return None

    combined_log = (
        f"--- ASTRO CHECK ---\n{payload.astro_check_output}\n\n"
        f"--- NPM RUN BUILD ---\n{payload.build_output}"
    ).strip()
    ctx = dict(run.context_data or {})

    if payload.status == "success":
        await workflow_tracker.mark_node(
            run.id, "dev_task", "github_verify", "success",
            output_payload={
                "branch": payload.branch_name,
                "ci_run_url": payload.run_url,
                "astro_check": "✅ Passed",
                "npm_build": "✅ Passed",
            },
            run_status="awaiting_approval",
        )
        await workflow_tracker.mark_node(
            run.id, "dev_task", "merge_deploy", "paused",
            input_payload={"pr_number": run.pr_number, "pr_url": run.pr_url},
            run_status="awaiting_approval",
        )
        await bot_client.send_message(
            chat_id=run.telegram_chat_id,
            text=(
                f"✅ <b>Cloud CI Passed! (<code>{run.short_id}</code>)</b>\n\n"
                f"🎯 <b>Task:</b> {run.title}\n"
                f"• <code>astro check</code> &amp; <code>npm run build</code> succeeded on GitHub Actions.\n\n"
                "Ready to merge straight to <code>main</code>!"
            ),
            reply_markup=get_dev_deploy_keyboard(run.short_id, run.preview_url, run.pr_url),
        )
        return await workflow_tracker.repo.get_run(run.id)

    # CI Failed! Strict 1-shot auto-fix attempt if not yet tried
    autofix_used = bool(ctx.get("ci_autofix_used", False))
    modified_files: Dict[str, str] = ctx.get("modified_files", {})
    if not autofix_used and modified_files:
        ctx["ci_autofix_used"] = True
        primary_path = list(modified_files.keys())[0]
        buggy_code = modified_files[primary_path]
        await workflow_tracker.mark_node(
            run.id, "dev_task", "github_verify", "running",
            input_payload={"branch": payload.branch_name, "autofix_attempt": 1, "ci_run_url": payload.run_url},
            output_payload={"status": "CI failed — running strict 1-shot Gemini auto-fix..."},
            error_log=combined_log[-2500:],
            run_updates={"context_data": ctx},
            increment_attempt=True,
        )
        fixed_code, fix_tokens = await dev_software_agent.run_one_shot_autofix(
            goal=run.title,
            filepath=primary_path,
            buggy_code=buggy_code,
            error_log=combined_log,
        )
        if fixed_code:
            modified_files[primary_path] = fixed_code
            ctx["modified_files"] = modified_files
            pushed = await github_dev_client.commit_file(
                path=primary_path.lstrip("/\\"),
                content=fixed_code,
                commit_message=f"fix(bot): 1-shot CI auto-fix for {run.short_id}",
                branch=payload.branch_name,
            )
            await workflow_tracker.repo.update_run(
                run.id, {"context_data": ctx, "tokens_used": run.tokens_used + fix_tokens}
            )
            if pushed:
                await bot_client.send_message(
                    chat_id=run.telegram_chat_id,
                    text=(
                        f"🔧 <b>CI Failed — Applied 1-Shot Auto-Fix (<code>{run.short_id}</code>)</b>\n\n"
                        f"Pushed fix to <code>{payload.branch_name}</code>. Waiting for GitHub Actions re-check..."
                    ),
                    reply_markup=get_dev_workflow_link_keyboard(run.short_id),
                )
                return await workflow_tracker.repo.get_run(run.id)

    # Already used 1-shot auto-fix or could not push fix -> Halt & show error in dashboard
    await workflow_tracker.mark_node(
        run.id, "dev_task", "github_verify", "failed",
        output_payload={"ci_run_url": payload.run_url, "branch": payload.branch_name},
        error_log=combined_log[-3500:],
        run_status="failed",
        run_updates={"context_data": ctx},
    )
    err_tail = "\n".join(combined_log.splitlines()[-12:])
    await bot_client.send_message(
        chat_id=run.telegram_chat_id,
        text=(
            f"❌ <b>Cloud CI Build Failed (<code>{run.short_id}</code>)</b>\n\n"
            f"<pre>{err_tail}</pre>\n\n"
            "Open the Live Workflow Dashboard to see the exact failing node logs, inject an extra prompt, and re-run."
        ),
        reply_markup=get_dev_failure_keyboard(run.short_id),
    )
    return await workflow_tracker.repo.get_run(run.id)


async def merge_dev_pr_from_run(task_id: str) -> tuple[bool, str]:
    """Merges the PR into main (callable from Telegram or Web Dashboard)."""
    run = await workflow_tracker.repo.get_run(task_id)
    res = await _load_result(task_id)
    pr_number = (run.pr_number if run else None) or (res.pull_number if res else None)
    branch_name = (run.branch_name if run else None) or (res.branch_name if res else None)
    chat_id = (run.telegram_chat_id if run else None) or (res.chat_id if res else None)
    goal = (run.title if run else None) or (res.goal if res else task_id)

    if not pr_number and not branch_name:
        return False, "No PR or feature branch found for this task."

    merged = await github_dev_client.merge_pull_request(pr_number) if pr_number else True
    if not merged:
        return False, f"GitHub API declined merge for PR #{pr_number}."

    if branch_name:
        await github_dev_client.delete_feature_branch(branch_name)

    if run:
        await workflow_tracker.mark_node(
            run.id, "dev_task", "merge_deploy", "success",
            output_payload={"merged": True, "pr_number": pr_number, "branch_deleted": branch_name},
            run_status="completed",
        )
    if chat_id:
        await bot_client.send_message(
            chat_id=chat_id,
            text=(
                f"🎉 <b>Merged to Production! (<code>{task_id}</code>)</b>\n\n"
                f"🎯 <b>Task:</b> {goal}\n"
                f"🚀 Vercel deploy triggered for <a href=\"https://devscrolls.dev\">devscrolls.dev</a>."
            ),
        )
    active_dev_plans.pop(task_id, None)
    active_dev_results.pop(task_id, None)
    return True, "Merged PR into main."


async def discard_dev_from_run(task_id: str) -> tuple[bool, str]:
    """Deletes feature branch and marks workflow cancelled."""
    run = await workflow_tracker.repo.get_run(task_id)
    res = await _load_result(task_id)
    branch_name = (run.branch_name if run else None) or (res.branch_name if res else None)
    if branch_name:
        await github_dev_client.delete_feature_branch(branch_name)
    if run:
        await workflow_tracker.repo.update_run(run.id, {"status": "cancelled"})
    active_dev_plans.pop(task_id, None)
    active_dev_results.pop(task_id, None)
    return True, "Task discarded and feature branch deleted."


async def retrigger_dev_node(
    run: WorkflowRunRecord,
    node_key: Optional[str],
    extra_prompt: Optional[str] = None,
) -> str:
    """Replays a dev workflow starting from node_key with optional extra author guidance."""
    target = node_key or run.current_node or "plan_draft"
    if extra_prompt:
        await workflow_tracker.repo.update_run(run.id, {"extra_prompt": extra_prompt})

    if target in ("repo_scan", "plan_draft"):
        asyncio.create_task(
            start_dev_task_planning(
                chat_id=run.telegram_chat_id,
                user_id=run.telegram_user_id,
                goal=run.title,
                existing_task_id=run.short_id,
                extra_prompt=extra_prompt,
            )
        )
        return f"Re-running planning from '{target}'."

    if target in ("author_approval", "fetch_files", "generate_patch", "github_verify"):
        start_node = "generate_patch" if target == "github_verify" and not run.context_data.get("modified_files") else (
            "fetch_files" if target == "author_approval" else target
        )
        if target == "github_verify" and run.branch_name and run.context_data.get("modified_files"):
            # Re-push modified files to branch (triggering fresh CI)
            start_node = "generate_patch" if extra_prompt else "fetch_files"
        asyncio.create_task(
            execute_dev_implementation(
                task_id=run.short_id,
                chat_id=run.telegram_chat_id,
                user_id=run.telegram_user_id,
                extra_prompt=extra_prompt,
                start_from_node=start_node,
            )
        )
        return f"Re-running execution pipeline from '{start_node}'."

    if target == "merge_deploy":
        ok, msg = await merge_dev_pr_from_run(run.short_id)
        return msg

    return f"Triggered retry for node '{target}'."


# ------------------------------------------------------------------------------
# Telegram Callback Dispatcher
# ------------------------------------------------------------------------------
async def handle_dev_callback(
    action: str,
    target_id: str,
    cb_id: str,
    chat_id: int,
    message_id: int,
    user_id: int,
) -> None:
    if action == "dev_approve":
        await bot_client.answer_callback_query(cb_id, text="Plan approved. Starting workflow...")
        await execute_dev_implementation(
            task_id=target_id, chat_id=chat_id, user_id=user_id, message_id=message_id
        )
    elif action == "dev_cancel":
        await bot_client.answer_callback_query(cb_id, text="Task cancelled.")
        await discard_dev_from_run(target_id)
        await bot_client.edit_message_text(
            chat_id=chat_id,
            message_id=message_id,
            text="❌ <b>Task Cancelled:</b> Zero changes were merged.",
        )
    elif action == "dev_merge":
        await bot_client.answer_callback_query(cb_id, text="Merging to main...")
        ok, msg = await merge_dev_pr_from_run(target_id)
        if ok:
            await bot_client.edit_message_text(
                chat_id=chat_id,
                message_id=message_id,
                text=f"🎉 <b>Successfully Merged PR to <code>main</code>!</b> (<code>{target_id}</code>)",
            )
        else:
            await bot_client.send_message(chat_id=chat_id, text=f"⚠️ Merge note: {msg}")
    elif action == "dev_reject":
        await bot_client.answer_callback_query(cb_id, text="Branch discarded.")
        await discard_dev_from_run(target_id)
        await bot_client.edit_message_text(
            chat_id=chat_id,
            message_id=message_id,
            text="🗑️ <b>Task Discarded:</b> Feature branch deleted.",
        )
    elif action == "dev_retry":
        await bot_client.answer_callback_query(cb_id, text="Please send extra guidance.")
        conv = await session_manager.get_or_create_active_conversation(user_id)
        await session_manager.set_conversation_stage(conv.id, "dev_task_input")
        await bot_client.send_message(
            chat_id=chat_id,
            text="💬 Reply with clarification here, or open the Live Workflow Dashboard to inject guidance directly into the failed node.",
            reply_markup=get_dev_workflow_link_keyboard(target_id),
        )
