import {
  AppstoreOutlined,
  AuditOutlined,
  DashboardOutlined,
  DatabaseOutlined,
  DeploymentUnitOutlined,
  HistoryOutlined,
  KeyOutlined,
  LogoutOutlined,
  RobotOutlined,
  TeamOutlined,
} from '@ant-design/icons';
import { Button, Layout, Menu, Space, Typography } from 'antd';
import { Outlet, useLocation, useNavigate } from 'react-router-dom';

import { useAuth } from '@/auth';

const { Sider, Header, Content } = Layout;

export function AdminLayout() {
  const navigate = useNavigate();
  const location = useLocation();
  const { user, signOut } = useAuth();

  return (
    <Layout style={{ minHeight: '100vh' }}>
      <Sider theme="dark" width={208} breakpoint="lg" collapsedWidth={0}>
        <div
          style={{
            color: '#fff',
            padding: 20,
            fontWeight: 600,
            display: 'flex',
            alignItems: 'center',
            gap: 8,
          }}
        >
          <img
            src={`${import.meta.env.BASE_URL}brand/robo-mark-2tone.svg`}
            alt="RoBo"
            width={24}
            height={24}
          />
          <span>RoBo</span>
          <span style={{ color: 'rgba(255,255,255,.72)', fontWeight: 400, fontSize: 12 }}>
            管理端
          </span>
        </div>
        <Menu
          theme="dark"
          mode="inline"
          selectedKeys={[location.pathname]}
          onClick={({ key }) => navigate(key)}
          items={[
            { key: '/', icon: <DashboardOutlined />, label: '概览' },
            { key: '/users', icon: <TeamOutlined />, label: '用户管理' },
            { key: '/agents', icon: <RobotOutlined />, label: '智能体' },
            {
              key: '/market/mcp',
              icon: <AppstoreOutlined />,
              label: 'MCP市场',
            },
            {
              key: '/market/skills',
              icon: <DeploymentUnitOutlined />,
              label: '技能市场',
            },
            { key: '/knowledge', icon: <DatabaseOutlined />, label: '知识库' },
            { key: '/credentials', icon: <KeyOutlined />, label: '模型凭据' },
            { key: '/traces', icon: <HistoryOutlined />, label: '对话追踪' },
            { key: '/audit', icon: <AuditOutlined />, label: '审计日志' },
          ]}
        />
      </Sider>
      <Layout>
        <Header
          style={{
            background: '#fff',
            display: 'flex',
            justifyContent: 'flex-end',
            paddingInline: 24,
          }}
        >
          <Space>
            <Typography.Text>
              {user?.display_name || user?.username}
            </Typography.Text>
            <Button icon={<LogoutOutlined />} onClick={signOut}>
              退出
            </Button>
          </Space>
        </Header>
        <Content style={{ padding: 'clamp(12px, 3vw, 24px)' }}>
          <Outlet />
        </Content>
      </Layout>
    </Layout>
  );
}
