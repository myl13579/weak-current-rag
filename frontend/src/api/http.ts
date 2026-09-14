/**
 * REST 公共层：统一鉴权头、统一解包、统一 401 处理。
 *
 * 401 集中处理的必要性（代码审查 P1-6）：token 默认 30 分钟过期，过期后
 * 所有接口都会失败。若各调用点各自处理，用户只会看到零散报错而不会回到
 * 登录页，必须手动重新登录。
 *
 * 此前 `unwrap` 在 api/client.ts、api/auth.ts、api/admin.ts 各有一份完全相同的
 * 实现（P3-2），收敛到此处以便鉴权逻辑只有一处。
 */
import { clearToken, getToken } from '../auth/token';
import { clearCurrentUser } from '../auth/user';

export const BASE = '/api';

/** 登录态已失效（token 过期/无效），与普通业务错误区分开，便于调用方识别 */
export class UnauthorizedError extends Error {
  constructor(message = '登录已过期，请重新登录') {
    super(message);
    this.name = 'UnauthorizedError';
  }
}

/**
 * 权限不足（403）。单独成类型是为了让调用方能把「界面按本地缓存的角色显示了
 * 管理入口，但服务端不认」这种情况识别出来并收起入口，而不是只弹一句错误。
 */
export class ForbiddenError extends Error {
  constructor(message = '权限不足') {
    super(message);
    this.name = 'ForbiddenError';
  }
}

export function authHeaders(): Record<string, string> {
  const token = getToken();
  return token ? { Authorization: `Bearer ${token}` } : {};
}

/** 清除登录态并跳转登录页（已在登录页时只清凭据，避免重复跳转） */
export function handleUnauthorized(): void {
  clearToken();
  clearCurrentUser();
  if (typeof window === 'undefined') return;
  const { pathname } = window.location;
  if (pathname === '/login' || pathname.startsWith('/admin/login')) return;
  window.location.assign('/login');
}

/**
 * 校验响应状态：非 2xx 抛错（从响应体 detail 取可读信息，避免静默成功）。
 *
 * @param credentialsCheck 该端点是「校验凭据」的（登录/注册），其 401 表示
 *   账号密码错误而非会话过期，此时不得清登录态或跳转登录页。
 */
export async function ensureOk(
  resp: Response,
  options?: { credentialsCheck?: boolean },
): Promise<void> {
  if (resp.ok) return;

  if (resp.status === 401 && !options?.credentialsCheck) {
    handleUnauthorized();
    throw new UnauthorizedError();
  }

  if (resp.status === 403) {
    throw new ForbiddenError();
  }

  let detail = `请求失败 (${resp.status})`;
  try {
    const body = (await resp.json()) as { detail?: string };
    if (body?.detail) detail = body.detail;
  } catch {
    /* 响应体非 JSON，保留默认信息 */
  }
  throw new Error(detail);
}

/** 解包 JSON 出参：状态校验 + 解析。非 JSON 出参请直接用 `ensureOk`。 */
export async function unwrap<T>(
  resp: Response,
  options?: { credentialsCheck?: boolean },
): Promise<T> {
  await ensureOk(resp, options);
  return (await resp.json()) as T;
}
