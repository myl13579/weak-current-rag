/**
 * 管理员控制台：用户 / 行为日志 / 提示词 / 会话查看与摘要。
 *
 * 前端权限提示：本页面仅在路由层做 UI 防护，最终授权以后端 require_role("admin") 为准。
 */
import React, { useCallback, useEffect, useState } from 'react';
import {
  Alert,
  Button,
  Card,
  Drawer,
  Empty,
  Form,
  Input,
  InputNumber,
  Modal,
  Popconfirm,
  Space,
  Table,
  Tabs,
  Tag,
  Typography,
  message,
} from 'antd';
import type { ColumnsType } from 'antd/es/table';
import { ReloadOutlined, RollbackOutlined, UndoOutlined } from '@ant-design/icons';
import {
  AdminUser,
  BehaviorLog,
  PromptHistoryEntry,
  PromptInfo,
  AdminConversationSummary,
  AdminConversationDetail,
  listUsers,
  listBehaviorLogs,
  listPrompts,
  updatePrompt,
  promptHistory,
  rollbackPrompt,
  resetPrompt,
  listAdminConversations,
  getAdminConversation,
  summarizeConversation,
} from '../api/admin';

const { Title, Text, Paragraph } = Typography;

type TabKey = 'prompts' | 'users' | 'behavior' | 'conversations';

export const AdminPage: React.FC = () => {
  const [tab, setTab] = useState<TabKey>('prompts');
  return (
    <Card style={{ maxWidth: 1200, margin: '0 auto' }}>
      <Title level={4} style={{ marginTop: 0 }}>管理员控制台</Title>
      <Text type="secondary">
        本页仅 admin 角色可访问。所有读写操作均会落地到行为日志。
      </Text>
      <Tabs
        activeKey={tab}
        onChange={k => setTab(k as TabKey)}
        style={{ marginTop: 16 }}
        items={[
          { key: 'prompts', label: '提示词管理', children: <PromptsTab /> },
          { key: 'users', label: '用户信息', children: <UsersTab /> },
          { key: 'behavior', label: '行为监控', children: <BehaviorTab /> },
          { key: 'conversations', label: '对话查看与摘要', children: <ConversationsTab /> },
        ]}
      />
    </Card>
  );
};

// ============================================================
// 提示词管理
// ============================================================

