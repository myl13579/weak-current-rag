import { useCallback, useEffect, useRef } from 'react';
import { useChatStore } from '../store/chatStore';
import type { ChatMessage } from '../types';
import { ChatSocket } from '../ws/client';

/**
 * WebSocket 流式对话 Hook（M4）
 *
 * 连接生命周期与组件挂载绑定；对话状态放在 Zustand，切换页面不丢失。
 * 断线重连、心跳由 ChatSocket 内部负责。
 */
export function useChatStream() {
  const sessions = useChatStore(s => s.sessions);
  const activeSessionId = useChatStore(s => s.activeSessionId);
  const loading = useChatStore(s => s.loading);
  const role = useChatStore(s => s.role);
  const setRole = useChatStore(s => s.setRole);
  const createSession = useChatStore(s => s.createSession);
  const switchSession = useChatStore(s => s.switchSession);
  const deleteSession = useChatStore(s => s.deleteSession);
  const setLoading = useChatStore(s => s.setLoading);

  const socketRef = useRef<ChatSocket | null>(null);

  useEffect(() => {
    const socket = new ChatSocket({
      onToken: text => useChatStore.getState().appendToLastMessage(text),
      onDone: frame =>
        useChatStore
          .getState()
          .finalizeLastMessage(frame.answer, frame.references as ChatMessage['references']),
      onCancelled: () => useChatStore.getState().setLoading(false),
      onError: message => {
        const store = useChatStore.getState();
        store.finalizeLastMessage(`❌ ${message}`, []);
        store.setLoading(false);
      },
    });
    socketRef.current = socket;
    socket.connect();
    return () => {
      socket.close();
      socketRef.current = null;
    };
  }, []);

  const activeSession = activeSessionId
    ? sessions.find(s => s.id === activeSessionId) ?? null
    : null;

  const sendMessage = useCallback((content: string) => {
    const text = content.trim();
    const store = useChatStore.getState();
    if (!text || store.loading) return;

    if (!store.activeSessionId) store.createSession();
    store.addUserMessage(text);
    store.addAssistantPlaceholder();
    store.setLoading(true);
    socketRef.current?.ask(text, store.role);
  }, []);

  const cancel = useCallback(() => {
    socketRef.current?.cancel();
  }, []);

  const clearMessages = useCallback(() => {
    const id = useChatStore.getState().activeSessionId;
    if (id) useChatStore.getState().deleteSession(id);
  }, []);

  return {
    messages: activeSession?.messages ?? [],
    loading,
    role,
    setRole,
    sendMessage,
    cancel,
    clearMessages,
    // 会话管理
    sessions,
    activeSessionId,
    switchSession,
    deleteSession,
    createSession,
  };
}
