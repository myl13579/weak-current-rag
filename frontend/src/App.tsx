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
import { isAuthenticated } from './auth/token';

// 全局样式
import './styles/theme.css';
import './styles/chat.css';
import './styles/layout.css';

/**
 * 路由门卫：/login 直接渲染登录页，其余路径未登录则重定向。
 * 置于 BrowserRouter 内以便读取 location。
 */
const AuthGate: React.FC<{ children: React.ReactNode }> = ({ children }) => {
  const location = useLocation();
  if (location.pathname === '/login') return <LoginPage />;
  return isAuthenticated() ? <>{children}</> : <Navigate to="/login" replace />;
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
            </Routes>
          </Layout>
        </AuthGate>
      </BrowserRouter>
    </ErrorBoundary>
  </ConfigProvider>
);

export default App;
