import React, { useEffect, useState } from 'react';
import {
  Modal, Form, Input, Button, Tabs, message, Space, Upload, Avatar, Typography,
} from 'antd';
import { UserOutlined, CameraOutlined } from '@ant-design/icons';
import { getProfile, updateProfile, uploadAvatar } from '../api/auth';
import { getCurrentUser, setCurrentUser, CurrentUser } from '../auth/user';
import { useAvatarUrl } from '../hooks/useAvatarUrl';

const { Text } = Typography;

interface Props {
  open: boolean;
  onClose: () => void;
  /** 资料更新后通知外层重新读取本地用户信息（顶栏昵称/头像随之刷新） */
  onUpdated?: () => void;
}

/**
 * 个人资料弹窗：修改昵称 / 修改密码 / 上传头像。
 *
 * 头像展示：`/api/user/avatar` 需要鉴权头，故经 useAvatarUrl 拉 Blob 后以
 * objectURL 渲染（上传前该接口是「半实现」——只能上传、无法显示）。
 */
export const ProfileModal: React.FC<Props> = ({ open, onClose, onUpdated }) => {
  const [profile, setProfile] = useState<{ nickname?: string | null; avatar_key?: string | null } | null>(null);
  const [saving, setSaving] = useState(false);
  const [uploading, setUploading] = useState(false);
  const [profileForm] = Form.useForm();
  const [pwdForm] = Form.useForm();
  const avatarUrl = useAvatarUrl(profile?.avatar_key);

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

  /** 同步本地缓存。昵称与头像 key 必须由调用方传入服务端返回值 —— 组件内的
   *  profile 是本次渲染的旧快照，用它写回会让本地缓存落后于服务端（P1-5）。 */
  const refreshLocalUser = (
    next: { nickname?: string | null; avatar_key?: string | null },
  ) => {
    const cur = getCurrentUser();
    if (!cur) return;
    const merged: CurrentUser = {
      id: cur.id,
      username: cur.username,
      role: cur.role,
      nickname: next.nickname ?? cur.nickname,
      avatar_key: next.avatar_key ?? cur.avatar_key,
    };
    setCurrentUser(merged);
    onUpdated?.();
  };

  const handleNickname = async (values: { nickname?: string }) => {
    setSaving(true);
    try {
      const updated = await updateProfile({ nickname: values.nickname });
      setProfile(updated);
      refreshLocalUser(updated);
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
      const { avatar_key } = await uploadAvatar(file);
      // 同步刷新 profile 与本地缓存：avatar_key 变化会驱动 useAvatarUrl 重新拉取，
      // 否则上传成功但界面仍是旧头像（或一直为空）
      setProfile(prev => ({ ...prev, avatar_key }));
      refreshLocalUser({ avatar_key });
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
                  <Avatar size={56} src={avatarUrl ?? undefined} icon={<UserOutlined />} />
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
                  <Form.Item label="登录用户名">
                    <Input value={getCurrentUser()?.username ?? ''} disabled />
                    <Text type="secondary" style={{ fontSize: 12 }}>
                      登录用户名是登录标识，不可修改；下方昵称才是界面显示名。
                    </Text>
                  </Form.Item>
                  <Form.Item
                    name="nickname"
                    label="昵称"
                    extra="昵称会显示在页面右上角与下拉菜单中，改完即生效。"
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
