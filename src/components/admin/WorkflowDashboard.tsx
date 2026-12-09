import React, { useCallback, useEffect, useMemo, useState } from 'react';
import type { Session, User } from '@supabase/supabase-js';
import { isSupabaseConfigured, supabase } from '../../lib/supabase';
import styles from './WorkflowDashboard.module.css';

interface WorkflowStep {
  id: string;
  run_id: string;
  step_order: number;
  node_key: string;
  node_label: string;
  status: 'pending' | 'running' | 'paused' | 'success' | 'failed' | 'skipped';
  attempt: number;
  input_payload: Record<string, any>;
  output_payload: Record<string, any>;
  extra_prompt?: string | null;
  error_log?: string | null;
  tokens_used: number;
  duration_ms?: number | null;
  started_at?: string | null;
  finished_at?: string | null;
}

interface WorkflowRun {
  id: string;
  short_id: string;
  run_type: 'dev_task' | 'blog_pipeline';
  title: string;
  status: string;
  current_node: string;
  extra_prompt?: string | null;
  tokens_used: number;
  branch_name?: string | null;
  pr_number?: number | null;
  pr_url?: string | null;
  preview_url?: string | null;
  error_message?: string | null;
  created_at: string;
  updated_at: string;
}

interface WorkflowDetail {
  run: WorkflowRun;
  steps: WorkflowStep[];
}

function getBackendBaseUrl(): string {
  const envUrl = import.meta.env.PUBLIC_BACKEND_URL;
  if (envUrl) return envUrl.replace(/\/$/, '');
  if (typeof window !== 'undefined' && window.location.hostname === 'localhost') {
    return 'http://localhost:8000';
  }
  return 'https://devscrolls-blog-automation.onrender.com';
}

const NODE_ICONS: Record<string, string> = {
  pending: '⏳',
  running: '⚡',
  paused: '⏸️',
  success: '✅',
  failed: '❌',
  skipped: '⏭️',
};

