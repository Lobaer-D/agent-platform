import { DownloadOutlined, SearchOutlined } from '@ant-design/icons';
import {
  Alert,
  Avatar,
  Button,
  Empty,
  Input,
  List,
  Modal,
  Space,
  Spin,
  Tabs,
  Tag,
  Typography,
  message,
} from 'antd';
import { useEffect, useRef, useState } from 'react';

import { api, errorMessage } from '@/api/client';
import type { ConfiguredAgent } from './AgentConfigDrawer';

export type HubKind = 'mcp' | 'skill';

interface HubInfo {
  hub_id: string;
  display_name: string;
  description?: string;
  icon_url?: string;
}

interface HubCard {
  id: string;
  name: string;
  display_name?: string;
  description?: string;
  version?: string;
  author?: string | null;
  icon_url?: string | null;
  tags?: string[];
  installs?: number | null;
  downloads?: number | null;
  auth?: 'none' | 'inputs';
  inputs_schema?: Record<string, unknown>;
}

const PAGE_SIZE = 40;

/** Seed the install form with the schema's defaults / empty inputs. */
function defaultsFromSchema(
  schema: Record<string, unknown> | undefined,
): string {
  const properties = (schema?.properties ?? {}) as Record<
    string,
    { default?: unknown }
  >;
  if (Object.keys(properties).length === 0) return '';
  const values: Record<string, unknown> = {};
  for (const [key, spec] of Object.entries(properties)) {
    values[key] = spec?.default ?? '';
  }
  return JSON.stringify(values, null, 2);
}

/**
 * Browse one resource hub the way the AgentScope web UI does: pick a
 * source, then read every card it publishes as a list. No card dropdown —
 * descriptions, tags, versions and install state are part of the choice.
 *
 * Installing MCPs collects the card's `inputs_schema` answers as JSON;
 * skills just need a local name (and pin the card's version).
 */
