/**
 * 认证 / 个人资料 / 会话 REST 客户端（M5）
 *
 * 统一在此处注入 Authorization 头，业务组件不直接接触 token。
 */
import { clearToken, getToken, setToken } from '../auth/token';
import type { Reference } from '../types';

const BASE = '/api';

export interface AuthUser {
  id: string;
  username: string;
  role: 'admin' | 'user' | string;
  nickname?: string | null;
  avatar_key?: string | null;
}

interface AuthResponse {
  token: string;
  user: AuthUser;
}

/**
 * 会话消息：后端按 `list[dict]` 原样存取，结构由写入方决定，
 * 因此这里按可选字段声明，读取方需自行兜底（收紧为强类型属 P3-5 范围）。
 */
export interface SessionMessage {
  id?: string;
  role: 'user' | 'assistant';
  content: string;
  references?: Reference[];
  timestamp?: string;
}

export interface SessionSummary {
  id: string;
  title: string;
  session_type: string;
  message_count: number;
  created_at: string;
  updated_at: string;
}

/** 会话详情：后端不回 `message_count`，故不继承 SessionSummary */
export interface SessionDetail {
  id: string;
  title: string;
  session_type: string;
  messages: SessionMessage[];
  created_at: string;
  updated_at: string;
}

export function authHeaders(): Record<string, string> {
  const token = getToken();
  return token ? { Authorization: `Bearer ${token}` } : {};
}

async function unwrap<T>(resp: Response): Promise<T> {
  if (!resp.ok) {
    let detail = `请求失败 (${resp.status})`;
    try {
      const body = (await resp.json()) as { detail?: string };
      if (body?.detail) detail = body.detail;
    } catch {
      /* 响应体非 JSON，保留默认信息 */
    }
    throw new Error(detail);
  }
  return (await resp.json()) as T;
}

export async function login(username: string, password: string): Promise<AuthUser> {
  const resp = await fetch(`${BASE}/auth/login`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ username, password }),
  });
  const data = await unwrap<AuthResponse>(resp);
  setToken(data.token);
  return data.user;
}

export async function register(
  username: string,
  password: string,
  nickname?: string,
): Promise<AuthUser> {
  const resp = await fetch(`${BASE}/auth/register`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ username, password, nickname }),
  });
  const data = await unwrap<AuthResponse>(resp);
  setToken(data.token);
  return data.user;
}

export function logout(): void {
  clearToken();
}

export async function getProfile(): Promise<AuthUser> {
  const resp = await fetch(`${BASE}/user/profile`, { headers: authHeaders() });
  return unwrap<AuthUser>(resp);
}

export async function updateProfile(patch: {
  nickname?: string;
  password?: string;
}): Promise<AuthUser> {
  const resp = await fetch(`${BASE}/user/profile`, {
    method: 'PUT',
    headers: { 'Content-Type': 'application/json', ...authHeaders() },
    body: JSON.stringify(patch),
  });
  return unwrap<AuthUser>(resp);
}

export async function uploadAvatar(file: File): Promise<{ avatar_key: string }> {
  const form = new FormData();
  form.append('file', file);
  const resp = await fetch(`${BASE}/user/avatar`, {
    method: 'POST',
    headers: { ...authHeaders() },
    body: form,
  });
  return unwrap<{ avatar_key: string }>(resp);
}

export async function listSessions(): Promise<SessionSummary[]> {
  const resp = await fetch(`${BASE}/sessions`, { headers: authHeaders() });
  const data = await unwrap<{ sessions: SessionSummary[] }>(resp);
  return data.sessions;
}

export async function fetchSession(id: string): Promise<SessionDetail> {
  const resp = await fetch(`${BASE}/sessions/${encodeURIComponent(id)}`, {
    headers: authHeaders(),
  });
  return unwrap<SessionDetail>(resp);
}

export async function saveSession(payload: {
  id: string;
  title: string;
  messages: unknown[];
}): Promise<void> {
  const resp = await fetch(`${BASE}/sessions`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json', ...authHeaders() },
    body: JSON.stringify(payload),
  });
  await unwrap<{ status: string; id: string }>(resp);
}

export async function removeSession(id: string): Promise<void> {
  const resp = await fetch(`${BASE}/sessions/${encodeURIComponent(id)}`, {
    method: 'DELETE',
    headers: authHeaders(),
  });
  await unwrap<{ status: string; id: string }>(resp);
}
