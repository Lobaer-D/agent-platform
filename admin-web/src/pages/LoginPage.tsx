import { Button, Card, Form, Input, message } from 'antd';
import { useState } from 'react';
import { useNavigate } from 'react-router-dom';

import { api, errorMessage } from '@/api/client';
import { useAuth } from '@/auth';

export function LoginPage() {
  const { signIn } = useAuth();
  const navigate = useNavigate();
  const [loading, setLoading] = useState(false);

  const submit = async (values: { username: string; password: string }) => {
    setLoading(true);
    try {
      const { data } = await api.post('/api/auth/login', values);
      if (data.user.role !== 'admin') {
        message.error('仅管理员可登录管理端');
        return;
      }
      signIn(data.access_token, data.user);
      navigate('/', { replace: true });
    } catch (error) {
      message.error(errorMessage(error));
    } finally {
      setLoading(false);
    }
  };

  return (
    <div
      style={{
        minHeight: '100vh',
        display: 'grid',
        placeItems: 'center',
        background: '#f1f5f9',
      }}
    >
      <Card
        title={
          <span style={{ display: 'inline-flex', alignItems: 'center', gap: 8 }}>
            <img
              src={`${import.meta.env.BASE_URL}brand/robo-mark-2tone.svg`}
              alt="RoBo"
              width={22}
              height={22}
            />
            RoBo · 管理端
          </span>
        }
        style={{ width: 380 }}
      >
        <Form
          layout="vertical"
          onFinish={submit}
          initialValues={{ username: 'admin' }}
        >
          <Form.Item name="username" label="用户名" rules={[{ required: true }]}>
            <Input autoComplete="username" />
          </Form.Item>
          <Form.Item name="password" label="密码" rules={[{ required: true }]}>
            <Input.Password autoComplete="current-password" />
          </Form.Item>
          <Button type="primary" htmlType="submit" block loading={loading}>
            登录
          </Button>
        </Form>
      </Card>
    </div>
  );
}
