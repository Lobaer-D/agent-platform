import { PlusOutlined } from '@ant-design/icons';
import {
  Button,
  Card,
  Form,
  Input,
  Modal,
  Popconfirm,
  Select,
  Table,
  Tag,
  message,
} from 'antd';
import type { ColumnsType } from 'antd/es/table';
import { useEffect, useMemo, useState } from 'react';

import { api, errorMessage } from '@/api/client';

interface Credential {
  id: string;
  data: { type?: string; name?: string };
  editable: boolean;
}

interface Schema {
  title?: string;
  properties?: Record<string, { default?: unknown; title?: string }>;
}

export function CredentialsPage() {
  const [rows, setRows] = useState<Credential[]>([]);
  const [schemas, setSchemas] = useState<Schema[]>([]);
  const [open, setOpen] = useState(false);
  const [loading, setLoading] = useState(false);
  const [form] = Form.useForm();

  const typeOptions = useMemo(
    () =>
      schemas
        .map((schema) => ({
          value: String(schema.properties?.type?.default ?? ''),
          label:
            schema.title ?? String(schema.properties?.type?.default ?? ''),
        }))
        .filter((option) => option.value),
    [schemas],
  );

  const load = async () => {
    setLoading(true);
    try {
      const [credentialsResponse, schemasResponse] = await Promise.all([
        api.get('/credential/'),
        api.get('/credential/schemas'),
      ]);
      setRows(credentialsResponse.data.credentials);
      setSchemas(schemasResponse.data.schemas);
    } catch (error) {
      message.error(errorMessage(error));
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    void load();
  }, []);

  const createCredential = async () => {
    const values = await form.validateFields();
    let extra: Record<string, unknown> = {};
    if (values.extra) {
      try {
        extra = JSON.parse(values.extra);
      } catch {
        message.error('额外字段必须是合法 JSON');
        return;
      }
    }
    try {
      await api.post('/credential/', {
        data: {
          type: values.type,
          name: values.name,
          api_key: values.api_key,
          ...(values.base_url ? { base_url: values.base_url } : {}),
          ...extra,
        },
      });
      message.success('凭据已创建');
      setOpen(false);
      form.resetFields();
      await load();
    } catch (error) {
      message.error(errorMessage(error));
    }
  };

  const remove = async (credential: Credential) => {
    try {
      await api.delete(`/credential/${credential.id}`);
      await load();
    } catch (error) {
      message.error(errorMessage(error));
    }
  };

  const columns: ColumnsType<Credential> = [
    {
      title: '名称',
      render: (_, row) => row.data.name || '-',
      sorter: (a, b) =>
        (a.data.name ?? '').localeCompare(b.data.name ?? '', 'zh'),
    },
    {
      title: '类型',
      render: (_, row) => <Tag>{row.data.type ?? '-'}</Tag>,
      sorter: (a, b) =>
        (a.data.type ?? '').localeCompare(b.data.type ?? '', 'zh'),
    },
    { title: 'ID', dataIndex: 'id', ellipsis: true },
    {
      title: '操作',
      key: 'actions',
      width: 100,
      fixed: 'right',
      render: (_, row) => (
        <Popconfirm title="确认删除该凭据？" onConfirm={() => remove(row)}>
          <Button size="small" danger disabled={!row.editable}>
            删除
          </Button>
        </Popconfirm>
      ),
    },
  ];

  return (
    <Card
      title="模型凭据"
      extra={
        <Button
          type="primary"
          icon={<PlusOutlined />}
          onClick={() => setOpen(true)}
        >
          新建凭据
        </Button>
      }
    >
      <Table
        rowKey="id"
        loading={loading}
        columns={columns}
        dataSource={rows}
        scroll={{ x: 'max-content' }}
      />
      <Modal
        title="新建凭据"
        open={open}
        onOk={createCredential}
        onCancel={() => setOpen(false)}
      >
        <Form form={form} layout="vertical">
          <Form.Item name="type" label="类型" rules={[{ required: true }]}>
            <Select options={typeOptions} />
          </Form.Item>
          <Form.Item name="name" label="显示名" rules={[{ required: true }]}>
            <Input placeholder="例如：OpenAI 生产密钥" />
          </Form.Item>
          <Form.Item name="api_key" label="API Key" rules={[{ required: true }]}>
            <Input.Password />
          </Form.Item>
          <Form.Item name="base_url" label="Base URL（可选）">
            <Input placeholder="https://api.openai.com/v1" />
          </Form.Item>
          <Form.Item name="extra" label="额外字段 JSON（可选）">
            <Input.TextArea rows={3} placeholder='{"organization": "..."}' />
          </Form.Item>
        </Form>
      </Modal>
    </Card>
  );
}
