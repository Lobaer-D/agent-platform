import {
  Button,
  Card,
  Col,
  DatePicker,
  Descriptions,
  Empty,
  Row,
  Select,
  Space,
  Spin,
  Table,
  Tabs,
  Tag,
  Typography,
  message,
} from 'antd';
import type { ColumnsType } from 'antd/es/table';
import type { Dayjs } from 'dayjs';
import { useEffect, useMemo, useRef, useState } from 'react';

import { api, errorMessage } from '@/api/client';
import { formatDateTime as formatTime } from '@/utils/datetime';
import {
  fetchLangfuseLink,
  fetchTraceMessages,
  fetchTraceOperations,
  fetchTraceSessions,
  fetchTraceSummary,
  type TraceLangfuseLink,
  type TraceMessage,
  type TraceOperations,
  type TraceScope,
  type TraceSessionItem,
  type TraceSummary,
} from '@/api/traces';
import { MessageTimeline } from '@/components/trace/MessageTimeline';
import { OperationsTimeline } from '@/components/trace/OperationsTimeline';

interface UserOption {
  id: string;
  username: string;
  display_name: string;
}

interface AgentOption {
  owner_id: string;
  agent_id: string;
  name: string;
}

type DateRange = [Dayjs | null, Dayjs | null] | null;

const { RangePicker } = DatePicker;

