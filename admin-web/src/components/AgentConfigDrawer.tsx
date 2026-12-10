import { DeleteOutlined } from '@ant-design/icons';
import {
  Alert,
  Button,
  Drawer,
  Form,
  Input,
  Modal,
  Popconfirm,
  Select,
  Space,
  Table,
  Tabs,
  Tag,
  message,
} from 'antd';
import type { ColumnsType } from 'antd/es/table';
import { useEffect, useRef, useState } from 'react';

import { api, errorMessage } from '@/api/client';
import { MarketPicker } from './MarketPicker';

export interface ConfiguredAgent {
  owner_id: string;
  agent_id: string;
  name: string;
  system_prompt?: string;
}

interface ModelConfig {
  type: string;
  credential_id: string;
  model: string;
  model_class?: string;
  parameters?: Record<string, unknown>;
}

interface TtsModelConfig extends ModelConfig {
  voice_profile_id?: string | null;
}

interface PresetSkill {
  name: string;
  source: 'hub' | 'upload' | 'market';
  hub_id?: string;
  card_id?: string;
  version?: string | null;
  archive_path?: string;
  fmt?: string;
}

interface Preset {
  chat_model_config: ModelConfig | null;
  fallback_chat_model_config: ModelConfig | null;
  tts_model_config: TtsModelConfig | null;
  asr_model_config: ModelConfig | null;
  realtime_model_config: ModelConfig | null;
  knowledge_config: {
    knowledge_base_ids: string[];
    parameters: Record<string, unknown>;
  } | null;
  permission_mode?: string;
  mcps: Array<Record<string, unknown> & { name: string; mcp_config?: { type?: string } }>;
  skills: PresetSkill[];
}

const EMPTY_PRESET: Preset = {
  chat_model_config: null,
  fallback_chat_model_config: null,
  tts_model_config: null,
  asr_model_config: null,
  realtime_model_config: null,
  knowledge_config: null,
  permission_mode: 'default',
  mcps: [],
  skills: [],
};

interface Credential {
  id: string;
  data: { type?: string; name?: string };
}

interface ModelCard {
  name: string;
  label: string;
  model_class: string;
  output_types?: string[];
  parameter_schema?: {
    properties?: Record<string, unknown>;
  };
}

type ThinkingMode = 'default' | 'on' | 'off';

const THINKING_OUTPUT_TYPE = 'application/x-thinking';

const THINKING_OPTIONS: { value: ThinkingMode; label: string }[] = [
  { value: 'default', label: '跟随模型默认' },
  { value: 'on', label: '开启' },
  { value: 'off', label: '关闭' },
];

/**
 * Which tab a field lives on. Validation errors on a hidden tab would
 * otherwise make 保存配置 look like a no-op, so we jump to the tab that
 * holds the first invalid field.
 */
const FIELD_TAB: Record<string, string> = {
  agent_name: 'basic',
  system_prompt: 'basic',
  chat_credential_id: 'model',
  chat_model: 'model',
  chat_thinking: 'model',
  fallback_credential_id: 'model',
  fallback_model: 'model',
  fallback_thinking: 'model',
  tts_credential_id: 'voice',
  tts_model: 'voice',
  tts_voice: 'voice',
  asr_credential_id: 'voice',
  asr_model: 'voice',
  realtime_credential_id: 'voice',
  realtime_model: 'voice',
  permission_mode: 'mode',
  kb_ids: 'knowledge',
};

/**
 * A model is thinking-capable when its card exposes the thinking_enable
 * parameter, or declares the thinking output type. Cards that fail to load
 * (undefined) are treated as unknown, not as unsupported.
 */
function supportsThinking(card: ModelCard | undefined): boolean {
  if (!card) return false;
  if (card.parameter_schema?.properties?.thinking_enable) return true;
  return card.output_types?.includes(THINKING_OUTPUT_TYPE) ?? false;
}

function thinkingModeOf(
  config: ModelConfig | null | undefined,
): ThinkingMode {
  const value = config?.parameters?.thinking_enable;
  if (value === true) return 'on';
  if (value === false) return 'off';
  return 'default';
}

interface KnowledgeBase {
  id: string;
  name: string;
}

