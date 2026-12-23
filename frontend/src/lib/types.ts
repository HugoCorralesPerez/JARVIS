/** Formas que devuelve el servidor. Solo lo que la interfaz usa. */

export type Id = string
export type Level = 'info' | 'success' | 'warning' | 'error'

export interface Activity {
  state: 'idle' | 'thinking' | 'tool' | 'waiting'
  detail?: string
  run_id?: Id | null
}

export interface ModelProfile {
  provider: string | null
  model: string | null
  num_ctx: number | null
  temperature: number | null
  max_tokens: number | null
  think: boolean | null
}

export interface Agent {
  id: Id
  name: string
  role: string
  description: string
  instructions: string
  capabilities: string[]
  tools: string[]
  max_level: number
  max_steps: number
  profile: Partial<ModelProfile>
  enabled: boolean
  builtin: boolean
  modified: boolean
  updated_at: string
  activity: Activity
  stats: { total: number; completed: number; failed: number; avg_seconds: number | null; tools: { tool: string; n: number; ok: number }[] }
}

export interface AgentDetail extends Agent {
  model: ModelProfile
  runs: Run[]
  tasks: Task[]
  calls: ToolCall[]
}

export interface Tool {
  name: string
  title: string
  description: string
  level: number
  level_name: string
  category: string
  integration: string | null
  variable_level: boolean
  timeout_s: number
  parameters: { properties?: Record<string, { description?: string; type?: string }>; required?: string[] }
  mode: 'auto' | 'ask' | 'deny'
  available: boolean
  agents: string[]
}

export interface ToolCall {
  id: Id
  run_id: Id | null
  task_id: Id | null
  agent_id: Id | null
  tool: string
  level: number
  args: Record<string, unknown>
  status: 'running' | 'ok' | 'error' | 'denied' | 'interrupted'
  result: string | null
  error: string | null
  approval_id: Id | null
  duration_ms: number | null
  created_at: string
}

export interface PlanTask {
  title: string
  agent: string
  instructions: string
  deliverable: string
  depends_on: number[]
}

export interface Plan {
  summary: string
  success_criteria: string[]
  tasks: PlanTask[]
}

export type RunStatus = 'queued' | 'planning' | 'awaiting_plan' | 'running' | 'waiting_approval' | 'paused' | 'completed' | 'failed' | 'cancelled'

export interface Run {
  id: Id
  kind: 'mission' | 'agent' | 'chat'
  title: string
  goal: string
  agent_id: Id
  status: RunStatus
  status_reason: string
  project_id: Id | null
  project_name: string | null
  project_task_id: Id | null
  conversation_id: Id | null
  automation_run_id: Id | null
  options: { review_plan?: boolean; audit?: boolean; max_attempts?: number; max_parallel?: number; documents?: Id[]; actor?: string }
  plan: Plan | null
  budget: { llm_calls: number; tool_calls: number; tokens: number; minutes: number }
  usage: { llm_calls?: number; tool_calls?: number; tokens?: number; seconds?: number }
  audit: Audit | null
  error: string | null
  workspace: string
  created_at: string
  started_at: string | null
  finished_at: string | null
  updated_at: string
  tasks_total: number
  tasks_done: number
}

export interface Audit {
  approved: boolean
  issues: string[]
  corrections?: string
  /** Hechos que comprueba el programa. */
  checks?: { name: string; ok: boolean; detail?: string }[]
  /** Lo que el Auditor ha repasado, una cosa a una. */
  points?: { asked: string; found: string; met: boolean }[]
}

export interface RunTask {
  id: Id
  key: string
  seq: number
  title: string
  instructions: string
  deliverable: string
  agent_id: Id
  depends_on: string[]
  status: 'pending' | 'running' | 'waiting_approval' | 'auditing' | 'completed' | 'failed' | 'skipped' | 'cancelled'
  attempts: number
  output: string
  audit: Audit | null
  error: string | null
  started_at: string | null
  finished_at: string | null
}

export interface RunStep {
  id: number
  task_id: Id | null
  agent_id: Id | null
  type: string
  title: string
  content: Record<string, unknown>
  duration_ms: number | null
  created_at: string
}

