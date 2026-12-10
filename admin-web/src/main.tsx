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
    colorPrimary: '#18191C',
    colorInfo: '#18191C',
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
    Layout: { siderBg: '#18191C', headerBg: '#FFFFFF' },
    Table: { headerBg: '#FAFAFA', rowHoverBg: '#F7F8F9' },
    Menu: { darkItemSelectedBg: 'rgba(170, 59, 255, 0.18)' },
  },
};

ReactDOM.createRoot(document.getElementById('root')!).render(
  <React.StrictMode>
    <ConfigProvider locale={zhCN} theme={theme}>
      <App />
    </ConfigProvider>
  </React.StrictMode>,
);
