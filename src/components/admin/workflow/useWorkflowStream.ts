import { useCallback, useEffect, useRef, useState } from 'react';
import type { StreamStatus, WorkflowDetail, WorkflowRun, WorkflowStep } from './types';

interface UseWorkflowStreamOptions {
  backendBase: string;
  accessToken?: string;
  isAuthorized: boolean;
  selectedRunId: string;
  autoLive: boolean;
  onSelectFallbackRun?: (shortId: string) => void;
  onError?: (msg: string) => void;
}

function mergeRunIntoList(prev: WorkflowRun[], incoming: WorkflowRun): WorkflowRun[] {
  const idx = prev.findIndex((r) => r.id === incoming.id || r.short_id === incoming.short_id);
  if (idx === -1) {
    return [incoming, ...prev].slice(0, 30);
  }
  const next = [...prev];
  next[idx] = { ...next[idx], ...incoming };
  return next;
}

function mergeStepIntoDetail(
  prev: WorkflowDetail | null,
  targetRunId: string,
  incomingRun?: WorkflowRun | null,
  incomingStep?: WorkflowStep | null
): WorkflowDetail | null {
  if (!prev) return prev;
  const matchesSelected =
    prev.run.id === targetRunId ||
    prev.run.short_id === targetRunId ||
    (incomingRun && (prev.run.id === incomingRun.id || prev.run.short_id === incomingRun.short_id));

  if (!matchesSelected) return prev;

  const nextRun = incomingRun ? { ...prev.run, ...incomingRun } : prev.run;
  let nextSteps = prev.steps;

  if (incomingStep) {
    const idx = prev.steps.findIndex((s) => s.node_key === incomingStep.node_key || s.id === incomingStep.id);
    if (idx === -1) {
      nextSteps = [...prev.steps, incomingStep].sort((a, b) => a.step_order - b.step_order);
    } else {
      nextSteps = [...prev.steps];
      nextSteps[idx] = { ...nextSteps[idx], ...incomingStep };
    }
  }

  return { run: nextRun, steps: nextSteps };
}

