import React from 'react';
import { BrowserRouter, Navigate, Route, Routes, useLocation } from 'react-router-dom';
import { ConfigProvider, theme } from 'antd';
import zhCN from 'antd/locale/zh_CN';
import { Layout } from './components/Layout';
import { ErrorBoundary } from './components/ErrorBoundary';
import { ChatPage } from './pages/ChatPage';
import { KnowledgePage } from './pages/KnowledgePage';
import { HistoryPage } from './pages/HistoryPage';
import { LoginPage } from './pages/LoginPage';
import { AdminLoginPage } from './pages/AdminLoginPage';
import { AdminPage } from './pages/AdminPage';
import { isAuthenticated } from './auth/token';
import { isAdmin as isCurrentUserAdmin } from './auth/user';

// 全局样式
import './styles/theme.css';
import './styles/chat.css';
import './styles/layout.css';

/**
 * 路由门卫：
 * - /login、/admin/login 直接渲染（无需登录）
 * - /admin（后台）仅 admin 角色可访问
 * - 其余路径需登录
 */
const AuthGate: React.FC<{ children: React.ReactNode }> = ({ children }) => {
  const location = useLocation();
  if (location.pathname === '/login') return <LoginPage />;
  if (location.pathname === '/admin/login') return <AdminLoginPage />;
  if (!isAuthenticated()) return <Navigate to="/login" replace />;
  if (location.pathname.startsWith('/admin') && !isCurrentUserAdmin()) {
    return <Navigate to="/" replace />;
  }
  return <>{children}</>;
};

const App: React.FC = () => (
  <ConfigProvider
    locale={zhCN}
    theme={{
      token: {
        colorPrimary: '#1677ff',
        borderRadius: 8,
        fontFamily: `-apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, 'Helvetica Neue', Arial, sans-serif`,
      },
      algorithm: theme.defaultAlgorithm,
    }}
  >
    <ErrorBoundary>
      <BrowserRouter>
        <AuthGate>
          <Layout>
            <Routes>
              <Route path="/" element={<ChatPage />} />
              <Route path="/knowledge" element={<KnowledgePage />} />
              <Route path="/history" element={<HistoryPage />} />
              <Route path="/admin" element={<AdminPage />} />
              <Route path="*" element={<Navigate to="/" replace />} />
            </Routes>
          </Layout>
        </AuthGate>
      </BrowserRouter>
    </ErrorBoundary>
  </ConfigProvider>
);

export default App;
