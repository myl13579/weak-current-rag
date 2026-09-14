/**
 * /admin 路由门卫的判定逻辑（纯函数，供 App.tsx 的 AuthGate 使用）。
 *
 * 单独成模块是为了可测试：门卫是安全相关逻辑，「登录后立即进 /admin」这类
 * 时序场景曾经出过回归（登录在会话内完成、不刷新页面时，门卫仍持有挂载时
 * 的旧角色状态，把合法管理员重定向回首页）。把状态机显式化后可以用数据
 * 直接驱动用例，而不必依赖浏览器环境。
 */

export type AdminGateDecision = 'render' | 'blank' | 'redirect-home';

export interface AdminGateState {
  /** 是否已登录（存在 token） */
  authed: boolean;
  /** 目标路径是否要求 admin 角色 */
  needsAdmin: boolean;
  /**
   * 服务端角色是否已确认。未确认时不能放行 /admin（防止篡改本地缓存后
   * 直接渲染管理界面），但也不能据此重定向——那会把「刚登录、确认还没
   * 返回」的合法管理员踢回首页。
   */
  roleChecked: boolean;
  /** 已确认（或回退到缓存）的用户角色 */
  role: string | null | undefined;
}

export function resolveAdminGate(state: AdminGateState): AdminGateDecision {
  if (!state.authed) return 'redirect-home';
  if (!state.needsAdmin) return 'render';
  if (!state.roleChecked) return 'blank';
  return state.role === 'admin' ? 'render' : 'redirect-home';
}
