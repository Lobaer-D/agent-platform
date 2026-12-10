import { DeleteOutlined, PlusOutlined } from '@ant-design/icons';
import {
  Button,
  Card,
  Form,
  Input,
  Modal,
  Popconfirm,
  Space,
  Table,
  Tag,
  message,
} from 'antd';
import type { ColumnsType } from 'antd/es/table';
import { useEffect, useState } from 'react';

import { api, errorMessage } from '@/api/client';
import { HubBrowser } from '@/components/HubBrowser';
import { MarketMCPDrawer } from '@/components/MarketMCPDrawer';

interface MarketMCPItem {
  id: string;
  name: string;
  description: string;
  source: 'manual' | 'hub';
  hub_id?: string;
  version?: string | null;
  config?: {
    name?: string;
    mcp_config?: { type?: string };
  };
  created_at?: string;
}

const DEFAULT_MCP = `{
  "name": "filesystem",
  "is_stateful": true,
  "mcp_config": {
    "type": "stdio_mcp",
    "command": "npx",
    "args": ["-y", "@modelcontextprotocol/server-filesystem", "."]
  }
}`;

export function MarketMCPPage() {
  const [items, setItems] = useState<MarketMCPItem[]>([]);
  const [loading, setLoading] = useState(false);
  const [manualOpen, setManualOpen] = useState(false);
  const [hubOpen, setHubOpen] = useState(false);
  const [saving, setSaving] = useState(false);
  const [drawerId, setDrawerId] = useState<string | null>(null);
  const [form] = Form.useForm();

  const load = async () => {
    setLoading(true);
    try {
      const { data } = await api.get('/api/admin/market/mcps');
      setItems(data.items ?? []);
    } catch (error) {
      message.error(errorMessage(error));
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    void load();
  }, []);

  const addManual = async () => {
    const values = await form.validateFields();
    let parsed: unknown;
    try {
      parsed = JSON.parse(values.config);
    } catch {
      message.error('MCP 配置不是合法 JSON');
      return;
    }
    setSaving(true);
    try {
      await api.post('/api/admin/market/mcps', {
        name: values.name,
        description: values.description ?? '',
        config: parsed,
      });
      message.success('MCP 已加入市场');
      setManualOpen(false);
      form.resetFields();
      await load();
    } catch (error) {
      message.error(errorMessage(error));
    } finally {
      setSaving(false);
    }
  };

  const remove = async (item: MarketMCPItem) => {
    try {
      await api.delete(`/api/admin/market/mcps/${item.id}`);
      await load();
    } catch (error) {
      message.error(errorMessage(error));
    }
  };

  const columns: ColumnsType<MarketMCPItem> = [
    {
      title: '名称',
      dataIndex: 'name',
      render: (name: string, row) => (
        <Button type="link" onClick={() => setDrawerId(row.id)}>
          {name}
        </Button>
      ),
    },
    {
      title: '类型',
      key: 'type',
      render: (_, row) => <Tag>{row.config?.mcp_config?.type ?? 'mcp'}</Tag>,
    },
    {
      title: '来源',
      key: 'source',
      render: (_, row) => (
        <Tag color={row.source === 'hub' ? 'blue' : 'green'}>
          {row.source === 'hub' ? row.hub_id || 'MCP 源' : '手动'}
        </Tag>
      ),
    },
    {
      title: '描述',
      dataIndex: 'description',
      ellipsis: true,
      render: (description?: string) => description || '—',
    },
    {
      title: '加入时间',
      dataIndex: 'created_at',
      width: 180,
      render: (value?: string) =>
        value ? new Date(value).toLocaleString() : '—',
    },
    {
      title: '操作',
      key: 'actions',
      width: 120,
      render: (_, row) => (
        <Space>
          <Button size="small" onClick={() => setDrawerId(row.id)}>
            详情
          </Button>
          <Popconfirm
            title="从市场移除？已绑定该 MCP 的智能体不受影响。"
            onConfirm={() => void remove(row)}
          >
            <Button size="small" danger icon={<DeleteOutlined />} />
          </Popconfirm>
        </Space>
      ),
    },
  ];

  return (
    <Card
      title="MCP 市场"
      extra={
        <Space>
          <Button
            icon={<PlusOutlined />}
            onClick={() => setManualOpen(true)}
          >
            手动添加
          </Button>
          <Button type="primary" onClick={() => setHubOpen(true)}>
            从 MCP 源安装
          </Button>
        </Space>
      }
    >
      <Table
        rowKey="id"
        loading={loading}
        columns={columns}
        dataSource={items}
      />

      <Modal
        title="手动添加 MCP"
        open={manualOpen}
        onOk={() => void addManual()}
        confirmLoading={saving}
        onCancel={() => setManualOpen(false)}
        width={680}
        destroyOnClose
      >
        <Form
          form={form}
          layout="vertical"
          initialValues={{ config: DEFAULT_MCP }}
        >
          <Form.Item
            name="name"
            label="名称"
            rules={[{ required: true, message: '请填写名称' }]}
          >
            <Input placeholder="例如 filesystem" />
          </Form.Item>
          <Form.Item name="description" label="描述（可选）">
            <Input />
          </Form.Item>
          <Form.Item
            name="config"
            label="MCP 配置（JSON）"
            rules={[{ required: true, message: '请填写配置' }]}
          >
            <Input.TextArea rows={12} style={{ fontFamily: 'monospace' }} />
          </Form.Item>
        </Form>
      </Modal>

      <HubBrowser
        open={hubOpen}
        kind="mcp"
        target="market"
        agent={null}
        presentNames={items.map((item) => item.name)}
        onClose={() => setHubOpen(false)}
        onInstalled={load}
      />

      <MarketMCPDrawer
        marketId={drawerId}
        onClose={() => setDrawerId(null)}
        onChanged={load}
      />
    </Card>
  );
}
