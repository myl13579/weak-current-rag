import React from 'react';
import { Card, List, Tag, Typography, Button, Empty, Space, Popconfirm } from 'antd';
import {
  DeleteOutlined, MessageOutlined, RightOutlined,
} from '@ant-design/icons';
import { useNavigate } from 'react-router-dom';
import { useChatStore } from '../store/chatStore';

const { Text } = Typography;

export const HistoryPage: React.FC = () => {
  const navigate = useNavigate();
  const sessions = useChatStore(s => s.sessions);
  const switchSession = useChatStore(s => s.switchSession);
  const deleteSession = useChatStore(s => s.deleteSession);

  if (sessions.length === 0) {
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
      <Card title={`📋 对话历史（${sessions.length}）`}>
        <List
          dataSource={sessions}
          renderItem={session => {
            const msgCount = session.messages.length;
            const lastTime = new Date(session.updatedAt).toLocaleString('zh-CN');

            return (
              <List.Item
                actions={[
                  <Button
                    type="link"
                    icon={<RightOutlined />}
                    onClick={() => {
                      switchSession(session.id);
                      navigate('/');
                    }}
                  >
                    继续
                  </Button>,
                  <Popconfirm
                    title="删除此对话？"
                    onConfirm={() => deleteSession(session.id)}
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
                  description={
                    <Space>
                      <Text type="secondary">{lastTime}</Text>
                      {session.messages.length > 0 && (
                        <Text type="secondary" ellipsis style={{ maxWidth: 300 }}>
                          {session.messages[session.messages.length - 1].content.slice(0, 60)}
                        </Text>
                      )}
                    </Space>
                  }
                />
              </List.Item>
            );
          }}
        />
      </Card>
    </div>
  );
};