export default function WorkflowDashboard() {
  const [user, setUser] = useState<User | null>(null);
  const [session, setSession] = useState<Session | null>(null);
  const [authLoading, setAuthLoading] = useState(true);

  const [runs, setRuns] = useState<WorkflowRun[]>([]);
  const [selectedRunId, setSelectedRunId] = useState<string>(() => {
    if (typeof window !== 'undefined') {
      return new URLSearchParams(window.location.search).get('run') || '';
    }
    return '';
  });
  const [detail, setDetail] = useState<WorkflowDetail | null>(null);
  const [expandedNodeKey, setExpandedNodeKey] = useState<string>('');
  const [guidanceByNode, setGuidanceByNode] = useState<Record<string, string>>({});

  const [loadingRuns, setLoadingRuns] = useState(false);
  const [actionBusy, setActionBusy] = useState(false);
  const [autoPoll, setAutoPoll] = useState(true);
  const [feedback, setFeedback] = useState<{ msg: string; isError?: boolean } | null>(null);

  const adminEmailsEnv = useMemo(
    () =>
      (import.meta.env.PUBLIC_ADMIN_EMAIL || '')
        .split(',')
        .map((e: string) => e.trim().toLowerCase())
        .filter(Boolean),
    []
  );

  useEffect(() => {
    if (!isSupabaseConfigured) {
      setAuthLoading(false);
      return;
    }

    supabase.auth.getSession().then(({ data }) => {
      setSession(data.session ?? null);
      setUser(data.session?.user ?? null);
      setAuthLoading(false);
    });

    const { data: listener } = supabase.auth.onAuthStateChange((_evt, newSession) => {
      setSession(newSession ?? null);
      setUser(newSession?.user ?? null);
    });
    return () => listener.subscription.unsubscribe();
  }, []);

  const userEmail = user?.email?.toLowerCase() || '';
  const isAuthorized = !adminEmailsEnv.length || (Boolean(userEmail) && adminEmailsEnv.includes(userEmail));
  const backendBase = useMemo(() => getBackendBaseUrl(), []);

  const apiFetch = useCallback(
    async (path: string, init?: RequestInit) => {
      if (!session?.access_token) throw new Error('Missing auth session');
      const res = await fetch(`${backendBase}${path}`, {
        ...init,
        headers: {
          'Content-Type': 'application/json',
          Authorization: `Bearer ${session.access_token}`,
          ...(init?.headers || {}),
        },
      });
      const json = await res.json().catch(() => ({}));
      if (!res.ok) {
        throw new Error(json.detail || `HTTP ${res.status}`);
      }
      return json;
    },
    [backendBase, session?.access_token]
  );

  const fetchRuns = useCallback(async () => {
    if (!session?.access_token || !isAuthorized) return;
    setLoadingRuns(true);
    try {
      const list: WorkflowRun[] = await apiFetch('/api/workflow/runs?limit=25');
      setRuns(list);
      if (!selectedRunId && list.length > 0) {
        setSelectedRunId(list[0].short_id);
      }
    } catch (err: any) {
      setFeedback({ msg: err.message || 'Failed to load workflow runs', isError: true });
    } finally {
      setLoadingRuns(false);
    }
  }, [apiFetch, isAuthorized, selectedRunId, session?.access_token]);

  const fetchRunDetail = useCallback(
    async (targetId: string) => {
      if (!targetId || !session?.access_token || !isAuthorized) return;
      try {
        const data: WorkflowDetail = await apiFetch(`/api/workflow/runs/${encodeURIComponent(targetId)}`);
        setDetail(data);
        // Auto-focus failed, paused, or running node on initial selection
        setExpandedNodeKey((prev) => {
          if (prev && data.steps.some((s) => s.node_key === prev)) return prev;
          const focus =
            data.steps.find((s) => s.status === 'failed' || s.status === 'paused' || s.status === 'running') ||
            data.steps.find((s) => s.node_key === data.run.current_node);
          return focus?.node_key || '';
        });
      } catch (err: any) {
        setFeedback({ msg: err.message || 'Could not load workflow run details', isError: true });
      }
    },
    [apiFetch, isAuthorized, session?.access_token]
  );

  useEffect(() => {
    if (session?.access_token && isAuthorized) {
      void fetchRuns();
    }
  }, [session?.access_token, isAuthorized, fetchRuns]);

  useEffect(() => {
    if (selectedRunId && session?.access_token && isAuthorized) {
      void fetchRunDetail(selectedRunId);
      if (typeof window !== 'undefined') {
        const url = new URL(window.location.href);
        url.searchParams.set('run', selectedRunId);
        window.history.replaceState({}, '', url.toString());
      }
    }
  }, [selectedRunId, session?.access_token, isAuthorized, fetchRunDetail]);

  // Live auto-poll while run is active
  useEffect(() => {
    if (!autoPoll || !selectedRunId || !detail) return;
    const activeStates = ['queued', 'running'];
    if (!activeStates.includes(detail.run.status)) return;

    const timer = setInterval(() => {
      void fetchRunDetail(selectedRunId);
      void fetchRuns();
    }, 3000);
    return () => clearInterval(timer);
  }, [autoPoll, selectedRunId, detail, fetchRunDetail, fetchRuns]);

  const handleSignIn = async (provider: 'github' | 'google') => {
    if (typeof window !== 'undefined') {
      const target = window.location.pathname + window.location.search;
      sessionStorage.setItem('auth_redirect_target', target);
      await supabase.auth.signInWithOAuth({
        provider,
        options: { redirectTo: `${window.location.origin}${target}` },
      });
    }
  };

  const handleRetryNode = async (nodeKey: string) => {
    if (!detail) return;
    setActionBusy(true);
    setFeedback(null);
    try {
      const extra = (guidanceByNode[nodeKey] || '').trim();
      const resp = await apiFetch(`/api/workflow/runs/${detail.run.id}/retry`, {
        method: 'POST',
        body: JSON.stringify({
          node_key: nodeKey,
          extra_prompt: extra || null,
        }),
      });
      if (resp.detail) setDetail(resp.detail);
      setFeedback({ msg: resp.message || `Re-triggered node '${nodeKey}'.` });
      void fetchRuns();
    } catch (err: any) {
      setFeedback({ msg: err.message || 'Retry failed', isError: true });
    } finally {
      setActionBusy(false);
    }
  };

  const handleGateAction = async (action: 'approve_plan' | 'merge_pr' | 'discard' | 'refresh_build') => {
    if (!detail) return;
    setActionBusy(true);
    setFeedback(null);
    try {
      const activeExtra = (guidanceByNode[detail.run.current_node] || '').trim();
      const resp = await apiFetch(`/api/workflow/runs/${detail.run.id}/action`, {
        method: 'POST',
        body: JSON.stringify({
          action,
          extra_prompt: activeExtra || null,
        }),
      });
      if (resp.detail) setDetail(resp.detail);
      setFeedback({ msg: resp.message || 'Action applied.' });
      void fetchRuns();
    } catch (err: any) {
      setFeedback({ msg: err.message || 'Action failed', isError: true });
    } finally {
      setActionBusy(false);
    }
  };

  if (authLoading) {
    return (
      <div class={styles.container}>
        <div class={styles.authGate}>
          <h2 class={styles.authTitle}>Loading Live Workflows...</h2>
          <p class={styles.authSubtitle}>Verifying admin OAuth session</p>
        </div>
      </div>
    );
  }

  if (!user) {
    return (
      <div class={styles.container}>
        <div class={styles.authGate}>
          <div class={styles.authIcon}>⚡</div>
          <h2 class={styles.authTitle}>ScrollBot Live Workflow Console</h2>
          <p class={styles.authSubtitle}>
            Inspect every agent node, see exact error logs, inject guidance prompts, and re-trigger workflows right from your phone.
          </p>
          <div class={styles.authButtons}>
            <button type="button" class={styles.btnOAuth} onClick={() => handleSignIn('google')}>
              Sign in with Google
            </button>
            <button type="button" class={styles.btnOAuth} onClick={() => handleSignIn('github')}>
              Sign in with GitHub
            </button>
          </div>
        </div>
      </div>
    );
  }

  if (!isAuthorized) {
    return (
      <div class={styles.container}>
        <div class={styles.authGate}>
          <h2 class={styles.authTitle}>Access Restricted</h2>
          <p class={styles.authSubtitle}>
            Signed in as <strong>{user.email}</strong>, which is not on the admin allowlist.
          </p>
          <button type="button" class={styles.btnOAuth} onClick={() => supabase.auth.signOut()}>
            Sign Out
          </button>
        </div>
      </div>
    );
  }

  const run = detail?.run;
  const steps = detail?.steps || [];

  return (
    <div class={styles.container}>
      <div class={styles.topBar}>
        <div class={styles.titleGroup}>
          <h1 class={styles.pageTitle}>⚡ Live Workflow Console</h1>
          <span class={styles.subMeta}>
            n8n-style execution trace for Telegram <code>/new</code> &amp; <code>/newblog</code> • {user.email}
          </span>
        </div>
        <div class={styles.toolbarActions}>
          <button
            type="button"
            class={styles.btnSmall}
            onClick={() => setAutoPoll((v) => !v)}
          >
            {autoPoll ? '🟢 Live Poll: ON' : '⚪ Live Poll: OFF'}
          </button>
          <button
            type="button"
            class={styles.btnSmall}
            onClick={() => {
              void fetchRuns();
              if (selectedRunId) void fetchRunDetail(selectedRunId);
            }}
          >
            🔄 Refresh
          </button>
          <button type="button" class={styles.btnSmall} onClick={() => supabase.auth.signOut()}>
            Sign Out
          </button>
        </div>
      </div>

      {feedback && (
        <div class={`${styles.toast} ${feedback.isError ? styles.toastError : ''}`} style={{ marginBottom: 14 }}>
          {feedback.msg}
        </div>
      )}

      <div class={styles.grid}>
        {/* Sessions Sidebar */}
        <aside class={styles.sidebar}>
          <p class={styles.sidebarHeading}>
            Recent Sessions ({runs.length}) {loadingRuns ? '• ...' : ''}
          </p>
          <div class={styles.runList}>
            {runs.length === 0 && (
              <p class={styles.subMeta}>No workflow runs recorded yet. Trigger /new or /newblog in Telegram.</p>
            )}
            {runs.map((r) => (
              <button
                key={r.id}
                type="button"
                class={`${styles.runCard} ${r.short_id === selectedRunId || r.id === selectedRunId ? styles.runCardActive : ''}`}
                onClick={() => {
                  setExpandedNodeKey('');
                  setSelectedRunId(r.short_id);
                }}
              >
                <div class={styles.runCardTop}>
                  <span class={styles.typeChip}>{r.run_type === 'dev_task' ? 'DEV' : 'BLOG'}</span>
                  <span class={`${styles.statusPill} ${styles[`status_${r.status}`] || ''}`}>{r.status}</span>
                </div>
                <div class={styles.runTitle}>{r.title}</div>
                <div class={styles.runTime}>
                  {r.short_id} • {new Date(r.created_at).toLocaleString()}
                </div>
              </button>
            ))}
          </div>
        </aside>

        {/* Active Workflow Node Graph */}
        <section class={styles.workspace}>
          {!run ? (
            <div class={styles.summaryCard}>
              <p class={styles.subMeta}>Select a workflow session to inspect its live nodes and payloads.</p>
            </div>
          ) : (
            <>
              <div class={styles.summaryCard}>
                <div class={styles.summaryHeader}>
                  <div>
                    <h2 class={styles.summaryTitle}>{run.title}</h2>
                    <div class={styles.metaRow}>
                      <span>
                        ID: <code class={styles.metaCode}>{run.short_id}</code>
                      </span>
                      <span>
                        Current Node: <code class={styles.metaCode}>{run.current_node}</code>
                      </span>
                      <span>
                        Tokens: <code class={styles.metaCode}>{run.tokens_used}</code>
                      </span>
                      {run.branch_name && (
                        <span>
                          Branch: <code class={styles.metaCode}>{run.branch_name}</code>
                        </span>
                      )}
                    </div>
                  </div>
                  <span class={`${styles.statusPill} ${styles[`status_${run.status}`] || ''}`}>{run.status}</span>
                </div>

                {run.error_message && (
                  <pre class={`${styles.preBlock} ${styles.errorBlock}`} style={{ marginTop: 10 }}>
                    {run.error_message}
                  </pre>
                )}

                <div class={styles.gateActions}>
                  {run.run_type === 'dev_task' && run.current_node === 'author_approval' && run.status === 'awaiting_approval' && (
                    <button
                      type="button"
                      disabled={actionBusy}
                      class={`${styles.btnSmall} ${styles.btnSuccess}`}
                      onClick={() => handleGateAction('approve_plan')}
                    >
                      ✅ Approve Plan &amp; Generate Patch
                    </button>
                  )}
                  {run.run_type === 'dev_task' && run.current_node === 'github_verify' && run.branch_name && (
                    <button
                      type="button"
                      disabled={actionBusy}
                      class={styles.btnSmall}
                      onClick={() => handleGateAction('refresh_build')}
                    >
                      🧪 Poll GitHub CI Build
                    </button>
                  )}
                  {run.run_type === 'dev_task' && run.pr_number && run.status !== 'completed' && run.status !== 'cancelled' && (
                    <button
                      type="button"
                      disabled={actionBusy}
                      class={`${styles.btnSmall} ${styles.btnPrimary}`}
                      onClick={() => handleGateAction('merge_pr')}
                    >
                      🚀 Merge PR to Production
                    </button>
                  )}
                  {run.pr_url && (
                    <a href={run.pr_url} target="_blank" rel="noreferrer" class={styles.btnSmall} style={{ textDecoration: 'none' }}>
                      🐙 Open PR
                    </a>
                  )}
                  {run.preview_url && (
                    <a href={run.preview_url} target="_blank" rel="noreferrer" class={styles.btnSmall} style={{ textDecoration: 'none' }}>
                      🌐 Vercel Preview
                    </a>
                  )}
                  {run.run_type === 'dev_task' && run.status !== 'completed' && run.status !== 'cancelled' && (
                    <button
                      type="button"
                      disabled={actionBusy}
                      class={`${styles.btnSmall} ${styles.btnDanger}`}
                      onClick={() => handleGateAction('discard')}
                    >
                      🗑️ Discard
                    </button>
                  )}
                </div>
              </div>

              {/* Vertical n8n-Style Node Chain */}
              <div class={styles.canvasCard}>
                <div class={styles.nodeChain}>
                  {steps.map((step, idx) => {
                    const isExpanded = expandedNodeKey === step.node_key;
                    const nodeStatusClass =
                      step.status === 'failed'
                        ? styles.nodeFailed
                        : step.status === 'running'
                        ? styles.nodeRunning
                        : step.status === 'paused'
                        ? styles.nodePaused
                        : '';

                    return (
                      <React.Fragment key={step.id}>
                        {idx > 0 && (
                          <div
                            class={`${styles.connector} ${
                              steps[idx - 1].status === 'success'
                                ? styles.connectorSuccess
                                : step.status === 'running'
                                ? styles.connectorRunning
                                : ''
                            }`}
                          />
                        )}
                        <div
                          class={`${styles.nodeBox} ${nodeStatusClass} ${isExpanded ? styles.nodeSelected : ''}`}
                          onClick={() => setExpandedNodeKey(isExpanded ? '' : step.node_key)}
                        >
                          <div class={styles.nodeHeader}>
                            <div class={styles.nodeNameWrap}>
                              <span>{NODE_ICONS[step.status] || '⬜'}</span>
                              <span class={styles.nodeLabel}>{step.node_label}</span>
                            </div>
                            <span class={`${styles.statusPill} ${styles[`status_${step.status}`] || ''}`}>
                              {step.status}
                            </span>
                          </div>
                          <div class={styles.nodeMetrics}>
                            <span>attempt #{step.attempt}</span>
                            {step.duration_ms !== null && step.duration_ms !== undefined && (
                              <span>{(step.duration_ms / 1000).toFixed(1)}s</span>
                            )}
                            {step.tokens_used > 0 && <span>{step.tokens_used} tok</span>}
                            <span>{isExpanded ? '▲ hide details' : '▼ inspect / retry'}</span>
                          </div>

                          {isExpanded && (
                            <div class={styles.inspector} onClick={(e) => e.stopPropagation()}>
                              {step.extra_prompt && (
                                <>
                                  <div class={styles.sectionLabel}>Applied Author Guidance</div>
                                  <pre class={styles.preBlock}>{step.extra_prompt}</pre>
                                </>
                              )}

                              {step.error_log && (
                                <>
                                  <div class={styles.sectionLabel}>Error Traceback / Compiler Output</div>
                                  <pre class={`${styles.preBlock} ${styles.errorBlock}`}>{step.error_log}</pre>
                                </>
                              )}

                              {step.input_payload && Object.keys(step.input_payload).length > 0 && (
                                <>
                                  <div class={styles.sectionLabel}>Node Input</div>
                                  <pre class={styles.preBlock}>{JSON.stringify(step.input_payload, null, 2)}</pre>
                                </>
                              )}

                              {step.output_payload && Object.keys(step.output_payload).length > 0 && (
                                <>
                                  <div class={styles.sectionLabel}>Node Output</div>
                                  <pre class={styles.preBlock}>{JSON.stringify(step.output_payload, null, 2)}</pre>
                                </>
                              )}

                              <div class={styles.retryControls}>
                                <div class={styles.sectionLabel}>Inject Extra Prompt &amp; Re-Trigger From Here</div>
                                <textarea
                                  class={styles.guidanceInput}
                                  placeholder="Optional guidance for Gemini (e.g. 'Edit src/components/Footer.astro instead of Header.astro' or 'Keep mobile padding compact')..."
                                  value={guidanceByNode[step.node_key] || ''}
                                  onChange={(e) =>
                                    setGuidanceByNode((prev) => ({ ...prev, [step.node_key]: e.target.value }))
                                  }
                                />
                                <button
                                  type="button"
                                  disabled={actionBusy}
                                  class={`${styles.btnSmall} ${styles.btnPrimary}`}
                                  onClick={() => handleRetryNode(step.node_key)}
                                >
                                  {actionBusy ? 'Working...' : `🔄 Re-trigger '${step.node_key}'`}
                                </button>
                              </div>
                            </div>
                          )}
                        </div>
                      </React.Fragment>
                    );
                  })}
                </div>
              </div>
            </>
          )}
        </section>
      </div>
    </div>
  );
}
