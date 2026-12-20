"""Unit tests for the n8n-style Workflow Dashboard API, Tracker, and Cloud Dev Agent."""
from unittest.mock import AsyncMock, MagicMock, patch
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient

from app.main import app
from app.schemas.workflow import (
    GitHubVerifyCallbackPayload,
    WorkflowRunRecord,
    WorkflowStepRecord,
)
from app.workers.dev_verifier import DevVerifier
from app.workers.workflow_tracker import WorkflowTracker


@pytest.mark.asyncio
async def test_workflow_tracker_seeds_and_updates_nodes():
    mock_repo = MagicMock()
    run_id = uuid4()
    fake_run = WorkflowRunRecord(
        id=run_id,
        short_id="abcd1234",
        run_type="dev_task",
        title="Hide mobile banner",
        telegram_user_id=5435882029,
        telegram_chat_id=5435882029,
        current_node="repo_scan",
    )
    mock_repo.create_run = AsyncMock(return_value=fake_run)
    mock_repo.seed_steps = AsyncMock(return_value=[])
    mock_repo.upsert_step = AsyncMock(return_value=None)
    mock_repo.update_run = AsyncMock(return_value=fake_run)

    tracker = WorkflowTracker(repo=mock_repo)
    created = await tracker.start_dev_run("abcd1234", "Hide mobile banner", 5435882029, 5435882029)
    assert created.short_id == "abcd1234"
    mock_repo.seed_steps.assert_awaited_once()

    await tracker.mark_node(
        run_id,
        "dev_task",
        "plan_draft",
        "failed",
        error_log="Gemini quota exceeded",
        run_status="failed",
    )
    mock_repo.upsert_step.assert_awaited_once()
    mock_repo.update_run.assert_awaited_once()
    assert "abcd1234" in tracker.build_dashboard_url("abcd1234")


@pytest.mark.asyncio
async def test_dev_verifier_cloud_mode_uses_ci_pending_when_npm_missing(tmp_path):
    """Ensures Render Python runtime returns ci_pending instead of failing blindly."""
    verifier = DevVerifier(repo_path=tmp_path)  # Empty dir without node_modules
    with (
        patch("app.workers.dev_verifier.github_dev_client.create_feature_branch", AsyncMock(return_value=(True, "feat/bot-1"))),
        patch("app.workers.dev_verifier.github_dev_client.commit_file", AsyncMock(return_value=True)),
        patch(
            "app.workers.dev_verifier.github_dev_client.create_pull_request",
            AsyncMock(return_value={"number": 42, "html_url": "https://github.com/arcinterface-dev/devscrolls/pull/42"}),
        ),
    ):
        result = await verifier.verify_and_deploy_branch(
            task_id="abcd1234",
            user_id=1,
            chat_id=1,
            goal="Update header color",
            branch_name="feat/bot-abcd1234-123",
            modified_files={"src/components/Header.astro": "<header>New</header>"},
            diff_summary="Updated header",
        )

    assert result.status == "ci_pending"
    assert result.build_passed is False
    assert result.pull_number == 42


def test_workflow_api_requires_auth():
    client = TestClient(app)
    resp = client.get("/api/workflow/runs")
    assert resp.status_code == 401


def test_workflow_api_allows_admin_and_returns_run_detail():
    run_id = uuid4()
    fake_run = WorkflowRunRecord(
        id=run_id,
        short_id="ef567890",
        run_type="dev_task",
        title="Add copy button",
        telegram_user_id=5435882029,
        telegram_chat_id=5435882029,
        current_node="github_verify",
        status="failed",
    )
    fake_step = WorkflowStepRecord(
        run_id=run_id,
        step_order=6,
        node_key="github_verify",
        node_label="6. GitHub Branch & Astro Build CI",
        status="failed",
        error_log="TypeError in src/components/Header.astro",
    )

    from app.api.workflow_routes import require_admin_user

    app.dependency_overrides[require_admin_user] = lambda: "santhanakrishnanstark@gmail.com"
    try:
        with (
            patch("app.api.workflow_routes.workflow_tracker.repo.get_run", AsyncMock(return_value=fake_run)),
            patch("app.api.workflow_routes.workflow_tracker.repo.get_steps", AsyncMock(return_value=[fake_step])),
        ):
            client = TestClient(app)
            resp = client.get("/api/workflow/runs/ef567890")
            assert resp.status_code == 200
            body = resp.json()
            assert body["run"]["short_id"] == "ef567890"
            assert body["steps"][0]["node_key"] == "github_verify"
            assert "TypeError" in body["steps"][0]["error_log"]
    finally:
        app.dependency_overrides.clear()


def test_github_verify_callback_updates_run():
    run_id = uuid4()
    fake_run = WorkflowRunRecord(
        id=run_id,
        short_id="aa11bb22",
        run_type="dev_task",
        title="Fix footer spacing",
        telegram_user_id=5435882029,
        telegram_chat_id=5435882029,
        current_node="merge_deploy",
        status="awaiting_approval",
        branch_name="feat/bot-aa11bb22-999",
    )
    with (
        patch("app.api.workflow_routes.settings.INTERNAL_API_SECRET", "test-secret"),
        patch("app.api.workflow_routes.handle_github_ci_result", AsyncMock(return_value=fake_run)),
    ):
        client = TestClient(app)
        resp = client.post(
            "/api/workflow/github-verify-callback",
            headers={"X-Internal-Secret": "test-secret"},
            json=GitHubVerifyCallbackPayload(
                branch_name="feat/bot-aa11bb22-999",
                task_short_id="aa11bb22",
                status="success",
                astro_check_output="0 errors",
                build_output="built in 8s",
            ).model_dump(),
        )
        assert resp.status_code == 200
        assert resp.json()["workflow_status"] == "awaiting_approval"


