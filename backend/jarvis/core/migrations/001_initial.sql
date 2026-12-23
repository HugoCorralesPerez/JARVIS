-- Esquema inicial de JARVIS. Fechas en ISO 8601 UTC; fechas de tareas en AAAA-MM-DD local.

CREATE TABLE settings (
  key TEXT PRIMARY KEY,
  value TEXT NOT NULL,
  updated_at TEXT NOT NULL
);

-- ───────────────────────────── Proyectos ─────────────────────────────
CREATE TABLE projects (
  id TEXT PRIMARY KEY,
  name TEXT NOT NULL,
  slug TEXT NOT NULL UNIQUE,
  description TEXT NOT NULL DEFAULT '',
  objectives TEXT NOT NULL DEFAULT '[]',
  status TEXT NOT NULL DEFAULT 'active' CHECK (status IN ('planning','active','paused','completed','archived')),
  priority TEXT NOT NULL DEFAULT 'medium' CHECK (priority IN ('low','medium','high','critical')),
  start_date TEXT,
  due_date TEXT,
  agents TEXT NOT NULL DEFAULT '[]',
  documentation TEXT NOT NULL DEFAULT '',
  results TEXT NOT NULL DEFAULT '',
  created_at TEXT NOT NULL,
  updated_at TEXT NOT NULL,
  completed_at TEXT
);

CREATE TABLE tasks (
  id TEXT PRIMARY KEY,
  project_id TEXT NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
  parent_id TEXT REFERENCES tasks(id) ON DELETE CASCADE,
  title TEXT NOT NULL,
  description TEXT NOT NULL DEFAULT '',
  status TEXT NOT NULL DEFAULT 'todo' CHECK (status IN ('backlog','todo','in_progress','review','blocked','done','cancelled')),
  priority TEXT NOT NULL DEFAULT 'medium' CHECK (priority IN ('low','medium','high','critical')),
  agent_id TEXT,
  start_date TEXT,
  due_date TEXT,
  estimate_hours REAL,
  position REAL NOT NULL DEFAULT 0,
  result TEXT NOT NULL DEFAULT '',
  last_run_id TEXT,
  created_at TEXT NOT NULL,
  updated_at TEXT NOT NULL,
  completed_at TEXT
);
CREATE INDEX idx_tasks_project ON tasks(project_id, status, position);
CREATE INDEX idx_tasks_due ON tasks(due_date) WHERE due_date IS NOT NULL;

CREATE TABLE task_dependencies (
  task_id TEXT NOT NULL REFERENCES tasks(id) ON DELETE CASCADE,
  depends_on TEXT NOT NULL REFERENCES tasks(id) ON DELETE CASCADE,
  PRIMARY KEY (task_id, depends_on),
  CHECK (task_id <> depends_on)
);

-- ─────────────────────────── Conversaciones ──────────────────────────
CREATE TABLE conversations (
  id TEXT PRIMARY KEY,
  title TEXT NOT NULL DEFAULT 'Nueva conversación',
  title_locked INTEGER NOT NULL DEFAULT 0,
  agent_id TEXT NOT NULL DEFAULT 'jarvis',
  project_id TEXT REFERENCES projects(id) ON DELETE SET NULL,
  private INTEGER NOT NULL DEFAULT 0,       -- 1: ni lee ni escribe memoria
  summary TEXT NOT NULL DEFAULT '',         -- resumen de lo que ya no cabe en contexto
  summary_until INTEGER NOT NULL DEFAULT 0, -- último messages.seq incluido en el resumen
  archived INTEGER NOT NULL DEFAULT 0,
  created_at TEXT NOT NULL,
  updated_at TEXT NOT NULL
);

CREATE TABLE messages (
  seq INTEGER PRIMARY KEY AUTOINCREMENT,
  id TEXT NOT NULL UNIQUE,
  conversation_id TEXT NOT NULL REFERENCES conversations(id) ON DELETE CASCADE,
  role TEXT NOT NULL CHECK (role IN ('user','assistant')),
  content TEXT NOT NULL DEFAULT '',
  agent_id TEXT,
  run_id TEXT,
  status TEXT NOT NULL DEFAULT 'complete' CHECK (status IN ('streaming','complete','error','cancelled')),
  meta TEXT NOT NULL DEFAULT '{}',          -- adjuntos, citas, modelo, latencia
  created_at TEXT NOT NULL
);
CREATE INDEX idx_messages_conv ON messages(conversation_id, seq);

