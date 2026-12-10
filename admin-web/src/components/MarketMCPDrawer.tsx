import {
  Alert,
  Button,
  Collapse,
  Descriptions,
  Drawer,
  Form,
  Input,
  Modal,
  Segmented,
  Select,
  Space,
  Spin,
  Tabs,
  Tag,
  message,
} from 'antd';
import { useEffect, useMemo, useRef, useState } from 'react';

import { api, errorMessage } from '@/api/client';
import {
  JsonSchemaForm,
  initialArgs,
  missingRequired,
  type JsonSchema,
} from './JsonSchemaForm';

interface ToolItem {
  name: string;
  description: string;
  input_schema: JsonSchema;
  read_only: boolean;
  enabled: boolean;
}

interface MCPDetail {
  id: string;
  name: string;
  description: string;
  source: string;
  config: {
    name?: string;
    mcp_config?: {
      type?: string;
      command?: string;
      url?: string;
      args?: string[];
      env?: Record<string, string>;
      headers?: Record<string, string>;
    };
  };
  created_at?: string;
  updated_at?: string;
}

interface CallResult {
  ok: boolean;
  elapsed_ms: number;
  content: Array<Record<string, unknown>>;
  error: string | null;
  truncated: boolean;
}

function masked(value?: Record<string, string>) {
  return Object.fromEntries(
    Object.keys(value ?? {}).map((key) => [key, '••••']),
  );
}

function parseArgs(
  text: string,
  invalidMessage = '参数不是合法 JSON',
): Record<string, unknown> | null {
  let parsed: unknown;
  try {
    parsed = JSON.parse(text);
  } catch {
    message.error(invalidMessage);
    return null;
  }
  if (parsed === null || typeof parsed !== 'object' || Array.isArray(parsed)) {
    message.error('参数必须是 JSON 对象');
    return null;
  }
  return parsed as Record<string, unknown>;
}

