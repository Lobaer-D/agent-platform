import { Button, Empty, Modal, Space, Table, Tag, message } from 'antd';
import type { ColumnsType } from 'antd/es/table';
import { useEffect, useState } from 'react';

import { api, errorMessage } from '@/api/client';
import type { ConfiguredAgent } from './AgentConfigDrawer';

interface MarketItem {
  id: string;
  name: string;
  description?: string;
  source: 'manual' | 'upload' | 'hub';
  hub_id?: string;
  version?: string | null;
}

/**
 * Pick an item already published in the MCP / skill market and bind it
 * to the agent. The market is the only source of bindings, so an agent
 * never re-downloads or re-uploads the same resource.
 */
export function MarketPicker({
  open,
  kind,
  agent,
  boundNames,
  onClose,
  onBound,
}: {
  open: boolean;
  kind: 'mcp' | 'skill';
  agent: ConfiguredAgent | null;
  boundNames: string[];
  onClose: () => void;
  onBound: () => Promise<void> | void;
}) {
  const [items, setItems] = useState<MarketItem[]>([]);
  const [loading, setLoading] = useState(false);
  const [bound, setBound] = useState<string[]>(boundNames);
  const [bindingId, setBindingId] = useState<string>();

  useEffect(() => {
    setBound(boundNames);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [boundNames.join('\u0000')]);

  useEffect(() => {
    if (!open) return;
    setLoading(true);
    api
      .get(kind === 'mcp' ? '/api/admin/market/mcps' : '/api/admin/market/skills')
      .then(({ data }) => setItems(data.items ?? []))
      .catch((error) => message.error(errorMessage(error)))
      .finally(() => setLoading(false));
  }, [open, kind]);

  const bind = async (item: MarketItem) => {
    if (!agent) return;
    setBindingId(item.id);
    try {
      await api.post(
        `/api/admin/agents/${agent.agent_id}/${
          kind === 'mcp' ? 'mcps' : 'skills'
        }/from-market`,
        { market_id: item.id },
        { params: { owner_id: agent.owner_id } },
      );
      setBound((prev) => [...prev, item.name]);
      await onBound();
      message.success(`已绑定：${item.name}`);
    } catch (error) {
      message.error(errorMessage(error));
    } finally {
      setBindingId(undefined);
    }
  };

  const columns: ColumnsType<MarketItem> = [
    {
      title: '名称',
      dataIndex: 'name',
      render: (name: string, row) => (
        <Space size={6}>
          <span>{name}</span>
          {row.version ? <Tag>v{row.version}</Tag> : null}
        </Space>
      ),
    },
    {
      title: '来源',
      key: 'source',
      width: 110,
      render: (_, row) => (
        <Tag color={row.source === 'hub' ? 'blue' : 'green'}>
          {row.source === 'hub'
            ? row.hub_id || '社区'
            : row.source === 'manual'
              ? '手动'
              : '上传'}
        </Tag>
      ),
    },
    {
      title: '描述',
      dataIndex: 'description',
      render: (description?: string) => (
        <div
          style={{
            maxHeight: 72,
            overflowY: 'auto',
            whiteSpace: 'pre-wrap',
            overflowWrap: 'anywhere',
            color: 'rgba(0, 0, 0, 0.65)',
          }}
        >
          {description || '—'}
        </div>
      ),
    },
    {
      title: '操作',
      key: 'actions',
      width: 100,
      render: (_, row) =>
        bound.includes(row.name) ? (
          <Tag color="green">已绑定</Tag>
        ) : (
          <Button
            type="link"
            size="small"
            loading={bindingId === row.id}
            disabled={bindingId !== undefined && bindingId !== row.id}
            onClick={() => void bind(row)}
          >
            绑定
          </Button>
        ),
    },
  ];

  return (
    <Modal
      title={kind === 'mcp' ? '从 MCP 市场绑定' : '从技能市场绑定'}
      open={open}
      onCancel={onClose}
      footer={null}
      width={760}
      destroyOnClose
    >
      <Table
        rowKey="id"
        size="small"
        tableLayout="fixed"
        loading={loading}
        columns={columns}
        dataSource={items}
        pagination={{ pageSize: 10, showSizeChanger: false }}
        scroll={{ y: 400 }}
        locale={{
          emptyText: (
            <Empty
              description={
                kind === 'mcp'
                  ? 'MCP 市场还没有内容，请先到「MCP市场」添加'
                  : '技能市场还没有内容，请先到「技能市场」上传或安装'
              }
            />
          ),
        }}
      />
    </Modal>
  );
}