-- ───────────────────────────── Ejecuciones ───────────────────────────
CREATE TABLE runs (
  id TEXT PRIMARY KEY,
  kind TEXT NOT NULL CHECK (kind IN ('chat','mission','agent')),
  title TEXT NOT NULL DEFAULT '',
  goal TEXT NOT NULL,
  agent_id TEXT NOT NULL DEFAULT 'jarvis',
  status TEXT NOT NULL CHECK (status IN ('queued','planning','awaiting_plan','running','waiting_approval','paused','completed','failed','cancelled')),
  status_reason TEXT NOT NULL DEFAULT '',
  project_id TEXT REFERENCES projects(id) ON DELETE SET NULL,
  project_task_id TEXT REFERENCES tasks(id) ON DELETE SET NULL,
  conversation_id TEXT REFERENCES conversations(id) ON DELETE SET NULL,
  automation_run_id TEXT,
  options TEXT NOT NULL DEFAULT '{}',
  plan TEXT NOT NULL DEFAULT 'null',
  budget TEXT NOT NULL DEFAULT '{}',
  usage TEXT NOT NULL DEFAULT '{}',
  result TEXT NOT NULL DEFAULT '',
  audit TEXT NOT NULL DEFAULT 'null',
  error TEXT,
  workspace TEXT NOT NULL DEFAULT '',
  created_at TEXT NOT NULL,
  started_at TEXT,
  finished_at TEXT,
  updated_at TEXT NOT NULL
);
CREATE INDEX idx_runs_status ON runs(status, created_at);
CREATE INDEX idx_runs_conv ON runs(conversation_id);
CREATE INDEX idx_runs_project ON runs(project_id, created_at);

CREATE TABLE run_tasks (
  id TEXT PRIMARY KEY,
  run_id TEXT NOT NULL REFERENCES runs(id) ON DELETE CASCADE,
  key TEXT NOT NULL,
  seq INTEGER NOT NULL,
  title TEXT NOT NULL,
  instructions TEXT NOT NULL,
  deliverable TEXT NOT NULL DEFAULT '',
  agent_id TEXT NOT NULL,
  depends_on TEXT NOT NULL DEFAULT '[]',
  status TEXT NOT NULL DEFAULT 'pending' CHECK (status IN ('pending','running','waiting_approval','auditing','completed','failed','skipped','cancelled')),
  attempts INTEGER NOT NULL DEFAULT 0,
  output TEXT NOT NULL DEFAULT '',
  audit TEXT NOT NULL DEFAULT 'null',
  error TEXT,
  state TEXT NOT NULL DEFAULT 'null',       -- transcripción reanudable del agente
  started_at TEXT,
  finished_at TEXT,
  UNIQUE (run_id, key)
);
CREATE INDEX idx_run_tasks ON run_tasks(run_id, seq);

CREATE TABLE run_steps (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  run_id TEXT NOT NULL REFERENCES runs(id) ON DELETE CASCADE,
  task_id TEXT,
  agent_id TEXT NOT NULL,
  type TEXT NOT NULL CHECK (type IN ('think','tool','decision','audit','note','error')),
  title TEXT NOT NULL,
  content TEXT NOT NULL DEFAULT '{}',
  duration_ms INTEGER,
  created_at TEXT NOT NULL
);
CREATE INDEX idx_run_steps ON run_steps(run_id, id);

CREATE TABLE agent_messages (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  run_id TEXT NOT NULL REFERENCES runs(id) ON DELETE CASCADE,
  task_id TEXT,
  from_agent TEXT NOT NULL,
  to_agent TEXT NOT NULL,
  kind TEXT NOT NULL CHECK (kind IN ('assignment','result','review_request','correction','approval','question','answer','report')),
  content TEXT NOT NULL,
  created_at TEXT NOT NULL
);
CREATE INDEX idx_agent_messages ON agent_messages(run_id, id);

CREATE TABLE artifacts (
  id TEXT PRIMARY KEY,
  run_id TEXT REFERENCES runs(id) ON DELETE SET NULL,
  task_id TEXT,
  project_id TEXT REFERENCES projects(id) ON DELETE SET NULL,
  agent_id TEXT NOT NULL DEFAULT '',
  title TEXT NOT NULL,
  path TEXT NOT NULL,                       -- relativa a data/workspaces
  kind TEXT NOT NULL,
  size INTEGER NOT NULL,
  sha256 TEXT NOT NULL,
  created_at TEXT NOT NULL,
  updated_at TEXT NOT NULL,
  UNIQUE (path)
);

