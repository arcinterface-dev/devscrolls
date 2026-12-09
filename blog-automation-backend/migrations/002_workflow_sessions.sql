-- ==============================================================================
-- DevScrolls Blog Automation: Live n8n-Style Workflow Session Tracking
-- Migration: 002_workflow_sessions.sql
-- Run this in Supabase Project -> SQL Editor -> Run
-- ==============================================================================

-- 1. Workflow Runs (Unified Session Record for /new Dev Tasks & /newblog Pipelines)
CREATE TABLE IF NOT EXISTS automation.workflow_runs (
    id UUID DEFAULT gen_random_uuid() PRIMARY KEY,
    short_id TEXT UNIQUE NOT NULL,
    run_type TEXT NOT NULL CHECK (run_type IN ('dev_task', 'blog_pipeline')),
    title TEXT NOT NULL,
    telegram_user_id BIGINT NOT NULL,
    telegram_chat_id BIGINT NOT NULL,
    telegram_message_id BIGINT,
    conversation_id UUID REFERENCES automation.conversations(id) ON DELETE SET NULL,
    generation_job_id UUID REFERENCES automation.generation_jobs(id) ON DELETE SET NULL,
    status TEXT NOT NULL DEFAULT 'running'
        CHECK (status IN ('queued', 'running', 'paused', 'awaiting_approval', 'completed', 'failed', 'cancelled')),
    current_node TEXT NOT NULL,
    extra_prompt TEXT,
    tokens_used INTEGER DEFAULT 0,
    branch_name TEXT,
    pr_number INTEGER,
    pr_url TEXT,
    preview_url TEXT,
    context_data JSONB DEFAULT '{}'::jsonb,
    error_message TEXT,
    created_at TIMESTAMPTZ DEFAULT now(),
    updated_at TIMESTAMPTZ DEFAULT now()
);

DROP TRIGGER IF EXISTS trg_workflow_runs_updated ON automation.workflow_runs;
CREATE TRIGGER trg_workflow_runs_updated
    BEFORE UPDATE ON automation.workflow_runs
    FOR EACH ROW EXECUTE FUNCTION automation.set_updated_at();

-- 2. Workflow Steps (Individual n8n-Style Nodes inside a Run)
CREATE TABLE IF NOT EXISTS automation.workflow_steps (
    id UUID DEFAULT gen_random_uuid() PRIMARY KEY,
    run_id UUID NOT NULL REFERENCES automation.workflow_runs(id) ON DELETE CASCADE,
    step_order INTEGER NOT NULL,
    node_key TEXT NOT NULL,
    node_label TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'pending'
        CHECK (status IN ('pending', 'running', 'paused', 'success', 'failed', 'skipped')),
    attempt INTEGER NOT NULL DEFAULT 1,
    input_payload JSONB DEFAULT '{}'::jsonb,
    output_payload JSONB DEFAULT '{}'::jsonb,
    extra_prompt TEXT,
    error_log TEXT,
    tokens_used INTEGER DEFAULT 0,
    duration_ms INTEGER,
    started_at TIMESTAMPTZ,
    finished_at TIMESTAMPTZ,
    created_at TIMESTAMPTZ DEFAULT now(),
    updated_at TIMESTAMPTZ DEFAULT now(),
    UNIQUE (run_id, node_key)
);

DROP TRIGGER IF EXISTS trg_workflow_steps_updated ON automation.workflow_steps;
CREATE TRIGGER trg_workflow_steps_updated
    BEFORE UPDATE ON automation.workflow_steps
    FOR EACH ROW EXECUTE FUNCTION automation.set_updated_at();

-- ==============================================================================
-- Performance Indexes
-- ==============================================================================
CREATE INDEX IF NOT EXISTS idx_workflow_runs_short_id ON automation.workflow_runs(short_id);
CREATE INDEX IF NOT EXISTS idx_workflow_runs_created ON automation.workflow_runs(created_at DESC);
CREATE INDEX IF NOT EXISTS idx_workflow_runs_job ON automation.workflow_runs(generation_job_id);
CREATE INDEX IF NOT EXISTS idx_workflow_runs_branch ON automation.workflow_runs(branch_name);
CREATE INDEX IF NOT EXISTS idx_workflow_steps_run_order ON automation.workflow_steps(run_id, step_order);

-- ==============================================================================
-- Security & Row Level Security (Service Role Only; Browser uses OAuth JWT via FastAPI)
-- ==============================================================================
ALTER TABLE automation.workflow_runs ENABLE ROW LEVEL SECURITY;
ALTER TABLE automation.workflow_steps ENABLE ROW LEVEL SECURITY;

DROP POLICY IF EXISTS "Service role full access" ON automation.workflow_runs;
CREATE POLICY "Service role full access" ON automation.workflow_runs
    FOR ALL TO service_role USING (true) WITH CHECK (true);

DROP POLICY IF EXISTS "Service role full access" ON automation.workflow_steps;
CREATE POLICY "Service role full access" ON automation.workflow_steps
    FOR ALL TO service_role USING (true) WITH CHECK (true);

GRANT ALL ON TABLE automation.workflow_runs TO service_role;
GRANT ALL ON TABLE automation.workflow_steps TO service_role;

NOTIFY pgrst, 'reload config';
NOTIFY pgrst, 'reload schema';
