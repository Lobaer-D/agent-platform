import '@ant-design/v5-patch-for-react-19';
import '@fontsource-variable/geist';
import { ConfigProvider } from 'antd';
import type { ThemeConfig } from 'antd';
import zhCN from 'antd/locale/zh_CN';
import React from 'react';
import ReactDOM from 'react-dom/client';

import App from './App';

/** Shared with user-web so both apps read as one product. */
const theme: ThemeConfig = {
  token: {
    // RoBo coral is the brand accent; neutral text stays #18191C so the
    // base chrome is unchanged. Dark label on coral keeps AA contrast.
    colorPrimary: '#FF5C46',
    colorInfo: '#FF5C46',
    colorLink: '#CC3A24',
    colorTextLightSolid: '#1A0C09',
    colorText: '#18191C',
    colorTextSecondary: '#6B6F76',
    colorBorder: '#E5E7EB',
    colorBgLayout: '#F4F5F6',
    colorError: '#B91C1C',
    borderRadius: 10,
    controlHeight: 36,
    fontFamily:
      "'Geist Variable', -apple-system, BlinkMacSystemFont, 'Segoe UI', 'PingFang SC', 'Microsoft YaHei', sans-serif",
  },
  components: {
    Layout: { siderBg: '#141416', headerBg: '#FFFFFF' },
    Table: { headerBg: '#FAFAFA', rowHoverBg: '#F7F8F9' },
    Menu: {
      // Sidebar labels default to 65% white, which reads muddy on the
      // dark sider. Lift text to 85% and make the selected row a clear
      // coral block so the current page is obvious at a glance.
      darkItemColor: 'rgba(255, 255, 255, 0.85)',
      darkItemHoverColor: '#FFFFFF',
      darkItemHoverBg: 'rgba(255, 255, 255, 0.08)',
      darkItemSelectedColor: '#1A0C09',
      darkItemSelectedBg: '#FF5C46',
      darkGroupTitleColor: 'rgba(255, 255, 255, 0.62)',
    },
  },
};

ReactDOM.createRoot(document.getElementById('root')!).render(
  <React.StrictMode>
    <ConfigProvider locale={zhCN} theme={theme}>
      <App />
    </ConfigProvider>
  </React.StrictMode>,
);