-- ─────────────────────────────── Agentes ─────────────────────────────
CREATE TABLE agents (
  id TEXT PRIMARY KEY,
  name TEXT NOT NULL,
  role TEXT NOT NULL,
  description TEXT NOT NULL,
  instructions TEXT NOT NULL,
  capabilities TEXT NOT NULL DEFAULT '[]',
  tools TEXT NOT NULL DEFAULT '[]',
  max_level INTEGER NOT NULL DEFAULT 1 CHECK (max_level BETWEEN 0 AND 4),
  max_steps INTEGER NOT NULL DEFAULT 10,
  profile TEXT NOT NULL DEFAULT '{}',       -- modelo, temperatura… que sobrescriben los generales
  enabled INTEGER NOT NULL DEFAULT 1,
  builtin INTEGER NOT NULL DEFAULT 0,
  modified INTEGER NOT NULL DEFAULT 0,
  position INTEGER NOT NULL DEFAULT 100,
  created_at TEXT NOT NULL,
  updated_at TEXT NOT NULL
);

-- ────────────────────── Herramientas y permisos ──────────────────────
CREATE TABLE tool_calls (
  id TEXT PRIMARY KEY,
  run_id TEXT REFERENCES runs(id) ON DELETE CASCADE,
  task_id TEXT,
  agent_id TEXT NOT NULL,
  tool TEXT NOT NULL,
  level INTEGER NOT NULL,
  args TEXT NOT NULL,
  status TEXT NOT NULL CHECK (status IN ('running','ok','error','denied','interrupted')),
  result TEXT NOT NULL DEFAULT '',
  error TEXT,
  approval_id TEXT,
  duration_ms INTEGER,
  created_at TEXT NOT NULL
);
CREATE INDEX idx_tool_calls_run ON tool_calls(run_id, created_at);
CREATE INDEX idx_tool_calls_tool ON tool_calls(tool, created_at);

CREATE TABLE approvals (
  id TEXT PRIMARY KEY,
  kind TEXT NOT NULL DEFAULT 'tool' CHECK (kind IN ('tool','plan','automation')),
  run_id TEXT REFERENCES runs(id) ON DELETE CASCADE,
  task_id TEXT,
  automation_run_id TEXT,
  agent_id TEXT NOT NULL,
  tool TEXT NOT NULL,
  level INTEGER NOT NULL,
  title TEXT NOT NULL,
  reason TEXT NOT NULL DEFAULT '',
  args TEXT NOT NULL,
  args_hash TEXT NOT NULL,
  preview TEXT NOT NULL DEFAULT 'null',
  scopes TEXT NOT NULL DEFAULT '["once"]',
  status TEXT NOT NULL DEFAULT 'pending' CHECK (status IN ('pending','approved','denied','expired','cancelled')),
  scope TEXT,
  note TEXT NOT NULL DEFAULT '',
  created_at TEXT NOT NULL,
  expires_at TEXT NOT NULL,
  decided_at TEXT
);
CREATE INDEX idx_approvals_status ON approvals(status, created_at);

CREATE TABLE grants (
  id TEXT PRIMARY KEY,
  run_id TEXT REFERENCES runs(id) ON DELETE CASCADE,
  tool TEXT NOT NULL,
  target TEXT NOT NULL DEFAULT '*',         -- p. ej. dominio autorizado
  approval_id TEXT,
  created_at TEXT NOT NULL
);
CREATE INDEX idx_grants_run ON grants(run_id, tool);

-- ─────────────────────────────── Memoria ─────────────────────────────
CREATE TABLE memories (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  type TEXT NOT NULL CHECK (type IN ('episodic','semantic','project','preference')),
  subject TEXT NOT NULL DEFAULT '',         -- clave normalizada: permite detectar contradicciones
  content TEXT NOT NULL,
  project_id TEXT REFERENCES projects(id) ON DELETE CASCADE,
  importance INTEGER NOT NULL DEFAULT 5 CHECK (importance BETWEEN 1 AND 10),
  confidence REAL NOT NULL DEFAULT 0.7,
  sensitivity TEXT NOT NULL DEFAULT 'normal' CHECK (sensitivity IN ('normal','personal')),
  status TEXT NOT NULL DEFAULT 'active' CHECK (status IN ('proposed','active','superseded','conflict','expired')),
  stale INTEGER NOT NULL DEFAULT 0,
  superseded_by INTEGER REFERENCES memories(id) ON DELETE SET NULL,
  conflict_with INTEGER REFERENCES memories(id) ON DELETE SET NULL,
  valid_until TEXT,
  source_type TEXT NOT NULL CHECK (source_type IN ('user','conversation','run','document','system')),
  source_id TEXT,
  source_excerpt TEXT NOT NULL DEFAULT '',
  access_count INTEGER NOT NULL DEFAULT 0,
  last_accessed_at TEXT,
  confirmed_at TEXT,
  created_at TEXT NOT NULL,
  updated_at TEXT NOT NULL
);
CREATE INDEX idx_memories_status ON memories(status, type);
CREATE INDEX idx_memories_subject ON memories(subject) WHERE subject <> '';

