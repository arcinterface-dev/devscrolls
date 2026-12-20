import React, { useEffect, useMemo, useState } from 'react';
import type { Session, User } from '@supabase/supabase-js';
import { isSupabaseConfigured, supabase } from '../../lib/supabase';
import RunHistoryDrawer from './workflow/RunHistoryDrawer';
import WorkflowCanvas from './workflow/WorkflowCanvas';
import WorkflowInspector from './workflow/WorkflowInspector';
import { useWorkflowStream } from './workflow/useWorkflowStream';
import styles from './WorkflowDashboard.module.css';

function getBackendBaseUrl(): string {
  const envUrl = import.meta.env.PUBLIC_BACKEND_URL;
  if (envUrl) return envUrl.replace(/\/$/, '');
  if (typeof window !== 'undefined' && window.location.hostname === 'localhost') {
    return 'http://localhost:8000';
  }
  return 'https://devscrolls-blog-automation.onrender.com';
}

const STREAM_LABELS = {
  live: { dot: '🟢', text: 'Live Stream' },
  syncing: { dot: '🟡', text: 'Connecting...' },
  reconnecting: { dot: '🟠', text: 'Sync Fallback' },
  paused: { dot: '⚪', text: 'Live Paused' },
} as const;

export default function WorkflowDashboard() {
  const [user, setUser] = useState<User | null>(null);
  const [session, setSession] = useState<Session | null>(null);
  const [authLoading, setAuthLoading] = useState(true);

  const [selectedRunId, setSelectedRunId] = useState<string>(() => {
    if (typeof window !== 'undefined') {
      return new URLSearchParams(window.location.search).get('run') || '';
    }
    return '';
  });
  const [selectedNodeKey, setSelectedNodeKey] = useState<string>('');
  const [inspectorOpen, setInspectorOpen] = useState<boolean>(true);
  const [runsDrawerOpen, setRunsDrawerOpen] = useState<boolean>(true);
  const [guidanceByNode, setGuidanceByNode] = useState<Record<string, string>>({});

  const [actionBusy, setActionBusy] = useState(false);
  const [autoLive, setAutoLive] = useState(true);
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

  useEffect(() => {
    if (typeof window !== 'undefined' && window.innerWidth < 960) {
      setRunsDrawerOpen(false);
      setInspectorOpen(false);
    }
  }, []);

  const userEmail = user?.email?.toLowerCase() || '';
  const isAuthorized = !adminEmailsEnv.length || (Boolean(userEmail) && adminEmailsEnv.includes(userEmail));
  const backendBase = useMemo(() => getBackendBaseUrl(), []);

  const {
    runs,
    detail,
    loadingRuns,
    streamStatus,
    lastSyncedAt,
    apiFetch,
    fetchRuns,
    fetchRunDetail,
    applyServerDetail,
  } = useWorkflowStream({
    backendBase,
    accessToken: session?.access_token,
    isAuthorized,
    selectedRunId,
    autoLive,
    onSelectFallbackRun: (shortId) => setSelectedRunId(shortId),
    onError: (msg) => setFeedback({ msg, isError: true }),
  });

  // Sync URL query param & auto-select active/failed/paused node on run switch
  useEffect(() => {
    if (selectedRunId && typeof window !== 'undefined') {
      const url = new URL(window.location.href);
      url.searchParams.set('run', selectedRunId);
      window.history.replaceState({}, '', url.toString());
    }
  }, [selectedRunId]);

  useEffect(() => {
    if (!detail) return;
    setSelectedNodeKey((prev) => {
      if (prev && detail.steps.some((s) => s.node_key === prev)) return prev;
      const focus =
        detail.steps.find((s) => s.status === 'failed' || s.status === 'paused' || s.status === 'running') ||
        detail.steps.find((s) => s.node_key === detail.run.current_node) ||
        detail.steps[0];
      return focus?.node_key || '';
    });
  }, [detail]);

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
      if (resp.detail) applyServerDetail(resp.detail);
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
      if (resp.detail) applyServerDetail(resp.detail);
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
      <div className={styles.authWrap}>
        <div className={styles.authGate}>
          <h2 className={styles.authTitle}>Loading Live Workflows...</h2>
          <p className={styles.authSubtitle}>Verifying admin OAuth session</p>
        </div>
      </div>
    );
  }

  if (!user) {
    return (
      <div className={styles.authWrap}>
        <div className={styles.authGate}>
          <div className={styles.authIcon}>⚡</div>
          <h2 className={styles.authTitle}>ScrollBot Live Workflow Canvas</h2>
          <p className={styles.authSubtitle}>
            Inspect every agent node on an interactive n8n/Figma canvas, see live transitions without refreshing, and replay steps with custom guidance.
          </p>
          <div className={styles.authButtons}>
            <button type="button" className={styles.btnOAuth} onClick={() => handleSignIn('google')}>
              Sign in with Google
            </button>
            <button type="button" className={styles.btnOAuth} onClick={() => handleSignIn('github')}>
              Sign in with GitHub
            </button>
          </div>
        </div>
      </div>
    );
  }

  if (!isAuthorized) {
    return (
      <div className={styles.authWrap}>
        <div className={styles.authGate}>
          <h2 className={styles.authTitle}>Access Restricted</h2>
          <p className={styles.authSubtitle}>
            Signed in as <strong>{user.email}</strong>, which is not on the admin allowlist.
          </p>
          <button type="button" className={styles.btnOAuth} onClick={() => supabase.auth.signOut()}>
            Sign Out
          </button>
        </div>
      </div>
    );
  }

  const run = detail?.run || null;
  const steps = detail?.steps || [];
  const selectedStep = steps.find((s) => s.node_key === selectedNodeKey) || null;
  const streamMeta = STREAM_LABELS[streamStatus];

  return (
    <div className={styles.studioShell}>
      {/* Compact Studio Top Bar */}
      <div className={styles.studioBar}>
        <div className={styles.barLeft}>
          <button
            type="button"
            className={`${styles.btnSmall} ${runsDrawerOpen ? styles.btnActive : ''}`}
            onClick={() => setRunsDrawerOpen((v) => !v)}
          >
            ☰ Sessions ({runs.length})
          </button>

          {run && (
            <div className={styles.runMetaBar}>
              <span className={styles.typeTag}>{run.run_type === 'dev_task' ? 'DEV' : 'BLOG'}</span>
              <span className={styles.runHeading} title={run.title}>{run.title}</span>
              <code className={styles.metaCode}>{run.short_id}</code>
              <span className={`${styles.statusPill} ${styles[`status_${run.status}`] || ''}`}>
                {run.status}
              </span>
              {run.tokens_used > 0 && <code className={styles.metaCode}>{run.tokens_used} tok</code>}
              {run.pr_url && (
                <a href={run.pr_url} target="_blank" rel="noreferrer" className={styles.linkPill}>
                  🐙 PR #{run.pr_number || ''}
                </a>
              )}
              {run.preview_url && (
                <a href={run.preview_url} target="_blank" rel="noreferrer" className={styles.linkPill}>
                  🌐 Preview
                </a>
              )}
            </div>
          )}
        </div>

        <div className={styles.barRight}>
          <button
            type="button"
            className={styles.btnSmall}
            onClick={() => setAutoLive((v) => !v)}
            title={lastSyncedAt ? `Last synced ${lastSyncedAt.toLocaleTimeString()}` : 'Toggle live updates'}
          >
            {streamMeta.dot} {streamMeta.text}
          </button>
          <button
            type="button"
            className={styles.btnSmall}
            onClick={() => {
              void fetchRuns();
              if (selectedRunId) void fetchRunDetail(selectedRunId);
            }}
          >
            🔄 Sync
          </button>
          <button
            type="button"
            className={`${styles.btnSmall} ${inspectorOpen ? styles.btnActive : ''}`}
            onClick={() => setInspectorOpen((v) => !v)}
          >
            ⚙ Inspector
          </button>
          <button type="button" className={styles.btnSmall} onClick={() => supabase.auth.signOut()}>
            Sign Out
          </button>
        </div>
      </div>

      {feedback && (
        <div className={`${styles.toast} ${feedback.isError ? styles.toastError : ''}`}>
          <span>{feedback.msg}</span>
          <button type="button" className={styles.toastClose} onClick={() => setFeedback(null)}>
            ✕
          </button>
        </div>
      )}

      {/* Main 3-Pane Figma / n8n Studio */}
      <div className={styles.studioBody}>
        <RunHistoryDrawer
          runs={runs}
          selectedRunId={selectedRunId}
          loading={loadingRuns}
          isOpen={runsDrawerOpen}
          onSelectRun={(shortId) => {
            setSelectedNodeKey('');
            setSelectedRunId(shortId);
            if (typeof window !== 'undefined' && window.innerWidth < 960) {
              setRunsDrawerOpen(false);
            }
          }}
          onClose={() => setRunsDrawerOpen(false)}
        />

        <main className={styles.canvasPane}>
          {!run ? (
            <div className={styles.emptyCanvas}>
              <div className={styles.emptyCanvasCard}>
                <h3>No Workflow Selected</h3>
                <p>Select a run from Sessions, or trigger <code>/new</code> / <code>/newblog</code> in Telegram to watch it stream live.</p>
              </div>
            </div>
          ) : (
            <WorkflowCanvas
              run={run}
              steps={steps}
              selectedNodeKey={selectedNodeKey}
              onSelectNode={(nodeKey) => {
                setSelectedNodeKey(nodeKey);
                setInspectorOpen(true);
              }}
            />
          )}
        </main>

        {run && inspectorOpen && (
          <WorkflowInspector
            run={run}
            step={selectedStep}
            guidance={selectedStep ? guidanceByNode[selectedStep.node_key] || '' : ''}
            actionBusy={actionBusy}
            onChangeGuidance={(val) => {
              if (!selectedStep) return;
              setGuidanceByNode((prev) => ({ ...prev, [selectedStep.node_key]: val }));
            }}
            onRetryNode={handleRetryNode}
            onGateAction={handleGateAction}
            onClose={() => setInspectorOpen(false)}
          />
        )}
      </div>
    </div>
  );
}
