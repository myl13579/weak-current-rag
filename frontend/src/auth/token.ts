/**
 * Access token 存储（单一来源）。
 *
 * 说明：M5 之前由 WebSocket 客户端临时托管；现抽为独立模块，
 * 供 REST 客户端（api/*）与 WebSocket 客户端共用。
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
