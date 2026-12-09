# 管理端智能体模型思考模式开关 — 设计

## 背景

管理员为智能体配置主模型和备用模型时，无法控制模型是否启用深度思考。
AgentScope 的模型参数类已经提供 `thinking_enable`，并由各厂商适配器映射到
对应的 API（DashScope、OpenAI、DeepSeek、Anthropic、Gemini、MiniMax 等）：

- `None`（不写）：使用服务商默认行为；
- `true`：显式开启思考；
- `false`：显式关闭思考。

后端 `ChatModelConfig.parameters` 会原样传入
`model_cls.Parameters(**config.parameters)`，因此本功能不需要后端改动，
只需在管理端提供配置入口，并把值写入模型参数。

## 方案

采用纯前端方案：在管理端智能体配置抽屉中增加「思考模式」三态选项，
保存时写入 `chat_model_config / fallback_chat_model_config` 的
`parameters.thinking_enable`。

不新增后端字段、不改数据库结构、不做数据迁移。备选方案（后端显式
`thinking_mode` 字段、`AgentSettings` 新增列）都只增加一层映射，收益为零。

## 数据契约

存储结构保持 `parameters` 字典：

```json
{
  "chat_model_config": {
    "type": "dashscope",
    "credential_id": "...",
    "model": "qwen3-max",
    "model_class": "dashscope_chat",
    "parameters": { "thinking_enable": true }
  }
}
```

- 读取：`parameters.thinking_enable` 为 `true` / `false` / 缺失时，
  表单分别映射为 `on` / `off` / `default`。
- 保存：调用现有 `PUT /api/admin/agents/{agent_id}/preset`。
  配置对用户**新建会话**生效，已有会话不受影响。

## 界面

修改 `admin-web/src/components/AgentConfigDrawer.tsx`：

1. 扩展 `ModelCard` 类型，读取 `/model/` 已返回的
   `parameter_schema` 和 `output_types`。
2. 在「主模型」和「备用模型」下方各增加一个「思考模式」下拉：
   - 跟随模型默认（`default`，不写参数）
   - 开启（`on`，写入 `true`）
   - 关闭（`off`，写入 `false`）
3. 仅当所选模型支持思考时显示该下拉。判断条件：
   `parameter_schema.properties.thinking_enable` 存在，或
   `output_types` 包含 `application/x-thinking`。模型不支持或模型卡
   未加载时隐藏。
4. 切换模型时，把对应的思考模式重置为「跟随模型默认」。

## 保存逻辑

现有 `buildModel()` 硬编码 `parameters: {}`，会丢弃所有已有参数。改为：

- 凭据与模型均未变化时，以 `preset` 中已有 `parameters` 为基线；
  模型变化时以空对象为基线。
- 模型支持思考：按表单值写入 `true` / `false`，选择「跟随默认」时
  删除 `thinking_enable`。
- 模型明确不支持思考：删除 `thinking_enable`，保留其他参数。
- 模型卡加载失败、无法判断能力：保留已有 `thinking_enable` 原值，
  不做破坏性删除。
- 主模型与备用模型分别处理。

## 测试与验证

- 运行 `pnpm build`（`tsc --noEmit && vite build`）确认类型检查和构建通过。
- 手动链路：选择支持思考的模型 → 思考模式选「开启」→ 保存 →
  重新打开配置回显「开启」；`GET /preset` 返回的
  `parameters.thinking_enable` 为 `true`。
- 选择「跟随默认」保存后，`parameters` 中不再包含 `thinking_enable`。
- 可选：增加后端往返测试，确认 preset 保存后模型参数不丢失。

## 不做的事

- 不控制用户端是否展示思考过程（用户端已有独立的显示选项）。
- 不改动已有会话的模型配置。
- 不为 TTS / ASR / Realtime 模型增加该选项。