export function HubBrowser({
  open,
  kind,
  agent,
  target = 'agent',
  presentNames,
  onClose,
  onInstalled,
}: {
  open: boolean;
  kind: HubKind;
  /** Required when ``target`` is ``agent``. */
  agent: ConfiguredAgent | null;
  /**
   * ``agent`` installs directly onto an agent (legacy); ``market`` adds
   * the card to the shared market instead.
   */
  target?: 'agent' | 'market';
  /** Names already installed, shown as "已添加". */
  presentNames: string[];
  onClose: () => void;
  onInstalled: () => Promise<void> | void;
}) {
  const isMcp = kind === 'mcp';
  const toMarket = target === 'market';
  const [hubs, setHubs] = useState<HubInfo[]>([]);
  const [hubsLoading, setHubsLoading] = useState(false);
  const [hubId, setHubId] = useState<string>();
  const [query, setQuery] = useState('');
  const [cards, setCards] = useState<HubCard[]>([]);
  const [nextCursor, setNextCursor] = useState<string | null>(null);
  const [loading, setLoading] = useState(false);
  const [loadingMore, setLoadingMore] = useState(false);

  const [installing, setInstalling] = useState<HubCard | null>(null);
  const [installName, setInstallName] = useState('');
  const [installValues, setInstallValues] = useState('');
  const [submitting, setSubmitting] = useState(false);

  // Bumped on every hub/search change so a stale response cannot land
  // after a newer one and overwrite the list.
  const requestId = useRef(0);

  const loadCards = async (
    targetHub: string,
    q: string,
    append = false,
    cursor?: string | null,
  ) => {
    const id = append ? requestId.current : ++requestId.current;
    if (append) {
      setLoadingMore(true);
    } else {
      setLoading(true);
      setNextCursor(null);
    }
    try {
      const { data } = await api.get(
        `/hub/${kind}/${encodeURIComponent(targetHub)}/cards`,
        {
          params: {
            q: q || undefined,
            limit: PAGE_SIZE,
            cursor: cursor ?? undefined,
          },
        },
      );
      if (id !== requestId.current) return;
      const page: HubCard[] = data.cards ?? [];
      setCards((prev) => (append ? [...prev, ...page] : page));
      setNextCursor(data.next_cursor ?? null);
    } catch (error) {
      if (id === requestId.current) message.error(errorMessage(error));
    } finally {
      if (id === requestId.current) {
        setLoading(false);
        setLoadingMore(false);
      }
    }
  };

  // Reset and load the hub list whenever the browser opens.
  useEffect(() => {
    if (!open) return;
    setHubs([]);
    setHubId(undefined);
    setQuery('');
    setCards([]);
    setNextCursor(null);
    setInstalling(null);
    setHubsLoading(true);
    api
      .get(`/hub/${kind}`)
      .then(({ data }) => {
        const list: HubInfo[] = data ?? [];
        setHubs(list);
        if (list.length > 0) setHubId(list[0].hub_id);
      })
      .catch((error) => message.error(errorMessage(error)))
      .finally(() => setHubsLoading(false));
  }, [open, kind]);

  // Debounced card search; the hub may answer `q` from its own index.
  useEffect(() => {
    if (!open || !hubId) return;
    const timer = setTimeout(() => {
      void loadCards(hubId, query);
    }, query ? 300 : 0);
    return () => clearTimeout(timer);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [open, hubId, query]);

  const installed = new Set(presentNames.map((name) => name.toLowerCase()));

  const startInstall = (card: HubCard) => {
    setInstalling(card);
    setInstallName(card.name);
    setInstallValues(isMcp ? defaultsFromSchema(card.inputs_schema) : '');
  };

  const submitInstall = async () => {
    if (!installing || !hubId || (!toMarket && !agent)) return;
    const name = installName.trim();
    if (!name) {
      message.error('请填写安装名称');
      return;
    }
    let values: Record<string, unknown> = {};
    if (isMcp && installValues.trim()) {
      try {
        values = JSON.parse(installValues) as Record<string, unknown>;
      } catch {
        message.error('参数不是合法 JSON');
        return;
      }
    }
    setSubmitting(true);
    try {
      if (toMarket) {
        await api.post(
          isMcp
            ? '/api/admin/market/mcps/from-hub'
            : '/api/admin/market/skills/from-hub',
          {
            hub_id: hubId,
            card_id: installing.id,
            name,
            description: installing.description ?? '',
            version: isMcp ? undefined : installing.version ?? null,
            values: isMcp ? values : undefined,
          },
        );
      } else if (agent) {
        if (isMcp) {
          await api.post(
            `/api/admin/agents/${agent.agent_id}/mcps/from-hub`,
            {
              hub_id: hubId,
              card_id: installing.id,
              name,
              values,
            },
            { params: { owner_id: agent.owner_id } },
          );
        } else {
          await api.post(
            `/api/admin/agents/${agent.agent_id}/skills/from-hub`,
            {
              hub_id: hubId,
              card_id: installing.id,
              name,
              version: installing.version ?? null,
            },
            { params: { owner_id: agent.owner_id } },
          );
        }
      }
      await onInstalled();
      message.success(
        toMarket
          ? isMcp
            ? 'MCP 已加入市场'
            : '技能已加入市场'
          : isMcp
            ? 'MCP 已添加'
            : '技能已添加',
      );
      setInstalling(null);
    } catch (error) {
      message.error(errorMessage(error));
    } finally {
      setSubmitting(false);
    }
  };

  const title = isMcp ? '从 MCP 源安装' : '从社区安装技能';

  return (
    <>
      <Modal
        title={title}
        open={open}
        onCancel={onClose}
        footer={null}
        width={860}
        destroyOnClose
      >
        {hubsLoading ? (
          <div style={{ textAlign: 'center', padding: 40 }}>
            <Spin />
          </div>
        ) : hubs.length === 0 ? (
          <Empty description="没有可用的资源源" />
        ) : (
          <>
            <Tabs
              activeKey={hubId}
              onChange={(value) => {
                setHubId(value);
                setQuery('');
              }}
              items={hubs.map((hub) => ({
                key: hub.hub_id,
                label: hub.display_name,
              }))}
            />
            <Input
              allowClear
              prefix={<SearchOutlined />}
              placeholder={isMcp ? '搜索 MCP 名称或描述' : '搜索技能名称或描述'}
              value={query}
              onChange={(event) => setQuery(event.target.value)}
              style={{ marginBottom: 12 }}
            />
            <div style={{ maxHeight: 440, overflowY: 'auto' }}>
              {loading ? (
                <div style={{ textAlign: 'center', padding: 40 }}>
                  <Spin />
                </div>
              ) : cards.length === 0 ? (
                <Empty description={query ? '没有匹配的结果' : '该源暂无可安装的条目'} />
              ) : (
                <List
                  dataSource={cards}
                  split
                  renderItem={(card) => {
                    const added = installed.has(card.name.toLowerCase());
                    const label = card.display_name || card.name;
                    return (
                      <List.Item
                        actions={[
                          added ? (
                            <Tag key="added" color="green">
                              已添加
                            </Tag>
                          ) : (
                            <Button
                              key="install"
                              type="primary"
                              ghost
                              icon={<DownloadOutlined />}
                              onClick={() => startInstall(card)}
                            >
                              安装
                            </Button>
                          ),
                        ]}
                      >
                        <List.Item.Meta
                          avatar={
                            <Avatar
                              shape="square"
                              src={card.icon_url ?? undefined}
                              alt={label}
                            >
                              {label.slice(0, 1).toUpperCase()}
                            </Avatar>
                          }
                          title={
                            <Space size={6} wrap>
                              <span>{label}</span>
                              {card.author ? (
                                <Typography.Text type="secondary">
                                  @{card.author}
                                </Typography.Text>
                              ) : null}
                              {card.version ? (
                                <Tag>v{card.version}</Tag>
                              ) : null}
                              {isMcp && card.auth === 'inputs' ? (
                                <Tag color="orange">需配置</Tag>
                              ) : null}
                              {(card.tags ?? []).slice(0, 4).map((tag) => (
                                <Tag key={tag}>{tag}</Tag>
                              ))}
                            </Space>
                          }
                          description={
                            <>
                              <div>{card.description}</div>
                              {card.installs != null || card.downloads != null ? (
                                <Typography.Text type="secondary">
                                  {card.installs != null
                                    ? `安装 ${card.installs}`
                                    : ''}
                                  {card.installs != null &&
                                  card.downloads != null
                                    ? ' · '
                                    : ''}
                                  {card.downloads != null
                                    ? `下载 ${card.downloads}`
                                    : ''}
                                </Typography.Text>
                              ) : null}
                            </>
                          }
                        />
                      </List.Item>
                    );
                  }}
                />
              )}
              {nextCursor ? (
                <div style={{ textAlign: 'center', marginTop: 12 }}>
                  <Button
                    loading={loadingMore}
                    onClick={() => {
                      if (hubId) {
                        void loadCards(hubId, query, true, nextCursor);
                      }
                    }}
                  >
                    加载更多
                  </Button>
                </div>
              ) : null}
            </div>
          </>
        )}
      </Modal>

      <Modal
        title={`${isMcp ? '安装 MCP' : '安装技能'}：${
          installing?.display_name ?? installing?.name ?? ''
        }`}
        open={installing !== null}
        onOk={() => void submitInstall()}
        okText="安装"
        confirmLoading={submitting}
        onCancel={() => setInstalling(null)}
        width={620}
      >
        <Space direction="vertical" style={{ width: '100%' }} size={12}>
          <div>
            <label htmlFor="hub-install-name">
              <Typography.Text strong>安装名称</Typography.Text>
            </label>
            <Input
              id="hub-install-name"
              value={installName}
              onChange={(event) => setInstallName(event.target.value)}
              placeholder={installing?.name}
            />
          </div>
          {isMcp && installValues ? (
            <div>
              <label htmlFor="hub-install-values">
                <Typography.Text strong>参数（JSON）</Typography.Text>
              </label>
              <Input.TextArea
                id="hub-install-values"
                rows={6}
                value={installValues}
                onChange={(event) => setInstallValues(event.target.value)}
                style={{ fontFamily: 'monospace' }}
              />
              <Alert
                type="info"
                showIcon
                message="该 MCP 需要凭据或配置；请把 JSON 中的值补全后安装。"
                style={{ marginTop: 8 }}
              />
            </div>
          ) : null}
          {!isMcp && installing?.version ? (
            <Typography.Text type="secondary">
              将安装固定版本 v{installing.version}
            </Typography.Text>
          ) : null}
        </Space>
      </Modal>
    </>
  );
}