export interface RunMessage {
  id: number
  task_id: Id | null
  from_agent: Id
  to_agent: Id
  kind: 'assignment' | 'result' | 'review_request' | 'correction' | 'approval' | 'question' | 'answer' | 'report'
  content: string
  created_at: string
}

export interface Artifact {
  id: Id
  run_id: Id | null
  task_id: Id | null
  project_id: Id | null
  agent_id: Id
  title: string
  path: string
  kind: 'documento' | 'código' | 'datos' | 'gráfico' | 'archivo'
  size: number
  created_at: string
  updated_at: string
  text?: string | null
}

export interface Approval {
  id: Id
  kind: 'tool' | 'plan' | 'automation' | string
  run_id: Id | null
  task_id: Id | null
  automation_run_id: Id | null
  agent_id: Id | null
  tool: string
  level: number
  title: string
  reason: string
  args: Record<string, unknown>
  preview: Record<string, unknown> & { plan?: Plan }
  scopes: ('once' | 'run')[]
  status: 'pending' | 'approved' | 'denied' | 'expired' | 'cancelled'
  scope: string | null
  note: string
  created_at: string
  expires_at: string
  decided_at: string | null
  run_title: string | null
  run_kind: string | null
  conversation_id: Id | null
}

export interface RunDetail extends Run {
  result: string
  tasks: RunTask[]
  messages: RunMessage[]
  steps: RunStep[]
  artifacts: Artifact[]
  approvals: Approval[]
}

export type TaskStatus = 'backlog' | 'todo' | 'in_progress' | 'review' | 'blocked' | 'done' | 'cancelled'
export type Priority = 'low' | 'medium' | 'high' | 'critical'
export type ProjectStatus = 'planning' | 'active' | 'paused' | 'completed' | 'archived'

export interface Task {
  id: Id
  project_id: Id
  project_name: string
  parent_id: Id | null
  title: string
  description: string
  status: TaskStatus
  priority: Priority
  agent_id: Id | null
  start_date: string | null
  due_date: string | null
  estimate_hours: number | null
  position: number
  result: string
  last_run_id: Id | null
  created_at: string
  updated_at: string
  completed_at: string | null
  depends_on: Id[]
  waiting_for: string[]
  overdue: boolean
}

export interface Summary {
  total: number
  done: number
  in_progress: number
  blocked: number
  overdue: number
  progress: number
}

export interface Project {
  id: Id
  name: string
  slug: string
  description: string
  objectives: string[]
  status: ProjectStatus
  priority: Priority
  start_date: string | null
  due_date: string | null
  agents: string[]
  documentation: string
  results: string
  created_at: string
  updated_at: string
  completed_at: string | null
  summary: Summary
}

export interface ProjectDetail extends Project {
  tasks: Task[]
  health: {
    summary: Summary
    problems: string[]
    next: { id: Id; title: string; priority: Priority; agent_id: Id | null }[]
    state: string
    forecast: string | null
  }
  folder: string
}

export interface Timeline {
  start: string
  end: string
  due_date: string | null
  late: boolean
  tasks: { id: Id; title: string; status: TaskStatus; agent_id: Id | null; start: string; finish: string; slack: number; critical: boolean; depends_on: Id[] }[]
}

export interface PlannedTask {
  title: string
  description: string
  agent: string
  priority: Priority
  estimate_hours: number
  depends_on: number[]
  subtasks: string[]
}

export interface ProjectPlan {
  name: string
  description: string
  objectives: string[]
  tasks: PlannedTask[]
}

export interface JarvisEvent {
  id: number
  ts: string
  type: string
  category: string
  level: Level
  actor: string
  message: string
  data: Record<string, any>
  run_id: Id | null
  project_id: Id | null
}

export interface Notification {
  id: Id
  title: string
  body: string
  level: Level
  link: string | null
  read: boolean | number
  created_at: string
}

