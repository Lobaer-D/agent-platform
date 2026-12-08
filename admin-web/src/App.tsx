import { Result } from 'antd';
import type { ReactNode } from 'react';
import { BrowserRouter, Navigate, Route, Routes } from 'react-router-dom';

import { AuthProvider, useAuth } from './auth';
import { AdminLayout } from './layouts/AdminLayout';
import { AgentsPage } from './pages/AgentsPage';
import { AuditPage } from './pages/AuditPage';
import { CredentialsPage } from './pages/CredentialsPage';
import { DashboardPage } from './pages/DashboardPage';
import { KnowledgePage } from './pages/KnowledgePage';
import { LoginPage } from './pages/LoginPage';
import { MarketMCPPage } from './pages/MarketMCPPage';
import { MarketSkillsPage } from './pages/MarketSkillsPage';
import { TracesPage } from './pages/TracesPage';
import { UsersPage } from './pages/UsersPage';

function RequireAdmin({ children }: { children: ReactNode }) {
  const { user } = useAuth();
  if (!user) return <Navigate to="/login" replace />;
  if (user.role !== 'admin') return <Result status="403" title="仅管理员可访问" />;
  return <>{children}</>;
}

export default function App() {
  return (
    <AuthProvider>
      <BrowserRouter basename="/admin">
        <Routes>
          <Route path="/login" element={<LoginPage />} />
          <Route
            element={
              <RequireAdmin>
                <AdminLayout />
              </RequireAdmin>
            }
          >
            <Route index element={<DashboardPage />} />
            <Route path="/users" element={<UsersPage />} />
            <Route path="/agents" element={<AgentsPage />} />
            <Route path="/market/mcp" element={<MarketMCPPage />} />
            <Route path="/market/skills" element={<MarketSkillsPage />} />
            <Route path="/knowledge" element={<KnowledgePage />} />
            <Route path="/credentials" element={<CredentialsPage />} />
            <Route path="/traces" element={<TracesPage />} />
            <Route path="/audit" element={<AuditPage />} />
          </Route>
          <Route path="*" element={<Navigate to="/" replace />} />
        </Routes>
      </BrowserRouter>
    </AuthProvider>
  );
}
