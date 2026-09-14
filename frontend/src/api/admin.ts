/**
 * 管理员 REST 客户端：用户 / 行为监控 / 提示词 / 会话查看与摘要。
 *
 * 所有接口均要求 admin 角色，由后端 require_role("admin") 依赖强制；
 * 前端调用入口仅作辅助，实际失败将由后端返回 403。
 */
import { authHeaders } from './auth';

const BASE = '/api/admin';

export interface AdminUser {
  id: string;
  username: string;
  role: string;
  nickname?: string | null;
  created_at: string;
  session_count: number;
}

export interface BehaviorLog {
  id: number;
  user_id?: string | null;
  action: string;
  detail: Record<string, unknown>;
  ip?: string | null;
  created_at: string;
}

/** 提示词完整状态 —— `update` / `rollback` / `reset` 与列表元素同构 */
export interface PromptInfo {
  key: string;
  content: string;
  default_content?: string | null;
  version: number;
  updated_by?: string | null;
  updated_at?: string | null;
  is_overridden: boolean;
}

export interface PromptHistoryEntry {
  version: number;
  content: string;
  updated_by?: string | null;
  created_at: string;
}

export interface AdminConversationSummary {
  id: string;
  user_id: string | null;
  username?: string | null;
  title: string;
  session_type: string;
  message_count: number;
  created_at: string;
  updated_at: string;
}

export interface AdminConversationDetail extends AdminConversationSummary {
  /** 历史会话消息按 `list[dict]` 原样存取，字段不保证齐全 */
  messages: Array<{ role?: string; content?: string }>;
}

async function unwrap<T>(resp: Response): Promise<T> {
  if (!resp.ok) {
    let detail = `请求失败 (${resp.status})`;
    try {
      const body = (await resp.json()) as { detail?: string };
      if (body?.detail) detail = body.detail;
    } catch {
      /* 忽略非 JSON 响应 */
    }
    throw new Error(detail);
  }
  return (await resp.json()) as T;
}

// --------------------------- 用户 ---------------------------

export async function listUsers(): Promise<AdminUser[]> {
  const resp = await fetch(`${BASE}/users`, { headers: authHeaders() });
  const data = await unwrap<{ users: AdminUser[] }>(resp);
  return data.users;
}

// --------------------------- 行为监控 ---------------------------

export async function listBehaviorLogs(opts?: {
  limit?: number;
  user_id?: string;
}): Promise<BehaviorLog[]> {
  const params = new URLSearchParams();
  if (opts?.limit) params.set('limit', String(opts.limit));
  if (opts?.user_id) params.set('user_id', opts.user_id);
  const query = params.toString();
  const resp = await fetch(
    `${BASE}/behavior-logs${query ? `?${query}` : ''}`,
    { headers: authHeaders() },
  );
  const data = await unwrap<{ logs: BehaviorLog[] }>(resp);
  return data.logs;
}

// --------------------------- 提示词 ---------------------------

export async function listPrompts(): Promise<PromptInfo[]> {
  const resp = await fetch(`${BASE}/prompts`, { headers: authHeaders() });
  const data = await unwrap<{ prompts: PromptInfo[] }>(resp);
  return data.prompts;
}

export async function updatePrompt(key: string, content: string): Promise<PromptInfo> {
  const resp = await fetch(`${BASE}/prompts/${encodeURIComponent(key)}`, {
    method: 'PUT',
    headers: { 'Content-Type': 'application/json', ...authHeaders() },
    body: JSON.stringify({ content }),
  });
  return unwrap<PromptInfo>(resp);
}

export async function promptHistory(key: string, limit = 20): Promise<PromptHistoryEntry[]> {
  const resp = await fetch(
    `${BASE}/prompts/${encodeURIComponent(key)}/history?limit=${limit}`,
    { headers: authHeaders() },
  );
  const data = await unwrap<{ history: PromptHistoryEntry[] }>(resp);
  return data.history;
}

export async function rollbackPrompt(key: string, version: number): Promise<PromptInfo> {
  const resp = await fetch(`${BASE}/prompts/${encodeURIComponent(key)}/rollback`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json', ...authHeaders() },
    body: JSON.stringify({ version }),
  });
  return unwrap<PromptInfo>(resp);
}

export async function resetPrompt(key: string): Promise<PromptInfo> {
  const resp = await fetch(`${BASE}/prompts/${encodeURIComponent(key)}/reset`, {
    method: 'POST',
    headers: authHeaders(),
  });
  return unwrap<PromptInfo>(resp);
}

// --------------------------- 会话 ---------------------------

export async function listAdminConversations(opts?: {
  limit?: number;
  user_id?: string;
}): Promise<AdminConversationSummary[]> {
  const params = new URLSearchParams();
  if (opts?.limit) params.set('limit', String(opts.limit));
  if (opts?.user_id) params.set('user_id', opts.user_id);
  const query = params.toString();
  const resp = await fetch(
    `${BASE}/conversations${query ? `?${query}` : ''}`,
    { headers: authHeaders() },
  );
  const data = await unwrap<{ conversations: AdminConversationSummary[] }>(resp);
  return data.conversations;
}

export async function getAdminConversation(sessionId: string): Promise<AdminConversationDetail> {
  const resp = await fetch(
    `${BASE}/conversations/${encodeURIComponent(sessionId)}`,
    { headers: authHeaders() },
  );
  return unwrap<AdminConversationDetail>(resp);
}

export async function summarizeConversation(sessionId: string): Promise<string> {
  const resp = await fetch(
    `${BASE}/conversations/${encodeURIComponent(sessionId)}/summary`,
    { method: 'POST', headers: authHeaders() },
  );
  const data = await unwrap<{ session_id: string; summary: string }>(resp);
  return data.summary;
}