export interface Overview {
  agents: { id: Id; name: string; role: string; enabled: boolean; activity: Activity }[]
  runs: Run[]
  approvals: Approval[]
  tasks: { open: number; overdue: number; week: number; next: Task[] }
  projects: Project[]
  automations: { total: number; enabled: number; next: { id: Id; name: string; next_run_at: string }[]; running: number; failed_day: number }
  knowledge: { documents: number; processing: number; errors: number; chunks: number }
  memory: { by_type: Record<string, number>; attention: number; stale: number }
  unread: number
  recent: JarvisEvent[]
  today: { calls: number; tokens: number; tools: number; tasks_done: number; runs_done: number; date: string }
}

export interface Resources {
  cpu: number
  cores: number
  memory: { total: number; used: number; percent: number }
  disk: { total: number; free: number }
  process: { memory: number; uptime_s: number }
  models: { name: string; memory: number }[]
  queue: number
}

export interface Metrics {
  hours: number
  series: { t: string; input: number; output: number; calls: number; errors: number }[]
  calls: number
  errors: number
  tokens: { input: number; output: number }
  external_tokens: number
  first_token_ms: { p50: number | null; p95: number | null }
  tokens_per_second: { p50: number | null; p10: number | null }
  models: { model: string; calls: number; tokens: number; latency_p50: number; latency_p95: number }[]
  roles: { role: string; calls: number; tokens: number; latency_p50: number; latency_p95: number }[]
  tools: { tool: string; total: number; ok: number; errors: number; denied: number; avg_ms: number }[]
  runs: Record<string, number>
  agents: { agent_id: Id; total: number; completed: number; failed: number }[]
}

export interface Conversation {
  id: Id
  title: string
  agent_id: Id
  project_id: Id | null
  private: boolean
  archived: boolean
  created_at: string
  updated_at: string
  messages: number
  preview: string | null
  busy: number
}

export interface Source {
  n: number
  kind: string
  ref: string
  title: string
  snippet: string
  document_id?: Id
  page?: number | null
  seq?: number
  url?: string
}

export interface MessageMeta {
  memories?: { id: number; content: string }[]
  model?: string
  tools?: { id: Id; tool: string; status: string; summary?: string }[]
  steps?: number
  forced?: boolean
  sources?: Source[]
  usage?: { tokens?: number; seconds?: number; llm_calls?: number; tool_calls?: number }
  error?: string
  hint?: string
  mission?: Id
  attachments?: { id: Id; title: string; filename: string }[]
  voice?: boolean
}

export interface ChatMessage {
  id: Id
  seq: number
  conversation_id: Id
  role: 'user' | 'assistant' | 'system'
  content: string
  agent_id: Id | null
  run_id: Id | null
  status: 'streaming' | 'complete' | 'error' | 'cancelled'
  meta: MessageMeta
  created_at: string
}

export interface ConversationDetail extends Omit<Conversation, 'messages' | 'preview' | 'busy'> {
  summary: string
  items: ChatMessage[]
}

export interface GraphNode {
  id: string
  type: string
  label: string
  position: { x: number; y: number }
  config: Record<string, any>
}

export interface GraphEdge {
  id: string
  source: string
  target: string
  branch: string
}

export interface Graph {
  nodes: GraphNode[]
  edges: GraphEdge[]
}

export interface Problem {
  node?: string | null
  field?: string | null
  message: string
  level?: string
}

export interface Automation {
  id: Id
  name: string
  description: string
  enabled: boolean
  graph: Graph
  project_id: Id | null
  authorizations: Record<string, unknown>
  max_runs_per_hour: number
  next_run_at: string | null
  last_run_at: string | null
  last_status: string | null
}

export interface Sensitive {
  node: string
  name: string
  tool: string
  level: number
  args: Record<string, unknown>
  can_authorize: boolean
  reason: string
}

export interface AutomationDetail extends Automation {
  problems: Problem[]
  sensitive: Sensitive[]
  runs: AutomationRun[]
}

export interface AutomationRun {
  id: Id
  automation_id: Id
  automation_name?: string
  status: string
  trigger_type: string
  payload: Record<string, any>
  error: string | null
  started_at: string
  finished_at: string | null
}