interface VoiceModelCard {
  name: string;
  label: string;
  /** Realtime adapter type; TTS/ASR use the credential type instead. */
  model_type?: string;
  parameter_schema?: {
    properties?: Record<string, { enum?: string[]; default?: unknown }>;
  };
}

const PERMISSION_MODES = [
  { value: 'default', label: '默认（每次工具操作需确认）' },
  { value: 'accept_edits', label: '自动接受编辑（工作目录内修改自动允许）' },
  { value: 'explore', label: '只读探索（禁止任何修改）' },
  { value: 'bypass', label: '跳过权限检查（仅限受信/沙箱环境）' },
  { value: 'dont_ask', label: '不询问（所有询问转为拒绝，适合无人值守）' },
];

function normalizePreset(raw: Partial<Preset> | undefined): Preset {
  return {
    ...EMPTY_PRESET,
    ...raw,
    mcps: raw?.mcps ?? [],
    skills: raw?.skills ?? [],
  };
}

function formFields(preset: Preset) {
  const chat = preset.chat_model_config;
  const fallback = preset.fallback_chat_model_config;
  const tts = preset.tts_model_config;
  const asr = preset.asr_model_config;
  const realtime = preset.realtime_model_config;
  return {
    chat_credential_id: chat?.credential_id,
    chat_model: chat?.model,
    chat_thinking: thinkingModeOf(chat),
    fallback_credential_id: fallback?.credential_id,
    fallback_model: fallback?.model,
    fallback_thinking: thinkingModeOf(fallback),
    tts_credential_id: tts?.credential_id,
    tts_type: tts?.type,
    tts_model: tts?.model,
    tts_voice: (tts?.parameters as { voice?: string } | undefined)?.voice,
    asr_credential_id: asr?.credential_id,
    asr_type: asr?.type,
    asr_model: asr?.model,
    realtime_credential_id: realtime?.credential_id,
    realtime_type: realtime?.type,
    realtime_model: realtime?.model,
    kb_ids: preset.knowledge_config?.knowledge_base_ids ?? [],
    permission_mode: preset.permission_mode ?? 'default',
  };
}