@pytest.mark.asyncio
async def test_gemini_structured_retries_on_truncated_json():
    from pydantic import BaseModel
    from app.ai.providers.gemini_provider import GeminiProvider

    class SamplePlan(BaseModel):
        target_files: list[str]
        action_summary: str

    provider = GeminiProvider(api_key="test-key", model="gemini-3.5-flash")

    truncated_resp = MagicMock()
    truncated_resp.text = '{"target_files": ["src/components/Footer.astro'
    truncated_resp.usage_metadata = MagicMock(prompt_token_count=50, candidates_token_count=20)

    valid_resp = MagicMock()
    valid_resp.text = '{"target_files": ["src/components/Footer.astro"], "action_summary": "Updated footer"}'
    valid_resp.usage_metadata = MagicMock(prompt_token_count=50, candidates_token_count=30)

    with patch.object(
        provider,
        "_call_with_retry_and_fallback",
        AsyncMock(side_effect=[(truncated_resp, "gemini-3.5-flash"), (valid_resp, "gemini-3.5-flash")]),
    ) as mock_call:
        parsed, usage = await provider.generate_structured(
            system_prompt="sys",
            user_prompt="usr",
            response_schema=SamplePlan,
            max_tokens=800,
        )
        assert parsed.target_files == ["src/components/Footer.astro"]
        assert mock_call.await_count == 2
        # First call must apply safe floor (>=4096) so thinking models don't starve JSON output
        assert mock_call.await_args_list[0].kwargs["config"].max_output_tokens >= 4096
        assert mock_call.await_args_list[1].kwargs["config"].thinking_config.thinking_budget == 0


@pytest.mark.asyncio
async def test_dev_agent_uses_search_replace_and_blocks_hallucinated_paths():
    from app.ai.agents.dev_agent import CodeFileEdit, CodeGenerationOutput, CodePatchHunk, DevSoftwareEngineerAgent
    from app.ai.provider_interface import UsageMetadata

    mock_provider = MagicMock()
    usage = UsageMetadata(provider="gemini", model="gemini-3.5-flash", operation="generate_structured", input_tokens=10, output_tokens=10)
    big_file = "header\n" + ("// filler line\n" * 4000) + "<input type=\"text\" />\nfooter\n"

    # 1. Refuses hallucinated new path
    mock_provider.generate_structured = AsyncMock(return_value=(
        CodeGenerationOutput(
            files=[CodeFileEdit(filepath="src/components/nonexistent/Fake.tsx", hunks=[CodePatchHunk(search_block="a", replace_block="b")])],
            summary_of_changes="bad",
        ),
        usage,
    ))
    agent = DevSoftwareEngineerAgent(provider=mock_provider)
    with pytest.raises(RuntimeError, match="hallucinated"):
        await agent.generate_code(
            goal="Change input",
            target_files=["src/components/tools/DailyScroll/index.tsx"],
            preloaded_files={"src/components/tools/DailyScroll/index.tsx": big_file},
        )

    # 2. Applies exact search-and-replace hunk onto 4000-line file without losing surrounding lines
    mock_provider.generate_structured = AsyncMock(return_value=(
        CodeGenerationOutput(
            files=[
                CodeFileEdit(
                    filepath="src/components/tools/DailyScroll/index.tsx",
                    hunks=[CodePatchHunk(search_block='<input type="text" />', replace_block='<textarea rows={2} />')],
                )
            ],
            summary_of_changes="Converted input to textarea",
        ),
        usage,
    ))
    modified, summary, _ = await agent.generate_code(
        goal="Use textarea",
        target_files=["src/components/tools/DailyScroll/index.tsx"],
        preloaded_files={"src/components/tools/DailyScroll/index.tsx": big_file},
    )
    updated_text = modified["src/components/tools/DailyScroll/index.tsx"]
    assert '<textarea rows={2} />' in updated_text
    assert 'header\n' in updated_text
    assert 'footer\n' in updated_text
    assert updated_text.count('// filler line') == 4000


@pytest.mark.asyncio
async def test_workflow_event_bus_publishes_on_mark_node():
    from app.schemas.workflow import WorkflowRunRecord, WorkflowStepRecord
    from app.workers.workflow_events import WorkflowEventBus
    from app.workers import workflow_tracker as wt_mod

    bus = WorkflowEventBus()
    run_id = uuid4()
    step_rec = WorkflowStepRecord(
        run_id=run_id,
        step_order=2,
        node_key="plan_draft",
        node_label="2. Draft Implementation Plan",
        status="running",
    )
    run_rec = WorkflowRunRecord(
        id=run_id,
        short_id="abcd1234",
        run_type="dev_task",
        title="Test live event",
        telegram_user_id=1,
        telegram_chat_id=1,
        current_node="plan_draft",
        status="running",
    )

    mock_repo = MagicMock()
    mock_repo.upsert_step = AsyncMock(return_value=step_rec)
    mock_repo.update_run = AsyncMock(return_value=run_rec)
    tracker = wt_mod.WorkflowTracker(repo=mock_repo)

    with patch.object(wt_mod, "workflow_event_bus", bus):
        async with bus.subscribe() as queue:
            await tracker.mark_node(run_id, "dev_task", "plan_draft", "running", run_status="running")
            msg = queue.get_nowait()

    assert msg["event"] == "step_updated"
    assert msg["data"]["short_id"] == "abcd1234"
    assert msg["data"]["step"]["node_key"] == "plan_draft"


@pytest.mark.asyncio
async def test_workflow_stream_requires_auth():
    from httpx import ASGITransport, AsyncClient
    from app.main import app

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        res = await client.get("/api/workflow/stream")
        assert res.status_code == 401
