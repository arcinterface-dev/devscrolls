import React, { useEffect, useState } from 'react';
import { NODE_META, type LayoutMode, type WorkflowStep } from './types';
import styles from './WorkflowCanvas.module.css';

interface WorkflowNodeCardProps {
  step: WorkflowStep;
  x: number;
  y: number;
  width: number;
  height: number;
  isSelected: boolean;
  isCurrent: boolean;
  layoutMode: LayoutMode;
  onSelect: (nodeKey: string) => void;
}

function formatDuration(step: WorkflowStep, nowMs: number): string | null {
  if (step.status === 'running' && step.started_at) {
    const startMs = Date.parse(step.started_at);
    if (!Number.isNaN(startMs)) {
      const elapsedSec = Math.max(0, (nowMs - startMs) / 1000);
      return `${elapsedSec.toFixed(1)}s`;
    }
  }
  if (step.duration_ms !== null && step.duration_ms !== undefined) {
    return `${(step.duration_ms / 1000).toFixed(1)}s`;
  }
  return null;
}

export default function WorkflowNodeCard({
  step,
  x,
  y,
  width,
  height,
  isSelected,
  isCurrent,
  layoutMode,
  onSelect,
}: WorkflowNodeCardProps) {
  const meta = NODE_META[step.node_key] || {
    kind: 'agent',
    icon: '⚙️',
    shortTitle: step.node_label,
    subtitle: step.node_key,
  };

  const [nowMs, setNowMs] = useState(() => Date.now());
  useEffect(() => {
    if (step.status !== 'running') return;
    const id = setInterval(() => setNowMs(Date.now()), 250);
    return () => clearInterval(id);
  }, [step.status]);

  const durationText = formatDuration(step, nowMs);
  const isGate = meta.kind === 'gate';
  const statusClass = styles[`nodeStatus_${step.status}`] || '';

  return (
    <div
      role="button"
      tabIndex={0}
      data-node-card="true"
      aria-pressed={isSelected}
      className={[
        styles.nodeCard,
        statusClass,
        isGate ? styles.nodeGate : '',
        isSelected ? styles.nodeSelected : '',
        isCurrent && step.status === 'running' ? styles.nodePulse : '',
      ]
        .filter(Boolean)
        .join(' ')}
      style={{
        left: `${x}px`,
        top: `${y}px`,
        width: `${width}px`,
        height: `${height}px`,
      }}
      onClick={(e) => {
        e.stopPropagation();
        onSelect(step.node_key);
      }}
      onKeyDown={(e) => {
        if (e.key === 'Enter' || e.key === ' ') {
          e.preventDefault();
          onSelect(step.node_key);
        }
      }}
    >
      {/* Input & Output n8n-style ports */}
      <span
        className={`${styles.port} ${
          layoutMode === 'tb' ? styles.portTop : styles.portLeft
        } ${step.status === 'success' || step.status === 'running' ? styles.portActive : ''}`}
      />
      <span
        className={`${styles.port} ${
          layoutMode === 'tb' ? styles.portBottom : styles.portRight
        } ${step.status === 'success' ? styles.portSuccess : ''}`}
      />

      <div className={styles.nodeTopRow}>
        <div className={styles.nodeTitleGroup}>
          <span className={`${styles.nodeIconBox} ${isGate ? styles.nodeIconGate : ''}`}>
            {meta.icon}
          </span>
          <div className={styles.nodeTextCol}>
            <div className={styles.nodeTitle} title={step.node_label}>
              {step.step_order}. {meta.shortTitle}
            </div>
            <div className={styles.nodeSub}>{meta.subtitle}</div>
          </div>
        </div>
        <span className={`${styles.badge} ${styles[`badge_${step.status}`] || ''}`}>
          {step.status === 'running' && <span className={styles.liveDot} />}
          {isGate && step.status === 'paused' ? 'GATE' : step.status}
        </span>
      </div>

      <div className={styles.nodeBottomRow}>
        <span className={styles.metricChip}>#{step.attempt}</span>
        {durationText && <span className={styles.metricChip}>{durationText}</span>}
        {step.tokens_used > 0 && <span className={styles.metricChip}>{step.tokens_used} tok</span>}
        {step.error_log && <span className={styles.errorChip}>ERR</span>}
      </div>
    </div>
  );
}
