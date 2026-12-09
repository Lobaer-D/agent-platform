# 管理端智能体思考模式开关 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 在管理端智能体配置中为主模型和备用模型增加三态「思考模式」选项，并持久化到模型参数 `thinking_enable`。

**Architecture:** 纯前端改动。`parameters` 会经现有 `PUT /api/admin/agents/{id}/preset` 原样保存，再由 AgentScope 的模型适配器读取，因此后端与数据库不变。改动集中在 `admin-web/src/components/AgentConfigDrawer.tsx`：模型卡能力判断、表单状态映射、三态下拉、保存时参数合并。

**Tech Stack:** React 19、Ant Design 5、TypeScript、Vite（`admin-web`）。

## Global Constraints

- 不修改后端代码、数据库结构或迁移。
- 思考模式取值仅为 `'default' | 'on' | 'off'`；持久化为 `parameters.thinking_enable` 的缺失 / `true` / `false`。
- 仅在模型支持思考时显示选项；判断依据为 `/model/` 返回的 `parameter_schema.properties.thinking_enable` 或 `output_types` 包含 `application/x-thinking`。
- 保持现有中文文案风格（管理端未使用 i18n）。
- 每个任务结束运行 `cd admin-web && pnpm build` 必须通过。

---

### Task 1: 模型卡类型、思考能力判断与表单状态映射

**Files:**
- Modify: `admin-web/src/components/AgentConfigDrawer.tsx`（`ModelCard` 接口、`formFields` 函数、模块级辅助函数）

**Interfaces:**
- Produces:
  - `interface ModelCard` 新增可选字段 `output_types?: string[]` 与 `parameter_schema?: { properties?: Record<string, unknown> }`
  - `type ThinkingMode = 'default' | 'on' | 'off'`
  - `function supportsThinking(card: ModelCard | undefined): boolean`
  - `function thinkingModeOf(config: ModelConfig | null | undefined): ThinkingMode`
  - `const THINKING_OPTIONS: { value: ThinkingMode; label: string }[]`
  - `formFields(preset)` 返回值新增 `chat_thinking` 与 `fallback_thinking`

- [ ] **Step 1: 扩展 `ModelCard` 接口**

把 `admin-web/src/components/AgentConfigDrawer.tsx` 中的：

```ts
interface ModelCard {
  name: string;
  label: string;
  model_class: string;
}
```

替换为：

```ts
interface ModelCard {
  name: string;
  label: string;
  model_class: string;
  output_types?: string[];
  parameter_schema?: {
    properties?: Record<string, unknown>;
  };
}
```

- [ ] **Step 2: 增加思考模式类型与辅助函数**

在 `ModelCard` 接口之后、`KnowledgeBase` 接口之前插入：

```ts
type ThinkingMode = 'default' | 'on' | 'off';

const THINKING_OUTPUT_TYPE = 'application/x-thinking';

const THINKING_OPTIONS: { value: ThinkingMode; label: string }[] = [
  { value: 'default', label: '跟随模型默认' },
  { value: 'on', label: '开启' },
  { value: 'off', label: '关闭' },
];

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
```

- [ ] **Step 3: 在 `formFields` 中映射已保存的思考模式**

在 `formFields` 返回对象中，`chat_model` 与 `fallback_model` 两行之后分别插入：

```ts
    chat_thinking: thinkingModeOf(chat),
    fallback_thinking: thinkingModeOf(fallback),
```

插入后该返回对象的开头应为：

```ts
  return {
    chat_credential_id: chat?.credential_id,
    chat_model: chat?.model,
    chat_thinking: thinkingModeOf(chat),
    fallback_credential_id: fallback?.credential_id,
    fallback_model: fallback?.model,
    fallback_thinking: thinkingModeOf(fallback),
    tts_credential_id: tts?.credential_id,
```

- [ ] **Step 4: 类型检查与构建**

Run:

```bash
cd admin-web && pnpm build
```

Expected: `tsc --noEmit` 无报错，`vite build` 成功退出（退出码 0）。

- [ ] **Step 5: 提交**

```bash
git add admin-web/src/components/AgentConfigDrawer.tsx
git commit -m "feat(admin): model thinking capability detection and form state

Co-Authored-By: Claude Code <noreply@anthropic.com>"
```

---

### Task 2: 主模型与备用模型的三态下拉

**Files:**
- Modify: `admin-web/src/components/AgentConfigDrawer.tsx`（组件内 `useWatch`、`modelCard` 辅助函数、模型 Tab 的 JSX）

**Interfaces:**
- Consumes: Task 1 的 `supportsThinking`、`THINKING_OPTIONS`、`ThinkingMode`、`formFields` 新字段。
- Produces: 表单字段 `chat_thinking` / `fallback_thinking`，取值为 `'default' | 'on' | 'off'`。

- [ ] **Step 1: 监听所选模型名**

在现有 `Form.useWatch` 调用之后（`const ttsModelName = Form.useWatch('tts_model', form);` 之后）插入：

```ts
  const chatModelName = Form.useWatch('chat_model', form);
  const fallbackModelName = Form.useWatch('fallback_model', form);
```

- [ ] **Step 2: 增加模型卡查找与支持判断**

在 `providerOf` 定义之后插入：

```ts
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
```

- [ ] **Step 3: 主模型下拉增加切换重置与思考模式选项**

