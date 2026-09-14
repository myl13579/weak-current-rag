import React, { useEffect, useMemo, useState } from 'react';
import { Layout as AntLayout, Menu, Button, Drawer, Dropdown, Avatar, Space } from 'antd';
import {
  MessageOutlined, DatabaseOutlined, HistoryOutlined,
  MenuOutlined, SettingOutlined, UserOutlined, LogoutOutlined,
  KeyOutlined, IdcardOutlined,
} from '@ant-design/icons';
import { useNavigate, useLocation } from 'react-router-dom';
import { isAdmin as isCurrentUserAdmin, getCurrentUser, displayName } from '../auth/user';
import { logout, USER_UPDATED_EVENT } from '../api/auth';
import { useAvatarUrl } from '../hooks/useAvatarUrl';
import { ProfileModal } from './ProfileModal';

const { Sider, Content, Header } = AntLayout;

export const Layout: React.FC<{ children: React.ReactNode }> = ({ children }) => {
  const navigate = useNavigate();
  const location = useLocation();
  const [mobileMenuOpen, setMobileMenuOpen] = useState(false);
  const [profileOpen, setProfileOpen] = useState(false);
  // 用 state 承载而非每次渲染直读 localStorage：ProfileModal 更新资料后
  // 可通过 onUpdated 触发重读，顶栏昵称/头像才会即时刷新（P1-5）
  const [user, setUser] = useState(() => getCurrentUser());
  const avatarUrl = useAvatarUrl(user?.avatar_key);

  // 角色以服务端为权威：localStorage 可被任意编辑，而菜单/路由/知识库管理入口
  // 的显隐都读它。AuthGate 挂载时已用服务端资料覆盖缓存，这里只需在该缓存被
  // 刷新后同步顶栏，无需再发一次请求（代码审查缺陷 1）
  useEffect(() => {
    const sync = () => setUser(getCurrentUser());
    window.addEventListener(USER_UPDATED_EVENT, sync);
    return () => window.removeEventListener(USER_UPDATED_EVENT, sync);
  }, []);

  const menuItems = useMemo(() => {
    const base = [
      { key: '/', icon: <MessageOutlined />, label: '智能问答' },
      { key: '/knowledge', icon: <DatabaseOutlined />, label: '知识库' },
      { key: '/history', icon: <HistoryOutlined />, label: '历史记录' },
    ];
    if (isCurrentUserAdmin()) {
      base.push({ key: '/admin', icon: <SettingOutlined />, label: '管理控制台' });
    }
    return base;
  }, [user?.role]);

  const handleMenuClick = (key: string) => {
    navigate(key);
    setMobileMenuOpen(false);
  };

  const handleLogout = () => {
    logout(); // 同时清理 token 与本地用户信息
    navigate('/login', { replace: true });
  };

  const userMenuItems = user
    ? [
        // 显示名（昵称优先）+ 登录用户名 + 角色：三者都可见，
        // 避免把「昵称已改、用户名未变」误读成「修改没生效」
        {
          key: 'identity',
          icon: <UserOutlined />,
          label: `${displayName(user)}（${user.username} · ${user.role}）`,
          disabled: true,
        },
        { type: 'divider' as const },
        { key: 'profile', icon: <IdcardOutlined />, label: '修改昵称', onClick: () => setProfileOpen(true) },
        { key: 'password', icon: <KeyOutlined />, label: '修改密码', onClick: () => setProfileOpen(true) },
        { key: 'avatar', icon: <UserOutlined />, label: '上传头像', onClick: () => setProfileOpen(true) },
        { type: 'divider' as const },
        { key: 'logout', icon: <LogoutOutlined />, label: '退出登录', onClick: handleLogout },
      ]
    : [];

  const sidebar = (
    <>
      <div className="sidebar-header">
        ⚡ 弱电问答
      </div>
      <Menu
        mode="inline"
        selectedKeys={[
          // 选中匹配的菜单项（处理 /admin 子路径）
          ...menuItems
            .filter(m => location.pathname === m.key || (m.key !== '/' && location.pathname.startsWith(m.key)))
            .map(m => m.key),
        ]}
        items={menuItems}
        onClick={({ key }) => handleMenuClick(key)}
      />
    </>
  );

  return (
    <AntLayout style={{ minHeight: '100vh' }}>
      {/* 桌面端侧边栏 */}
      <Sider
        width={220}
        theme="light"
        className="desktop-sider"
        style={{
          borderRight: '1px solid var(--border-light)',
          background: '#fff',
        }}
      >
        {sidebar}
      </Sider>

      {/* 移动端顶部栏 */}
      <div className="mobile-header">
        <Button
          type="text"
          icon={<MenuOutlined />}
          onClick={() => setMobileMenuOpen(true)}
          size="large"
        />
        <span style={{ fontWeight: 600, fontSize: 16 }}>⚡ 弱电问答</span>
      </div>

      {/* 内容区 Header：用户菜单 */}
      <AntLayout>
        <Header
          className="app-header"
          style={{
            background: '#fff',
            borderBottom: '1px solid var(--border-light)',
            padding: '0 24px',
            display: 'flex',
            justifyContent: 'flex-end',
            alignItems: 'center',
          }}
        >
          {user ? (
            <Dropdown menu={{ items: userMenuItems }} placement="bottomRight">
              <Space style={{ cursor: 'pointer' }}>
                <Avatar size="small" src={avatarUrl ?? undefined} icon={<UserOutlined />} />
                {/* 显示名 = 昵称优先（见 auth/user.displayName）：此处若直接渲染
                    username，改昵称后顶栏不会变化，用户会误以为修改没生效 */}
                <span>{displayName(user)}</span>
                {isCurrentUserAdmin() && (
                  <span style={{ color: 'var(--primary)', fontSize: 12 }}>· admin</span>
                )}
              </Space>
            </Dropdown>
          ) : null}
        </Header>
        <Content style={{ padding: 24 }}>{children}</Content>
      </AntLayout>

      <Drawer
        title="⚡ 弱电问答"
        placement="left"
        onClose={() => setMobileMenuOpen(false)}
        open={mobileMenuOpen}
        width={220}
        styles={{ body: { padding: 0 } }}
      >
        {sidebar}
      </Drawer>

      <ProfileModal
        open={profileOpen}
        onClose={() => setProfileOpen(false)}
        onUpdated={() => setUser(getCurrentUser())}
      />
    </AntLayout>
  );
};