export function MarketMCPDrawer({
  marketId,
  onClose,
  onChanged,
}: {
  marketId: string | null;
  onClose: () => void;
  onChanged: () => void;
}) {
  const [detail, setDetail] = useState<MCPDetail | null>(null);
  const [boundAgents, setBoundAgents] = useState(0);
  const [tools, setTools] = useState<ToolItem[]>([]);
  const [toolsError, setToolsError] = useState('');
  const [loadingTools, setLoadingTools] = useState(false);
  const [activeTab, setActiveTab] = useState('overview');
  const [revealed, setRevealed] = useState(false);
  const [selectedTool, setSelectedTool] = useState<string | undefined>();
  const [mode, setMode] = useState<'form' | 'json'>('form');
  const [args, setArgs] = useState<Record<string, unknown>>({});
  const [jsonText, setJsonText] = useState('{}');
  const [running, setRunning] = useState(false);
  const [result, setResult] = useState<CallResult | null>(null);
  const [editOpen, setEditOpen] = useState(false);
  const [saving, setSaving] = useState(false);
  const [syncing, setSyncing] = useState(false);
  const [editForm] = Form.useForm();
  const marketIdRef = useRef<string | null>(marketId);

  const currentTool = useMemo(
    () => tools.find((tool) => tool.name === selectedTool),
    [tools, selectedTool],
  );

  const loadDetail = async (id: string) => {
    const { data } = await api.get(`/api/admin/market/mcps/${id}`);
    if (marketIdRef.current !== id) return;
    setDetail(data.mcp);
    setBoundAgents(data.bound_agents ?? 0);
  };

  const loadTools = async (id: string, refresh = false) => {
    setLoadingTools(true);
    setToolsError('');
    try {
      const { data } = await api.get(
        `/api/admin/market/mcps/${id}/tools`,
        { params: refresh ? { refresh: true } : undefined },
      );
      if (marketIdRef.current !== id) return;
      if (data.error) {
        setToolsError(data.error);
      } else {
        setTools(data.tools ?? []);
        setToolsError('');
      }
    } catch (error) {
      if (marketIdRef.current === id) setToolsError(errorMessage(error));
    } finally {
      if (marketIdRef.current === id) setLoadingTools(false);
    }
  };

  useEffect(() => {
    marketIdRef.current = marketId;
    if (!marketId) return;
    setDetail(null);
    setTools([]);
    setToolsError('');
    setLoadingTools(false);
    setResult(null);
    setSelectedTool(undefined);
    setActiveTab('overview');
    setRevealed(false);
    setRunning(false);
    void loadDetail(marketId).catch((error) => {
      if (marketIdRef.current === marketId) {
        message.error(errorMessage(error));
      }
    });
    void loadTools(marketId);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [marketId]);

  const selectTool = (name: string) => {
    const tool = tools.find((item) => item.name === name);
    const nextArgs = tool ? initialArgs(tool.input_schema) : {};
    setSelectedTool(name);
    setArgs(nextArgs);
    setJsonText(JSON.stringify(nextArgs, null, 2));
    setResult(null);
    setActiveTab('test');
  };

  const run = async () => {
    if (!marketId || !selectedTool) return;
    const id = marketId;
    let payload = args;
    if (mode === 'json') {
      const parsed = parseArgs(jsonText);
      if (!parsed) return;
      payload = parsed;
    }
    const missing = missingRequired(
      currentTool?.input_schema ?? {},
      payload,
    );
    if (missing.length > 0) {
      message.error(`请填写必填参数：${missing.join('、')}`);
      return;
    }
    setRunning(true);
    setResult(null);
    try {
      const { data } = await api.post(
        `/api/admin/market/mcps/${id}/tools/${encodeURIComponent(
          selectedTool,
        )}/call`,
        { arguments: payload },
      );
      if (marketIdRef.current !== id) return;
      setResult(data);
    } catch (error) {
      if (marketIdRef.current !== id) return;
      setResult({
        ok: false,
        elapsed_ms: 0,
        content: [],
        error: errorMessage(error),
        truncated: false,
      });
    } finally {
      if (marketIdRef.current === id) setRunning(false);
    }
  };

  const saveEdit = async () => {
    if (!marketId) return;
    const id = marketId;
    const values = await editForm.validateFields();
    let config: unknown;
    try {
      config = JSON.parse(values.config);
    } catch {
      message.error('MCP 配置不是合法 JSON');
      return;
    }
    setSaving(true);
    try {
      await api.put(`/api/admin/market/mcps/${id}`, {
        name: values.name,
        description: values.description ?? '',
        config,
      });
      if (marketIdRef.current !== id) return;
      message.success('已保存');
      setEditOpen(false);
      await loadDetail(id);
      await loadTools(id, true);
      onChanged();
    } catch (error) {
      if (marketIdRef.current === id) {
        message.error(errorMessage(error));
      }
    } finally {
      setSaving(false);
    }
  };

  const sync = async () => {
    if (!marketId) return;
    setSyncing(true);
    try {
      const { data } = await api.post(
        `/api/admin/market/mcps/${marketId}/sync`,
      );
      message.success(
        `已同步 ${data.updated_agents} 个智能体、${data.updated_mcps} 个 MCP；下次会话生效`,
      );
      onChanged();
    } catch (error) {
      message.error(errorMessage(error));
    } finally {
      setSyncing(false);
    }
  };

  const config = detail?.config;
  const mcpConfig = config?.mcp_config;

  return (
    <Drawer
      title={`MCP 详情：${detail?.name ?? ''}`}
      width="min(880px, 100vw)"
      open={marketId !== null}
      onClose={onClose}
      extra={
        <Space>
          <Button onClick={() => setEditOpen(true)} disabled={!detail}>
            编辑
          </Button>
          <Button
            loading={syncing}
            onClick={() =>
              Modal.confirm({
                title: '同步到已绑定智能体？',
                content: `将更新 ${boundAgents} 个智能体；仅更新配置，运行中的会话下次访问生效。`,
                okText: '同步',
                cancelText: '取消',
                onOk: () => sync(),
              })
            }
            disabled={!detail}
          >
            同步到已绑定智能体
          </Button>
        </Space>
      }
    >
      {!detail ? (
        <Spin />
      ) : (
        <Tabs
          activeKey={activeTab}
          onChange={setActiveTab}
          items={[
            {
              key: 'overview',
              label: '概览',
              children: (
                <>
                  <Descriptions column={1} size="small" bordered>
                    <Descriptions.Item label="名称">
                      {detail.name}
                    </Descriptions.Item>
                    <Descriptions.Item label="来源">
                      {detail.source === 'hub' ? 'Hub' : '手动'}
                    </Descriptions.Item>
                    <Descriptions.Item label="描述">
                      {detail.description || '—'}
                    </Descriptions.Item>
                    <Descriptions.Item label="绑定智能体">
                      {boundAgents}
                    </Descriptions.Item>
                    <Descriptions.Item label="类型">
                      {mcpConfig?.type ?? '—'}
                    </Descriptions.Item>
                    <Descriptions.Item label="命令/地址">
                      {mcpConfig?.command ?? mcpConfig?.url ?? '—'}
                    </Descriptions.Item>
                    <Descriptions.Item label="参数">
                      {mcpConfig?.args?.length
                        ? mcpConfig.args.join(' ')
                        : '—'}
                    </Descriptions.Item>
                    <Descriptions.Item label="环境变量">
                      <pre style={{ margin: 0 }}>
                        {JSON.stringify(
                          revealed
                            ? mcpConfig?.env ?? {}
                            : masked(mcpConfig?.env),
                          null,
                          2,
                        )}
                      </pre>
                    </Descriptions.Item>
                    <Descriptions.Item label="请求头">
                      <pre style={{ margin: 0 }}>
                        {JSON.stringify(
                          revealed
                            ? mcpConfig?.headers ?? {}
                            : masked(mcpConfig?.headers),
                          null,
                          2,
                        )}
                      </pre>
                    </Descriptions.Item>
                  </Descriptions>
                  <Button
                    size="small"
                    style={{ marginTop: 12 }}
                    onClick={() => setRevealed((value) => !value)}
                  >
                    {revealed ? '隐藏敏感配置' : '显示敏感配置'}
                  </Button>
                </>
              ),
            },
            {
              key: 'tools',
              label: `工具（${tools.length}）`,
              children: (
                <>
                  <Space style={{ marginBottom: 12 }}>
                    <Button
                      size="small"
                      loading={loadingTools}
                      onClick={() =>
                        marketId && void loadTools(marketId, true)
                      }
                    >
                      刷新
                    </Button>
                  </Space>
                  {toolsError && (
                    <Alert
                      type="error"
                      showIcon
                      message="工具加载失败"
                      description={toolsError}
                      action={
                        <Button
                          size="small"
                          onClick={() =>
                            marketId && void loadTools(marketId, true)
                          }
                        >
                          重试
                        </Button>
                      }
                      style={{ marginBottom: 12 }}
                    />
                  )}
                  <Collapse
                    items={tools.map((tool) => ({
                      key: tool.name,
                      label: (
                        <Space>
                          <span>{tool.name}</span>
                          {tool.read_only && <Tag>只读</Tag>}
                        </Space>
                      ),
                      children: (
                        <>
                          <p>{tool.description || '无描述'}</p>
                          <pre
                            style={{
                              background: '#F7F8F9',
                              padding: 12,
                              borderRadius: 8,
                              overflow: 'auto',
                            }}
                          >
                            {JSON.stringify(tool.input_schema, null, 2)}
                          </pre>
                          <Button
                            size="small"
                            type="primary"
                            onClick={() => selectTool(tool.name)}
                          >
                            去测试
                          </Button>
                        </>
                      ),
                    }))}
                  />
                </>
              ),
            },
            {
              key: 'test',
              label: '调用测试',
              children: (
                <>
                  <Space style={{ marginBottom: 12 }} wrap>
                    <Select
                      style={{ width: 280 }}
                      placeholder="选择工具"
                      value={selectedTool}
                      options={tools.map((tool) => ({
                        value: tool.name,
                        label: tool.name,
                      }))}
                      onChange={selectTool}
                    />
                    <Segmented
                      value={mode}
                      onChange={(value) => {
                        const next = value as 'form' | 'json';
                        if (next === 'json') {
                          setJsonText(JSON.stringify(args, null, 2));
                        } else {
                          const parsed = parseArgs(
                            jsonText,
                            'JSON 非法，无法切换到表单',
                          );
                          if (!parsed) return;
                          setArgs(parsed);
                        }
                        setMode(next);
                      }}
                      options={[
                        { value: 'form', label: '自动表单' },
                        { value: 'json', label: '原始 JSON' },
                      ]}
                    />
                    <Button
                      type="primary"
                      loading={running}
                      disabled={!selectedTool}
                      onClick={() => void run()}
                    >
                      执行
                    </Button>
                  </Space>
                  {!selectedTool ? (
                    <Alert
                      type="info"
                      showIcon
                      message="请先选择一个工具"
                    />
                  ) : mode === 'form' ? (
                    <JsonSchemaForm
                      key={selectedTool}
                      schema={currentTool?.input_schema ?? {}}
                      value={args}
                      onChange={setArgs}
                    />
                  ) : (
                    <Input.TextArea
                      rows={10}
                      value={jsonText}
                      onChange={(event) => setJsonText(event.target.value)}
                      style={{ fontFamily: 'monospace' }}
                    />
                  )}
                  {result && (
                    <div style={{ marginTop: 16 }}>
                      <Space style={{ marginBottom: 8 }}>
                        <Tag color={result.ok ? 'green' : 'red'}>
                          {result.ok ? '成功' : '失败'}
                        </Tag>
                        <span>{result.elapsed_ms} ms</span>
                        {result.truncated && <Tag>结果已截断</Tag>}
                      </Space>
                      {result.error && (
                        <Alert
                          type="error"
                          showIcon
                          message={result.error}
                          style={{ marginBottom: 8 }}
                        />
                      )}
                      <pre
                        style={{
                          background: '#F7F8F9',
                          padding: 12,
                          borderRadius: 8,
                          maxHeight: 360,
                          overflow: 'auto',
                        }}
                      >
                        {JSON.stringify(result.content, null, 2)}
                      </pre>
                    </div>
                  )}
                </>
              ),
            },
          ]}
        />
      )}

      <Modal
        title="编辑 MCP"
        open={editOpen}
        onOk={() => void saveEdit()}
        confirmLoading={saving}
        onCancel={() => setEditOpen(false)}
        width={680}
        destroyOnClose
        afterOpenChange={(open) => {
          if (open && detail) {
            editForm.setFieldsValue({
              name: detail.name,
              description: detail.description,
              config: JSON.stringify(detail.config, null, 2),
            });
          }
        }}
      >
        <Form form={editForm} layout="vertical">
          <Form.Item
            name="name"
            label="名称"
            rules={[{ required: true, message: '请填写名称' }]}
          >
            <Input />
          </Form.Item>
          <Form.Item name="description" label="描述">
            <Input />
          </Form.Item>
          <Form.Item
            name="config"
            label="MCP 配置（JSON）"
            rules={[{ required: true, message: '请填写配置' }]}
          >
            <Input.TextArea
              rows={14}
              style={{ fontFamily: 'monospace' }}
            />
          </Form.Item>
        </Form>
      </Modal>
    </Drawer>
  );
}
