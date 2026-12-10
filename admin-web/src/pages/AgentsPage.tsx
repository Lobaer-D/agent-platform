import { PlusOutlined } from '@ant-design/icons';
import {
  Alert,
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
import { useAuth } from '@/auth';
import {
  AgentConfigDrawer,
  type ConfiguredAgent,
} from '@/components/AgentConfigDrawer';

interface AgentItem {
  owner_id: string;
  agent_id: string;
  name: string;
  system_prompt: string;
  chat_model_config: {
    type: string;
    credential_id: string;
    model: string;
    model_class?: string;
  } | null;
  assigned_users: number;
}

export function AgentsPage() {
  const { user } = useAuth();
  const [rows, setRows] = useState<AgentItem[]>([]);
  const [configuring, setConfiguring] = useState<ConfiguredAgent | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState('');
  const [createOpen, setCreateOpen] = useState(false);
  const [creating, setCreating] = useState(false);
  const [createForm] = Form.useForm();

  const load = async () => {
    setLoading(true);
    setError('');
    try {
      const { data } = await api.get('/api/admin/agents');
      setRows(data.items);
    } catch (err) {
      const text = errorMessage(err);
      setError(text);
      message.error(text);
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    void load();
  }, []);

  const createAgent = async () => {
    if (creating) return;
    let values: { name: string; system_prompt?: string };
    try {
      values = await createForm.validateFields();
    } catch {
      return;
    }
    setCreating(true);
    try {
      const { data } = await api.post('/agent/', values);
      setCreateOpen(false);
      createForm.resetFields();
      await load();
      if (user) {
        setConfiguring({
          owner_id: user.id,
          agent_id: data.agent_id,
          name: values.name,
          system_prompt: values.system_prompt,
        });
        message.success('智能体已创建，请继续完成模型、MCP、技能等配置');
      }
    } catch (error) {
      message.error(errorMessage(error));
    } finally {
      setCreating(false);
    }
  };

  const removeAgent = async (agent: AgentItem) => {
    try {
      await api.delete(`/agent/${agent.agent_id}`);
      await load();
    } catch (error) {
      message.error(errorMessage(error));
    }
  };

  const columns: ColumnsType<AgentItem> = [
    {
      title: '名称',
      dataIndex: 'name',
      ellipsis: true,
      sorter: (a, b) => a.name.localeCompare(b.name, 'zh'),
    },
    {
      title: '默认模型',
      key: 'model',
      render: (_, agent) =>
        agent.chat_model_config ? (
          <Tag color="blue">{agent.chat_model_config.model}</Tag>
        ) : (
          <Tag color="red">未绑定</Tag>
        ),
    },
    {
      title: '已分配用户',
      dataIndex: 'assigned_users',
      sorter: (a, b) => a.assigned_users - b.assigned_users,
    },
    {
      title: '操作',
      key: 'actions',
      width: 150,
      fixed: 'right',
      render: (_, agent) => (
        <Space>
          <Button
            size="small"
            type="primary"
            ghost
            onClick={() => setConfiguring(agent)}
          >
            配置
          </Button>
          <Popconfirm
            title="确认删除该智能体？"
            onConfirm={() => removeAgent(agent)}
          >
            <Button size="small" danger>
              删除
            </Button>
          </Popconfirm>
        </Space>
      ),
    },
  ];

  return (
    <Card
      title="智能体"
      extra={
        <Button
          type="primary"
          icon={<PlusOutlined />}
          onClick={() => setCreateOpen(true)}
        >
          新建智能体
        </Button>
      }
    >
      {error && (
        <Alert
          type="error"
          showIcon
          message="加载智能体失败"
          description={error}
          action={
            <Button size="small" onClick={() => void load()}>
              重试
            </Button>
          }
          style={{ marginBottom: 16 }}
        />
      )}
      <Table
        rowKey={(row) => `${row.owner_id}:${row.agent_id}`}
        loading={loading}
        columns={columns}
        dataSource={rows}
        scroll={{ x: 640 }}
      />

      <Modal
        title="新建智能体"
        open={createOpen}
        confirmLoading={creating}
        onOk={() => void createAgent()}
        onCancel={() => {
          setCreateOpen(false);
          createForm.resetFields();
        }}
      >
        <Form form={createForm} layout="vertical">
          <Form.Item name="name" label="名称" rules={[{ required: true }]}>
            <Input />
          </Form.Item>
          <Form.Item
            name="system_prompt"
            label="系统提示词"
            initialValue="你是一个有帮助的助手。"
          >
            <Input.TextArea rows={6} />
          </Form.Item>
        </Form>
      </Modal>

      <AgentConfigDrawer
        agent={configuring}
        onClose={() => setConfiguring(null)}
        onSaved={() => void load()}
      />
    </Card>
  );
}
