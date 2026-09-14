/**
 * 当前登录用户信息（含角色），用于前端路由守卫与菜单渲染。
 *
 * 注意：前端的角色判断仅用于「界面显隐」；真正的授权边界在后端
 * （`require_role("admin")`），前端守卫不可作为安全依据。
 */

const USER_KEY = 'wcr_user';

export interface CurrentUser {
  id: string;
  username: string;
  role: string;
  nickname?: string | null;
  /** 头像对象 key；仅作「是否需要拉取头像」的判据，不直接用于渲染 URL */
  avatar_key?: string | null;
}

export function setCurrentUser(user: CurrentUser): void {
  localStorage.setItem(USER_KEY, JSON.stringify(user));
}

export function getCurrentUser(): CurrentUser | null {
  try {
    const raw = localStorage.getItem(USER_KEY);
    return raw ? (JSON.parse(raw) as CurrentUser) : null;
  } catch {
    return null;
  }
}

export function clearCurrentUser(): void {
  localStorage.removeItem(USER_KEY);
}

export function isAdmin(): boolean {
  return getCurrentUser()?.role === 'admin';
}
