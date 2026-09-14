import React, { useCallback, useEffect, useState } from 'react';
import { Card, List, Tag, Typography, Button, Empty, Space, Popconfirm, message } from 'antd';
import {
  DeleteOutlined, MessageOutlined, RightOutlined,
} from '@ant-design/icons';
import { useNavigate } from 'react-router-dom';
import { listSessions, fetchSession, removeSession, SessionSummary } from '../api/auth';
import { useChatStore, ChatSession } from '../store/chatStore';
import type { ChatMessage } from '../types';

const { Text } = Typography;

/**
 * 对话历史：从后端 /api/sessions 加载当前用户的会话（按角色已分离），
 * 「继续」拉取会话详情恢复进本地 store，「删除」同步后端。
 */
export const HistoryPage: React.FC = () => {
  const navigate = useNavigate();
  const [items, setItems] = useState<SessionSummary[]>([]);
  const [loading, setLoading] = useState(false);
  const loadRemoteSession = useChatStore(s => s.loadRemoteSession);
  const deleteLocalSession = useChatStore(s => s.deleteSession);

  const load = useCallback(async () => {
    setLoading(true);
    try {
      setItems(await listSessions());
    } catch (err) {
      message.error(err instanceof Error ? err.message : '加载历史失败');
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    void load();
  }, [load]);

  const handleContinue = async (id: string) => {
    try {
      const detail = await fetchSession(id);
      const session: ChatSession = {
        id: detail.id,
        title: detail.title,
        messages: (detail.messages as ChatMessage[]).map((m, i) => ({
          id: m.id ?? `h_${i}_${Date.now()}`,
          role: m.role,
          content: m.content,
          references: m.references,
          timestamp: m.timestamp ?? new Date().toISOString(),
        })),
        createdAt: detail.created_at,
        updatedAt: detail.updated_at,
      };
      loadRemoteSession(session);
      navigate('/');
    } catch (err) {
      message.error(err instanceof Error ? err.message : '打开会话失败');
    }
  };

  const handleDelete = async (id: string) => {
    try {
      await removeSession(id);
      deleteLocalSession(id);
      message.success('已删除');
      await load();
    } catch (err) {
      message.error(err instanceof Error ? err.message : '删除失败');
    }
  };

  if (!loading && items.length === 0) {
    return (
      <div className="history-container">
        <Card title="📋 对话历史">
          <Empty
            description="暂无历史记录"
            image={Empty.PRESENTED_IMAGE_SIMPLE}
          >
            <Button type="primary" onClick={() => navigate('/')}>
              开始新对话
            </Button>
          </Empty>
        </Card>
      </div>
    );
  }

  return (
    <div className="history-container">
      <Card title={`📋 对话历史（${items.length}）`} extra={
        <Button size="small" onClick={load} loading={loading}>刷新</Button>
      }>
        <List
          loading={loading}
          dataSource={items}
          renderItem={session => {
            const lastTime = new Date(session.updated_at).toLocaleString('zh-CN');
            const msgCount = session.message_count ?? 0;

            return (
              <List.Item
                actions={[
                  <Button
                    type="link"
                    icon={<RightOutlined />}
                    onClick={() => handleContinue(session.id)}
                  >
                    继续
                  </Button>,
                  <Popconfirm
                    title="删除此对话？"
                    onConfirm={() => handleDelete(session.id)}
                  >
                    <Button type="link" danger icon={<DeleteOutlined />} />
                  </Popconfirm>,
                ]}
              >
                <List.Item.Meta
                  avatar={<MessageOutlined style={{ fontSize: 20, color: 'var(--primary)' }} />}
                  title={
                    <Space>
                      <span style={{ fontWeight: 500 }}>{session.title}</span>
                      <Tag>{msgCount} 条消息</Tag>
                    </Space>
                  }
                  description={<Text type="secondary">{lastTime}</Text>}
                />
              </List.Item>
            );
          }}
        />
      </Card>
    </div>
  );
};
