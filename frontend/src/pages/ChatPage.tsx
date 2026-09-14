import React, { useState, useRef, useEffect, useMemo } from 'react';
import { Input, Button, Card, Space, Tag, Select, Typography, Tooltip } from 'antd';
import {
  SendOutlined, UserOutlined, RobotOutlined, DeleteOutlined, StopOutlined,
} from '@ant-design/icons';
import { marked } from 'marked';
import DOMPurify from 'dompurify';
import { useChatStream } from '../hooks/useChatStream';
import type { UserRole } from '../types';

const { TextArea } = Input;
const { Text } = Typography;

const roleOptions: { value: UserRole; label: string; emoji: string }[] = [
  { value: 'user', label: '普通用户', emoji: '👤' },
  { value: 'engineer', label: '施工/安装', emoji: '🔧' },
  { value: 'designer', label: '设计工程师', emoji: '📐' },
  { value: 'manager', label: '项目管理', emoji: '📊' },
];

/** 将 Markdown 渲染为 HTML，并做 XSS 消毒（H1 修复：防存储型 XSS） */
function renderMarkdown(text: string): string {
  if (!text) return '';
  try {
    const raw = marked.parse(text, { breaks: true }) as string;
    // DOMPurify 默认白名单：剥离 <script>/onerror 等事件属性与危险标签
    return DOMPurify.sanitize(raw);
  } catch {
    return text;
  }
}

/** "思考中" 动画组件 */
const ThinkingDots: React.FC = () => (
  <div className="thinking-dots">
    <span /><span /><span />
  </div>
);