export function TracesPage() {
  const [users, setUsers] = useState<UserOption[]>([]);
  const [assigned, setAssigned] = useState<AgentOption[]>([]);
  const [allAgents, setAllAgents] = useState<AgentOption[]>([]);
  const [userId, setUserId] = useState<string>();
  const [agentId, setAgentId] = useState<string>();
  const [scope, setScope] = useState<TraceScope>('all');
  const [range, setRange] = useState<DateRange>(null);

  const [rows, setRows] = useState<TraceSessionItem[]>([]);
  const [total, setTotal] = useState(0);
  const [page, setPage] = useState(1);
  const [loadingSessions, setLoadingSessions] = useState(false);

  const [selected, setSelected] = useState<TraceSessionItem | null>(null);
  const [messages, setMessages] = useState<TraceMessage[]>([]);
  const [hasMore, setHasMore] = useState(false);
  const [nextBefore, setNextBefore] = useState<string | null>(null);
  const [summary, setSummary] = useState<TraceSummary | null>(null);
  const [langfuseLink, setLangfuseLink] = useState<TraceLangfuseLink | null>(
    null,
  );
  const [loadingDetail, setLoadingDetail] = useState(false);
  const [loadingOlder, setLoadingOlder] = useState(false);

  const [activeTab, setActiveTab] = useState('overview');
  const [operations, setOperations] = useState<TraceOperations | null>(null);
  const [loadingOperations, setLoadingOperations] = useState(false);

  const sessionsRequest = useRef(0);
  const detailRequest = useRef(0);
  const olderRequest = useRef(0);
  const operationsRequest = useRef(0);
  const operationsLoadedRef = useRef<string | null>(null);
  const selectedRef = useRef<TraceSessionItem | null>(null);
  selectedRef.current = selected;

  const loadUsers = async (query = '') => {
    try {
      const { data } = await api.get('/api/admin/users', {
        params: { query, page_size: 50 },
      });
      setUsers(data.items as UserOption[]);
    } catch (error) {
      message.error(errorMessage(error));
    }
  };

  useEffect(() => {
    void loadUsers();
    void api
      .get('/api/admin/agents')
      .then(({ data }) => setAllAgents(data.items as AgentOption[]))
      .catch((error) => message.error(errorMessage(error)));
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  useEffect(() => {
    if (!userId) {
      setAssigned([]);
      setAgentId(undefined);
      return;
    }
    void api
      .get(`/api/admin/users/${userId}/agents`)
      .then(({ data }) => setAssigned(data.items as AgentOption[]))
      .catch((error) => message.error(errorMessage(error)));
  }, [userId]);

  const agentNames = useMemo(() => {
    const map = new Map<string, string>();
    allAgents.forEach((agent) => map.set(agent.agent_id, agent.name));
    return map;
  }, [allAgents]);

  const agentOptions = useMemo(() => {
    const ids = new Set(assigned.map((item) => item.agent_id));
    return allAgents
      .filter((agent) => ids.has(agent.agent_id))
      .map((agent) => ({ value: agent.agent_id, label: agent.name }));
  }, [allAgents, assigned]);

  const loadSessions = async (nextPage = page) => {
    if (!userId) {
      sessionsRequest.current += 1;
      setRows([]);
      setTotal(0);
      setPage(1);
      setLoadingSessions(false);
      return;
    }
    const request = ++sessionsRequest.current;
    setLoadingSessions(true);
    try {
      const data = await fetchTraceSessions({
        user_id: userId,
        agent_id: agentId,
        scope,
        from: range?.[0]?.toISOString(),
        to: range?.[1]?.toISOString(),
        page: nextPage,
        page_size: 20,
      });
      if (request !== sessionsRequest.current) return;
      setRows(data.items);
      setTotal(data.total);
      setPage(nextPage);
    } catch (error) {
      if (request !== sessionsRequest.current) return;
      message.error(errorMessage(error));
    } finally {
      if (request === sessionsRequest.current) setLoadingSessions(false);
    }
  };

  useEffect(() => {
    void loadSessions(1);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [userId, agentId, scope, range]);

  const clearOperations = () => {
    operationsRequest.current += 1;
    operationsLoadedRef.current = null;
    setOperations(null);
    setLoadingOperations(false);
  };

  const loadOperations = async (session: TraceSessionItem) => {
    const request = ++operationsRequest.current;
    setLoadingOperations(true);
    try {
      const data = await fetchTraceOperations(session.session_id, {
        user_id: session.user_id,
        agent_id: session.agent_id,
      });
      if (request !== operationsRequest.current) return;
      if (selectedRef.current?.session_id !== session.session_id) return;
      setOperations(data);
      operationsLoadedRef.current = session.session_id;
    } catch (error) {
      if (request !== operationsRequest.current) return;
      if (selectedRef.current?.session_id !== session.session_id) return;
      message.error(errorMessage(error));
    } finally {
      if (request === operationsRequest.current) setLoadingOperations(false);
    }
  };

  const openSession = async (row: TraceSessionItem) => {
    const request = ++detailRequest.current;
    olderRequest.current += 1;
    clearOperations();
    selectedRef.current = row;
    setSelected(row);
    setMessages([]);
    setSummary(null);
    setLangfuseLink(null);
    setHasMore(false);
    setNextBefore(null);
    setLoadingDetail(true);
    setLoadingOlder(false);
    if (activeTab === 'operations') void loadOperations(row);
    try {
      const [messagePage, summaryData, linkData] = await Promise.all([
        fetchTraceMessages(row.session_id, {
          user_id: row.user_id,
          agent_id: row.agent_id,
          limit: 20,
        }),
        fetchTraceSummary(row.session_id, {
          user_id: row.user_id,
          agent_id: row.agent_id,
        }),
        fetchLangfuseLink(row.session_id).catch(() => null),
      ]);
      if (request !== detailRequest.current) return;
      if (selectedRef.current?.session_id !== row.session_id) return;
      setMessages(messagePage.messages);
      setHasMore(messagePage.has_more);
      setNextBefore(messagePage.next_before);
      setSummary(summaryData);
      setLangfuseLink(linkData);
    } catch (error) {
      if (request !== detailRequest.current) return;
      if (selectedRef.current?.session_id !== row.session_id) return;
      message.error(errorMessage(error));
    } finally {
      if (request === detailRequest.current) setLoadingDetail(false);
    }
  };

  const loadOlder = async () => {
    if (!selected || !nextBefore || loadingOlder) return;
    const session = selected;
    const cursor = nextBefore;
    const request = ++olderRequest.current;
    setLoadingOlder(true);
    try {
      const data = await fetchTraceMessages(session.session_id, {
        user_id: session.user_id,
        agent_id: session.agent_id,
        before: cursor,
        limit: 20,
      });
      if (request !== olderRequest.current) return;
      if (selectedRef.current?.session_id !== session.session_id) return;
      setMessages((previous) => [...data.messages, ...previous]);
      setHasMore(data.has_more);
      setNextBefore(data.next_before);
    } catch (error) {
      if (request !== olderRequest.current) return;
      if (selectedRef.current?.session_id !== session.session_id) return;
      message.error(errorMessage(error));
    } finally {
      if (request === olderRequest.current) setLoadingOlder(false);
    }
  };

  const columns: ColumnsType<TraceSessionItem> = [
    {
      title: '会话',
      dataIndex: 'name',
      render: (value: string, row) => value || row.session_id,
    },
    {
      title: '智能体',
      render: (_, row) =>
        agentNames.get(row.agent_id) ?? row.agent_name ?? row.agent_id,
    },
    {
      title: '来源',
      dataIndex: 'source',
      render: (value: TraceSessionItem['source']) => (
        <Tag color={value === 'archived' ? 'orange' : 'green'}>
          {value === 'archived' ? '已归档' : '在线'}
        </Tag>
      ),
    },
    {
      title: '创建时间',
      dataIndex: 'created_at',
      render: (value: string | null) => formatTime(value),
    },
    {
      title: '最后活动',
      dataIndex: 'updated_at',
      render: (value: string | null) => formatTime(value),
    },
    {
      title: '删除人',
      dataIndex: 'deleted_by_username',
      render: (value: string | null) => value ?? '-',
    },
  ];

  return (
    <Card title="对话追踪">
      <Space wrap style={{ marginBottom: 16 }}>
        <Select
          showSearch
          filterOption={false}
          placeholder="搜索用户"
          style={{ width: 220 }}
          value={userId}
          onSearch={(value) => void loadUsers(value)}
          onChange={(value) => {
            setUserId(value);
            setAgentId(undefined);
            setSelected(null);
            clearOperations();
          }}
          options={users.map((user) => ({
            value: user.id,
            label: `${user.display_name || user.username} (${user.username})`,
          }))}
        />
        <Select
          allowClear
          placeholder="全部智能体"
          style={{ width: 200 }}
          value={agentId}
          onChange={(value) => setAgentId(value)}
          options={agentOptions}
        />
        <Select
          style={{ width: 120 }}
          value={scope}
          onChange={(value) => setScope(value as TraceScope)}
          options={[
            { value: 'all', label: '全部' },
            { value: 'live', label: '在线' },
            { value: 'archived', label: '已归档' },
          ]}
        />
        <RangePicker
          value={range}
          onChange={(value) => setRange(value as DateRange)}
        />
        <Button onClick={() => void loadSessions(1)}>刷新</Button>
      </Space>

      <Row gutter={16}>
        <Col xs={24} lg={10}>
          <Table
            rowKey="session_id"
            size="small"
            loading={loadingSessions}
            dataSource={rows}
            columns={columns}
            scroll={{ x: 'max-content' }}
            pagination={{
              current: page,
              total,
              pageSize: 20,
              onChange: (next) => void loadSessions(next),
            }}
            onRow={(row) => ({
              tabIndex: 0,
              role: 'button',
              'aria-label': `查看会话 ${row.session_id}`,
              style: { cursor: 'pointer' },
              onClick: () => void openSession(row),
              onKeyDown: (event) => {
                if (event.key === 'Enter' || event.key === ' ') {
                  event.preventDefault();
                  void openSession(row);
                }
              },
            })}
          />
        </Col>
        <Col xs={24} lg={14}>
          {selected ? (
            <Spin spinning={loadingDetail || loadingOperations}>
              <Tabs
                activeKey={activeTab}
                onChange={(key) => {
                  setActiveTab(key);
                  if (
                    key === 'operations' &&
                    selected &&
                    operationsLoadedRef.current !== selected.session_id
                  ) {
                    void loadOperations(selected);
                  }
                }}
                items={[
                  {
                    key: 'overview',
                    label: '概览',
                    children: summary ? (
                      <div>
                        <Descriptions
                          size="small"
                          column={2}
                          items={[
                            {
                              key: 'source',
                              label: '来源',
                              children:
                                selected.source === 'archived'
                                  ? '已归档'
                                  : '在线',
                            },
                            {
                              key: 'agent',
                              label: '智能体',
                              children:
                                agentNames.get(selected.agent_id) ??
                                selected.agent_name,
                            },
                            {
                              key: 'created',
                              label: '创建时间',
                              children: formatTime(selected.created_at),
                            },
                            {
                              key: 'updated',
                              label: '最后活动',
                              children: formatTime(selected.updated_at),
                            },
                            {
                              key: 'messages',
                              label: '消息数',
                              children: summary.message_count,
                            },
                            {
                              key: 'tools',
                              label: '工具调用',
                              children: summary.tool_call_count,
                            },
                            {
                              key: 'errors',
                              label: '工具失败',
                              children: summary.tool_error_count,
                            },
                            {
                              key: 'tokens',
                              label: 'Token',
                              children: `${summary.prompt_tokens} in / ${summary.completion_tokens} out`,
                            },
                            {
                              key: 'duration',
                              label: '时长',
                              children: `${summary.duration_seconds}s`,
                            },
                            {
                              key: 'deleted',
                              label: '删除人',
                              children:
                                selected.deleted_by_username ?? '-',
                            },
                          ]}
                        />
                        {langfuseLink?.enabled && langfuseLink.url && (
                          <Button
                            style={{ marginTop: 16 }}
                            onClick={() =>
                              window.open(
                                langfuseLink.url!,
                                '_blank',
                                'noopener',
                              )
                            }
                          >
                            在 Langfuse 查看链路
                          </Button>
                        )}
                        {summary.tools.length > 0 && (
                          <Table
                            style={{ marginTop: 16 }}
                            size="small"
                            rowKey="name"
                            pagination={false}
                            dataSource={summary.tools}
                            columns={[
                              { title: '工具', dataIndex: 'name' },
                              { title: '调用', dataIndex: 'calls' },
                              { title: '失败', dataIndex: 'errors' },
                              {
                                title: '总耗时(ms)',
                                dataIndex: 'total_duration_ms',
                              },
                              {
                                title: '最长(ms)',
                                dataIndex: 'max_duration_ms',
                              },
                            ]}
                          />
                        )}
                      </div>
                    ) : (
                      <Empty description="暂无统计" />
                    ),
                  },
                  {
                    key: 'messages',
                    label: '对话时间线',
                    children: (
                      <div>
                        <MessageTimeline messages={messages} />
                        {hasMore && (
                          <Button
                            loading={loadingOlder}
                            disabled={loadingOlder}
                            onClick={() => void loadOlder()}
                          >
                            加载更早消息
                          </Button>
                        )}
                      </div>
                    ),
                  },
                  {
                    key: 'operations',
                    label: '平台操作',
                    children: (
                      <OperationsTimeline
                        items={operations?.items ?? []}
                        total={operations?.total ?? 0}
                        truncated={operations?.truncated ?? false}
                      />
                    ),
                  },
                ]}
              />
            </Spin>
          ) : (
            <Empty description="选择左侧会话查看详情" />
          )}
        </Col>
      </Row>
      <Typography.Text type="secondary">
        工具输入/输出与 thinking 默认折叠；查看对话会写入审计日志。
      </Typography.Text>
    </Card>
  );
}
