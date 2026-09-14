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
import { resolveAdminGate } from './auth/gate';
import { refreshCurrentUser } from './api/auth';

// 全局样式
import './styles/theme.css';
import './styles/chat.css';
import './styles/layout.css';

/**
 * 路由门卫：
 * - /login、/admin/login 直接渲染（无需登录）
 * - /admin（后台）仅 admin 角色可访问，进入前等服务端确认
 * - 其余路径需登录
 *
 * 角色判定以**服务端**为权威（本地缓存可被篡改）。确认时机是**登录态翻转**：
 * 登录/登出都不刷新页面，若只在挂载时确认一次，会话内登录的管理员会拿着
 * 「未登录时」的旧状态（user=null 且已确认）被重定向回首页——正是
 * 「点击管理控制台跳回智能问答」的根因。判定逻辑见 auth/gate.ts（纯函数）。
 */
const AuthGate: React.FC<{ children: React.ReactNode }> = ({ children }) => {
  const location = useLocation();
  const authed = isAuthenticated();
  const [user, setUser] = useState<CurrentUser | null>(() => getCurrentUser());
  const [roleChecked, setRoleChecked] = useState(false);

  useEffect(() => {
    if (!authed) {
      setUser(null);
      setRoleChecked(true);
      return;
    }
    // 登录态从无到有（登录完成）时必须重新确认：roleChecked 置回 false，
    // /admin 在确认返回前保持空白而非重定向
    let cancelled = false;
    setRoleChecked(false);
    void refreshCurrentUser().then(latest => {
      if (cancelled) return;
      setUser(latest ?? getCurrentUser());
      setRoleChecked(true);
    });
    return () => {
      cancelled = true;
    };
  }, [authed]);

  if (location.pathname === '/login') return <LoginPage />;
  if (location.pathname === '/admin/login') return <AdminLoginPage />;

  const decision = resolveAdminGate({
    authed,
    needsAdmin: location.pathname.startsWith('/admin'),
    roleChecked,
    role: user?.role,
  });

  if (decision === 'redirect-home') {
    // 未登录去登录页；已登录但非 admin（服务端确认过）回首页
    return authed ? <Navigate to="/" replace /> : <Navigate to="/login" replace />;
  }
  if (decision === 'blank') return null; // 仅 /admin 等待确认时短暂空白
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