export const ChatPage: React.FC = () => {
  const {
    messages, loading, role, setRole, sendMessage, cancel, clearMessages,
    sessions, activeSessionId, switchSession, createSession,
  } = useChatStream();
  const [input, setInput] = useState('');
  const bottomRef = useRef<HTMLDivElement>(null);

  // 进入页面时自动创建新会话
  useEffect(() => {
    if (!activeSessionId && sessions.length === 0) {
      createSession();
    }
  }, []);

  // 自动滚动到底部
  useEffect(() => {
    const timer = setTimeout(() => {
      bottomRef.current?.scrollIntoView({ behavior: 'smooth' });
    }, 50);
    return () => clearTimeout(timer);
  }, [messages]);

  const handleSend = () => {
    if (!input.trim() || loading) return;
    sendMessage(input);
    setInput('');
  };

  const handleKeyDown = (e: React.KeyboardEvent) => {
    if (e.key === 'Enter' && !e.shiftKey) {
      e.preventDefault();
      handleSend();
    }
  };

  const currentRole = useMemo(
    () => roleOptions.find(o => o.value === role),
    [role],
  );

  return (
    <div className="chat-container">
      <Card
        className="chat-card"
        title={
          <Space style={{ width: '100%', justifyContent: 'space-between' }}>
            <Space>
              <RobotOutlined style={{ fontSize: 20, color: 'var(--primary)' }} />
              <span style={{ fontWeight: 600 }}>弱电智能问答</span>
            </Space>
            <Space>
              <Select
                value={role}
                onChange={setRole}
                options={roleOptions.map(o => ({
                  value: o.value,
                  label: `${o.emoji} ${o.label}`,
                }))}
                style={{ width: 150 }}
                size="small"
              />
              {messages.length > 0 && (
                <Tooltip title="清空对话">
                  <Button
                    size="small"
                    icon={<DeleteOutlined />}
                    onClick={clearMessages}
                    type="text"
                  />
                </Tooltip>
              )}
            </Space>
          </Space>
        }
        styles={{ body: { padding: 0, display: 'flex', flexDirection: 'column', height: 'calc(100vh - 160px)' } }}
      >
        {/* 消息区域 */}
        <div className="messages-container">
          {messages.length === 0 && (
            <div className="empty-state">
              <RobotOutlined style={{ fontSize: 56, color: 'var(--primary)' }} />
              <h2>您好！我是弱电领域智能助手</h2>
              <p>您可以查询以下内容：</p>
              <div className="suggestion-chips">
                {[
                  { icon: '📋', text: '综合布线系统包含哪些子系统？' },
                  { icon: '📏', text: 'GB 50311 对水平线缆长度有何规定？' },
                  { icon: '🔌', text: '监控摄像头 PoE 供电距离限制？' },
                  { icon: '📐', text: '弱电桥架安装规范要求' },
                ].map((s, i) => (
                  <Tag
                    key={i}
                    className="suggestion-chip"
                    onClick={() => {
                      sendMessage(s.text);
                    }}
                  >
                    {s.icon} {s.text}
                  </Tag>
                ))}
              </div>
              <Text type="secondary" style={{ fontSize: 13, marginTop: 24, display: 'block' }}>
                当前角色：{currentRole?.emoji} {currentRole?.label}
              </Text>
            </div>
          )}

          {messages.map((msg, idx) => {
            const isLast = idx === messages.length - 1;
            const isStreaming = isLast && msg.role === 'assistant' && loading;

            return (
              <div
                key={msg.id}
                className={`message-item ${msg.role === 'user' ? 'message-user' : 'message-assistant'}`}
                style={{
                  justifyContent: msg.role === 'user' ? 'flex-end' : 'flex-start',
                }}
              >
                {msg.role === 'assistant' && (
                  <div className="avatar-col">
                    <div className="avatar assistant-avatar">
                      <RobotOutlined />
                    </div>
                  </div>
                )}

                <div
                  className={`bubble ${msg.role === 'user' ? 'bubble-user' : 'bubble-assistant'}`}
                >
                  {msg.role === 'assistant' && (
                    <Text style={{ fontSize: 12, color: 'var(--text-tertiary)', display: 'block', marginBottom: 4 }}>
                      助手
                    </Text>
                  )}

                  {msg.role === 'user' ? (
                    <span>{msg.content}</span>
                  ) : msg.content ? (
                    <div
                      className={`markdown-body ${isStreaming ? 'typing-cursor' : ''}`}
                      dangerouslySetInnerHTML={{ __html: renderMarkdown(msg.content) }}
                    />
                  ) : isStreaming ? (
                    <ThinkingDots />
                  ) : null}

                  {/* 引用标签 - 按文件去重，显示最高匹配度 */}
                  {msg.references && msg.references.length > 0 && (
                    <div className="references-bar">
                      {(() => {
                        // 按文件名分组，取最高分
                        const fileMap = new Map<string, { label: string; score: number }>();
                        for (const ref of msg.references) {
                          // 用文件名或引用 id 作去重键：source 只有 local/web 两种
                          // 语义值，不能再当唯一键使用（见代码审查 P1-1）
                          const key = ref.filename || ref.id;
                          const label = ref.filename
                            ? ref.filename.replace(/\.(md|docx|pdf|txt)$/i, '')
                            : ref.source === 'web'
                              ? '🌐 网络'
                              : '📄 知识库';
                          const existing = fileMap.get(key);
                          if (!existing || ref.score > existing.score) {
                            fileMap.set(key, { label, score: ref.score });
                          }
                        }
                        const unique = Array.from(fileMap.values());
                        return (
                          <>
                            <Text style={{ fontSize: 12, color: 'var(--text-tertiary)' }}>
                              参考来源（{unique.length} 个文件）· 数值为检索相关度
                            </Text>
                            <div style={{ marginTop: 4 }}>
                              {unique.slice(0, 4).map((item, ri) => {
                                const pct = Math.round(item.score * 100);
                                return (
                                  <Tooltip
                                    key={ri}
                                    title="检索相关度，非置信度；关键词与向量两路的分值量纲不同，不可直接比较"
                                  >
                                    <Tag className="ref-tag">
                                      {item.label}
                                      <span
                                        style={{
                                          color: 'var(--text-tertiary)',
                                          marginLeft: 4,
                                        }}
                                      >
                                        {pct}%
                                      </span>
                                    </Tag>
                                  </Tooltip>
                                );
                              })}
                              {unique.length > 4 && (
                                <Text style={{ fontSize: 11, color: 'var(--text-tertiary)' }}>
                                  +{unique.length - 4}
                                </Text>
                              )}
                            </div>
                          </>
                        );
                      })()}
                    </div>
                  )}
                </div>

                {msg.role === 'user' && (
                  <div className="avatar-col">
                    <div className="avatar user-avatar">
                      <UserOutlined />
                    </div>
                  </div>
                )}
              </div>
            );
          })}

          <div ref={bottomRef} />
        </div>

        {/* 输入区域 */}
        <div className="input-area">
          <div className="input-wrapper">
            <TextArea
              value={input}
              onChange={e => setInput(e.target.value)}
              onKeyDown={handleKeyDown}
              placeholder="请输入您的弱电技术问题... (Enter 发送, Shift+Enter 换行)"
              rows={2}
              disabled={loading}
              className="chat-textarea"
            />
            {loading ? (
              <Button
                danger
                icon={<StopOutlined />}
                onClick={cancel}
                className="send-btn"
              >
                停止
              </Button>
            ) : (
              <Button
                type="primary"
                icon={<SendOutlined />}
                onClick={handleSend}
                className="send-btn"
              >
                发送
              </Button>
            )}
          </div>
          <Text style={{ fontSize: 11, color: 'var(--text-tertiary)', textAlign: 'center', display: 'block', marginTop: 6 }}>
            AI 助手回答仅供参考，关键决策请核实原始规范文档
          </Text>
        </div>
      </Card>
    </div>
  );
};