把「模型」Tab 中的主模型 `Form.Item`：

```tsx
                  <Form.Item
                    name="chat_model"
                    label="主模型"
                    rules={[{ required: true, message: '请选择模型' }]}
                  >
                    <Select
                      showSearch
                      options={modelOptions(chatCredentialId)}
                    />
                  </Form.Item>
```

替换为：

```tsx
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
```

- [ ] **Step 4: 备用模型下拉增加切换重置与思考模式选项**

把备用模型 `Form.Item`：

```tsx
                  <Form.Item name="fallback_model" label="备用模型（可选）">
                    <Select
                      showSearch
                      allowClear
                      options={modelOptions(fallbackCredentialId)}
                    />
                  </Form.Item>
```

替换为：

```tsx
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
```

- [ ] **Step 5: 类型检查与构建**

Run:

```bash
cd admin-web && pnpm build
```

Expected: 退出码 0，无 TypeScript 报错。

- [ ] **Step 6: 提交**

```bash
git add admin-web/src/components/AgentConfigDrawer.tsx
git commit -m "feat(admin): add tri-state thinking-mode select for agent models

Co-Authored-By: Claude Code <noreply@anthropic.com>"
```

---

### Task 3: 保存时写入 `thinking_enable` 并保留已有参数

**Files:**
- Modify: `admin-web/src/components/AgentConfigDrawer.tsx`（`buildModel` 函数）

**Interfaces:**
- Consumes: Task 2 的表单字段 `chat_thinking` / `fallback_thinking`；`supportsThinking`；`preset.chat_model_config` / `preset.fallback_chat_model_config`。
- Produces: `buildModel(values, prefix)` 返回的 `ModelConfig.parameters` 包含（或有意省略）`thinking_enable`。

- [ ] **Step 1: 替换 `buildModel` 实现**

把现有：

```ts
  const buildModel = (
    values: Record<string, unknown>,
    prefix: string,
  ): ModelConfig | null => {
    const credentialId = values[`${prefix}_credential_id`] as string | undefined;
    const model = values[`${prefix}_model`] as string | undefined;
    const type = providerOf(credentialId);
    if (!credentialId || !model || !type) return null;
    const card = models[type]?.find((m) => m.name === model);
    return {
      type,
      credential_id: credentialId,
      model,
      model_class: card?.model_class ?? '',
      parameters: {},
    };
  };
```

替换为：

```ts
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
```

- [ ] **Step 2: 类型检查与构建**

Run:

```bash
cd admin-web && pnpm build
```

Expected: 退出码 0，无 TypeScript 报错。

- [ ] **Step 3: 提交**

```bash
git add admin-web/src/components/AgentConfigDrawer.tsx
git commit -m "feat(admin): persist thinking_enable when saving agent models

Co-Authored-By: Claude Code <noreply@anthropic.com>"
```

---

### Task 4: 端到端验证

**Files:**
- 无代码改动；验证 Task 1-3 的行为。

- [ ] **Step 1: 启动后端**

```bash
cd backend
cp .env.example .env   # 若尚未存在
uv sync
uv run python -m agent_platform
```

Expected: 后端监听 `http://localhost:8000`。

- [ ] **Step 2: 启动管理端**

另开终端：

```bash
cd admin-web
pnpm install
pnpm dev
```

打开 `http://localhost:5174/admin/`，用管理员（默认 `admin` / `admin123`）登录。

- [ ] **Step 3: 验证「开启」持久化**

1. 准备一个支持思考的模型凭据与模型卡（`/model/` 返回的 `parameter_schema` 含 `thinking_enable`）。
2. 管理端 → 智能体 → 配置 → 模型：选择该模型。
3. 「思考模式」选择「开启」，保存。
4. 关闭并重新打开配置抽屉，确认回显为「开启」。
5. 调用 `GET /api/admin/agents/{agent_id}/preset?owner_id={owner_id}`，确认
   `chat_model_config.parameters.thinking_enable` 为 `true`。

- [ ] **Step 4: 验证「跟随默认」移除参数**

1. 同一配置中把「思考模式」改为「跟随模型默认」，保存。
2. 重新请求 preset，确认 `parameters` 中不再出现 `thinking_enable`。

- [ ] **Step 5: 验证不支持思考的模型不显示选项**

1. 在配置抽屉中选择一个模型卡不含 `thinking_enable`、`output_types` 也不含
   `application/x-thinking` 的模型。
2. 确认「思考模式」下拉消失；保存后 preset 中不写入 `thinking_enable`。

- [ ] **Step 6: 无代码改动，无需提交**

---

## Self-Review

- **Spec coverage:** 数据契约（Task 1/3）、界面三态与能力判断（Task 1/2）、
  模型切换重置（Task 2）、参数保留与未知模型卡处理（Task 3）、验证（Task 4）。
  全部覆盖。
- **Placeholder scan:** 无 TBD/TODO；所有代码步骤均含完整代码。
- **Type consistency:** `ThinkingMode`、`supportsThinking`、`thinkingModeOf`、
  `THINKING_OPTIONS`、`chat_thinking` / `fallback_thinking` 在 Task 1-3 中命名一致；
  `buildModel(values, prefix)` 签名未变。
- **Out of scope:** 后端往返测试为可选，本计划不包含；用户端展示控制不在范围内。