export function useWorkflowStream({
  backendBase,
  accessToken,
  isAuthorized,
  selectedRunId,
  autoLive,
  onSelectFallbackRun,
  onError,
}: UseWorkflowStreamOptions) {
  const [runs, setRuns] = useState<WorkflowRun[]>([]);
  const [detail, setDetail] = useState<WorkflowDetail | null>(null);
  const [loadingRuns, setLoadingRuns] = useState(false);
  const [streamStatus, setStreamStatus] = useState<StreamStatus>(autoLive ? 'syncing' : 'paused');
  const [lastSyncedAt, setLastSyncedAt] = useState<Date | null>(null);

  const selectedRunRef = useRef(selectedRunId);
  selectedRunRef.current = selectedRunId;

  const detailRef = useRef(detail);
  detailRef.current = detail;

  const onSelectFallbackRef = useRef(onSelectFallbackRun);
  onSelectFallbackRef.current = onSelectFallbackRun;

  const onErrorRef = useRef(onError);
  onErrorRef.current = onError;

  const apiFetch = useCallback(
    async (path: string, init?: RequestInit) => {
      if (!accessToken) throw new Error('Missing auth session');
      const res = await fetch(`${backendBase}${path}`, {
        ...init,
        headers: {
          'Content-Type': 'application/json',
          Authorization: `Bearer ${accessToken}`,
          ...(init?.headers || {}),
        },
      });
      const json = await res.json().catch(() => ({}));
      if (!res.ok) {
        throw new Error(json.detail || `HTTP ${res.status}`);
      }
      return json;
    },
    [backendBase, accessToken]
  );

  const fetchRuns = useCallback(async () => {
    if (!accessToken || !isAuthorized) return;
    setLoadingRuns(true);
    try {
      const list: WorkflowRun[] = await apiFetch('/api/workflow/runs?limit=25');
      setRuns(list);
      setLastSyncedAt(new Date());
      if (!selectedRunRef.current && list.length > 0 && onSelectFallbackRef.current) {
        onSelectFallbackRef.current(list[0].short_id);
      }
    } catch (err: any) {
      onErrorRef.current?.(err.message || 'Failed to load workflow runs');
    } finally {
      setLoadingRuns(false);
    }
  }, [apiFetch, accessToken, isAuthorized]);

  const fetchRunDetail = useCallback(
    async (targetId: string) => {
      if (!targetId || !accessToken || !isAuthorized) return;
      try {
        const data: WorkflowDetail = await apiFetch(`/api/workflow/runs/${encodeURIComponent(targetId)}`);
        if (selectedRunRef.current === targetId) {
          setDetail(data);
          setRuns((prev) => mergeRunIntoList(prev, data.run));
          setLastSyncedAt(new Date());
        }
      } catch (err: any) {
        onErrorRef.current?.(err.message || 'Could not load workflow run details');
      }
    },
    [apiFetch, accessToken, isAuthorized]
  );

  // Initial load & URL selection sync
  useEffect(() => {
    if (accessToken && isAuthorized) {
      void fetchRuns();
    }
  }, [accessToken, isAuthorized, fetchRuns]);

  useEffect(() => {
    if (selectedRunId && accessToken && isAuthorized) {
      void fetchRunDetail(selectedRunId);
    }
  }, [selectedRunId, accessToken, isAuthorized, fetchRunDetail]);

  // Real-time SSE stream via fetch + ReadableStream (carries Bearer token)
  useEffect(() => {
    if (!autoLive || !accessToken || !isAuthorized) {
      setStreamStatus('paused');
      return;
    }

    let cancelled = false;
    let reconnectTimer: ReturnType<typeof setTimeout> | null = null;
    let controller: AbortController | null = null;
    let attempt = 0;

    const connect = async () => {
      if (cancelled) return;
      controller = new AbortController();
      setStreamStatus(attempt === 0 ? 'syncing' : 'reconnecting');

      try {
        const qs = selectedRunRef.current ? `?run_id=${encodeURIComponent(selectedRunRef.current)}` : '';
        const res = await fetch(`${backendBase}/api/workflow/stream${qs}`, {
          headers: {
            Authorization: `Bearer ${accessToken}`,
            Accept: 'text/event-stream',
          },
          signal: controller.signal,
        });

        if (!res.ok || !res.body) {
          throw new Error(`Stream HTTP ${res.status}`);
        }

        attempt = 0;
        setStreamStatus('live');
        const reader = res.body.getReader();
        const decoder = new TextDecoder();
        let buffer = '';

        while (!cancelled) {
          const { done, value } = await reader.read();
          if (done) break;
          buffer += decoder.decode(value, { stream: true });

          const frames = buffer.split('\n\n');
          buffer = frames.pop() || '';

          for (const frame of frames) {
            if (!frame.trim() || frame.startsWith(':')) continue;
            let eventName = 'message';
            const dataLines: string[] = [];
            for (const line of frame.split('\n')) {
              if (line.startsWith('event:')) {
                eventName = line.slice(6).trim();
              } else if (line.startsWith('data:')) {
                dataLines.push(line.slice(5).trim());
              }
            }
            if (dataLines.length === 0) continue;
            try {
              const payload = JSON.parse(dataLines.join('\n'));
              setLastSyncedAt(new Date());

              if (eventName === 'run_created' && payload.run) {
                setRuns((prev) => mergeRunIntoList(prev, payload.run));
              } else if (eventName === 'run_updated' && payload.run) {
                setRuns((prev) => mergeRunIntoList(prev, payload.run));
                setDetail((prev) => mergeStepIntoDetail(prev, payload.run.id, payload.run, null));
              } else if (eventName === 'step_updated') {
                if (payload.run) {
                  setRuns((prev) => mergeRunIntoList(prev, payload.run));
                }
                const targetId = payload.short_id || payload.run_id || '';
                setDetail((prev) =>
                  mergeStepIntoDetail(prev, targetId, payload.run, payload.step)
                );
                // Hydrate full detail if a brand-new run just became selected
                if (!detailRef.current && selectedRunRef.current) {
                  void fetchRunDetail(selectedRunRef.current);
                }
              }
            } catch {
              // Ignore malformed heartbeat/comment frames
            }
          }
        }
      } catch (err: any) {
        if (cancelled || err?.name === 'AbortError') return;
      }

      if (!cancelled) {
        setStreamStatus('reconnecting');
        const delayMs = Math.min(12000, 1500 * Math.pow(1.6, attempt));
        attempt += 1;
        reconnectTimer = setTimeout(() => {
          void fetchRuns();
          if (selectedRunRef.current) void fetchRunDetail(selectedRunRef.current);
          void connect();
        }, delayMs);
      }
    };

    void connect();

    return () => {
      cancelled = true;
      if (reconnectTimer) clearTimeout(reconnectTimer);
      controller?.abort();
    };
  }, [autoLive, accessToken, isAuthorized, backendBase, fetchRuns, fetchRunDetail]);

  // Safety-net sync: tab focus + lightweight fallback polling when stream isn't live
  // Crucially continues syncing during 'awaiting_approval' and 'paused' states too!
  useEffect(() => {
    if (!autoLive || !accessToken || !isAuthorized) return;

    const syncNow = () => {
      if (typeof document !== 'undefined' && document.visibilityState === 'hidden') return;
      void fetchRuns();
      if (selectedRunRef.current) void fetchRunDetail(selectedRunRef.current);
    };

    const onVisibility = () => {
      if (document.visibilityState === 'visible') syncNow();
    };

    window.addEventListener('focus', syncNow);
    document.addEventListener('visibilitychange', onVisibility);

    const timer = setInterval(() => {
      if (typeof document !== 'undefined' && document.visibilityState === 'hidden') return;
      if (streamStatus === 'live') return;
      void fetchRuns();
      const curStatus = detailRef.current?.run.status;
      if (
        selectedRunRef.current &&
        curStatus &&
        ['queued', 'running', 'awaiting_approval', 'paused'].includes(curStatus)
      ) {
        void fetchRunDetail(selectedRunRef.current);
      }
    }, 3500);

    return () => {
      window.removeEventListener('focus', syncNow);
      document.removeEventListener('visibilitychange', onVisibility);
      clearInterval(timer);
    };
  }, [autoLive, accessToken, isAuthorized, streamStatus, fetchRuns, fetchRunDetail]);

  const applyServerDetail = useCallback((nextDetail: WorkflowDetail) => {
    setDetail(nextDetail);
    setRuns((prev) => mergeRunIntoList(prev, nextDetail.run));
    setLastSyncedAt(new Date());
  }, []);

  return {
    runs,
    detail,
    loadingRuns,
    streamStatus,
    lastSyncedAt,
    apiFetch,
    fetchRuns,
    fetchRunDetail,
    applyServerDetail,
  };
}
