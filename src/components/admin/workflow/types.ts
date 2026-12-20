export type StepStatus = 'pending' | 'running' | 'paused' | 'success' | 'failed' | 'skipped';

export interface WorkflowStep {
  id: string;
  run_id: string;
  step_order: number;
  node_key: string;
  node_label: string;
  status: StepStatus;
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

export interface WorkflowRun {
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

export interface WorkflowDetail {
  run: WorkflowRun;
  steps: WorkflowStep[];
}

export type LayoutMode = 'lr' | 'tb' | 'mermaid';
export type StreamStatus = 'live' | 'syncing' | 'reconnecting' | 'paused';

export interface GraphEdgeDef {
  id: string;
  from: string;
  to: string;
  label?: string;
  kind?: 'normal' | 'loop' | 'gate';
}

export interface NodeMetaDef {
  kind: 'trigger' | 'agent' | 'gate' | 'verify' | 'deploy';
  icon: string;
  shortTitle: string;
  subtitle: string;
}

export const NODE_META: Record<string, NodeMetaDef> = {
  // Dev Task nodes
  repo_scan: { kind: 'trigger', icon: '🗂️', shortTitle: 'Scan Repo Tree', subtitle: 'GitHub index' },
  plan_draft: { kind: 'agent', icon: '🧠', shortTitle: 'Draft Plan', subtitle: 'Gemini architect' },
  author_approval: { kind: 'gate', icon: '🛡️', shortTitle: 'Author Gate', subtitle: 'Approve / Guide' },
  fetch_files: { kind: 'agent', icon: '📥', shortTitle: 'Fetch Files', subtitle: 'Target context' },
  generate_patch: { kind: 'agent', icon: '⚡', shortTitle: 'Generate Patch', subtitle: 'Search & replace' },
  github_verify: { kind: 'verify', icon: '🧪', shortTitle: 'Astro Build CI', subtitle: 'GitHub Actions' },
  merge_deploy: { kind: 'deploy', icon: '🚀', shortTitle: 'Merge & Deploy', subtitle: 'Production live' },

  // Blog Pipeline nodes
  input_confirmed: { kind: 'trigger', icon: '🎙️', shortTitle: 'Verified Input', subtitle: 'Transcript / Text' },
  perspective_analysis: { kind: 'agent', icon: '🧭', shortTitle: 'Perspective', subtitle: 'Agent 1' },
  research: { kind: 'agent', icon: '🔎', shortTitle: 'Tavily Research', subtitle: 'Agent 2' },
  fact_check: { kind: 'verify', icon: '⚖️', shortTitle: 'Fact Checker', subtitle: 'Agent 3' },
  writing: { kind: 'agent', icon: '✍️', shortTitle: 'Blog Writer', subtitle: 'Agent 4' },
  editorial_review: { kind: 'verify', icon: '📋', shortTitle: 'Editorial Check', subtitle: 'Quality pass' },
  user_review: { kind: 'gate', icon: '🛡️', shortTitle: 'Draft Approval', subtitle: 'Author gate' },
  publishing: { kind: 'deploy', icon: '🚢', shortTitle: 'Publish Blog', subtitle: 'GitHub & Vercel' },
};

export const DEV_TASK_EDGES: GraphEdgeDef[] = [
  { id: 'e1', from: 'repo_scan', to: 'plan_draft' },
  { id: 'e2', from: 'plan_draft', to: 'author_approval', label: 'Review' },
  { id: 'e3', from: 'author_approval', to: 'fetch_files', label: 'Approved', kind: 'gate' },
  { id: 'e4', from: 'fetch_files', to: 'generate_patch' },
  { id: 'e5', from: 'generate_patch', to: 'github_verify', label: 'Push PR' },
  { id: 'e6', from: 'github_verify', to: 'merge_deploy', label: 'CI Pass' },
  { id: 'e7', from: 'github_verify', to: 'generate_patch', label: 'Auto-Fix Retry', kind: 'loop' },
];

export const BLOG_PIPELINE_EDGES: GraphEdgeDef[] = [
  { id: 'b1', from: 'input_confirmed', to: 'perspective_analysis' },
  { id: 'b2', from: 'perspective_analysis', to: 'research', label: 'Claims' },
  { id: 'b3', from: 'research', to: 'fact_check', label: 'Sources' },
  { id: 'b4', from: 'fact_check', to: 'writing', label: 'Verified' },
  { id: 'b5', from: 'writing', to: 'editorial_review' },
  { id: 'b6', from: 'editorial_review', to: 'user_review', label: 'Draft Ready' },
  { id: 'b7', from: 'user_review', to: 'publishing', label: 'Approved', kind: 'gate' },
];

export function getEdgesForRun(runType: WorkflowRun['run_type'], steps: WorkflowStep[]): GraphEdgeDef[] {
  const baseEdges = runType === 'dev_task' ? DEV_TASK_EDGES : BLOG_PIPELINE_EDGES;
  const keySet = new Set(steps.map((s) => s.node_key));
  const matched = baseEdges.filter((e) => keySet.has(e.from) && keySet.has(e.to));
  if (matched.length > 0) return matched;
  // Fallback sequential edges for custom/unknown node lists
  const sequential: GraphEdgeDef[] = [];
  for (let i = 1; i < steps.length; i++) {
    sequential.push({ id: `seq-${i}`, from: steps[i - 1].node_key, to: steps[i].node_key });
  }
  return sequential;
}

export function buildMermaidSource(run: WorkflowRun, steps: WorkflowStep[]): string {
  const edges = getEdgesForRun(run.run_type, steps);
  const lines: string[] = ['flowchart LR'];

  for (const step of steps) {
    const meta = NODE_META[step.node_key];
    const cleanLabel = (meta?.shortTitle || step.node_label).replace(/"/g, "'");
    const statusTag = step.status.toUpperCase();
    if (meta?.kind === 'gate') {
      lines.push(`    ${step.node_key}{"${cleanLabel} [${statusTag}]"}`);
    } else {
      lines.push(`    ${step.node_key}["${cleanLabel} [${statusTag}]"]`);
    }
  }

  for (const edge of edges) {
    if (edge.label) {
      lines.push(`    ${edge.from} -->|${edge.label}| ${edge.to}`);
    } else {
      lines.push(`    ${edge.from} --> ${edge.to}`);
    }
  }

  lines.push('');
  lines.push('    classDef success fill:#064e3b,stroke:#10b981,color:#ecfdf5;');
  lines.push('    classDef running fill:#1e3a8a,stroke:#3b82f6,color:#eff6ff;');
  lines.push('    classDef paused fill:#78350f,stroke:#f59e0b,color:#fffbeb;');
  lines.push('    classDef failed fill:#7f1d1d,stroke:#ef4444,color:#fef2f2;');
  lines.push('    classDef pending fill:#1e293b,stroke:#64748b,color:#cbd5e1;');

  for (const step of steps) {
    const cls = ['success', 'running', 'paused', 'failed'].includes(step.status) ? step.status : 'pending';
    lines.push(`    class ${step.node_key} ${cls};`);
  }

  return lines.join('\n');
}