export interface AutomationRunDetail extends AutomationRun {
  graph: Graph
  nodes: {
    id: number
    node_id: string
    status: string
    attempt: number
    input: Record<string, unknown> | null
    output: Record<string, unknown> | null
    error: string | null
    run_id: Id | null
    started_at: string
    finished_at: string | null
  }[]
}

export interface Doc {
  id: Id
  title: string
  filename: string
  folder: string
  project_id: Id | null
  conversation_id: Id | null
  origin: string
  mime: string
  size: number
  status: 'queued' | 'indexing' | 'ready' | 'partial' | 'error'
  error: string | null
  pages: number | null
  chars: number
  chunks: number
  created_at: string
  updated_at: string
}

export interface Chunk {
  seq: number
  text: string
  heading: string | null
  page: number | null
}

export interface Hit extends Chunk {
  chunk_id: number
  document_id: Id
  title: string
  filename: string
  folder: string
  score: number
  similarity: number | null
  match: string
}

export type MemoryType = 'preference' | 'semantic' | 'episodic' | 'project'

export interface Memory {
  id: number
  type: MemoryType
  subject: string
  content: string
  project_id: Id | null
  project_name: string | null
  importance: number
  confidence: number
  sensitivity: string
  status: 'active' | 'proposed' | 'superseded' | 'conflict' | 'expired'
  stale: number
  superseded_by: number | null
  conflict_with: number | null
  valid_until: string | null
  source_type: string
  source_id: string | null
  source_excerpt: string
  access_count: number
  last_accessed_at: string | null
  confirmed_at: string | null
  created_at: string
  updated_at: string
}

export interface Settings {
  general: { user_name: string; reply_style: string; notify_desktop: boolean }
  models: {
    default: ModelProfile
    roles: Record<string, Partial<ModelProfile>>
    fallback_model: string
    embedding_model: string
    keep_alive_minutes: number
    request_timeout_s: number
  }
  memory: { enabled: boolean; auto_extract: boolean; min_importance: number; confirm_personal: boolean; max_injected: number }
  permissions: { levels: Record<string, 'auto' | 'ask' | 'deny'>; tools: Record<string, 'auto' | 'ask' | 'deny'>; read_folders: string[]; approval_hours: number }
  integrations: { web: boolean; web_sources: string[]; searxng_url: string; external_models: boolean; external_daily_tokens: number }
  voice: { microphone: boolean; voice: string; rate: number; language: string; speak_replies: boolean }
  autonomy: {
    review_plan: boolean
    audit_tasks: boolean
    max_parallel: number
    max_attempts: number
    max_minutes: number
    max_llm_calls: number
    max_tool_calls: number
    max_tokens: number
    resume_on_start: boolean
    keep_awake: boolean
  }
  dashboard: { panels: { id: string; span: number; hidden: boolean }[] }
  _info: { levels: { level: number; name: string; always_ask: boolean }[]; external_configured: boolean; external_host: string; data_dir: string; port: number }
}

export interface InstalledModel {
  name: string
  size: number
  parameters: string
  quantization: string
  capabilities: string[]
  loaded: boolean
  memory: number
  provider?: string
}

export interface CatalogModel {
  name: string
  title: string
  size: number
  memory: number
  use: 'chat' | 'embedding'
  note: string
  installed: boolean
  fits: boolean
  /** Lo que ya se bajó de una descarga interrumpida. */
  partial: { done: number; total: number } | null
}

export interface Download {
  model: string
  done: number
  total: number
  /** Bytes por segundo en el último minuto; 0 mientras no se sabe. */
  speed: number
  status: 'downloading' | 'error'
  error?: string
}

export interface Models {
  providers: { name: string; local: boolean; ok: boolean; detail: string; version: string }[]
  installed: InstalledModel[]
  catalog: CatalogModel[]
  downloads: Download[]
  assignments: (ModelProfile & { role: string })[]
  embedding: { model: string; ready: boolean }
}

export interface VoiceStatus {
  transcription: { ok: boolean; problems: string[]; engine: string; loaded: boolean }
  speech: { ok: boolean; engine: string; voices: number }
  microphone: boolean
}