const PromptsTab: React.FC = () => {
  const [prompts, setPrompts] = useState<PromptInfo[]>([]);
  const [loading, setLoading] = useState(false);
  const [editing, setEditing] = useState<PromptInfo | null>(null);
  const [history, setHistory] = useState<{
    key: string;
    items: PromptHistoryEntry[];
  } | null>(null);

  const load = useCallback(async () => {
    setLoading(true);
    try {
      setPrompts(await listPrompts());
    } catch (err) {
      message.error(err instanceof Error ? err.message : '加载失败');
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    void load();
  }, [load]);

  const handleSave = async (key: string, content: string) => {
    try {
      await updatePrompt(key, content);
      message.success('已保存（自动产生新版本）');
      setEditing(null);
      await load();
    } catch (err) {
      message.error(err instanceof Error ? err.message : '保存失败');
    }
  };

  const openHistory = async (key: string) => {
    try {
      const items = await promptHistory(key, 50);
      setHistory({ key, items });
    } catch (err) {
      message.error(err instanceof Error ? err.message : '加载历史失败');
    }
  };

  const handleRollback = async (key: string, version: number) => {
    try {
      await rollbackPrompt(key, version);
      message.success(`已回滚到 v${version}`);
      setHistory(null);
      await load();
    } catch (err) {
      message.error(err instanceof Error ? err.message : '回滚失败');
    }
  };

  const handleReset = async (key: string) => {
    try {
      await resetPrompt(key);
      message.success('已恢复默认值');
      await load();
    } catch (err) {
      message.error(err instanceof Error ? err.message : '重置失败');
    }
  };

  const columns: ColumnsType<PromptInfo> = [
    { title: 'Key', dataIndex: 'key', width: 220 },
    {
      title: '当前版本',
      dataIndex: 'version',
      width: 90,
      render: v => <Tag color="blue">v{v}</Tag>,
    },
    {
      title: '最近更新',
      dataIndex: 'updated_at',
      width: 180,
      render: v => (v ? new Date(v).toLocaleString() : '-'),
    },
    {
      title: '更新者',
      dataIndex: 'updated_by',
      width: 120,
      render: v => v || '系统',
    },
    {
      title: '状态',
      dataIndex: 'is_overridden',
      width: 100,
      render: v => (v ? <Tag color="green">已覆盖</Tag> : <Tag>默认值</Tag>),
    },
    {
      title: '操作',
      width: 280,
      render: (_, record) => (
        <Space>
          <Button size="small" onClick={() => setEditing(record)}>编辑</Button>
          <Button size="small" icon={<UndoOutlined />} onClick={() => openHistory(record.key)}>
            历史/回滚
          </Button>
          {record.is_overridden && (
            <Popconfirm
              title="确认恢复默认值？"
              onConfirm={() => handleReset(record.key)}
            >
              <Button size="small" danger>恢复默认</Button>
            </Popconfirm>
          )}
        </Space>
      ),
    },
  ];

  return (
    <>
      <Space style={{ marginBottom: 12 }}>
        <Button icon={<ReloadOutlined />} onClick={load} loading={loading}>
          刷新
        </Button>
        <Text type="secondary">共 {prompts.length} 条</Text>
      </Space>
      <Table
        rowKey="key"
        size="small"
        loading={loading}
        dataSource={prompts}
        columns={columns}
        pagination={false}
      />

      <PromptEditor
        prompt={editing}
        onClose={() => setEditing(null)}
        onSave={handleSave}
      />
      <PromptHistory
        data={history}
        onClose={() => setHistory(null)}
        onRollback={handleRollback}
      />
    </>
  );
};

const PromptEditor: React.FC<{
  prompt: PromptInfo | null;
  onClose: () => void;
  onSave: (key: string, content: string) => Promise<void>;
}> = ({ prompt, onClose, onSave }) => {
  const [form] = Form.useForm<{ content: string }>();
  const [saving, setSaving] = useState(false);

  useEffect(() => {
    form.setFieldsValue({ content: prompt?.content ?? '' });
  }, [prompt, form]);

  if (!prompt) return null;

  const submit = async () => {
    const values = await form.validateFields();
    setSaving(true);
    try {
      await onSave(prompt.key, values.content);
    } finally {
      setSaving(false);
    }
  };

  return (
    <Modal
      title={`编辑提示词：${prompt.key}`}
      open={!!prompt}
      onCancel={onClose}
      width={720}
      onOk={submit}
      confirmLoading={saving}
      okText="保存"
    >
      <Alert
        message="保存后将生成新版本，可在「历史/回滚」中回退。"
        type="info"
        showIcon
        style={{ marginBottom: 12 }}
      />
      <Form form={form} layout="vertical">
        <Form.Item
          name="content"
          label={`当前 v${prompt.version}（${prompt.content.length} 字符）`}
          rules={[{ required: true, message: '内容不能为空' }]}
        >
          <Input.TextArea rows={14} />
        </Form.Item>
      </Form>
    </Modal>
  );
};

const PromptHistory: React.FC<{
  data: { key: string; items: PromptHistoryEntry[] } | null;
  onClose: () => void;
  onRollback: (key: string, version: number) => Promise<void>;
}> = ({ data, onClose, onRollback }) => {
  if (!data) return null;
  return (
    <Drawer
      title={`${data.key} · 版本历史`}
      open={!!data}
      onClose={onClose}
      width={720}
    >
      <Alert
        message="回滚会基于选中版本生成一个新版本，而非物理删除后续版本——便于审计追溯。"
        type="warning"
        showIcon
        style={{ marginBottom: 16 }}
      />
      <Space direction="vertical" style={{ width: '100%' }} size="middle">
        {data.items.map(item => (
          <Card key={item.version} size="small" title={`v${item.version}`}>
            <Paragraph
              type="secondary"
              style={{ marginBottom: 8 }}
              copyable={false}
            >
              {new Date(item.created_at).toLocaleString()} · {item.updated_by || '系统'}
            </Paragraph>
            <pre
              style={{
                whiteSpace: 'pre-wrap',
                background: '#fafafa',
                padding: 8,
                borderRadius: 4,
                maxHeight: 200,
                overflow: 'auto',
                fontSize: 12,
              }}
            >
              {item.content}
            </pre>
            <Popconfirm
              title={`回滚到 v${item.version}？`}
              onConfirm={() => onRollback(data.key, item.version)}
            >
              <Button icon={<RollbackOutlined />} size="small">
                回滚到该版本
              </Button>
            </Popconfirm>
          </Card>
        ))}
      </Space>
    </Drawer>
  );
};

// ============================================================
// 用户信息
// ============================================================

const UsersTab: React.FC = () => {
  const [items, setItems] = useState<AdminUser[]>([]);
  const [loading, setLoading] = useState(false);

  const load = useCallback(async () => {
    setLoading(true);
    try {
      setItems(await listUsers());
    } catch (err) {
      message.error(err instanceof Error ? err.message : '加载失败');
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    void load();
  }, [load]);

  const columns: ColumnsType<AdminUser> = [
    { title: '用户名', dataIndex: 'username' },
    { title: '角色', dataIndex: 'role', width: 100, render: r => <Tag color={r === 'admin' ? 'red' : 'default'}>{r}</Tag> },
    { title: '昵称', dataIndex: 'nickname', render: v => v || '-' },
    { title: '会话数', dataIndex: 'session_count', width: 100, render: v => (v ?? 0) },
    {
      title: '注册时间',
      dataIndex: 'created_at',
      render: v => new Date(v).toLocaleString(),
    },
  ];

  return (
    <>
      <Space style={{ marginBottom: 12 }}>
        <Button icon={<ReloadOutlined />} onClick={load} loading={loading}>刷新</Button>
        <Text type="secondary">共 {items.length} 个用户</Text>
      </Space>
      <Table
        rowKey="id"
        size="small"
        loading={loading}
        dataSource={items}
        columns={columns}
        pagination={{ pageSize: 20 }}
      />
    </>
  );
};

// ============================================================
// 行为监控
// ============================================================

const BehaviorTab: React.FC = () => {
  const [items, setItems] = useState<BehaviorLog[]>([]);
  const [loading, setLoading] = useState(false);
  // 输入值与生效值分离：原先每敲一个字符就重新拉取整表，
  // 输入 10 位 user_id 会触发 10 次查询（代码审查 P2-14）
  const [userIdInput, setUserIdInput] = useState<string>('');
  const [userIdFilter, setUserIdFilter] = useState<string>('');
  const [limit, setLimit] = useState<number>(100);

  const load = useCallback(async () => {
    setLoading(true);
    try {
      const data = await listBehaviorLogs({
        limit,
        user_id: userIdFilter || undefined,
      });
      setItems(data);
    } catch (err) {
      message.error(err instanceof Error ? err.message : '加载失败');
    } finally {
      setLoading(false);
    }
  }, [limit, userIdFilter]);

  useEffect(() => {
    void load();
  }, [load]);

  const columns: ColumnsType<BehaviorLog> = [
    {
      title: '时间',
      dataIndex: 'created_at',
      width: 180,
      render: v => new Date(v).toLocaleString(),
    },
    { title: '用户', dataIndex: 'user_id', width: 140, render: v => v || '匿名' },
    { title: '动作', dataIndex: 'action', width: 180, render: a => <Tag>{a}</Tag> },
    { title: 'IP', dataIndex: 'ip', width: 130 },
    {
      title: '详情',
      dataIndex: 'detail',
      render: v => (
        <pre
          style={{
            margin: 0,
            fontSize: 12,
            maxWidth: 480,
            maxHeight: 64,
            overflow: 'auto',
          }}
        >
          {v ? JSON.stringify(v, null, 2) : '-'}
        </pre>
      ),
    },
  ];

  return (
    <>
      <Space style={{ marginBottom: 12 }} wrap>
        <Input
          placeholder="按用户 ID 过滤（回车生效）"
          value={userIdInput}
          onChange={e => setUserIdInput(e.target.value)}
          onPressEnter={() => setUserIdFilter(userIdInput.trim())}
          onBlur={() => setUserIdFilter(userIdInput.trim())}
          allowClear
          style={{ width: 240 }}
        />
        <InputNumber
          min={10}
          max={500}
          value={limit}
          onChange={v => setLimit(v ?? 100)}
          addonAfter="条"
        />
        <Button icon={<ReloadOutlined />} onClick={load} loading={loading}>
          刷新
        </Button>
        <Text type="secondary">共 {items.length} 条</Text>
      </Space>
      <Table
        rowKey="id"
        size="small"
        loading={loading}
        dataSource={items}
        columns={columns}
        pagination={{ pageSize: 20 }}
      />
    </>
  );
};

// ============================================================
// 对话查看与摘要
// ============================================================

const ConversationsTab: React.FC = () => {
  const [items, setItems] = useState<AdminConversationSummary[]>([]);
  const [loading, setLoading] = useState(false);
  // 同 BehaviorTab：输入值与生效值分离，避免逐字符拉取（P2-14）
  const [userIdInput, setUserIdInput] = useState<string>('');
  const [userIdFilter, setUserIdFilter] = useState<string>('');
  const [detail, setDetail] = useState<{
    session: AdminConversationDetail;
    summary: string | null;
  } | null>(null);
  const [summarizing, setSummarizing] = useState(false);

  const load = useCallback(async () => {
    setLoading(true);
    try {
      setItems(await listAdminConversations({ limit: 200, user_id: userIdFilter || undefined }));
    } catch (err) {
      message.error(err instanceof Error ? err.message : '加载失败');
    } finally {
      setLoading(false);
    }
  }, [userIdFilter]);

  useEffect(() => {
    void load();
  }, [load]);

  const openDetail = async (id: string) => {
    try {
      const session = await getAdminConversation(id);
      setDetail({ session, summary: null });
    } catch (err) {
      message.error(err instanceof Error ? err.message : '打开失败');
    }
  };

  const generateSummary = async (id: string) => {
    setSummarizing(true);
    try {
      const summary = await summarizeConversation(id);
      setDetail(prev => (prev ? { ...prev, summary } : prev));
      message.success('摘要已生成（仅返回，未落库）');
    } catch (err) {
      message.error(err instanceof Error ? err.message : '摘要失败');
    } finally {
      setSummarizing(false);
    }
  };

  const columns: ColumnsType<AdminConversationSummary> = [
    { title: '会话ID', dataIndex: 'id', width: 220, ellipsis: true },
    { title: '用户', dataIndex: 'user_id', width: 140 },
    { title: '标题', dataIndex: 'title', ellipsis: true },
    { title: '消息数', dataIndex: 'message_count', width: 90 },
    {
      title: '更新时间',
      dataIndex: 'updated_at',
      width: 180,
      render: v => new Date(v).toLocaleString(),
    },
    {
      title: '操作',
      width: 100,
      render: (_, record) => (
        <Button size="small" onClick={() => openDetail(record.id)}>
          查看
        </Button>
      ),
    },
  ];

  return (
    <>
      <Space style={{ marginBottom: 12 }} wrap>
        <Input
          placeholder="按用户 ID 过滤（回车生效）"
          value={userIdInput}
          onChange={e => setUserIdInput(e.target.value)}
          onPressEnter={() => setUserIdFilter(userIdInput.trim())}
          onBlur={() => setUserIdFilter(userIdInput.trim())}
          allowClear
          style={{ width: 240 }}
        />
        <Button icon={<ReloadOutlined />} onClick={load} loading={loading}>
          刷新
        </Button>
        <Text type="secondary">共 {items.length} 个会话</Text>
      </Space>
      <Table
        rowKey="id"
        size="small"
        loading={loading}
        dataSource={items}
        columns={columns}
        pagination={{ pageSize: 15 }}
      />

      <Modal
        title="会话详情"
        open={!!detail}
        onCancel={() => setDetail(null)}
        footer={null}
        width={760}
      >
        {detail && (
          <>
            <Space style={{ marginBottom: 12 }}>
              <Tag color="blue">用户 {detail.session.user_id}</Tag>
              <Tag>{detail.session.message_count} 条消息</Tag>
              <Button
                size="small"
                type="primary"
                loading={summarizing}
                onClick={() => generateSummary(detail.session.id)}
              >
                生成摘要
              </Button>
            </Space>
            {detail.summary && (
              <Alert
                message="LLM 摘要"
                description={
                  <div style={{ whiteSpace: 'pre-wrap' }}>{detail.summary}</div>
                }
                type="success"
                showIcon
                style={{ marginBottom: 12 }}
              />
            )}
            <div
              style={{
                maxHeight: 360,
                overflow: 'auto',
                background: '#fafafa',
                padding: 12,
                borderRadius: 4,
              }}
            >
              {detail.session.messages.length === 0 ? (
                <Empty description="无消息" />
              ) : (
                detail.session.messages.map((m, idx) => (
                  <div key={idx} style={{ marginBottom: 8 }}>
                    <Tag color={m.role === 'user' ? 'blue' : 'green'}>{m.role}</Tag>
                    <span>{m.content}</span>
                  </div>
                ))
              )}
            </div>
          </>
        )}
      </Modal>
    </>
  );
};
