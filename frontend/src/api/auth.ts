/**
 * 认证 / 个人资料 / 会话 REST 客户端（M5）
 *
 * 鉴权头、解包与 401 处理统一由 `api/http.ts` 提供，业务组件不直接接触 token。
 */
import { clearToken, setToken } from '../auth/token';
import { clearCurrentUser } from '../auth/user';
import type { Reference } from '../types';
import { BASE, authHeaders, ensureOk, unwrap } from './http';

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

export async function login(username: string, password: string): Promise<AuthUser> {
  const resp = await fetch(`${BASE}/auth/login`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ username, password }),
  });
  // 此处的 401 是「账号密码错误」，不是会话过期，故不清登录态
  const data = await unwrap<AuthResponse>(resp, { credentialsCheck: true });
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
  const data = await unwrap<AuthResponse>(resp, { credentialsCheck: true });
  setToken(data.token);
  return data.user;
}

/** 清除登录态：token 与当前用户信息一并清理，避免残留半登录态 */
export function logout(): void {
  clearToken();
  clearCurrentUser();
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

/**
 * 拉取当前用户头像二进制（未设置头像时后端返回 404）。
 *
 * 不能用 `unwrap`（它会按 JSON 解析）；也不能把该接口直接写进 `<img src>`——
 * 浏览器不会为图片请求带上 Bearer 令牌，而把 token 放进 URL 会落进访问日志。
 * 状态码语义复用 `ensureOk`，与其它接口保持一致的 401 处理。
 */
export async function fetchAvatarBlob(): Promise<Blob> {
  const resp = await fetch(`${BASE}/user/avatar`, { headers: authHeaders() });
  await ensureOk(resp);
  return resp.blob();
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
