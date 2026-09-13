import React, { useState } from 'react';
import { useNavigate } from 'react-router-dom';
import { Button, Card, Form, Input, Tabs, Typography, Divider, message, Space } from 'antd';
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
  const [userLoading, setUserLoading] = useState(false);
  const [adminLoading, setAdminLoading] = useState(false);
  const [userForm] = Form.useForm<FormValues>();
  const [adminForm] = Form.useForm<FormValues>();
  const navigate = useNavigate();

  // 普通用户 / 注册
  const handleUserSubmit = async (values: FormValues) => {
    setUserLoading(true);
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
      });
      message.success(tab === 'login' ? '登录成功' : '注册成功，已自动登录');
      navigate('/', { replace: true });
    } catch (err) {
      message.error(err instanceof Error ? err.message : '操作失败');
    } finally {
      setUserLoading(false);
    }
  };

  // 管理员登录入口 —— 走同一个 /api/auth/login，登录后校验角色
  const handleAdminSubmit = async (values: FormValues) => {
    setAdminLoading(true);
    try {
      const user = await login(values.username, values.password);
      if (user.role !== 'admin') {
        // 不删除该账号，但阻止进入管理端
        adminForm.resetFields(['password']);
        message.error(
          '该账号不是管理员，请使用上方"普通用户登录"',
          4
        );
        return;
      }
      setCurrentUser({
        id: user.id,
        username: user.username,
        role: user.role,
        nickname: user.nickname,
      });
      message.success('管理员登录成功');
      navigate('/', { replace: true });
    } catch (err) {
      message.error(err instanceof Error ? err.message : '操作失败');
    } finally {
      setAdminLoading(false);
    }
  };

  return (
    <div style={{ display: 'flex', justifyContent: 'center', paddingTop: 56 }}>
      <div style={{ width: 380 }}>
        {/* ===== 用户 / 注册卡片 ===== */}
        <Card>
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
            form={userForm}
            layout="vertical"
            onFinish={handleUserSubmit}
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
              loading={userLoading}
            >
              {tab === 'login' ? '登录' : '注册并登录'}
            </Button>
          </Form>
        </Card>

        {/* ===== 管理员登录入口 ===== */}
        <Divider plain style={{ margin: '20px 0 14px' }}>
          或
        </Divider>

        <Card size="small" style={{ background: '#fafafa' }}>
          <Space style={{ width: '100%', marginBottom: 12 }}>
            <CrownOutlined style={{ color: '#d4a017', fontSize: 16 }} />
            <Text strong style={{ fontSize: 14 }}>
              管理员登录入口
            </Text>
          </Space>
          <Form
            form={adminForm}
            layout="vertical"
            onFinish={handleAdminSubmit}
            requiredMark={false}
            size="middle"
          >
            <Form.Item
              name="username"
              label="管理员账号"
              rules={[
                { required: true, message: '请输入账号' },
                { min: 3, max: 64, message: '账号长度 3-64 个字符' },
              ]}
              style={{ marginBottom: 8 }}
            >
              <Input
                prefix={<UserOutlined />}
                placeholder="管理员账号"
                autoComplete="username"
              />
            </Form.Item>
            <Form.Item
              name="password"
              label="密码"
              rules={[
                { required: true, message: '请输入密码' },
                { min: 8, max: 64, message: '密码长度 8-64 个字符' },
              ]}
              style={{ marginBottom: 12 }}
            >
              <Input.Password
                prefix={<LockOutlined />}
                placeholder="管理员密码"
                autoComplete="current-password"
              />
            </Form.Item>
            <Button
              block
              icon={<CrownOutlined />}
              loading={adminLoading}
              htmlType="submit"
            >
              管理员登录
            </Button>
          </Form>
        </Card>

        <Text
          type="secondary"
          style={{
            display: 'block',
            textAlign: 'center',
            marginTop: 12,
            fontSize: 12,
          }}
        >
          非管理员请使用上方"登录" / "注册"
        </Text>
      </div>
    </div>
  );
};