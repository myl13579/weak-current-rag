import React, { useEffect, useState } from 'react';
import {
  Modal, Form, Input, Button, Tabs, message, Space, Upload, Avatar, Typography,
} from 'antd';
import { UserOutlined, CameraOutlined } from '@ant-design/icons';
import { getProfile, updateProfile, uploadAvatar } from '../api/auth';
import { getCurrentUser, setCurrentUser, CurrentUser } from '../auth/user';

const { Text } = Typography;

interface Props {
  open: boolean;
  onClose: () => void;
}

/**
 * 个人资料弹窗：修改昵称 / 修改密码 / 上传头像。
 * 后端接口早已存在（GET/PUT /api/user/profile、POST /api/user/avatar），
 * 此前前端未提供入口，本组件补齐 UI。
 */
export const ProfileModal: React.FC<Props> = ({ open, onClose }) => {
  const [profile, setProfile] = useState<{ nickname?: string | null } | null>(null);
  const [saving, setSaving] = useState(false);
  const [uploading, setUploading] = useState(false);
  const [profileForm] = Form.useForm();
  const [pwdForm] = Form.useForm();

  const load = async () => {
    try {
      const p = await getProfile();
      setProfile(p);
      profileForm.setFieldsValue({ nickname: p.nickname ?? '' });
    } catch {
      message.error('加载个人资料失败');
    }
  };

  useEffect(() => {
    if (open) {
      load();
      pwdForm.resetFields();
    }
  }, [open]);

  /** 同步本地缓存。昵称必须由调用方传入服务端返回值 —— 组件内的 profile
   *  是本次渲染的旧快照，用它写回会让本地缓存落后于服务端（P1-5）。 */
  const refreshLocalUser = (nickname: string | null | undefined) => {
    const cur = getCurrentUser();
    if (!cur) return;
    const next: CurrentUser = {
      id: cur.id,
      username: cur.username,
      role: cur.role,
      nickname: nickname ?? cur.nickname,
    };
    setCurrentUser(next);
  };

  const handleNickname = async (values: { nickname?: string }) => {
    setSaving(true);
    try {
      const updated = await updateProfile({ nickname: values.nickname });
      setProfile(updated);
      refreshLocalUser(updated.nickname);
      message.success('昵称已更新');
    } catch (err) {
      message.error(err instanceof Error ? err.message : '更新失败');
    } finally {
      setSaving(false);
    }
  };

  const handlePassword = async (values: { password: string }) => {
    setSaving(true);
    try {
      await updateProfile({ password: values.password });
      pwdForm.resetFields();
      message.success('密码已修改');
    } catch (err) {
      message.error(err instanceof Error ? err.message : '修改失败');
    } finally {
      setSaving(false);
    }
  };

  const handleAvatar = async (file: File) => {
    setUploading(true);
    try {
      await uploadAvatar(file);
      message.success('头像已上传');
    } catch (err) {
      message.error(err instanceof Error ? err.message : '头像上传失败');
    } finally {
      setUploading(false);
    }
    return false; // 阻止 antd 默认上传
  };

  return (
    <Modal
      title="个人资料"
      open={open}
      onCancel={onClose}
      footer={null}
      width={440}
      destroyOnClose
    >
      <Tabs
        items={[
          {
            key: 'profile',
            label: '基本资料',
            children: (
              <Space direction="vertical" style={{ width: '100%' }} size="middle">
                <div style={{ display: 'flex', alignItems: 'center', gap: 16 }}>
                  <Avatar size={56} icon={<UserOutlined />} />
                  <Upload
                    showUploadList={false}
                    beforeUpload={handleAvatar as unknown as (f: File) => boolean}
                    disabled={uploading}
                  >
                    <Button icon={<CameraOutlined />} loading={uploading}>
                      上传头像
                    </Button>
                  </Upload>
                  <Text type="secondary" style={{ fontSize: 12 }}>
                    支持 jpg / png / webp，≤ 2MB
                  </Text>
                </div>
                <Form
                  form={profileForm}
                  layout="vertical"
                  onFinish={handleNickname}
                  requiredMark={false}
                >
                  <Form.Item
                    name="nickname"
                    label="昵称"
                    rules={[
                      { required: true, message: '请输入昵称' },
                      { max: 64, message: '昵称最长 64 个字符' },
                    ]}
                  >
                    <Input placeholder="昵称" />
                  </Form.Item>
                  <Button type="primary" htmlType="submit" loading={saving} block>
                    保存昵称
                  </Button>
                </Form>
              </Space>
            ),
          },
          {
            key: 'password',
            label: '修改密码',
            children: (
              <Form
                form={pwdForm}
                layout="vertical"
                onFinish={handlePassword}
                requiredMark={false}
              >
                <Form.Item
                  name="password"
                  label="新密码"
                  rules={[
                    { required: true, message: '请输入新密码' },
                    { min: 8, max: 64, message: '密码长度 8-64 个字符' },
                  ]}
                >
                  <Input.Password placeholder="新密码（至少 8 位）" autoComplete="new-password" />
                </Form.Item>
                <Form.Item
                  name="confirm"
                  label="确认新密码"
                  dependencies={['password']}
                  rules={[
                    { required: true, message: '请再次输入新密码' },
                    ({ getFieldValue }) => ({
                      validator(_, value) {
                        if (!value || getFieldValue('password') === value) {
                          return Promise.resolve();
                        }
                        return Promise.reject(new Error('两次输入的密码不一致'));
                      },
                    }),
                  ]}
                >
                  <Input.Password placeholder="再次输入新密码" autoComplete="new-password" />
                </Form.Item>
                <Button type="primary" htmlType="submit" loading={saving} block>
                  修改密码
                </Button>
              </Form>
            ),
          },
        ]}
      />
    </Modal>
  );
};
