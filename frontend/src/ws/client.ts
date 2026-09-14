/**
 * WebSocket 对话客户端（M4）
 *
 * 协议见 docs/ws-protocol.md
 * - 认证：连接建立后发送 auth 帧（token 不进 URL，避免日志泄漏）
 * - 心跳：每 30s 发送 ping
 * - 重连：指数退避 + 抖动（1s → 2s → … → 30s 上限）
 * - wss：前端按页面协议自动选择 ws/wss，TLS 由反向代理终止
 */
import { getToken } from '../auth/token';
import type { IntentInfo, Reference } from '../types';

export interface AuthOkFrame {
  type: 'auth_ok';
  user: string;
  role: string;
}

/** 一轮结束帧 —— 字段与后端 `/api/chat/ask` 的 ChatAnswerResponse 同构 */
export interface DoneFrame {
  type: 'done';
  answer: string;
  references: Reference[];
  intent: IntentInfo | null;
  from_web: boolean;
  needs_clarification: boolean;
}

export type ServerFrame =
  | AuthOkFrame
  | { type: 'token'; data: string }
  | DoneFrame
  | { type: 'cancelled' }
  | { type: 'pong'; ts?: number }
  /** 致命：本轮/本连接不可继续（认证失败、空闲超时、生成失败） */
  | { type: 'error'; message: string }
  /** 非致命：单条帧被拒，连接与当前回答不受影响（空 query、限流等） */
  | { type: 'warn'; message: string };

export interface ChatSocketHandlers {
  onAuthOk?: (frame: AuthOkFrame) => void;
  onToken?: (text: string) => void;
  onDone?: (frame: DoneFrame) => void;
  onCancelled?: () => void;
  onError?: (message: string) => void;
  /** 非致命提示：调用方应只做提示，不要改动消息体 */
  onWarn?: (message: string) => void;
  /** 登录态失效（无 token / 服务端 4401）：上层应清理凭据并回到登录页 */
  onUnauthorized?: () => void;
  onOpen?: () => void;
  onClose?: () => void;
}

const HEARTBEAT_MS = 30_000;
const MAX_BACKOFF_MS = 30_000;
/** 服务端定义的「认证失败/过期」关闭码，见 docs/ws-protocol.md §4 */
const WS_CLOSE_UNAUTHORIZED = 4401;

function buildUrl(): string {
  const scheme = window.location.protocol === 'https:' ? 'wss' : 'ws';
  return `${scheme}://${window.location.host}/ws/chat`;
}

export class ChatSocket {
  private ws: WebSocket | null = null;
  private heartbeat: number | null = null;
  private reconnectTimer: number | null = null;
  private reconnectAttempt = 0;
  private manualClose = false;
  private queue: Array<Record<string, unknown>> = [];

  constructor(private readonly handlers: ChatSocketHandlers) {}

  connect(): void {
    const token = getToken();
    if (!token) {
      // 无凭据时重连必然失败，直接交由上层处理登录态
      this.handlers.onUnauthorized?.();
      return;
    }

    this.manualClose = false;
    const ws = new WebSocket(buildUrl());
    this.ws = ws;

    ws.onopen = () => {
      this.reconnectAttempt = 0;
      ws.send(JSON.stringify({ type: 'auth', token }));
      this.startHeartbeat();
      this.handlers.onOpen?.();
      const pending = this.queue.splice(0);
      pending.forEach(frame => ws.send(JSON.stringify(frame)));
    };

    ws.onmessage = event => {
      let frame: ServerFrame;
      try {
        frame = JSON.parse(event.data as string) as ServerFrame;
      } catch {
        return;
      }
      switch (frame.type) {
        case 'auth_ok':
          this.handlers.onAuthOk?.(frame);
          break;
        case 'token':
          this.handlers.onToken?.(frame.data);
          break;
        case 'done':
          this.handlers.onDone?.(frame);
          break;
        case 'cancelled':
          this.handlers.onCancelled?.();
          break;
        case 'error':
          this.handlers.onError?.(frame.message);
          break;
        case 'warn':
          this.handlers.onWarn?.(frame.message);
          break;
        case 'pong':
          break;
      }
    };

    ws.onclose = event => {
      this.stopHeartbeat();
      this.handlers.onClose?.();
      // 4401 = 认证失败/过期：凭据已失效，重连只会反复被拒（原实现会无限
      // 退避重连并把用户留在报错页面），改为停止重连并交由上层登出（P1-6）
      if (event.code === WS_CLOSE_UNAUTHORIZED) {
        this.manualClose = true;
        this.handlers.onUnauthorized?.();
        return;
      }
      if (!this.manualClose) this.scheduleReconnect();
    };

    ws.onerror = () => {
      /* 关闭事件随后触发，重连逻辑统一在 onclose 处理 */
    };
  }

  private scheduleReconnect(): void {
    if (this.reconnectTimer !== null) return;
    const base = Math.min(1000 * 2 ** this.reconnectAttempt, MAX_BACKOFF_MS);
    const jitter = Math.random() * 0.3 * base;
    this.reconnectAttempt += 1;
    this.reconnectTimer = window.setTimeout(() => {
      this.reconnectTimer = null;
      this.connect();
    }, base + jitter);
  }

  private startHeartbeat(): void {
    this.stopHeartbeat();
    this.heartbeat = window.setInterval(() => {
      this.send({ type: 'ping', ts: Date.now() });
    }, HEARTBEAT_MS);
  }

  private stopHeartbeat(): void {
    if (this.heartbeat !== null) {
      window.clearInterval(this.heartbeat);
      this.heartbeat = null;
    }
  }

  send(frame: Record<string, unknown>): void {
    if (this.ws && this.ws.readyState === WebSocket.OPEN) {
      this.ws.send(JSON.stringify(frame));
    } else {
      this.queue.push(frame);
    }
  }

  ask(query: string, role: string, sessionId?: string): void {
    this.send({ type: 'message', query, role, session_id: sessionId ?? null });
  }

  cancel(): void {
    this.send({ type: 'cancel' });
  }

  close(): void {
    this.manualClose = true;
    this.stopHeartbeat();
    if (this.reconnectTimer !== null) {
      window.clearTimeout(this.reconnectTimer);
      this.reconnectTimer = null;
    }
    this.ws?.close();
    this.ws = null;
  }
}
