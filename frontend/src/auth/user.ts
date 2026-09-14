/**
 * 当前登录用户信息（含角色），用于前端路由守卫与菜单渲染。
 *
 * 注意：前端的角色判断仅用于「界面显隐」；真正的授权边界在后端
 * （`require_role("admin")`），前端守卫不可作为安全依据。
 */

import { useChatStore } from '../store/chatStore';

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
  // 身份是会话状态的归属边界：登录/注册/资料刷新都会走这里，
  // 在此统一把会话 store 绑到当前账号（幂等，同账号不清空）
  useChatStore.getState().bindUser(user.id);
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
  // 登出同为 SPA 内跳转（不刷新页面），必须清空内存中的会话状态，
  // 否则下一个登录的账号会看到上一个账号的对话
  useChatStore.getState().bindUser(null);
}

export function isAdmin(): boolean {
  return getCurrentUser()?.role === 'admin';
}

/**
 * 界面显示名：优先昵称，未设置昵称时回退登录用户名。
 *
 * 登录用户名（username）是登录标识，产品上不可修改；昵称才是对外的显示名。
 * 顶栏等位置必须用本函数而非直接渲染 username——否则改昵称后界面毫无变化，
 * 用户会以为「修改成功但没生效」（缺陷报告 #1 的根因）。
 */
export function displayName(
  user: { nickname?: string | null; username: string } | null | undefined,
): string {
  if (!user) return '';
  return user.nickname?.trim() ? user.nickname.trim() : user.username;
}
