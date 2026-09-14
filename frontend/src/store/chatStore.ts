import { create } from 'zustand';
import type { ChatMessage, UserRole } from '../types';

export interface ChatSession {
  id: string;
  title: string;
  messages: ChatMessage[];
  createdAt: string;
  updatedAt: string;
}

interface ChatStore {
  sessions: ChatSession[];
  activeSessionId: string | null;
  loading: boolean;
  role: UserRole;

  // 会话管理
  createSession: () => string;
  /** 返回当前活跃会话 id；不存在则新建。内部读实时状态，避免调用方用到过期快照。 */
  ensureActiveSession: () => string;
  switchSession: (id: string) => void;
  deleteSession: (id: string) => void;
  loadRemoteSession: (session: ChatSession) => void;

  // 当前会话操作
  setLoading: (v: boolean) => void;
  setRole: (role: UserRole) => void;
  appendToLastMessage: (token: string) => void;
  finalizeLastMessage: (content: string, refs: ChatMessage['references']) => void;
  addUserMessage: (content: string) => string;
  addAssistantPlaceholder: () => string;
}

function generateId(): string {
  return `${Date.now()}_${Math.random().toString(36).slice(2, 8)}`;
}

function truncateTitle(text: string): string {
  const cleaned = text.replace(/[#*【】\[\]]/g, '').trim();
  return cleaned.length > 30 ? cleaned.slice(0, 30) + '…' : cleaned;
}

export const useChatStore = create<ChatStore>((set, get) => ({
  sessions: [],
  activeSessionId: null,
  loading: false,
  role: 'user',

  createSession: () => {
    const id = generateId();
    const now = new Date().toISOString();
    const newSession: ChatSession = {
      id,
      title: '新对话',
      messages: [],
      createdAt: now,
      updatedAt: now,
    };
    set(state => ({
      sessions: [newSession, ...state.sessions],
      activeSessionId: id,
    }));
    return id;
  },

  ensureActiveSession: () => {
    const { activeSessionId, createSession: create } = get();
    return activeSessionId ?? create();
  },

  switchSession: (id: string) => {
    set({ activeSessionId: id });
  },

  deleteSession: (id: string) => {
    set(state => {
      const sessions = state.sessions.filter(s => s.id !== id);
      const activeSessionId = state.activeSessionId === id
        ? (sessions[0]?.id ?? null)
        : state.activeSessionId;
      return { sessions, activeSessionId };
    });
  },

  // 从后端载入历史会话（upsert 进本地并设为当前活跃），供「历史记录 → 继续」使用
  loadRemoteSession: (session: ChatSession) => {
    set(state => {
      const exists = state.sessions.some(s => s.id === session.id);
      const sessions = exists
        ? state.sessions.map(s => (s.id === session.id ? session : s))
        : [session, ...state.sessions];
      return { sessions, activeSessionId: session.id };
    });
  },

  setLoading: (loading: boolean) => set({ loading }),
  setRole: (role: UserRole) => set({ role }),

  addUserMessage: (content: string) => {
    const msg: ChatMessage = {
      id: generateId(),
      role: 'user',
      content,
      timestamp: new Date().toISOString(),
    };
    set(state => {
      const sessions = state.sessions.map(s =>
        s.id === state.activeSessionId
          ? {
              ...s,
              messages: [...s.messages, msg],
              updatedAt: new Date().toISOString(),
              title: s.messages.length === 0 ? truncateTitle(content) : s.title,
            }
          : s
      );
      return { sessions };
    });
    return msg.id;
  },

  addAssistantPlaceholder: () => {
    const id = generateId();
    const msg: ChatMessage = {
      id,
      role: 'assistant',
      content: '',
      timestamp: new Date().toISOString(),
    };
    set(state => {
      const sessions = state.sessions.map(s =>
        s.id === state.activeSessionId
          ? { ...s, messages: [...s.messages, msg], updatedAt: new Date().toISOString() }
          : s
      );
      return { sessions };
    });
    return id;
  },

  appendToLastMessage: (token: string) => {
    set(state => {
      const sessions = state.sessions.map(s => {
        if (s.id !== state.activeSessionId) return s;
        const msgs = [...s.messages];
        const last = msgs[msgs.length - 1];
        if (last && last.role === 'assistant') {
          msgs[msgs.length - 1] = { ...last, content: last.content + token };
        }
        return { ...s, messages: msgs };
      });
      return { sessions };
    });
  },

  finalizeLastMessage: (content: string, refs: ChatMessage['references']) => {
    set(state => {
      const sessions = state.sessions.map(s => {
        if (s.id !== state.activeSessionId) return s;
        const msgs = [...s.messages];
        const last = msgs[msgs.length - 1];
        if (last && last.role === 'assistant') {
          msgs[msgs.length - 1] = { ...last, content, references: refs };
        }
        return { ...s, messages: msgs, updatedAt: new Date().toISOString() };
      });
      return { sessions };
    });
  },
}));

/** 获取当前活跃会话的便捷 selector */
export function useActiveSession() {
  return useChatStore(state => {
    if (!state.activeSessionId) return null;
    return state.sessions.find(s => s.id === state.activeSessionId) ?? null;
  });
}
