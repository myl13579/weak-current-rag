/**
 * 认证 / 个人资料 / 会话 REST 客户端（M5）
 *
 * 鉴权头、解包与 401 处理统一由 `api/http.ts` 提供，业务组件不直接接触 token。
 */
import { clearToken, setToken } from '../auth/token';
import { clearCurrentUser, setCurrentUser } from '../auth/user';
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

/**
 * 本地用户缓存被服务端资料刷新后广播的事件。
 *
 * 让顶栏等组件在角色/昵称被权威值覆盖后同步更新，而无需各自再发一次
 * `/api/user/profile` 请求（页面加载只做一次校验）。
 */
export const USER_UPDATED_EVENT = 'wcr:user-updated';

/**
 * 用**服务端**资料覆盖本地用户缓存，返回最新用户（未登录或失败时返回 null）。
 *
 * 角色必须由服务端权威给出：本地缓存（localStorage）可被用户任意编辑，
 * 而所有前端权限显隐（知识库上传/删除入口、管理控制台菜单与路由）都读它。
 * 篡改缓存后界面会显示管理入口，虽然服务端仍会 403，但用户会看到不该看到的
 * 功能（代码审查「缺陷 1」）。故页面加载时以服务端值覆盖缓存。
 */
export async function refreshCurrentUser(): Promise<AuthUser | null> {
  let profile: AuthUser;
  try {
    profile = await getProfile();
  } catch {
    // 401 已由 http 层统一登出；其他错误保留现有缓存，不误清登录态
    return null;
  }

  setCurrentUser({
    id: profile.id,
    username: profile.username,
    role: profile.role,
    nickname: profile.nickname,
    avatar_key: profile.avatar_key,
  });
  // 广播放在 try 之外：通知失败不应把「刷新成功」变成 null
  if (typeof window !== 'undefined') {
    window.dispatchEvent(new Event(USER_UPDATED_EVENT));
  }
  return profile;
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
