"""Pydantic schemas for the n8n-style live workflow runs, steps, and control actions."""
from datetime import datetime, timezone
from typing import Any, Dict, List, Literal, Optional
from uuid import UUID, uuid4
from pydantic import BaseModel, Field

WorkflowRunType = Literal["dev_task", "blog_pipeline"]
WorkflowRunStatus = Literal[
    "queued",
    "running",
    "paused",
    "awaiting_approval",
    "completed",
    "failed",
    "cancelled",
]
WorkflowStepStatus = Literal[
    "pending",
    "running",
    "paused",
    "success",
    "failed",
    "skipped",
]


class WorkflowStepRecord(BaseModel):
    """Represents a single n8n-style node inside a workflow execution."""
    id: UUID = Field(default_factory=uuid4)
    run_id: UUID
    step_order: int
    node_key: str
    node_label: str
    status: WorkflowStepStatus = "pending"
    attempt: int = 1
    input_payload: Dict[str, Any] = Field(default_factory=dict)
    output_payload: Dict[str, Any] = Field(default_factory=dict)
    extra_prompt: Optional[str] = None
    error_log: Optional[str] = None
    tokens_used: int = 0
    duration_ms: Optional[int] = None
    started_at: Optional[datetime] = None
    finished_at: Optional[datetime] = None
    created_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    updated_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))


class WorkflowRunRecord(BaseModel):
    """Represents a complete end-to-end session tracked in the live dashboard."""
    id: UUID = Field(default_factory=uuid4)
    short_id: str
    run_type: WorkflowRunType
    title: str
    telegram_user_id: int
    telegram_chat_id: int
    telegram_message_id: Optional[int] = None
    conversation_id: Optional[UUID] = None
    generation_job_id: Optional[UUID] = None
    status: WorkflowRunStatus = "running"
    current_node: str
    extra_prompt: Optional[str] = None
    tokens_used: int = 0
    branch_name: Optional[str] = None
    pr_number: Optional[int] = None
    pr_url: Optional[str] = None
    preview_url: Optional[str] = None
    context_data: Dict[str, Any] = Field(default_factory=dict)
    error_message: Optional[str] = None
    created_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    updated_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))


class WorkflowRunDetail(BaseModel):
    """Hydrated run + ordered steps returned to the frontend workflow dashboard."""
    run: WorkflowRunRecord
    steps: List[WorkflowStepRecord] = Field(default_factory=list)


class NodeRetryRequest(BaseModel):
    """Payload sent from the mobile/web dashboard when retrying or guiding a node."""
    node_key: Optional[str] = Field(default=None, description="Node to retry from; defaults to current/failed node")
    extra_prompt: Optional[str] = Field(default=None, max_length=2000, description="Optional author guidance injected into retry")


class NodeActionRequest(BaseModel):
    """Payload for explicit human gate actions from the workflow dashboard (approve/merge/discard)."""
    action: Literal["approve_plan", "merge_pr", "discard", "refresh_build"]
    extra_prompt: Optional[str] = Field(default=None, max_length=2000)


class GitHubVerifyCallbackPayload(BaseModel):
    """Webhook payload sent from GitHub Actions bot-verify workflow."""
    branch_name: str
    task_short_id: Optional[str] = None
    commit_sha: Optional[str] = None
    status: Literal["success", "failed"]
    run_url: Optional[str] = None
    astro_check_output: str = ""
    build_output: str = ""
