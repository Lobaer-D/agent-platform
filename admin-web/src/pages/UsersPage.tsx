import { MoreOutlined, PlusOutlined } from '@ant-design/icons';
import {
  Alert,
  Button,
  Dropdown,
  Form,
  Input,
  Modal,
  Select,
  Space,
  Table,
  Tag,
  Transfer,
  message,
} from 'antd';
import type { MenuProps } from 'antd';
import type { ColumnsType } from 'antd/es/table';
import { type Key, useEffect, useState } from 'react';

import { api, errorMessage, storedUser } from '@/api/client';
import { formatDateTime } from '@/utils/datetime';

interface AdminUser {
  id: string;
  username: string;
  display_name: string;
  role: 'admin' | 'user';
  status: 'active' | 'disabled';
  assigned_agents: number;
  last_login_at: string | null;
}

interface AgentItem {
  owner_id: string;
  agent_id: string;
  name: string;
}

const keyOf = (ownerId: string, agentId: string) => `${ownerId}::${agentId}`;

export function UsersPage() {
  const [rows, setRows] = useState<AdminUser[]>([]);
  const [total, setTotal] = useState(0);
  const [page, setPage] = useState(1);
  const [query, setQuery] = useState('');
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState('');
  const [selectedKeys, setSelectedKeys] = useState<Key[]>([]);
  const [modal, modalContextHolder] = Modal.useModal();

  const [createOpen, setCreateOpen] = useState(false);
  const [passwordUser, setPasswordUser] = useState<AdminUser | null>(null);
  const [assignUser, setAssignUser] = useState<AdminUser | null>(null);
  const [agentOptions, setAgentOptions] = useState<AgentItem[]>([]);
  const [assignKeys, setAssignKeys] = useState<string[]>([]);

  const [createForm] = Form.useForm();
  const [passwordForm] = Form.useForm();

  const [editUser, setEditUser] = useState<AdminUser | null>(null);
  const [deleteTarget, setDeleteTarget] = useState<AdminUser | null>(null);
  const [editForm] = Form.useForm();
  const [deleteForm] = Form.useForm();
  const me = storedUser();

  const load = async (nextPage = page, nextQuery = query) => {
    setLoading(true);
    setError('');
    try {
      const { data } = await api.get('/api/admin/users', {
        params: { page: nextPage, page_size: 20, query: nextQuery },
      });
      setRows(data.items);
      setTotal(data.total);
      setPage(nextPage);
      setQuery(nextQuery);
    } catch (err) {
      setError(errorMessage(err));
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    void load(1, '');
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  const createUser = async () => {
    const values = await createForm.validateFields();
    try {
      await api.post('/api/admin/users', values);
      message.success('已创建');
      setCreateOpen(false);
      createForm.resetFields();
      await load();
    } catch (error) {
      message.error(errorMessage(error));
    }
  };

  const toggleStatus = async (user: AdminUser) => {
    try {
      await api.patch(`/api/admin/users/${user.id}`, {
        status: user.status === 'active' ? 'disabled' : 'active',
      });
      await load();
    } catch (error) {
      message.error(errorMessage(error));
    }
  };

  const bulkSetStatus = (status: AdminUser['status']) => {
    const ids = selectedKeys.map(String);
    if (ids.length === 0) return;
    const verb = status === 'active' ? '启用' : '禁用';
    modal.confirm({
      title: `确认${verb} ${ids.length} 个用户？`,
      content:
        status === 'disabled'
          ? '被禁用的用户会立即无法登录，已分配的智能体仍会保留。'
          : undefined,
      okText: verb,
      okButtonProps: { danger: status === 'disabled' },
      cancelText: '取消',
      onOk: async () => {
        const results = await Promise.allSettled(
          ids.map((id) => api.patch(`/api/admin/users/${id}`, { status })),
        );
        const failed = results.filter((result) => result.status === 'rejected').length;
        if (failed > 0) {
          message.warning(`${ids.length - failed} 个已${verb}，${failed} 个失败`);
        } else {
          message.success(`已${verb} ${ids.length} 个用户`);
        }
        setSelectedKeys([]);
        await load();
      },
    });
  };

  const resetPassword = async () => {
    if (!passwordUser) return;
    const values = await passwordForm.validateFields();
    try {
      await api.post(
        `/api/admin/users/${passwordUser.id}/reset-password`,
        values,
      );
      message.success('密码已重置');
      setPasswordUser(null);
      passwordForm.resetFields();
    } catch (error) {
      message.error(errorMessage(error));
    }
  };

  const openEdit = (user: AdminUser) => {
    setEditUser(user);
  };

  const moreItems = (user: AdminUser): MenuProps['items'] => [
    { key: 'edit', label: '编辑' },
    { key: 'password', label: '重置密码' },
    {
      key: 'toggle',
      label: user.status === 'active' ? '禁用' : '启用',
    },
    { type: 'divider' },
    {
      key: 'delete',
      label: '删除',
      danger: true,
      disabled: user.id === me?.id,
    },
  ];

  const saveEdit = async () => {
    if (!editUser) return;
    const values = await editForm.validateFields();
    try {
      await api.patch(`/api/admin/users/${editUser.id}`, values);
      message.success('已保存');
      setEditUser(null);
      await load();
    } catch (error) {
      message.error(errorMessage(error));
    }
  };

  const confirmDelete = async () => {
    if (!deleteTarget) return;
    const values = await deleteForm.validateFields();
    if (values.confirm_name !== deleteTarget.username) {
      message.error('输入的用户名不匹配');
      return;
    }
    try {
      await api.delete(`/api/admin/users/${deleteTarget.id}`);
      message.success('用户已删除');
      setDeleteTarget(null);
      deleteForm.resetFields();
      await load();
    } catch (error) {
      message.error(errorMessage(error));
    }
  };

  const openAssign = async (user: AdminUser) => {
    setAssignUser(user);
    try {
      const [agentsResponse, assignedResponse] = await Promise.all([
        api.get('/api/admin/agents'),
        api.get(`/api/admin/users/${user.id}/agents`),
      ]);
      setAgentOptions(agentsResponse.data.items);
      setAssignKeys(
        assignedResponse.data.items.map(
          (item: { owner_id: string; agent_id: string }) =>
            keyOf(item.owner_id, item.agent_id),
        ),
      );
    } catch (error) {
      message.error(errorMessage(error));
    }
  };

  const saveAssignments = async () => {
    if (!assignUser) return;
    const agents = assignKeys.map((key) => {
      const [owner_id, agent_id] = key.split('::');
      return { owner_id, agent_id };
    });
    try {
      await api.put(`/api/admin/users/${assignUser.id}/agents`, { agents });
      message.success('分配已保存');
      setAssignUser(null);
      await load();
    } catch (error) {
      message.error(errorMessage(error));
    }
  };

  const columns: ColumnsType<AdminUser> = [
    { title: '用户名', dataIndex: 'username' },
    { title: '显示名', dataIndex: 'display_name' },
    {
      title: '角色',
      dataIndex: 'role',
      render: (role: string) => (
        <Tag color={role === 'admin' ? 'gold' : 'blue'}>{role}</Tag>
      ),
    },
    {
      title: '状态',
      dataIndex: 'status',
      render: (status: string) => (
        <Tag color={status === 'active' ? 'green' : 'red'}>
          {status === 'active' ? '启用' : '禁用'}
        </Tag>
      ),
    },
    { title: '已分配智能体', dataIndex: 'assigned_agents' },
    {
      title: '最近登录',
      dataIndex: 'last_login_at',
      render: (value: string | null) => formatDateTime(value),
    },
    {
      title: '操作',
      key: 'actions',
      width: 160,
      fixed: 'right',
      render: (_, user) => (
        <Space>
          <Button
            size="small"
            aria-label={`分配智能体：${user.username}`}
            onClick={() => openAssign(user)}
          >
            分配智能体
          </Button>
          <Dropdown
            menu={{
              items: moreItems(user),
              onClick: ({ key }) => {
                if (key === 'edit') openEdit(user);
                else if (key === 'password') setPasswordUser(user);
                else if (key === 'toggle') void toggleStatus(user);
                else if (key === 'delete') {
                  setDeleteTarget(user);
                }
              },
            }}
          >
            <Button
              size="small"
              icon={<MoreOutlined />}
              aria-label={`更多操作：${user.username}`}
            />
          </Dropdown>
        </Space>
      ),
    },
  ];

  return (
    <div>
      {modalContextHolder}
      <Space style={{ marginBottom: 16 }} wrap>
        <Input.Search
          placeholder="搜索用户名"
          allowClear
          style={{ width: 240 }}
          onSearch={(value) => load(1, value)}
        />
        <Button
          type="primary"
          icon={<PlusOutlined />}
          onClick={() => setCreateOpen(true)}
        >
          新建用户
        </Button>
      </Space>

      {error && (
        <Alert
          type="error"
          showIcon
          closable
          message="用户列表加载失败"
          description={error}
          action={
            <Button size="small" onClick={() => load(page, query)}>
              重试
            </Button>
          }
          style={{ marginBottom: 16 }}
          onClose={() => setError('')}
        />
      )}

      {selectedKeys.length > 0 && (
        <div
          role="region"
          aria-label="批量操作"
          style={{
            display: 'flex',
            alignItems: 'center',
            gap: 12,
            flexWrap: 'wrap',
            marginBottom: 12,
            padding: '8px 12px',
            background: '#F7F8F9',
            border: '1px solid #E5E7EB',
            borderRadius: 10,
          }}
        >
          <span style={{ color: '#18191C', fontWeight: 500 }}>
            已选 {selectedKeys.length} 项
          </span>
          <Space size="small">
            <Button size="small" onClick={() => bulkSetStatus('active')}>
              批量启用
            </Button>
            <Button size="small" danger onClick={() => bulkSetStatus('disabled')}>
              批量禁用
            </Button>
            <Button size="small" type="text" onClick={() => setSelectedKeys([])}>
              取消选择
            </Button>
          </Space>
        </div>
      )}

      <Table
        rowKey="id"
        loading={loading}
        columns={columns}
        dataSource={rows}
        rowSelection={{
          selectedRowKeys: selectedKeys,
          onChange: (keys) => setSelectedKeys(keys),
          preserveSelectedRowKeys: true,
        }}
        scroll={{ x: 'max-content' }}
        pagination={{
          current: page,
          total,
          pageSize: 20,
          onChange: (next) => load(next, query),
        }}
      />

      <Modal
        title="新建用户"
        open={createOpen}
        onOk={createUser}
        onCancel={() => setCreateOpen(false)}
      >
        <Form form={createForm} layout="vertical" initialValues={{ role: 'user' }}>
          <Form.Item
            name="username"
            label="用户名"
            rules={[{ required: true, min: 3 }]}
          >
            <Input />
          </Form.Item>
          <Form.Item
            name="password"
            label="初始密码"
            rules={[{ required: true, min: 6 }]}
          >
            <Input.Password />
          </Form.Item>
          <Form.Item name="display_name" label="显示名">
            <Input />
          </Form.Item>
        </Form>
      </Modal>

      <Modal
        title={`重置密码：${passwordUser?.username ?? ''}`}
        open={passwordUser !== null}
        onOk={resetPassword}
        onCancel={() => setPasswordUser(null)}
      >
        <Form form={passwordForm} layout="vertical">
          <Form.Item
            name="new_password"
            label="新密码"
            rules={[{ required: true, min: 6 }]}
          >
            <Input.Password />
          </Form.Item>
        </Form>
      </Modal>

      <Modal
        title={`分配智能体：${assignUser?.username ?? ''}`}
        open={assignUser !== null}
        width={720}
        onOk={saveAssignments}
        onCancel={() => setAssignUser(null)}
      >
        <Transfer
          dataSource={agentOptions.map((agent) => ({
            key: keyOf(agent.owner_id, agent.agent_id),
            title: agent.name,
          }))}
          titles={['可分配', '已分配']}
          targetKeys={assignKeys}
          onChange={(keys) => setAssignKeys(keys as string[])}
          render={(item) => item.title ?? ''}
          listStyle={{ width: 300, height: 360 }}
        />
      </Modal>

      <Modal
        title={`编辑用户：${editUser?.username ?? ''}`}
        open={editUser !== null}
        onOk={() => void saveEdit()}
        onCancel={() => setEditUser(null)}
        destroyOnClose
        afterOpenChange={(open) => {
          if (open && editUser) {
            editForm.setFieldsValue({
              display_name: editUser.display_name,
              role: editUser.role,
              status: editUser.status,
            });
          }
        }}
      >
        <Form form={editForm} layout="vertical">
          <Form.Item name="display_name" label="显示名">
            <Input />
          </Form.Item>
          <Form.Item name="role" label="角色">
            <Select
              options={[
                { value: 'user', label: 'user' },
                { value: 'admin', label: 'admin' },
              ]}
            />
          </Form.Item>
          <Form.Item name="status" label="状态">
            <Select
              options={[
                { value: 'active', label: '启用' },
                { value: 'disabled', label: '禁用' },
              ]}
            />
          </Form.Item>
        </Form>
      </Modal>

      <Modal
        title={`删除用户：${deleteTarget?.username ?? ''}`}
        open={deleteTarget !== null}
        okText="删除"
        okButtonProps={{ danger: true }}
        onOk={() => void confirmDelete()}
        onCancel={() => setDeleteTarget(null)}
        destroyOnClose
        afterOpenChange={(open) => {
          if (open) deleteForm.resetFields();
        }}
      >
        <Alert
          type="warning"
          showIcon
          message="删除不可恢复"
          description="该用户的智能体分配、会话、空间与轨迹会一并删除。"
          style={{ marginBottom: 12 }}
        />
        <Form form={deleteForm} layout="vertical">
          <Form.Item
            name="confirm_name"
            label={`输入用户名 ${deleteTarget?.username ?? ''} 确认`}
            rules={[{ required: true, message: '请输入用户名' }]}
          >
            <Input autoComplete="off" />
          </Form.Item>
        </Form>
      </Modal>
    </div>
  );
}