CREATE VIRTUAL TABLE memories_fts USING fts5(
  content, subject, content='memories', content_rowid='id', tokenize='unicode61 remove_diacritics 2'
);
CREATE TRIGGER memories_ai AFTER INSERT ON memories BEGIN
  INSERT INTO memories_fts(rowid, content, subject) VALUES (new.id, new.content, new.subject);
END;
CREATE TRIGGER memories_ad AFTER DELETE ON memories BEGIN
  INSERT INTO memories_fts(memories_fts, rowid, content, subject) VALUES ('delete', old.id, old.content, old.subject);
END;
CREATE TRIGGER memories_au AFTER UPDATE OF content, subject ON memories BEGIN
  INSERT INTO memories_fts(memories_fts, rowid, content, subject) VALUES ('delete', old.id, old.content, old.subject);
  INSERT INTO memories_fts(rowid, content, subject) VALUES (new.id, new.content, new.subject);
END;

-- Al borrar, los términos desaparecen también del índice de texto (no solo se marcan).
INSERT INTO memories_fts(memories_fts, rank) VALUES ('secure-delete', 1);

CREATE TABLE memory_history (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  memory_id INTEGER NOT NULL REFERENCES memories(id) ON DELETE CASCADE,
  action TEXT NOT NULL,
  detail TEXT NOT NULL DEFAULT '',
  created_at TEXT NOT NULL
);

-- ───────────────────────────── Conocimiento ──────────────────────────
CREATE TABLE documents (
  id TEXT PRIMARY KEY,
  title TEXT NOT NULL,
  filename TEXT NOT NULL,
  folder TEXT NOT NULL DEFAULT '',
  project_id TEXT REFERENCES projects(id) ON DELETE SET NULL,
  conversation_id TEXT REFERENCES conversations(id) ON DELETE SET NULL,
  origin TEXT NOT NULL DEFAULT 'upload',    -- upload, inbox, chat, agent
  mime TEXT NOT NULL,
  size INTEGER NOT NULL,
  sha256 TEXT NOT NULL,
  path TEXT NOT NULL,                       -- relativa a data/documents
  status TEXT NOT NULL DEFAULT 'queued' CHECK (status IN ('queued','indexing','ready','partial','error')),
  error TEXT,
  pages INTEGER,
  chars INTEGER NOT NULL DEFAULT 0,
  created_at TEXT NOT NULL,
  updated_at TEXT NOT NULL
);
CREATE INDEX idx_documents_folder ON documents(folder);
CREATE INDEX idx_documents_project ON documents(project_id);
CREATE INDEX idx_documents_sha ON documents(sha256);

CREATE TABLE chunks (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  document_id TEXT NOT NULL REFERENCES documents(id) ON DELETE CASCADE,
  seq INTEGER NOT NULL,
  text TEXT NOT NULL,
  heading TEXT NOT NULL DEFAULT '',
  page INTEGER,
  embedded INTEGER NOT NULL DEFAULT 0
);
CREATE INDEX idx_chunks_doc ON chunks(document_id, seq);
CREATE INDEX idx_chunks_pending ON chunks(embedded) WHERE embedded = 0;

CREATE VIRTUAL TABLE chunks_fts USING fts5(
  text, heading, content='chunks', content_rowid='id', tokenize='unicode61 remove_diacritics 2'
);
CREATE TRIGGER chunks_ai AFTER INSERT ON chunks BEGIN
  INSERT INTO chunks_fts(rowid, text, heading) VALUES (new.id, new.text, new.heading);
END;
CREATE TRIGGER chunks_ad AFTER DELETE ON chunks BEGIN
  INSERT INTO chunks_fts(chunks_fts, rowid, text, heading) VALUES ('delete', old.id, old.text, old.heading);
END;

INSERT INTO chunks_fts(chunks_fts, rank) VALUES ('secure-delete', 1);

