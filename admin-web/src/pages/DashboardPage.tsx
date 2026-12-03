import { Card, Col, Row, Statistic, Table, message } from 'antd';
import { useEffect, useState } from 'react';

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

  useEffect(() => {
    void api
      .get('/api/admin/stats/overview')
      .then((response) => setData(response.data))
      .catch((error) => message.error(errorMessage(error)));
  }, []);

  return (
    <div>
      <Row gutter={16}>
        <Col span={6}>
          <Card>
            <Statistic title="用户总数" value={data?.users_total ?? 0} />
          </Card>
        </Col>
        <Col span={6}>
          <Card>
            <Statistic title="活跃用户" value={data?.users_active ?? 0} />
          </Card>
        </Col>
        <Col span={6}>
          <Card>
            <Statistic title="智能体" value={data?.agents_total ?? 0} />
          </Card>
        </Col>
        <Col span={6}>
          <Card>
            <Statistic title="分配关系" value={data?.assignments_total ?? 0} />
          </Card>
        </Col>
      </Row>
      <Row gutter={16} style={{ marginTop: 16 }}>
        <Col span={6}>
          <Card>
            <Statistic title="今日登录" value={data?.today_logins ?? 0} />
          </Card>
        </Col>
        <Col span={6}>
          <Card>
            <Statistic title="今日聊天提交" value={data?.today_chats ?? 0} />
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
