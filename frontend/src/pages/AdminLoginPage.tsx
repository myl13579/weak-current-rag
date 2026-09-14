import React, { useEffect, useState } from 'react';
import { useNavigate } from 'react-router-dom';
import { Button, Card, Form, Input, Typography, message } from 'antd';
import { LockOutlined, UserOutlined, CrownOutlined, ArrowLeftOutlined } from '@ant-design/icons';
import { login, logout } from '../api/auth';
import { setCurrentUser, isAdmin } from '../auth/user';

const { Title, Text } = Typography;

/**
 * 管理员登录入口页（/admin/login）。
 * 与普通用户登录分离：仅接受管理员账号，成功后直接进入管理控制台（/admin）。
 */
export const AdminLoginPage: React.FC = () => {
  const [loading, setLoading] = useState(false);
  const [form] = Form.useForm<{ username: string; password: string }>();
  const navigate = useNavigate();

  // 已登录的管理员直接进后台，避免重复登录
  useEffect(() => {
    if (isAdmin()) {
      navigate('/admin', { replace: true });
    }
  }, [navigate]);

  const handleSubmit = async (values: { username: string; password: string }) => {
    setLoading(true);
    try {
      const user = await login(values.username, values.password);
      if (user.role !== 'admin') {
        // login() 已写入 token：非管理员必须立刻清理，否则会留下
        // 「isAuthenticated 为真但 getCurrentUser 为 null」的半登录态，
        // 用户既进不了后台、又看不到自己的账号信息（代码审查 P1-4）。
        logout();
        form.resetFields(['password']);
        message.error('该账号不是管理员，请使用普通用户登录', 4);
        return;
      }
      setCurrentUser({
        id: user.id,
        username: user.username,
        role: user.role,
        nickname: user.nickname,
        avatar_key: user.avatar_key,
      });
      message.success('管理员登录成功');
      navigate('/admin', { replace: true });
    } catch (err) {
      message.error(err instanceof Error ? err.message : '操作失败');
    } finally {
      setLoading(false);
    }
  };

  return (
    <div style={{ display: 'flex', justifyContent: 'center', paddingTop: 72 }}>
      <Card style={{ width: 380 }}>
        <div style={{ textAlign: 'center', marginBottom: 4 }}>
          <CrownOutlined style={{ color: '#d4a017', fontSize: 20 }} />
        </div>
        <Title level={4} style={{ textAlign: 'center', marginBottom: 4 }}>
          管理员登录
        </Title>
        <Text
          type="secondary"
          style={{ display: 'block', textAlign: 'center', marginBottom: 16 }}
        >
          仅限管理员账号，登录后进入管理控制台
        </Text>

        <Form
          form={form}
          layout="vertical"
          onFinish={handleSubmit}
          requiredMark={false}
        >
          <Form.Item
            name="username"
            label="管理员账号"
            rules={[
              { required: true, message: '请输入管理员账号' },
              { min: 3, max: 64, message: '账号长度 3-64 个字符' },
            ]}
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
          >
            <Input.Password
              prefix={<LockOutlined />}
              placeholder="管理员密码"
              autoComplete="current-password"
            />
          </Form.Item>

          <Button
            type="primary"
            htmlType="submit"
            block
            loading={loading}
            icon={<CrownOutlined />}
          >
            登录
          </Button>
        </Form>

        <div style={{ textAlign: 'center', marginTop: 16 }}>
          <Button
            type="link"
            size="small"
            icon={<ArrowLeftOutlined />}
            onClick={() => navigate('/login')}
          >
            返回用户登录
          </Button>
        </div>
      </Card>
    </div>
  );
};