-- ─────────────────────────── Automatizaciones ────────────────────────
CREATE TABLE automations (
  id TEXT PRIMARY KEY,
  name TEXT NOT NULL,
  description TEXT NOT NULL DEFAULT '',
  enabled INTEGER NOT NULL DEFAULT 0,
  graph TEXT NOT NULL,
  project_id TEXT REFERENCES projects(id) ON DELETE SET NULL,
  authorizations TEXT NOT NULL DEFAULT '{}', -- nodo -> huella de la acción preautorizada
  max_runs_per_hour INTEGER NOT NULL DEFAULT 20,
  next_run_at TEXT,
  last_run_at TEXT,
  last_status TEXT,
  created_at TEXT NOT NULL,
  updated_at TEXT NOT NULL
);

CREATE TABLE automation_runs (
  id TEXT PRIMARY KEY,
  automation_id TEXT NOT NULL REFERENCES automations(id) ON DELETE CASCADE,
  status TEXT NOT NULL CHECK (status IN ('running','waiting_approval','completed','failed','cancelled')),
  trigger_type TEXT NOT NULL,
  payload TEXT NOT NULL DEFAULT '{}',
  graph TEXT NOT NULL,                      -- copia del flujo tal como se ejecutó
  depth INTEGER NOT NULL DEFAULT 0,         -- encadenamiento entre automatizaciones
  error TEXT,
  started_at TEXT NOT NULL,
  finished_at TEXT
);
CREATE INDEX idx_automation_runs ON automation_runs(automation_id, started_at);

CREATE TABLE automation_node_runs (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  automation_run_id TEXT NOT NULL REFERENCES automation_runs(id) ON DELETE CASCADE,
  node_id TEXT NOT NULL,
  status TEXT NOT NULL CHECK (status IN ('running','waiting_approval','ok','error','skipped')),
  attempt INTEGER NOT NULL DEFAULT 1,
  input TEXT NOT NULL DEFAULT 'null',
  output TEXT NOT NULL DEFAULT 'null',
  error TEXT,
  run_id TEXT,
  started_at TEXT NOT NULL,
  finished_at TEXT
);
CREATE INDEX idx_automation_node_runs ON automation_node_runs(automation_run_id, id);

-- ───────────────────── Observabilidad y avisos ───────────────────────
CREATE TABLE events (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  ts TEXT NOT NULL,
  type TEXT NOT NULL,
  category TEXT NOT NULL,
  level TEXT NOT NULL DEFAULT 'info' CHECK (level IN ('debug','info','warning','error')),
  actor TEXT NOT NULL DEFAULT 'system',
  message TEXT NOT NULL,
  data TEXT NOT NULL DEFAULT '{}',
  run_id TEXT,
  project_id TEXT
);
CREATE INDEX idx_events_category ON events(category, id);
CREATE INDEX idx_events_level ON events(level, id);
CREATE INDEX idx_events_run ON events(run_id, id) WHERE run_id IS NOT NULL;
CREATE INDEX idx_events_project ON events(project_id, id) WHERE project_id IS NOT NULL;

CREATE TABLE model_calls (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  ts TEXT NOT NULL,
  provider TEXT NOT NULL,
  model TEXT NOT NULL,
  role TEXT NOT NULL,
  run_id TEXT,
  prompt_tokens INTEGER NOT NULL DEFAULT 0,
  completion_tokens INTEGER NOT NULL DEFAULT 0,
  latency_ms INTEGER NOT NULL DEFAULT 0,
  first_token_ms INTEGER,
  load_ms INTEGER,
  status TEXT NOT NULL CHECK (status IN ('ok','error','cancelled')),
  error TEXT
);
CREATE INDEX idx_model_calls_ts ON model_calls(ts);

CREATE TABLE notifications (
  id TEXT PRIMARY KEY,
  title TEXT NOT NULL,
  body TEXT NOT NULL DEFAULT '',
  level TEXT NOT NULL DEFAULT 'info' CHECK (level IN ('info','success','warning','error')),
  link TEXT NOT NULL DEFAULT '',
  read INTEGER NOT NULL DEFAULT 0,
  created_at TEXT NOT NULL
);

CREATE TABLE voice_interactions (
  id TEXT PRIMARY KEY,
  kind TEXT NOT NULL CHECK (kind IN ('stt','tts')),
  text TEXT NOT NULL,
  engine TEXT NOT NULL,
  voice TEXT NOT NULL DEFAULT '',
  language TEXT NOT NULL DEFAULT '',
  audio_ms INTEGER,
  latency_ms INTEGER NOT NULL,
  conversation_id TEXT REFERENCES conversations(id) ON DELETE SET NULL,
  created_at TEXT NOT NULL
);
