import React, { useState } from 'react';
import { Layout as AntLayout, Menu, Button, Drawer } from 'antd';
import {
  MessageOutlined, DatabaseOutlined, HistoryOutlined,
  MenuOutlined,
} from '@ant-design/icons';
import { useNavigate, useLocation } from 'react-router-dom';

const { Sider, Content } = AntLayout;

const menuItems = [
  { key: '/', icon: <MessageOutlined />, label: '智能问答' },
  { key: '/knowledge', icon: <DatabaseOutlined />, label: '知识库' },
  { key: '/history', icon: <HistoryOutlined />, label: '历史记录' },
];

export const Layout: React.FC<{ children: React.ReactNode }> = ({ children }) => {
  const navigate = useNavigate();
  const location = useLocation();
  const [mobileMenuOpen, setMobileMenuOpen] = useState(false);

  const handleMenuClick = (key: string) => {
    navigate(key);
    setMobileMenuOpen(false);
  };

  const sidebar = (
    <>
      <div className="sidebar-header">
        ⚡ 弱电问答
      </div>
      <Menu
        mode="inline"
        selectedKeys={[location.pathname]}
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

      {/* 移动端侧边栏 */}
      <div className="mobile-header">
        <Button
          type="text"
          icon={<MenuOutlined />}
          onClick={() => setMobileMenuOpen(true)}
          size="large"
        />
        <span style={{ fontWeight: 600, fontSize: 16 }}>⚡ 弱电问答</span>
      </div>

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

      <Content style={{ padding: 24 }}>
        {children}
      </Content>
    </AntLayout>
  );
};
