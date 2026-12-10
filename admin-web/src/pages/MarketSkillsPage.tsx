import { DeleteOutlined, UploadOutlined } from '@ant-design/icons';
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
  Upload,
  message,
} from 'antd';
import type { UploadFile } from 'antd/es/upload/interface';
import type { ColumnsType } from 'antd/es/table';
import { useEffect, useState } from 'react';

import { api, errorMessage } from '@/api/client';
import { HubBrowser } from '@/components/HubBrowser';
import { MarketSkillDrawer } from '@/components/MarketSkillDrawer';

interface MarketSkillItem {
  id: string;
  name: string;
  description: string;
  source: 'upload' | 'hub';
  hub_id?: string;
  version?: string | null;
  fmt?: string;
  created_at?: string;
}

export function MarketSkillsPage() {
  const [items, setItems] = useState<MarketSkillItem[]>([]);
  const [loading, setLoading] = useState(false);
  const [uploadOpen, setUploadOpen] = useState(false);
  const [hubOpen, setHubOpen] = useState(false);
  const [saving, setSaving] = useState(false);
  const [drawerId, setDrawerId] = useState<string | null>(null);
  const [fileList, setFileList] = useState<UploadFile[]>([]);
  const [form] = Form.useForm();

  const load = async () => {
    setLoading(true);
    try {
      const { data } = await api.get('/api/admin/market/skills');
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

  const upload = async () => {
    const values = await form.validateFields();
    const file = fileList[0]?.originFileObj;
    if (!file) {
      message.error('请选择技能压缩包');
      return;
    }
    const body = new FormData();
    body.append('name', values.name);
    body.append('description', values.description ?? '');
    body.append('file', file);
    setSaving(true);
    try {
      await api.post('/api/admin/market/skills/upload', body);
      message.success('技能已加入市场');
      setUploadOpen(false);
      form.resetFields();
      setFileList([]);
      await load();
    } catch (error) {
      message.error(errorMessage(error));
    } finally {
      setSaving(false);
    }
  };

  const remove = async (item: MarketSkillItem) => {
    try {
      await api.delete(`/api/admin/market/skills/${item.id}`);
      await load();
    } catch (error) {
      message.error(errorMessage(error));
    }
  };

  const columns: ColumnsType<MarketSkillItem> = [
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
      title: '来源',
      key: 'source',
      render: (_, row) => (
        <Tag color={row.source === 'hub' ? 'blue' : 'green'}>
          {row.source === 'hub' ? row.hub_id || '社区' : '上传'}
        </Tag>
      ),
    },
    {
      title: '版本',
      dataIndex: 'version',
      width: 120,
      render: (version?: string | null) => (version ? `v${version}` : '—'),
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
            title="从市场移除？已绑定该技能的智能体不受影响。"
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
      title="技能市场"
      extra={
        <Space>
          <Button
            icon={<UploadOutlined />}
            onClick={() => setUploadOpen(true)}
          >
            上传技能
          </Button>
          <Button type="primary" onClick={() => setHubOpen(true)}>
            从社区安装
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
        title="上传技能"
        open={uploadOpen}
        onOk={() => void upload()}
        confirmLoading={saving}
        onCancel={() => setUploadOpen(false)}
        destroyOnClose
      >
        <Form form={form} layout="vertical">
          <Form.Item
            name="name"
            label="名称"
            rules={[{ required: true, message: '请填写名称' }]}
          >
            <Input placeholder="安装到智能体时使用的名称" />
          </Form.Item>
          <Form.Item name="description" label="描述（可选）">
            <Input />
          </Form.Item>
          <Form.Item label="技能压缩包" required>
            <Upload
              accept=".zip,.tar,.tar.gz,.tgz"
              maxCount={1}
              fileList={fileList}
              beforeUpload={() => false}
              onChange={({ fileList: next }) => setFileList(next)}
            >
              <Button icon={<UploadOutlined />}>选择压缩包</Button>
            </Upload>
          </Form.Item>
        </Form>
      </Modal>

      <HubBrowser
        open={hubOpen}
        kind="skill"
        target="market"
        agent={null}
        presentNames={items.map((item) => item.name)}
        onClose={() => setHubOpen(false)}
        onInstalled={load}
      />

      <MarketSkillDrawer
        marketId={drawerId}
        onClose={() => setDrawerId(null)}
        onChanged={load}
      />
    </Card>
  );
}
