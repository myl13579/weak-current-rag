import React, { useEffect, useState } from 'react';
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
import { getCurrentUser, CurrentUser } from './auth/user';
import { refreshCurrentUser } from './api/auth';

// 全局样式
import './styles/theme.css';
import './styles/chat.css';
import './styles/layout.css';

/**
 * 路由门卫：
 * - /login、/admin/login 直接渲染（无需登录）
 * - /admin（后台）仅 admin 角色可访问
 * - 其余路径需登录
 *
 * 角色判定以**服务端**为权威：本地缓存可被任意编辑，若只看缓存，篡改后
 * /admin 会渲染出来（接口仍 403，但用户看到了不该看到的界面）。因此进入
 * /admin 前先等服务端确认角色，未确认时不渲染（代码审查「缺陷 1」）。
 */
const AuthGate: React.FC<{ children: React.ReactNode }> = ({ children }) => {
  const location = useLocation();
  const [user, setUser] = useState<CurrentUser | null>(() => getCurrentUser());
  const [roleChecked, setRoleChecked] = useState(false);

  useEffect(() => {
    if (!isAuthenticated()) {
      setRoleChecked(true);
      return;
    }
    void refreshCurrentUser().then(latest => {
      setUser(latest ?? getCurrentUser());
      setRoleChecked(true);
    });
  }, []);

  if (location.pathname === '/login') return <LoginPage />;
  if (location.pathname === '/admin/login') return <AdminLoginPage />;
  if (!isAuthenticated()) return <Navigate to="/login" replace />;

  const needsAdmin = location.pathname.startsWith('/admin');
  // 仅 /admin 需要等待服务端确认，普通页面不引入首屏白屏
  if (needsAdmin && !roleChecked) return null;
  if (needsAdmin && user?.role !== 'admin') return <Navigate to="/" replace />;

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
