import { Card, Input, Select, Space, Table, Tag, message } from 'antd';
import { useEffect, useState } from 'react';

import { api, errorMessage } from '@/api/client';

interface AuditLog {
  id: string;
  username: string;
  action: string;
  resource_type: string | null;
  resource_id: string | null;
  ip: string | null;
  created_at: string | null;
  detail: unknown;
}

const actions = [
  'login',
  'login_failed',
  'user.create',
  'user.update',
  'user.disable',
  'user.reset_password',
  'agent.assign',
  'chat.submit',
];

export function AuditPage() {
  const [rows, setRows] = useState<AuditLog[]>([]);
  const [total, setTotal] = useState(0);
  const [page, setPage] = useState(1);
  const [action, setAction] = useState<string | undefined>();
  const [userId, setUserId] = useState('');

  const load = async (
    nextPage = page,
    nextAction = action,
    nextUser = userId,
  ) => {
    try {
      const { data } = await api.get('/api/admin/audit-logs', {
        params: {
          page: nextPage,
          page_size: 20,
          ...(nextAction ? { action: nextAction } : {}),
          ...(nextUser ? { user_id: nextUser } : {}),
        },
      });
      setRows(data.items);
      setTotal(data.total);
      setPage(nextPage);
    } catch (error) {
      message.error(errorMessage(error));
    }
  };

  useEffect(() => {
    void load(1);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  return (
    <Card title="审计日志">
      <Space style={{ marginBottom: 16 }} wrap>
        <Select
          allowClear
          placeholder="动作"
          style={{ width: 200 }}
          value={action}
          onChange={(value) => {
            setAction(value);
            void load(1, value, userId);
          }}
          options={actions.map((value) => ({ value, label: value }))}
        />
        <Input.Search
          placeholder="用户 ID"
          allowClear
          style={{ width: 280 }}
          onSearch={(value) => {
            setUserId(value);
            void load(1, action, value);
          }}
        />
      </Space>
      <Table
        rowKey="id"
        dataSource={rows}
        pagination={{
          current: page,
          total,
          pageSize: 20,
          onChange: (next) => load(next),
        }}
        columns={[
          {
            title: '时间',
            dataIndex: 'created_at',
            render: (v: string | null) =>
              v?.replace('T', ' ').slice(0, 19) ?? '-',
          },
          { title: '用户', dataIndex: 'username' },
          {
            title: '动作',
            dataIndex: 'action',
            render: (v: string) => <Tag>{v}</Tag>,
          },
          {
            title: '资源',
            render: (_, row: AuditLog) =>
              row.resource_type
                ? `${row.resource_type}:${row.resource_id ?? ''}`
                : '-',
          },
          {
            title: 'IP',
            dataIndex: 'ip',
            render: (v: string | null) => v ?? '-',
          },
        ]}
      />
    </Card>
  );
}
