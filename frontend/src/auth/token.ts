/**
 * Access token 存储（单一来源）。
 *
 * 说明：M5 之前由 WebSocket 客户端临时托管；现抽为独立模块，
 * 供 REST 客户端（api/*）与 WebSocket 客户端共用。
 *
 * 安全权衡（M3 缓解）：
 * - 当前存于 localStorage，理论上可被 XSS 窃取；但本项目已通过 dompurify
 *   消毒修复存储型 XSS（H1），切断了主泄露途径。
 * - token 短时效（默认 30min，见后端 access_token_expire_minutes），泄露窗口受限。
 * - 完整升级方案为 HttpOnly + Secure + SameSite Cookie（前后端认证通道需配套改造），
 *   留作后续增强；当前缓解可满足开发/内网部署。
 */

const TOKEN_KEY = 'wcr_token';

export function getToken(): string | null {
  return localStorage.getItem(TOKEN_KEY);
}

export function setToken(token: string): void {
  localStorage.setItem(TOKEN_KEY, token);
}

export function clearToken(): void {
  localStorage.removeItem(TOKEN_KEY);
}

export function isAuthenticated(): boolean {
  return Boolean(getToken());
}
