import React, { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import WorkflowNodeCard from './WorkflowNodeCard';
import {
  buildMermaidSource,
  getEdgesForRun,
  NODE_META,
  type GraphEdgeDef,
  type LayoutMode,
  type WorkflowRun,
  type WorkflowStep,
} from './types';
import styles from './WorkflowCanvas.module.css';

interface WorkflowCanvasProps {
  run: WorkflowRun;
  steps: WorkflowStep[];
  selectedNodeKey: string;
  onSelectNode: (nodeKey: string) => void;
}

interface NodePos {
  x: number;
  y: number;
  row: number;
  col: number;
}

const NODE_W = 216;
const NODE_H = 92;

function computePositions(
  steps: WorkflowStep[],
  mode: LayoutMode
): { positions: Record<string, NodePos>; width: number; height: number } {
  const positions: Record<string, NodePos> = {};
  if (steps.length === 0) {
    return { positions, width: 600, height: 320 };
  }

  if (mode === 'tb') {
    const gapY = 48;
    const padX = 80;
    const padY = 48;
    steps.forEach((step, idx) => {
      positions[step.node_key] = {
        x: padX,
        y: padY + idx * (NODE_H + gapY),
        row: idx,
        col: 0,
      };
    });
    return {
      positions,
      width: NODE_W + padX * 2,
      height: padY * 2 + steps.length * NODE_H + Math.max(0, steps.length - 1) * gapY,
    };
  }

  // Horizontal n8n-style 2-row lane so 7-8 nodes stay readable at ~0.95-1.0x zoom
  const colsPerRow = steps.length > 4 ? Math.ceil(steps.length / 2) : steps.length;
  const gapX = 64;
  const gapY = 86;
  const padX = 56;
  const padY = 58;

  steps.forEach((step, idx) => {
    const row = Math.floor(idx / colsPerRow);
    const col = idx % colsPerRow;
    positions[step.node_key] = {
      x: padX + col * (NODE_W + gapX),
      y: padY + row * (NODE_H + gapY),
      row,
      col,
    };
  });

  const rows = Math.ceil(steps.length / colsPerRow);
  return {
    positions,
    width: padX * 2 + colsPerRow * NODE_W + Math.max(0, colsPerRow - 1) * gapX,
    height: padY * 2 + rows * NODE_H + Math.max(0, rows - 1) * gapY + 36,
  };
}

function buildEdgePath(
  edge: GraphEdgeDef,
  fromPos: NodePos,
  toPos: NodePos,
  mode: LayoutMode
): { d: string; labelX: number; labelY: number } {
  if (mode === 'tb') {
    const x1 = fromPos.x + NODE_W / 2;
    const y1 = fromPos.y + NODE_H;
    const x2 = toPos.x + NODE_W / 2;
    const y2 = toPos.y;

    if (edge.kind === 'loop') {
      const arcX = Math.max(x1, x2) + NODE_W / 2 + 52;
      return {
        d: `M ${fromPos.x + NODE_W} ${fromPos.y + NODE_H / 2} C ${arcX} ${fromPos.y + NODE_H / 2}, ${arcX} ${toPos.y + NODE_H / 2}, ${toPos.x + NODE_W} ${toPos.y + NODE_H / 2}`,
        labelX: arcX - 8,
        labelY: (fromPos.y + toPos.y + NODE_H) / 2,
      };
    }

    const midY = (y1 + y2) / 2;
    return {
      d: `M ${x1} ${y1} C ${x1} ${midY}, ${x2} ${midY}, ${x2} ${y2}`,
      labelX: (x1 + x2) / 2,
      labelY: midY,
    };
  }

  // LR mode
  const x1 = fromPos.x + NODE_W;
  const y1 = fromPos.y + NODE_H / 2;
  const x2 = toPos.x;
  const y2 = toPos.y + NODE_H / 2;

  if (edge.kind === 'loop') {
    const dropY = Math.max(fromPos.y, toPos.y) + NODE_H + 46;
    const sx = fromPos.x + NODE_W / 2;
    const sy = fromPos.y + NODE_H;
    const ex = toPos.x + NODE_W / 2;
    const ey = toPos.y + NODE_H;
    return {
      d: `M ${sx} ${sy} C ${sx} ${dropY}, ${ex} ${dropY}, ${ex} ${ey}`,
      labelX: (sx + ex) / 2,
      labelY: dropY - 12,
    };
  }

  // Wrapping from end of Row 1 down to start of Row 2 via smooth S-channel
  if (toPos.row > fromPos.row && x2 < x1) {
    const channelY = fromPos.y + NODE_H + 43;
    const outX = x1 + 36;
    const inX = x2 - 36;
    return {
      d: `M ${x1} ${y1} C ${outX} ${y1}, ${outX} ${channelY}, ${(x1 + x2) / 2} ${channelY} S ${inX} ${y2}, ${x2} ${y2}`,
      labelX: (x1 + x2) / 2,
      labelY: channelY - 8,
    };
  }

  const dx = Math.max(40, Math.abs(x2 - x1) * 0.5);
  return {
    d: `M ${x1} ${y1} C ${x1 + dx} ${y1}, ${x2 - dx} ${y2}, ${x2} ${y2}`,
    labelX: (x1 + x2) / 2,
    labelY: (y1 + y2) / 2 - 10,
  };
}

export default function WorkflowCanvas({
  run,
  steps,
  selectedNodeKey,
  onSelectNode,
}: WorkflowCanvasProps) {
  const viewportRef = useRef<HTMLDivElement | null>(null);
  const [layoutMode, setLayoutMode] = useState<LayoutMode>('lr');
  const [zoom, setZoom] = useState(1);
  const [pan, setPan] = useState({ x: 24, y: 24 });
  const [isPanning, setIsPanning] = useState(false);
  const [copiedMermaid, setCopiedMermaid] = useState(false);
  const [showMermaidCode, setShowMermaidCode] = useState(false);

  const panStateRef = useRef<{
    active: boolean;
    startX: number;
    startY: number;
    origX: number;
    origY: number;
  }>({ active: false, startX: 0, startY: 0, origX: 0, origY: 0 });

  const { positions, width: graphW, height: graphH } = useMemo(
    () => computePositions(steps, layoutMode),
    [steps, layoutMode]
  );

  const edges = useMemo(() => getEdgesForRun(run.run_type, steps), [run.run_type, steps]);
  const stepMap = useMemo(() => {
    const map: Record<string, WorkflowStep> = {};
    for (const s of steps) map[s.node_key] = s;
    return map;
  }, [steps]);

  const mermaidSource = useMemo(() => buildMermaidSource(run, steps), [run, steps]);

  const fitToView = useCallback(() => {
    const el = viewportRef.current;
    if (!el || graphW <= 0 || graphH <= 0) return;
    const rect = el.getBoundingClientRect();
    if (rect.width <= 0 || rect.height <= 0) return;
    const pad = 40;
    const scaleX = (rect.width - pad) / graphW;
    const scaleY = (rect.height - pad) / graphH;
    const nextZoom = Math.min(1.05, Math.max(0.42, Math.min(scaleX, scaleY)));
    const nextX = Math.max(16, (rect.width - graphW * nextZoom) / 2);
    const nextY = Math.max(16, (rect.height - graphH * nextZoom) / 2);
    setZoom(Number(nextZoom.toFixed(2)));
    setPan({ x: Math.round(nextX), y: Math.round(nextY) });
  }, [graphW, graphH]);

  useEffect(() => {
    if (layoutMode !== 'mermaid') {
      const id = requestAnimationFrame(() => fitToView());
      return () => cancelAnimationFrame(id);
    }
  }, [run.id, layoutMode, fitToView]);

  const handlePointerDown = (e: React.PointerEvent<HTMLDivElement>) => {
    if (e.button !== 0) return;
    const target = e.target as HTMLElement;
    if (target.closest('[data-node-card="true"]') || target.closest('[data-canvas-ui="true"]')) {
      return;
    }
    panStateRef.current = {
      active: true,
      startX: e.clientX,
      startY: e.clientY,
      origX: pan.x,
      origY: pan.y,
    };
    setIsPanning(true);
    e.currentTarget.setPointerCapture(e.pointerId);
  };

  const handlePointerMove = (e: React.PointerEvent<HTMLDivElement>) => {
    if (!panStateRef.current.active) return;
    const dx = e.clientX - panStateRef.current.startX;
    const dy = e.clientY - panStateRef.current.startY;
    setPan({
      x: panStateRef.current.origX + dx,
      y: panStateRef.current.origY + dy,
    });
  };

  const handlePointerUp = (e: React.PointerEvent<HTMLDivElement>) => {
    if (!panStateRef.current.active) return;
    panStateRef.current.active = false;
    setIsPanning(false);
    try {
      e.currentTarget.releasePointerCapture(e.pointerId);
    } catch {
      // Ignore release errors
    }
  };

  const handleWheel = (e: React.WheelEvent<HTMLDivElement>) => {
    if (layoutMode === 'mermaid') return;
    if (e.ctrlKey || e.metaKey) {
      e.preventDefault();
      const delta = e.deltaY > 0 ? -0.08 : 0.08;
      setZoom((z) => Number(Math.min(1.8, Math.max(0.4, z + delta)).toFixed(2)));
    } else {
      setPan((p) => ({ x: p.x - e.deltaX, y: p.y - e.deltaY }));
    }
  };

  const handleCopyMermaid = async () => {
    try {
      await navigator.clipboard.writeText(mermaidSource);
      setCopiedMermaid(true);
      setTimeout(() => setCopiedMermaid(false), 1800);
    } catch {
      // Ignore clipboard failures
    }
  };

  return (
    <div
      ref={viewportRef}
      className={`${styles.viewport} ${isPanning ? styles.viewportPanning : ''}`}
      onPointerDown={handlePointerDown}
      onPointerMove={handlePointerMove}
      onPointerUp={handlePointerUp}
      onWheel={handleWheel}
    >
      {/* Top-Left Canvas Mode Switcher */}
      <div className={styles.floatingTopLeft} data-canvas-ui="true">
        <div className={styles.segmented}>
          <button
            type="button"
            className={`${styles.segBtn} ${layoutMode === 'lr' ? styles.segBtnActive : ''}`}
            onClick={() => setLayoutMode('lr')}
            title="n8n-style horizontal flowchart"
          >
            ◫ Flowchart
          </button>
          <button
            type="button"
            className={`${styles.segBtn} ${layoutMode === 'tb' ? styles.segBtnActive : ''}`}
            onClick={() => setLayoutMode('tb')}
            title="Vertical top-to-bottom flowchart"
          >
            ☰ Vertical
          </button>
          <button
            type="button"
            className={`${styles.segBtn} ${layoutMode === 'mermaid' ? styles.segBtnActive : ''}`}
            onClick={() => setLayoutMode('mermaid')}
            title="Interactive Mermaid diagram & syntax"
          >
            ◇ Mermaid
          </button>
        </div>
      </div>

      {/* Legend Pill */}
      <div className={styles.floatingTopRight} data-canvas-ui="true">
        <span className={styles.legendItem}><i className={`${styles.dot} ${styles.dotSuccess}`} />Done</span>
        <span className={styles.legendItem}><i className={`${styles.dot} ${styles.dotRunning}`} />Running</span>
        <span className={styles.legendItem}><i className={`${styles.dot} ${styles.dotPaused}`} />Gate</span>
        <span className={styles.legendItem}><i className={`${styles.dot} ${styles.dotFailed}`} />Failed</span>
      </div>

      {layoutMode === 'mermaid' ? (
        <div className={styles.mermaidContainer} data-canvas-ui="true">
          <div className={styles.mermaidHeader}>
            <div>
              <strong>Interactive Mermaid Blueprint</strong>
              <span className={styles.mermaidHint}>Click any node to inspect details • Copy syntax anytime</span>
            </div>
            <div className={styles.mermaidBtns}>
              <button
                type="button"
                className={styles.ctrlBtn}
                onClick={() => setShowMermaidCode((v) => !v)}
              >
                {showMermaidCode ? 'Hide Source' : 'View Source'}
              </button>
              <button type="button" className={styles.ctrlBtn} onClick={handleCopyMermaid}>
                {copiedMermaid ? '✅ Copied' : '📋 Copy Mermaid'}
              </button>
            </div>
          </div>

          <div className={styles.mermaidFlowWrap}>
            {steps.map((step, idx) => {
              const meta = NODE_META[step.node_key];
              const isGate = meta?.kind === 'gate';
              const isSel = selectedNodeKey === step.node_key;
              return (
                <React.Fragment key={step.id}>
                  {idx > 0 && (
                    <div className={styles.mermaidArrow}>
                      <span
                        className={`${styles.mermaidArrowLine} ${
                          steps[idx - 1].status === 'success' ? styles.mermaidArrowDone : ''
                        }`}
                      />
                      <span className={styles.mermaidArrowHead}>▶</span>
                    </div>
                  )}
                  <button
                    type="button"
                    onClick={() => onSelectNode(step.node_key)}
                    className={[
                      styles.mermaidNode,
                      styles[`mermaid_${step.status}`] || '',
                      isGate ? styles.mermaidDiamond : '',
                      isSel ? styles.mermaidSelected : '',
                    ]
                      .filter(Boolean)
                      .join(' ')}
                  >
                    <span className={styles.mermaidIcon}>{meta?.icon || '⚙️'}</span>
                    <span className={styles.mermaidLabel}>{meta?.shortTitle || step.node_label}</span>
                    <span className={styles.mermaidStatus}>{step.status}</span>
                  </button>
                </React.Fragment>
              );
            })}
          </div>

          {showMermaidCode && <pre className={styles.mermaidPre}>{mermaidSource}</pre>}
        </div>
      ) : (
        <>
          {/* Transformed Figma/n8n Canvas Layer */}
          <div
            className={styles.canvasWorld}
            style={{
              width: `${graphW}px`,
              height: `${graphH}px`,
              transform: `translate(${pan.x}px, ${pan.y}px) scale(${zoom})`,
            }}
          >
            {/* SVG Bezier Edge Layer */}
            <svg
              className={styles.edgeSvg}
              width={graphW}
              height={graphH}
              viewBox={`0 0 ${graphW} ${graphH}`}
            >
              <defs>
                <marker id="arrow-default" viewBox="0 0 10 10" refX="8" refY="5" markerWidth="6" markerHeight="6" orient="auto-start-reverse">
                  <path d="M 0 1 L 10 5 L 0 9 z" fill="#64748b" />
                </marker>
                <marker id="arrow-success" viewBox="0 0 10 10" refX="8" refY="5" markerWidth="6" markerHeight="6" orient="auto-start-reverse">
                  <path d="M 0 1 L 10 5 L 0 9 z" fill="#10b981" />
                </marker>
                <marker id="arrow-running" viewBox="0 0 10 10" refX="8" refY="5" markerWidth="6" markerHeight="6" orient="auto-start-reverse">
                  <path d="M 0 1 L 10 5 L 0 9 z" fill="#3b82f6" />
                </marker>
                <marker id="arrow-paused" viewBox="0 0 10 10" refX="8" refY="5" markerWidth="6" markerHeight="6" orient="auto-start-reverse">
                  <path d="M 0 1 L 10 5 L 0 9 z" fill="#f59e0b" />
                </marker>
                <marker id="arrow-failed" viewBox="0 0 10 10" refX="8" refY="5" markerWidth="6" markerHeight="6" orient="auto-start-reverse">
                  <path d="M 0 1 L 10 5 L 0 9 z" fill="#ef4444" />
                </marker>
              </defs>

              {edges.map((edge) => {
                const fromPos = positions[edge.from];
                const toPos = positions[edge.to];
                if (!fromPos || !toPos) return null;

                const fromStep = stepMap[edge.from];
                const toStep = stepMap[edge.to];
                const { d, labelX, labelY } = buildEdgePath(edge, fromPos, toPos, layoutMode);

                let state: 'default' | 'success' | 'running' | 'paused' | 'failed' = 'default';
                if (edge.kind === 'loop') {
                  state = toStep?.attempt && toStep.attempt > 1 ? 'paused' : 'default';
                } else if (toStep?.status === 'running') {
                  state = 'running';
                } else if (toStep?.status === 'failed' || fromStep?.status === 'failed') {
                  state = 'failed';
                } else if (toStep?.status === 'paused' || fromStep?.status === 'paused') {
                  state = 'paused';
                } else if (fromStep?.status === 'success' && toStep?.status !== 'pending') {
                  state = 'success';
                } else if (fromStep?.status === 'success') {
                  state = 'success';
                }

                const isHighlighted =
                  selectedNodeKey === edge.from || selectedNodeKey === edge.to;

                return (
                  <g key={edge.id}>
                    <path
                      d={d}
                      className={[
                        styles.edgePath,
                        styles[`edge_${state}`] || '',
                        edge.kind === 'loop' ? styles.edgeLoop : '',
                        isHighlighted ? styles.edgeHighlighted : '',
                      ]
                        .filter(Boolean)
                        .join(' ')}
                      markerEnd={`url(#arrow-${state})`}
                    />
                    {edge.label && (
                      <g transform={`translate(${labelX}, ${labelY})`}>
                        <rect
                          x={-36}
                          y={-10}
                          width={72}
                          height={20}
                          rx={10}
                          className={styles.edgeLabelBg}
                        />
                        <text textAnchor="middle" dominantBaseline="central" className={styles.edgeLabelText}>
                          {edge.label}
                        </text>
                      </g>
                    )}
                  </g>
                );
              })}
            </svg>

            {/* Interactive Node Cards */}
            {steps.map((step) => {
              const pos = positions[step.node_key];
              if (!pos) return null;
              return (
                <WorkflowNodeCard
                  key={step.id}
                  step={step}
                  x={pos.x}
                  y={pos.y}
                  width={NODE_W}
                  height={NODE_H}
                  isSelected={selectedNodeKey === step.node_key}
                  isCurrent={run.current_node === step.node_key}
                  layoutMode={layoutMode}
                  onSelect={onSelectNode}
                />
              );
            })}
          </div>

          {/* Bottom-Left Zoom Controls */}
          <div className={styles.zoomBar} data-canvas-ui="true">
            <button
              type="button"
              className={styles.ctrlBtn}
              onClick={() => setZoom((z) => Number(Math.max(0.4, z - 0.12).toFixed(2)))}
              title="Zoom out"
            >
              −
            </button>
            <button
              type="button"
              className={styles.ctrlBtn}
              onClick={() => setZoom(1)}
              title="Reset zoom to 100%"
            >
              {Math.round(zoom * 100)}%
            </button>
            <button
              type="button"
              className={styles.ctrlBtn}
              onClick={() => setZoom((z) => Number(Math.min(1.8, z + 0.12).toFixed(2)))}
              title="Zoom in"
            >
              +
            </button>
            <button
              type="button"
              className={styles.ctrlBtn}
              onClick={fitToView}
              title="Fit flowchart to view"
            >
              ⛶ Fit
            </button>
          </div>

          {/* Bottom-Right Minimap */}
          <div className={styles.minimap} data-canvas-ui="true" aria-hidden="true">
            <svg width="136" height="74" viewBox={`0 0 ${graphW} ${graphH}`}>
              {steps.map((step) => {
                const pos = positions[step.node_key];
                if (!pos) return null;
                const fill =
                  step.status === 'success'
                    ? '#10b981'
                    : step.status === 'running'
                    ? '#3b82f6'
                    : step.status === 'paused'
                    ? '#f59e0b'
                    : step.status === 'failed'
                    ? '#ef4444'
                    : '#64748b';
                return (
                  <rect
                    key={step.id}
                    x={pos.x}
                    y={pos.y}
                    width={NODE_W}
                    height={NODE_H}
                    rx={14}
                    fill={fill}
                    opacity={selectedNodeKey === step.node_key ? 1 : 0.65}
                    stroke={selectedNodeKey === step.node_key ? '#ffffff' : 'none'}
                    strokeWidth={selectedNodeKey === step.node_key ? 14 : 0}
                  />
                );
              })}
            </svg>
          </div>
        </>
      )}
    </div>
  );
}
