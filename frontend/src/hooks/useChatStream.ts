import { useCallback } from 'react';
import { useChatStore } from '../store/chatStore';

/**
 * SSE 流式对话 Hook
 * 使用 Zustand 全局状态，切换页面不丢失对话
 */
export function useChatStream() {
  const {
    sessions, activeSessionId, loading, role, setRole,
    createSession, switchSession, deleteSession,
    setLoading, addUserMessage, addAssistantPlaceholder,
    appendToLastMessage, finalizeLastMessage,
  } = useChatStore();

  const activeSession = activeSessionId
    ? sessions.find(s => s.id === activeSessionId) ?? null
    : null;

  const sendMessage = useCallback(async (content: string) => {
    if (!content.trim() || loading) return;

    // 如果没有活跃会话，自动创建一个
    let sessionId = activeSessionId;
    if (!sessionId) {
      sessionId = createSession();
    }

    useChatStore.getState().addUserMessage(content.trim());
    const assistantId = useChatStore.getState().addAssistantPlaceholder();
    setLoading(true);

    const params = new URLSearchParams({ query: content.trim(), role });
    const url = `/api/chat/stream?${params}`;

    try {
      const response = await fetch(url);
      if (!response.ok) throw new Error(`SSE error: ${response.status}`);
      if (!response.body) throw new Error('No response body');

      const reader = response.body.getReader();
      const decoder = new TextDecoder();
      let buffer = '';
      let fullContent = '';

      while (true) {
        const { done, value } = await reader.read();
        if (done) break;

        buffer += decoder.decode(value, { stream: true });
        const lines = buffer.split('\n');
        buffer = lines.pop() || '';

        for (const line of lines) {
          if (line.startsWith('data: ')) {
            try {
              const raw = JSON.parse(line.slice(6));
              if (raw.token !== undefined) {
                fullContent += raw.token;
                appendToLastMessage(raw.token);
              }
              if (raw.answer !== undefined) {
                fullContent = raw.answer;
                finalizeLastMessage(raw.answer, raw.references || []);
              }
            } catch {
              // 忽略解析错误
            }
          }
        }
      }
    } catch (err: unknown) {
      const errMsg = err instanceof Error ? err.message : '未知错误';
      finalizeLastMessage(
        `❌ 请求出错: ${errMsg}。请检查后端服务是否运行。`,
        [],
      );
    } finally {
      setLoading(false);
    }
  }, [activeSessionId, loading, role, createSession, setLoading]);

  const clearMessages = useCallback(() => {
    if (activeSessionId) {
      deleteSession(activeSessionId);
    }
  }, [activeSessionId, deleteSession]);

  return {
    messages: activeSession?.messages ?? [],
    loading,
    role,
    setRole,
    sendMessage,
    clearMessages,
    // 会话管理
    sessions,
    activeSessionId,
    switchSession,
    deleteSession,
    createSession,
  };
}
