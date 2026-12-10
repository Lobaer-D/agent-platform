import { Alert, Button, Card, Col, Row, Statistic, Table, message } from 'antd';
import { useCallback, useEffect, useState } from 'react';

import { api, errorMessage } from '@/api/client';

interface Overview {
  users_total: number;
  users_active: number;
  agents_total: number;
  assignments_total: number;
  today_logins: number;
  today_chats: number;
  trend: { date: string; logins: number; chats: number }[];
}

export function DashboardPage() {
  const [data, setData] = useState<Overview | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState('');

  const load = useCallback(async () => {
    setLoading(true);
    setError('');
    try {
      const response = await api.get('/api/admin/stats/overview');
      setData(response.data);
    } catch (err) {
      const text = errorMessage(err);
      setError(text);
      message.error(text);
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    void load();
  }, [load]);

  return (
    <div>
      {error && (
        <Alert
          type="error"
          showIcon
          message="概览加载失败"
          description={error}
          action={
            <Button size="small" onClick={() => void load()}>
              重试
            </Button>
          }
          style={{ marginBottom: 16 }}
        />
      )}
      <Row gutter={16}>
        <Col xs={24} sm={12} lg={6}>
          <Card>
            <Statistic title="用户总数" value={data ? data.users_total : '—'} loading={loading} />
          </Card>
        </Col>
        <Col xs={24} sm={12} lg={6}>
          <Card>
            <Statistic title="活跃用户" value={data ? data.users_active : '—'} loading={loading} />
          </Card>
        </Col>
        <Col xs={24} sm={12} lg={6}>
          <Card>
            <Statistic title="智能体" value={data ? data.agents_total : '—'} loading={loading} />
          </Card>
        </Col>
        <Col xs={24} sm={12} lg={6}>
          <Card>
            <Statistic title="分配关系" value={data ? data.assignments_total : '—'} loading={loading} />
          </Card>
        </Col>
      </Row>
      <Row gutter={16} style={{ marginTop: 16 }}>
        <Col xs={24} sm={12} lg={6}>
          <Card>
            <Statistic title="今日登录" value={data ? data.today_logins : '—'} loading={loading} />
          </Card>
        </Col>
        <Col xs={24} sm={12} lg={6}>
          <Card>
            <Statistic title="今日聊天提交" value={data ? data.today_chats : '—'} loading={loading} />
          </Card>
        </Col>
      </Row>
      <Card title="近 7 天趋势" style={{ marginTop: 16 }}>
        <Table
          rowKey="date"
          pagination={false}
          dataSource={data?.trend ?? []}
          columns={[
            { title: '日期', dataIndex: 'date' },
            { title: '登录', dataIndex: 'logins' },
            { title: '聊天提交', dataIndex: 'chats' },
          ]}
        />
      </Card>
    </div>
  );
}
