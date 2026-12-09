import { api } from './client';

export type TraceSource = 'live' | 'archived';
export type TraceScope = 'live' | 'archived' | 'all';

export interface TraceSessionItem {
  session_id: string;
  source: TraceSource;
  user_id: string;
  agent_id: string;
  agent_name: string;
  workspace_id: string;
  name: string;
  created_at: string | null;
  updated_at: string | null;
  deleted_at: string | null;
  deleted_by_username: string | null;
  message_count: number | null;
  tool_call_count: number | null;
  tool_error_count: number | null;
  status: 'active' | 'archived';
}

export interface TraceContentBlock {
  type: string;
  id?: string;
  text?: string;
  thinking?: string;
  hint?: unknown;
  name?: string;
  input?: string;
  output?: unknown;
  state?: string;
  source?: {
    type?: string;
    media_type?: string;
    url?: string;
    name?: string;
  };
  created_at?: string;
  finished_at?: string | null;
  [key: string]: unknown;
}

export interface TraceMessage {
  id: string;
  role: 'user' | 'assistant' | 'system';
  name: string;
  content: TraceContentBlock[];
  usage?: {
    input_tokens?: number;
    output_tokens?: number;
  } | null;
  created_at?: string;
  finished_at?: string | null;
  finished_reason?: string | null;
  error?: unknown;
}

export interface TraceSessionsPage {
  items: TraceSessionItem[];
  total: number;
  page: number;
  page_size: number;
}

export interface TraceMessagesPage {
  source: TraceSource;
  session: TraceSessionItem;
  messages: TraceMessage[];
  has_more: boolean;
  next_before: string | null;
}

export interface TraceToolStat {
  name: string;
  calls: number;
  errors: number;
  total_duration_ms: number;
  max_duration_ms: number;
}

export interface TraceSummary {
  source: TraceSource;
  message_count: number;
  tool_call_count: number;
  tool_error_count: number;
  prompt_tokens: number;
  completion_tokens: number;
  total_tokens: number;
  started_at: string | null;
  last_message_at: string | null;
  duration_seconds: number;
  tools: TraceToolStat[];
}

export interface TraceOperation {
  id: string;
  action: string;
  resource_type: string | null;
  resource_id: string | null;
  detail: Record<string, unknown> | null;
  session_id: string | null;
  correlation: 'session' | 'time_window';
  created_at: string;
}

export interface TraceOperations {
  items: TraceOperation[];
  total: number;
  truncated: boolean;
}

export interface TraceLangfuseLink {
  enabled: boolean;
  url: string | null;
}

export interface TraceSessionQuery {
  user_id: string;
  agent_id?: string;
  scope: TraceScope;
  from?: string;
  to?: string;
  page: number;
  page_size: number;
}

export async function fetchTraceSessions(params: TraceSessionQuery) {
  const { data } = await api.get<TraceSessionsPage>(
    '/api/admin/traces/sessions',
    { params },
  );
  return data;
}

export async function fetchTraceMessages(
  sessionId: string,
  params: {
    user_id: string;
    agent_id?: string;
    before?: string;
    limit?: number;
  },
) {
  const { data } = await api.get<TraceMessagesPage>(
    `/api/admin/traces/sessions/${sessionId}/messages`,
    { params },
  );
  return data;
}

export async function fetchTraceOperations(
  sessionId: string,
  params: { user_id: string; agent_id?: string },
) {
  const { data } = await api.get<TraceOperations>(
    `/api/admin/traces/sessions/${sessionId}/operations`,
    { params },
  );
  return data;
}

export async function fetchTraceSummary(
  sessionId: string,
  params: { user_id: string; agent_id?: string },
) {
  const { data } = await api.get<TraceSummary>(
    `/api/admin/traces/sessions/${sessionId}/summary`,
    { params },
  );
  return data;
}

export async function fetchLangfuseLink(
  sessionId: string,
): Promise<TraceLangfuseLink> {
  const { data } = await api.get<TraceLangfuseLink>(
    '/api/admin/traces/langfuse-link',
    { params: { session_id: sessionId } },
  );
  return data;
}
