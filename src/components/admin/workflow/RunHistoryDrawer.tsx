import React, { useMemo, useState } from 'react';
import type { WorkflowRun } from './types';
import styles from './WorkflowPanels.module.css';

interface RunHistoryDrawerProps {
  runs: WorkflowRun[];
  selectedRunId: string;
  loading: boolean;
  isOpen: boolean;
  onSelectRun: (shortId: string) => void;
  onClose: () => void;
}

export default function RunHistoryDrawer({
  runs,
  selectedRunId,
  loading,
  isOpen,
  onSelectRun,
  onClose,
}: RunHistoryDrawerProps) {
  const [query, setQuery] = useState('');
  const [filterType, setFilterType] = useState<'all' | 'dev_task' | 'blog_pipeline'>('all');

  const filteredRuns = useMemo(() => {
    const q = query.trim().toLowerCase();
    return runs.filter((r) => {
      if (filterType !== 'all' && r.run_type !== filterType) return false;
      if (!q) return true;
      return (
        r.title.toLowerCase().includes(q) ||
        r.short_id.toLowerCase().includes(q) ||
        r.status.toLowerCase().includes(q)
      );
    });
  }, [runs, query, filterType]);

  if (!isOpen) return null;

  return (
    <aside className={styles.runDrawer}>
      <div className={styles.runDrawerHead}>
        <span className={styles.runDrawerTitle}>
          Sessions ({filteredRuns.length}) {loading ? '• ...' : ''}
        </span>
        <button type="button" className={styles.closeBtn} onClick={onClose} title="Collapse sessions">
          ✕
        </button>
      </div>

      <input
        type="search"
        className={styles.searchInput}
        placeholder="Search runs or IDs..."
        value={query}
        onChange={(e) => setQuery(e.target.value)}
      />

      <div className={styles.filterRow}>
        {(['all', 'dev_task', 'blog_pipeline'] as const).map((t) => (
          <button
            key={t}
            type="button"
            className={`${styles.filterChip} ${filterType === t ? styles.filterChipActive : ''}`}
            onClick={() => setFilterType(t)}
          >
            {t === 'all' ? 'All' : t === 'dev_task' ? 'DEV' : 'BLOG'}
          </button>
        ))}
      </div>

      <div className={styles.runList}>
        {filteredRuns.length === 0 ? (
          <p className={styles.mutedText}>
            No matching workflow runs. Trigger <code>/new</code> or <code>/newblog</code> in Telegram.
          </p>
        ) : (
          filteredRuns.map((r) => {
            const active = r.short_id === selectedRunId || r.id === selectedRunId;
            return (
              <button
                key={r.id}
                type="button"
                className={`${styles.runCard} ${active ? styles.runCardActive : ''}`}
                onClick={() => onSelectRun(r.short_id)}
              >
                <div className={styles.runCardTop}>
                  <span className={styles.typeChip}>{r.run_type === 'dev_task' ? 'DEV' : 'BLOG'}</span>
                  <span className={`${styles.statusPill} ${styles[`status_${r.status}`] || ''}`}>
                    {r.status}
                  </span>
                </div>
                <div className={styles.runTitle}>{r.title}</div>
                <div className={styles.runTime}>
                  {r.short_id} • {new Date(r.created_at).toLocaleString()}
                </div>
              </button>
            );
          })
        )}
      </div>
    </aside>
  );
}
