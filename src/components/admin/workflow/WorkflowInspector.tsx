import React, { useState } from 'react';
import { NODE_META, type WorkflowRun, type WorkflowStep } from './types';
import styles from './WorkflowPanels.module.css';

interface WorkflowInspectorProps {
  run: WorkflowRun;
  step: WorkflowStep | null;
  guidance: string;
  actionBusy: boolean;
  onChangeGuidance: (val: string) => void;
  onRetryNode: (nodeKey: string) => void;
  onGateAction: (action: 'approve_plan' | 'merge_pr' | 'discard' | 'refresh_build') => void;
  onClose: () => void;
}

type InspectorTab = 'overview' | 'io' | 'logs' | 'replay';

export default function WorkflowInspector({
  run,
  step,
  guidance,
  actionBusy,
  onChangeGuidance,
  onRetryNode,
  onGateAction,
  onClose,
}: WorkflowInspectorProps) {
  const [tab, setTab] = useState<InspectorTab>('overview');
  const [copiedKey, setCopiedKey] = useState<string>('');

  if (!step) {
    return (
      <aside className={styles.inspectorDrawer}>
        <div className={styles.inspectorEmpty}>
          <div className={styles.emptyIcon}>🖱️</div>
          <p className={styles.emptyTitle}>Click any step node</p>
          <p className={styles.emptySub}>
            Select a node on the flowchart to inspect inputs, outputs, error logs, or replay with custom guidance.
          </p>
        </div>
      </aside>
    );
  }

  const meta = NODE_META[step.node_key];
  const hasInput = step.input_payload && Object.keys(step.input_payload).length > 0;
  const hasOutput = step.output_payload && Object.keys(step.output_payload).length > 0;
  const hasError = Boolean(step.error_log || (step.status === 'failed' && run.error_message));

  const copyText = async (label: string, text: string) => {
    try {
      await navigator.clipboard.writeText(text);
      setCopiedKey(label);
      setTimeout(() => setCopiedKey(''), 1500);
    } catch {
      // Ignore clipboard failures
    }
  };

  // Extract readable summary fields from input/output payloads
  const out = step.output_payload || {};
  const inp = step.input_payload || {};
  const targetFiles: string[] = Array.isArray(out.target_files)
    ? out.target_files
    : Array.isArray(inp.target_files)
    ? inp.target_files
    : [];
  const summaryText =
    out.action_summary || out.research_summary || out.summary_of_changes || out.transcript_preview || '';
  const diffPreview = out.diff_preview || '';

  return (
    <aside className={styles.inspectorDrawer}>
      <div className={styles.inspectorHeader}>
        <div className={styles.inspectorTitleWrap}>
          <span className={styles.inspectorIcon}>{meta?.icon || '⚙️'}</span>
          <div>
            <h3 className={styles.inspectorTitle}>{step.node_label}</h3>
            <div className={styles.inspectorMeta}>
              <code>{step.node_key}</code>
              <span>•</span>
              <span>attempt #{step.attempt}</span>
              {step.duration_ms !== null && step.duration_ms !== undefined && (
                <>
                  <span>•</span>
                  <span>{(step.duration_ms / 1000).toFixed(1)}s</span>
                </>
              )}
              {step.tokens_used > 0 && (
                <>
                  <span>•</span>
                  <span>{step.tokens_used} tok</span>
                </>
              )}
            </div>
          </div>
        </div>
        <button type="button" className={styles.closeBtn} onClick={onClose} title="Close inspector">
          ✕
        </button>
      </div>

      {/* Tabs */}
      <div className={styles.tabs}>
        <button
          type="button"
          className={`${styles.tabBtn} ${tab === 'overview' ? styles.tabActive : ''}`}
          onClick={() => setTab('overview')}
        >
          Overview
        </button>
        <button
          type="button"
          className={`${styles.tabBtn} ${tab === 'io' ? styles.tabActive : ''}`}
          onClick={() => setTab('io')}
        >
          I/O JSON
        </button>
        <button
          type="button"
          className={`${styles.tabBtn} ${tab === 'logs' ? styles.tabActive : ''}`}
          onClick={() => setTab('logs')}
        >
          Logs {hasError && <span className={styles.tabErrDot} />}
        </button>
        <button
          type="button"
          className={`${styles.tabBtn} ${tab === 'replay' ? styles.tabActive : ''}`}
          onClick={() => setTab('replay')}
        >
          Replay
        </button>
      </div>

      <div className={styles.inspectorBody}>
        {tab === 'overview' && (
          <div className={styles.tabContent}>
            <div className={styles.kvRow}>
              <span className={styles.kvLabel}>Status</span>
              <span className={`${styles.statusPill} ${styles[`status_${step.status}`] || ''}`}>
                {step.status}
              </span>
            </div>

            {step.started_at && (
              <div className={styles.kvRow}>
                <span className={styles.kvLabel}>Started</span>
                <span className={styles.kvVal}>{new Date(step.started_at).toLocaleTimeString()}</span>
              </div>
            )}

            {step.finished_at && (
              <div className={styles.kvRow}>
                <span className={styles.kvLabel}>Finished</span>
                <span className={styles.kvVal}>{new Date(step.finished_at).toLocaleTimeString()}</span>
              </div>
            )}

            {step.extra_prompt && (
              <div className={styles.cardSection}>
                <div className={styles.sectionTitle}>Applied Author Guidance</div>
                <div className={styles.noteBox}>{step.extra_prompt}</div>
              </div>
            )}

            {targetFiles.length > 0 && (
              <div className={styles.cardSection}>
                <div className={styles.sectionTitle}>Target Files</div>
                <div className={styles.chipList}>
                  {targetFiles.map((f) => (
                    <code key={f} className={styles.fileChip}>{f}</code>
                  ))}
                </div>
              </div>
            )}

            {summaryText && (
              <div className={styles.cardSection}>
                <div className={styles.sectionTitle}>Summary</div>
                <div className={styles.summaryBox}>{String(summaryText)}</div>
              </div>
            )}

            {diffPreview && (
              <div className={styles.cardSection}>
                <div className={styles.sectionTitle}>Diff Preview</div>
                <pre className={styles.codeBlock}>{String(diffPreview)}</pre>
              </div>
            )}

            {/* Gate Actions directly inside Inspector */}
            {run.run_type === 'dev_task' && (
              <div className={styles.cardSection}>
                <div className={styles.sectionTitle}>Gate &amp; Workflow Controls</div>
                <div className={styles.actionStack}>
                  {run.current_node === 'author_approval' && run.status === 'awaiting_approval' && (
                    <button
                      type="button"
                      disabled={actionBusy}
                      className={`${styles.actionBtn} ${styles.btnSuccess}`}
                      onClick={() => onGateAction('approve_plan')}
                    >
                      ✅ Approve Plan &amp; Generate Patch
                    </button>
                  )}
                  {run.current_node === 'github_verify' && run.branch_name && (
                    <button
                      type="button"
                      disabled={actionBusy}
                      className={styles.actionBtn}
                      onClick={() => onGateAction('refresh_build')}
                    >
                      🧪 Poll GitHub CI Build
                    </button>
                  )}
                  {run.pr_number && run.status !== 'completed' && run.status !== 'cancelled' && (
                    <button
                      type="button"
                      disabled={actionBusy}
                      className={`${styles.actionBtn} ${styles.btnPrimary}`}
                      onClick={() => onGateAction('merge_pr')}
                    >
                      🚀 Merge PR to Production
                    </button>
                  )}
                  {run.status !== 'completed' && run.status !== 'cancelled' && (
                    <button
                      type="button"
                      disabled={actionBusy}
                      className={`${styles.actionBtn} ${styles.btnDanger}`}
                      onClick={() => onGateAction('discard')}
                    >
                      🗑️ Discard Run
                    </button>
                  )}
                </div>
              </div>
            )}

            {!summaryText && !targetFiles.length && !hasError && !hasInput && !hasOutput && (
              <p className={styles.mutedText}>
                Waiting for this step to emit payload data. Updates will appear here automatically.
              </p>
            )}
          </div>
        )}

        {tab === 'io' && (
          <div className={styles.tabContent}>
            <div className={styles.cardSection}>
              <div className={styles.sectionHeaderRow}>
                <span className={styles.sectionTitle}>Node Input</span>
                {hasInput && (
                  <button
                    type="button"
                    className={styles.miniCopyBtn}
                    onClick={() => copyText('input', JSON.stringify(step.input_payload, null, 2))}
                  >
                    {copiedKey === 'input' ? 'Copied' : 'Copy'}
                  </button>
                )}
              </div>
              {hasInput ? (
                <pre className={styles.codeBlock}>{JSON.stringify(step.input_payload, null, 2)}</pre>
              ) : (
                <p className={styles.mutedText}>No input payload recorded.</p>
              )}
            </div>

            <div className={styles.cardSection}>
              <div className={styles.sectionHeaderRow}>
                <span className={styles.sectionTitle}>Node Output</span>
                {hasOutput && (
                  <button
                    type="button"
                    className={styles.miniCopyBtn}
                    onClick={() => copyText('output', JSON.stringify(step.output_payload, null, 2))}
                  >
                    {copiedKey === 'output' ? 'Copied' : 'Copy'}
                  </button>
                )}
              </div>
              {hasOutput ? (
                <pre className={styles.codeBlock}>{JSON.stringify(step.output_payload, null, 2)}</pre>
              ) : (
                <p className={styles.mutedText}>No output payload recorded yet.</p>
              )}
            </div>
          </div>
        )}

        {tab === 'logs' && (
          <div className={styles.tabContent}>
            {hasError ? (
              <div className={styles.cardSection}>
                <div className={styles.sectionHeaderRow}>
                  <span className={styles.sectionTitle}>Error Traceback / Compiler Output</span>
                  <button
                    type="button"
                    className={styles.miniCopyBtn}
                    onClick={() => copyText('err', step.error_log || run.error_message || '')}
                  >
                    {copiedKey === 'err' ? 'Copied' : 'Copy'}
                  </button>
                </div>
                <pre className={`${styles.codeBlock} ${styles.errorBlock}`}>
                  {step.error_log || run.error_message}
                </pre>
              </div>
            ) : (
              <p className={styles.mutedText}>No errors recorded on this step.</p>
            )}
          </div>
        )}

        {tab === 'replay' && (
          <div className={styles.tabContent}>
            <div className={styles.cardSection}>
              <div className={styles.sectionTitle}>Inject Author Guidance &amp; Replay</div>
              <p className={styles.mutedText}>
                Optional prompt guidance will be passed to the agent when re-running from{' '}
                <code>{step.node_key}</code>.
              </p>
              <textarea
                className={styles.guidanceInput}
                placeholder="e.g. 'Edit src/components/Footer.astro instead of Header.astro' or 'Keep spacing compact on mobile'..."
                value={guidance}
                onChange={(e) => onChangeGuidance(e.target.value)}
              />
              <button
                type="button"
                disabled={actionBusy}
                className={`${styles.actionBtn} ${styles.btnPrimary}`}
                onClick={() => onRetryNode(step.node_key)}
              >
                {actionBusy ? 'Working...' : `🔄 Re-trigger '${step.node_key}'`}
              </button>
            </div>
          </div>
        )}
      </div>
    </aside>
  );
}
