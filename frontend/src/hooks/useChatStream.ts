import { useCallback, useEffect, useRef } from 'react';
import { message } from 'antd';
import { saveSession } from '../api/auth';
import { handleUnauthorized } from '../api/http';
import { useChatStore } from '../store/chatStore';
import { ChatSocket } from '../ws/client';

/**
 * 把当前会话持久化到后端（F17 会话自动保存）。
 * best-effort：失败不打断对话，留待下次触发重试。
 */
function persistActiveSession(): void {
  const { sessions, activeSessionId } = useChatStore.getState();
  const session = activeSessionId
    ? sessions.find(s => s.id === activeSessionId)
    : null;
  if (!session) return;

  void saveSession({
    id: session.id,
    title: session.title,
    messages: session.messages,
  }).catch(() => undefined);
}

/**
 * WebSocket 流式对话 Hook（M4 / M5）
 *
 * 连接生命周期与组件挂载绑定；对话状态放在 Zustand，切换页面不丢失。
 * 断线重连、心跳由 ChatSocket 内部负责；一轮结束后自动持久化会话。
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
      onDone: frame => {
        const store = useChatStore.getState();
        store.finalizeLastMessage(frame.answer, frame.references);
        store.setLoading(false);
        persistActiveSession();
      },
      onCancelled: () => useChatStore.getState().setLoading(false),
      onWarn: warnText => {
        // 非致命提示（空 query / 限流 / 上一轮未结束）：只提示，不动消息体。
        // 原实现把这些也归入 error 分支，会把已流式输出的正文覆盖成错误文案。
        message.warning(warnText);
      },
      onUnauthorized: () => {
        // 登录态已失效：停止loading 并清理凭据回到登录页，避免用户停留在
        // 持续报错/反复重连的页面（代码审查 P1-6）
        useChatStore.getState().setLoading(false);
        handleUnauthorized();
      },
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

    // F20：把 session_id 传给后端，作为 checkpointer 的 thread_id 实现多轮记忆。
    // ensureActiveSession() 内部读实时状态：store 是本次调用开始时的快照，
    // 若在此处才新建会话，快照上的 activeSessionId 仍为 null，会把首轮问答
    // 打到一次性 thread 上、丢失首轮记忆。
    const sessionId = store.ensureActiveSession();
    store.addUserMessage(text);
    store.addAssistantPlaceholder();
    store.setLoading(true);
    socketRef.current?.ask(text, store.role, sessionId);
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
