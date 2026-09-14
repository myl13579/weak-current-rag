import React, { useState } from 'react';
import { useNavigate } from 'react-router-dom';
import { Button, Card, Form, Input, Tabs, Typography, message } from 'antd';
import { LockOutlined, UserOutlined, CrownOutlined } from '@ant-design/icons';
import { login, register } from '../api/auth';
import { setCurrentUser } from '../auth/user';

const { Title, Text } = Typography;

interface FormValues {
  username: string;
  password: string;
  nickname?: string;
}

export const LoginPage: React.FC = () => {
  const [tab, setTab] = useState<'login' | 'register'>('login');
  const [loading, setLoading] = useState(false);
  const [form] = Form.useForm<FormValues>();
  const navigate = useNavigate();

  // 普通用户 / 注册
  const handleSubmit = async (values: FormValues) => {
    setLoading(true);
    try {
      const user =
        tab === 'login'
          ? await login(values.username, values.password)
          : await register(values.username, values.password, values.nickname);
      setCurrentUser({
        id: user.id,
        username: user.username,
        role: user.role,
        nickname: user.nickname,
        avatar_key: user.avatar_key,
      });
      message.success(tab === 'login' ? '登录成功' : '注册成功，已自动登录');
      navigate('/', { replace: true });
    } catch (err) {
      message.error(err instanceof Error ? err.message : '操作失败');
    } finally {
      setLoading(false);
    }
  };

  return (
    <div style={{ display: 'flex', justifyContent: 'center', paddingTop: 72 }}>
      <Card style={{ width: 380 }}>
        <Title level={4} style={{ textAlign: 'center', marginBottom: 4 }}>
          弱电智能问答
        </Title>
        <Text
          type="secondary"
          style={{ display: 'block', textAlign: 'center', marginBottom: 16 }}
        >
          请登录后使用
        </Text>

        <Tabs
          activeKey={tab}
          onChange={key => setTab(key as 'login' | 'register')}
          items={[
            { key: 'login', label: '登录' },
            { key: 'register', label: '注册' },
          ]}
        />

        <Form
          form={form}
          layout="vertical"
          onFinish={handleSubmit}
          requiredMark={false}
        >
          <Form.Item
            name="username"
            label="用户名"
            rules={[
              { required: true, message: '请输入用户名' },
              { min: 3, max: 64, message: '用户名长度 3-64 个字符' },
            ]}
          >
            <Input
              prefix={<UserOutlined />}
              placeholder="用户名"
              autoComplete="username"
            />
          </Form.Item>

          {tab === 'register' && (
            <Form.Item name="nickname" label="昵称" rules={[{ max: 64 }]}>
              <Input placeholder="可选，默认与用户名相同" />
            </Form.Item>
          )}

          <Form.Item
            name="password"
            label="密码"
            rules={[
              { required: true, message: '请输入密码' },
              { min: 8, max: 64, message: '密码长度 8-64 个字符' },
            ]}
          >
            <Input.Password
              prefix={<LockOutlined />}
              placeholder="密码（至少 8 位）"
              autoComplete={tab === 'login' ? 'current-password' : 'new-password'}
            />
          </Form.Item>

          <Button
            type="primary"
            htmlType="submit"
            block
            loading={loading}
          >
            {tab === 'login' ? '登录' : '注册并登录'}
          </Button>
        </Form>

        {/* 管理员登录入口：跳转到独立的管理员登录页 */}
        <div style={{ textAlign: 'center', marginTop: 16 }}>
          <Button
            type="link"
            size="small"
            icon={<CrownOutlined />}
            onClick={() => navigate('/admin/login')}
          >
            管理员登录
          </Button>
        </div>
      </Card>
    </div>
  );
};