export function AgentConfigDrawer({
  agent,
  onClose,
  onSaved,
}: {
  agent: ConfiguredAgent | null;
  onClose: () => void;
  onSaved: () => void;
}) {
  const [form] = Form.useForm();
  const [preset, setPreset] = useState<Preset>(EMPTY_PRESET);
  const [credentials, setCredentials] = useState<Credential[]>([]);
  const [knowledgeBases, setKnowledgeBases] = useState<KnowledgeBase[]>([]);
  const [models, setModels] = useState<Record<string, ModelCard[]>>({});
  const [loading, setLoading] = useState(false);
  const [saving, setSaving] = useState(false);
  const [activeTab, setActiveTab] = useState('basic');

  // Snapshot of the form values right after the preset finishes loading.
  // `form.isFieldsTouched()` cannot be used for the dirty check: rc-field-form
  // marks a field touched whenever `setFieldsValue` changes it, so loading a
  // preset would make every field look edited.
  const baselineRef = useRef<string | null>(null);
  const formSnapshot = () => JSON.stringify(form.getFieldsValue(true));

  // Which market picker is open: binding only ever comes from the
  // market, never from a per-agent upload or manual config.
  const [marketPicker, setMarketPicker] = useState<'mcp' | 'skill' | null>(
    null,
  );
  const [voiceModels, setVoiceModels] = useState<
    Record<string, VoiceModelCard[]>
  >({});

  const chatCredentialId = Form.useWatch('chat_credential_id', form);
  const fallbackCredentialId = Form.useWatch('fallback_credential_id', form);
  const ttsCredentialId = Form.useWatch('tts_credential_id', form);
  const asrCredentialId = Form.useWatch('asr_credential_id', form);
  const realtimeCredentialId = Form.useWatch('realtime_credential_id', form);
  const ttsModelName = Form.useWatch('tts_model', form);
  const chatModelName = Form.useWatch('chat_model', form);
  const fallbackModelName = Form.useWatch('fallback_model', form);

  const providerOf = (credentialId?: string) =>
    credentials.find((c) => c.id === credentialId)?.data.type;

  const modelCard = (credentialId?: string, modelName?: string) => {
    const provider = providerOf(credentialId);
    if (!provider || !modelName) return undefined;
    return (models[provider] ?? []).find((model) => model.name === modelName);
  };

  const chatSupportsThinking = supportsThinking(
    modelCard(chatCredentialId, chatModelName),
  );
  const fallbackSupportsThinking = supportsThinking(
    modelCard(fallbackCredentialId, fallbackModelName),
  );

  const ensureModels = async (provider?: string) => {
    if (!provider || models[provider]) return;
    try {
      const { data } = await api.get('/model/', { params: { provider } });
      setModels((prev) => ({ ...prev, [provider]: data.models }));
    } catch {
      setModels((prev) => ({ ...prev, [provider]: [] }));
    }
  };

  const ensureVoiceModels = async (
    kind: 'tts' | 'asr' | 'realtime',
    provider?: string,
  ) => {
    if (!provider) return;
    const key = `${kind}:${provider}`;
    if (voiceModels[key]) return;
    const path =
      kind === 'tts'
        ? '/tts-model/'
        : kind === 'asr'
          ? '/asr-model/'
          : '/realtime/models';
    try {
      const { data } = await api.get(path, { params: { provider } });
      setVoiceModels((prev) => ({ ...prev, [key]: data.models ?? [] }));
    } catch {
      setVoiceModels((prev) => ({ ...prev, [key]: [] }));
    }
  };

  const applyPreset = (next: Preset, creds: Credential[] = credentials) => {
    setPreset(next);
    form.setFieldsValue(formFields(next));
    void ensureModels(next.chat_model_config?.type);
    void ensureModels(next.fallback_chat_model_config?.type);
    void ensureVoiceModels('tts', next.tts_model_config?.type);
    void ensureVoiceModels('asr', next.asr_model_config?.type);
    // A realtime config stores the adapter type (``model_type``), not the
    // credential type, so resolve the provider from the credential.
    const realtimeProvider = creds.find(
      (c) => c.id === next.realtime_model_config?.credential_id,
    )?.data.type;
    void ensureVoiceModels('realtime', realtimeProvider);
  };

  const reloadPreset = async (target: ConfiguredAgent) => {
    const { data } = await api.get(
      `/api/admin/agents/${target.agent_id}/preset`,
      { params: { owner_id: target.owner_id } },
    );
    applyPreset(normalizePreset(data.preset));
  };

  useEffect(() => {
    if (!agent) return;
    setLoading(true);
    setActiveTab('basic');
    baselineRef.current = null;
    form.resetFields();
    Promise.all([
      api.get(`/api/admin/agents/${agent.agent_id}/preset`, {
        params: { owner_id: agent.owner_id },
      }),
      api.get('/credential/'),
      api.get('/knowledge_bases/'),
    ])
      .then(([presetRes, credRes, kbRes]) => {
        const creds: Credential[] = credRes.data.credentials ?? [];
        applyPreset(normalizePreset(presetRes.data.preset), creds);
        setCredentials(creds);
        setKnowledgeBases(kbRes.data.knowledge_bases ?? []);
        form.setFieldsValue({
          agent_name: agent.name,
          system_prompt: agent.system_prompt ?? '',
        });
        baselineRef.current = formSnapshot();
      })
      .catch((error) => message.error(errorMessage(error)))
      .finally(() => setLoading(false));
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [agent]);

  const buildModel = (
    values: Record<string, unknown>,
    prefix: string,
  ): ModelConfig | null => {
    const credentialId = values[`${prefix}_credential_id`] as string | undefined;
    const model = values[`${prefix}_model`] as string | undefined;
    const type = providerOf(credentialId);
    if (!credentialId || !model || !type) return null;
    const card = models[type]?.find((m) => m.name === model);
    const previous =
      prefix === 'chat'
        ? preset.chat_model_config
        : preset.fallback_chat_model_config;
    // Keep unrelated parameters only while the model is unchanged; a new
    // model must not inherit the previous model's parameter set.
    const unchanged =
      previous?.credential_id === credentialId && previous?.model === model;
    const parameters: Record<string, unknown> = unchanged
      ? { ...(previous?.parameters ?? {}) }
      : {};
    // An unknown card (models failed to load) must not delete a saved
    // thinking_enable; only an explicitly unsupported card strips it.
    if (card) {
      if (!supportsThinking(card)) {
        delete parameters.thinking_enable;
      } else {
        const choice = values[`${prefix}_thinking`];
        if (choice === 'on') parameters.thinking_enable = true;
        else if (choice === 'off') parameters.thinking_enable = false;
        else delete parameters.thinking_enable;
      }
    }
    return {
      type,
      credential_id: credentialId,
      model,
      model_class: card?.model_class ?? '',
      parameters,
    };
  };

  const buildVoiceModel = (
    values: Record<string, unknown>,
    prefix: string,
    kind: 'tts' | 'asr' | 'realtime',
  ): ModelConfig | null => {
    const credentialId = values[`${prefix}_credential_id`] as
      | string
      | undefined;
    const model = values[`${prefix}_model`] as string | undefined;
    const provider = providerOf(credentialId);
    if (!credentialId || !model || !provider) return null;
    let type = provider;
    if (kind === 'realtime') {
      // Realtime stores the adapter type (``model_type``) on the config.
      const card = (voiceModels[`realtime:${provider}`] ?? []).find(
        (item) => item.name === model,
      );
      if (!card?.model_type) return null;
      type = card.model_type;
    }
    return {
      type,
      credential_id: credentialId,
      model,
      parameters: {},
    };
  };

  const save = async () => {
    if (!agent || saving) return;
    let values: Record<string, unknown>;
    try {
      values = await form.validateFields();
    } catch (error) {
      // Validation failure must be visible: switch to the tab holding the
      // first invalid field, then scroll it into view.
      const errorFields = (
        error as { errorFields?: { name: (string | number)[] }[] }
      ).errorFields;
      const field = errorFields?.[0]?.name?.[0] as string | undefined;
      const tab = field ? FIELD_TAB[field] : undefined;
      if (tab) setActiveTab(tab);
      if (field) {
        window.setTimeout(() => form.scrollToField(field, { block: 'center' }), 0);
      }
      message.error('请先补全必填项');
      return;
    }
    const tts = buildVoiceModel(values, 'tts', 'tts');
    if (tts) {
      const voice = values.tts_voice as string | undefined;
      if (voice) tts.parameters = { voice };
    }
    const kbIds = (values.kb_ids as string[] | undefined) ?? [];
    setSaving(true);
    try {
      await api.patch(`/agent/${agent.agent_id}`, {
        name: values.agent_name,
        system_prompt: values.system_prompt,
      });
      await api.put(
        `/api/admin/agents/${agent.agent_id}/preset`,
        {
          chat_model_config: buildModel(values, 'chat'),
          fallback_chat_model_config: buildModel(values, 'fallback'),
          tts_model_config: tts,
          asr_model_config: buildVoiceModel(values, 'asr', 'asr'),
          realtime_model_config: buildVoiceModel(
            values,
            'realtime',
            'realtime',
          ),
          knowledge_config: kbIds.length
            ? { knowledge_base_ids: kbIds, parameters: {} }
            : null,
          permission_mode: (values.permission_mode as string) || 'default',
          mcps: preset.mcps,
          skills: preset.skills,
        },
        { params: { owner_id: agent.owner_id } },
      );
      baselineRef.current = formSnapshot();
      message.success('配置已保存，用户新建会话时生效');
      onSaved();
    } catch (error) {
      message.error(errorMessage(error));
    } finally {
      setSaving(false);
    }
  };

  const removeMcp = async (name: string) => {
    if (!agent) return;
    try {
      await api.delete(
        `/api/admin/agents/${agent.agent_id}/mcps/${encodeURIComponent(name)}`,
        { params: { owner_id: agent.owner_id } },
      );
      await reloadPreset(agent);
    } catch (error) {
      message.error(errorMessage(error));
    }
  };

  const removeSkill = async (name: string) => {
    if (!agent) return;
    try {
      await api.delete(`/api/admin/agents/${agent.agent_id}/skills`, {
        params: { owner_id: agent.owner_id, name },
      });
      await reloadPreset(agent);
    } catch (error) {
      message.error(errorMessage(error));
    }
  };

  /**
   * The drawer is closed by the X, the mask, Escape and the footer button.
   * All four route through here so a half-edited config is never lost by a
   * stray click.
   */
  const requestClose = () => {
    if (saving) return;
    // Compare against the post-load snapshot instead of `isFieldsTouched()`:
    // a value that was edited and then changed back counts as unchanged.
    if (baselineRef.current === null || formSnapshot() === baselineRef.current) {
      onClose();
      return;
    }
    Modal.confirm({
      title: '放弃未保存的修改？',
      content: '关闭后本次修改不会保存。',
      okText: '放弃修改',
      okButtonProps: { danger: true },
      cancelText: '继续编辑',
      onOk: onClose,
    });
  };

  const credentialOptions = credentials.map((credential) => ({
    value: credential.id,
    label: `${credential.data.name || credential.id}（${credential.data.type}）`,
  }));

  const modelOptions = (credentialId?: string) => {
    const provider = providerOf(credentialId);
    return (provider ? models[provider] ?? [] : []).map((model) => ({
      value: model.name,
      label: `${model.label}（${model.name}）`,
    }));
  };

  const voiceOptions = (kind: 'tts' | 'asr' | 'realtime', credentialId?: string) => {
    const provider = providerOf(credentialId);
    return (provider ? voiceModels[`${kind}:${provider}`] ?? [] : []).map(
      (model) => ({
        value: model.name,
        label: `${model.label}（${model.name}）`,
      }),
    );
  };

  // TTS models may publish an enum of preset voices; fall back to free
  // text when the selected model does not.
  const ttsVoiceOptions = (() => {
    const provider = providerOf(ttsCredentialId);
    const card = (provider ? voiceModels[`tts:${provider}`] ?? [] : []).find(
      (model) => model.name === ttsModelName,
    );
    return card?.parameter_schema?.properties?.voice?.enum ?? [];
  })();

  const mcpColumns: ColumnsType<Preset['mcps'][number]> = [
    { title: '名称', dataIndex: 'name' },
    {
      title: '类型',
      key: 'type',
      render: (_, row) => <Tag>{row.mcp_config?.type ?? 'mcp'}</Tag>,
    },
    {
      title: '操作',
      key: 'actions',
      render: (_, row) => (
        <Popconfirm
          title={`解绑 MCP「${row.name}」？`}
          okText="解绑"
          okButtonProps={{ danger: true }}
          cancelText="取消"
          onConfirm={() => void removeMcp(row.name)}
        >
          <Button
            size="small"
            danger
            icon={<DeleteOutlined />}
            aria-label={`解绑 ${row.name}`}
          />
        </Popconfirm>
      ),
    },
  ];

  const skillColumns: ColumnsType<PresetSkill> = [
    { title: '名称', dataIndex: 'name' },
    {
      title: '来源',
      key: 'source',
      render: (_, row) => (
        <Tag
          color={
            row.source === 'market'
              ? 'purple'
              : row.source === 'hub'
                ? 'blue'
                : 'green'
          }
        >
          {row.source === 'market'
            ? '市场'
            : row.source === 'hub'
              ? row.hub_id || 'Hub'
              : '上传'}
        </Tag>
      ),
    },
    {
      title: '操作',
      key: 'actions',
      render: (_, row) => (
        <Popconfirm
          title={`解绑技能「${row.name}」？`}
          okText="解绑"
          okButtonProps={{ danger: true }}
          cancelText="取消"
          onConfirm={() => void removeSkill(row.name)}
        >
          <Button
            size="small"
            danger
            icon={<DeleteOutlined />}
            aria-label={`解绑 ${row.name}`}
          />
        </Popconfirm>
      ),
    },
  ];

  return (
    <Drawer
      title={`配置智能体：${agent?.name ?? ''}`}
      width="min(880px, 100vw)"
      open={agent !== null}
      onClose={requestClose}
      destroyOnClose
      extra={
        <Space>
          <Button onClick={requestClose}>关闭</Button>
          <Button
            type="primary"
            loading={saving}
            disabled={saving || loading}
            onClick={() => void save()}
          >
            保存配置
          </Button>
        </Space>
      }
    >
      <Alert
        type="info"
        showIcon
        style={{ marginBottom: 16 }}
        message="这里的配置由平台统一管理：用户端不可修改，用户新建会话时自动应用。"
      />
      <Form form={form} layout="vertical" disabled={loading}>
        <Tabs
          activeKey={activeTab}
          onChange={setActiveTab}
          items={[
            {
              key: 'basic',
              label: '基本',
              forceRender: true,
              children: (
                <>
                  <Form.Item
                    name="agent_name"
                    label="名称"
                    rules={[{ required: true, message: '请填写名称' }]}
                  >
                    <Input />
                  </Form.Item>
                  <Form.Item name="system_prompt" label="系统提示词">
                    <Input.TextArea rows={8} />
                  </Form.Item>
                </>
              ),
            },
            {
              key: 'model',
              label: '模型',
              forceRender: true,
              children: (
                <>
                  <Form.Item
                    name="chat_credential_id"
                    label="主模型凭据"
                    rules={[{ required: true, message: '请选择凭据' }]}
                  >
                    <Select
                      options={credentialOptions}
                      onChange={(value) =>
                        void ensureModels(providerOf(value))
                      }
                    />
                  </Form.Item>
                  <Form.Item
                    name="chat_model"
                    label="主模型"
                    rules={[{ required: true, message: '请选择模型' }]}
                  >
                    <Select
                      showSearch
                      options={modelOptions(chatCredentialId)}
                      onChange={() =>
                        form.setFieldValue('chat_thinking', 'default')
                      }
                    />
                  </Form.Item>
                  {chatSupportsThinking && (
                    <Form.Item
                      name="chat_thinking"
                      label="思考模式"
                      tooltip="控制模型是否启用深度思考；跟随模型默认时不写入参数。"
                    >
                      <Select options={THINKING_OPTIONS} />
                    </Form.Item>
                  )}
                  <Form.Item name="fallback_credential_id" label="备用凭据（可选）">
                    <Select
                      allowClear
                      options={credentialOptions}
                      onChange={(value) =>
                        void ensureModels(providerOf(value))
                      }
                    />
                  </Form.Item>
                  <Form.Item name="fallback_model" label="备用模型（可选）">
                    <Select
                      showSearch
                      allowClear
                      options={modelOptions(fallbackCredentialId)}
                      onChange={() =>
                        form.setFieldValue('fallback_thinking', 'default')
                      }
                    />
                  </Form.Item>
                  {fallbackSupportsThinking && (
                    <Form.Item
                      name="fallback_thinking"
                      label="思考模式"
                      tooltip="控制模型是否启用深度思考；跟随模型默认时不写入参数。"
                    >
                      <Select options={THINKING_OPTIONS} />
                    </Form.Item>
                  )}
                </>
              ),
            },
            {
              key: 'voice',
              label: '语音',
              forceRender: true,
              children: (
                <>
                  <Form.Item name="tts_credential_id" label="TTS 凭据">
                    <Select
                      allowClear
                      options={credentialOptions}
                      onChange={(value) =>
                        void ensureVoiceModels('tts', providerOf(value))
                      }
                    />
                  </Form.Item>
                  <Form.Item name="tts_model" label="TTS 模型">
                    <Select
                      showSearch
                      allowClear
                      options={voiceOptions('tts', ttsCredentialId)}
                      placeholder="请先选择 TTS 凭据"
                    />
                  </Form.Item>
                  <Form.Item name="tts_voice" label="预设音色（可选）">
                    {ttsVoiceOptions.length ? (
                      <Select
                        allowClear
                        options={ttsVoiceOptions.map((voice) => ({
                          value: voice,
                          label: voice,
                        }))}
                      />
                    ) : (
                      <Input placeholder="alloy" />
                    )}
                  </Form.Item>
                  <Form.Item name="asr_credential_id" label="ASR 凭据">
                    <Select
                      allowClear
                      options={credentialOptions}
                      onChange={(value) =>
                        void ensureVoiceModels('asr', providerOf(value))
                      }
                    />
                  </Form.Item>
                  <Form.Item name="asr_model" label="ASR 模型">
                    <Select
                      showSearch
                      allowClear
                      options={voiceOptions('asr', asrCredentialId)}
                      placeholder="请先选择 ASR 凭据"
                    />
                  </Form.Item>
                  <Form.Item
                    name="realtime_credential_id"
                    label="实时语音凭据"
                  >
                    <Select
                      allowClear
                      options={credentialOptions}
                      onChange={(value) =>
                        void ensureVoiceModels('realtime', providerOf(value))
                      }
                    />
                  </Form.Item>
                  <Form.Item name="realtime_model" label="实时语音模型">
                    <Select
                      showSearch
                      allowClear
                      options={voiceOptions(
                        'realtime',
                        realtimeCredentialId,
                      )}
                      placeholder="请先选择实时语音凭据"
                    />
                  </Form.Item>
                  <Alert
                    type="warning"
                    showIcon
                    message="自定义语音档案属于管理员个人，不能共享给用户；这里只能使用预设音色。"
                  />
                </>
              ),
            },
            {
              key: 'mode',
              label: '模式',
              forceRender: true,
              children: (
                <>
                  <Form.Item
                    name="permission_mode"
                    label="智能体模式（工具权限）"
                  >
                    <Select options={PERMISSION_MODES} />
                  </Form.Item>
                  <Alert
                    type="info"
                    showIcon
                    message="该模式会写入用户新建的会话，用户端不能修改。"
                  />
                </>
              ),
            },
            {
              key: 'knowledge',
              label: '知识库',
              forceRender: true,
              children: (
                <Form.Item name="kb_ids" label="关联知识库">
                  <Select
                    mode="multiple"
                    options={knowledgeBases.map((kb) => ({
                      value: kb.id,
                      label: kb.name,
                    }))}
                    placeholder="选择管理员已建好的知识库"
                  />
                </Form.Item>
              ),
            },
            {
              key: 'mcp',
              label: 'MCP',
              forceRender: true,
              children: (
                <>
                  <Space style={{ marginBottom: 12 }}>
                    <Button onClick={() => setMarketPicker('mcp')}>
                      从 MCP 市场绑定
                    </Button>
                  </Space>
                  <Alert
                    type="info"
                    showIcon
                    style={{ marginBottom: 12 }}
                    message="MCP 统一在「MCP市场」维护；这里只能绑定市场里已有的条目。"
                  />
                  <Table
                    rowKey={(row) => row.name}
                    size="small"
                    pagination={false}
                    columns={mcpColumns}
                    dataSource={preset.mcps}
                  />
                </>
              ),
            },
            {
              key: 'skill',
              label: '技能',
              forceRender: true,
              children: (
                <>
                  <Space style={{ marginBottom: 12 }} wrap>
                    <Button onClick={() => setMarketPicker('skill')}>
                      从技能市场绑定
                    </Button>
                  </Space>
                  <Alert
                    type="info"
                    showIcon
                    style={{ marginBottom: 12 }}
                    message="技能统一在「技能市场」上传或安装；这里只能绑定市场里已有的条目。"
                  />
                  <Table
                    rowKey={(row) => row.name}
                    size="small"
                    pagination={false}
                    columns={skillColumns}
                    dataSource={preset.skills}
                  />
                </>
              ),
            },
          ]}
        />
      </Form>

      <MarketPicker
        open={marketPicker === 'mcp'}
        kind="mcp"
        agent={agent}
        boundNames={preset.mcps.map((mcp) => mcp.name)}
        onClose={() => setMarketPicker(null)}
        onBound={async () => {
          if (agent) await reloadPreset(agent);
        }}
      />
      <MarketPicker
        open={marketPicker === 'skill'}
        kind="skill"
        agent={agent}
        boundNames={preset.skills.map((skill) => skill.name)}
        onClose={() => setMarketPicker(null)}
        onBound={async () => {
          if (agent) await reloadPreset(agent);
        }}
      />
    </Drawer>
  );
}
