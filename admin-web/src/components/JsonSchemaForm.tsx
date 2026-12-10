import { Input, InputNumber, Select, Switch } from 'antd';
import { useState } from 'react';

export interface JsonSchema {
  type?: string;
  title?: string;
  description?: string;
  properties?: Record<string, JsonSchema>;
  required?: string[];
  enum?: unknown[];
  default?: unknown;
  items?: JsonSchema;
}

interface Props {
  schema: JsonSchema;
  value: Record<string, unknown>;
  onChange: (value: Record<string, unknown>) => void;
  disabled?: boolean;
}

export function initialArgs(schema: JsonSchema): Record<string, unknown> {
  const result: Record<string, unknown> = {};
  for (const [key, prop] of Object.entries(schema.properties ?? {})) {
    if (prop.default !== undefined) result[key] = prop.default;
  }
  return result;
}

export function missingRequired(
  schema: JsonSchema,
  value: Record<string, unknown>,
): string[] {
  return (schema.required ?? []).filter((key) => {
    const current = value[key];
    return current === undefined || current === null || current === '';
  });
}

function JsonField({
  value,
  onChange,
  disabled,
}: {
  value: unknown;
  onChange: (value: unknown) => void;
  disabled?: boolean;
}) {
  const [text, setText] = useState(() =>
    JSON.stringify(value ?? null, null, 2),
  );
  return (
    <Input.TextArea
      rows={4}
      value={text}
      disabled={disabled}
      style={{ fontFamily: 'monospace' }}
      onChange={(event) => {
        setText(event.target.value);
        try {
          onChange(JSON.parse(event.target.value));
        } catch {
          // Keep the raw text until it becomes valid JSON.
        }
      }}
    />
  );
}

export function JsonSchemaForm({
  schema,
  value,
  onChange,
  disabled,
}: Props) {
  const properties = schema.properties ?? {};
  const required = new Set(schema.required ?? []);
  const set = (key: string, next: unknown) =>
    onChange({ ...value, [key]: next });

  if (Object.keys(properties).length === 0) {
    return <div style={{ color: '#6B6F76' }}>该工具没有参数。</div>;
  }

  return (
    <div style={{ display: 'grid', gap: 12 }}>
      {Object.entries(properties).map(([key, prop]) => {
        const label = `${prop.title ?? key}${required.has(key) ? ' *' : ''}`;
        const current = value[key];
        return (
          <div key={key}>
            <label
              style={{
                display: 'block',
                fontWeight: 500,
                marginBottom: 4,
              }}
            >
              {label}
            </label>
            {prop.enum ? (
              <Select
                style={{ width: '100%' }}
                disabled={disabled}
                value={current as string | undefined}
                options={prop.enum.map((item) => ({
                  value: item as string,
                  label: String(item),
                }))}
                onChange={(next) => set(key, next)}
              />
            ) : prop.type === 'boolean' ? (
              <Switch
                disabled={disabled}
                checked={Boolean(current)}
                onChange={(next) => set(key, next)}
              />
            ) : prop.type === 'number' || prop.type === 'integer' ? (
              <InputNumber
                style={{ width: '100%' }}
                disabled={disabled}
                value={current as number | undefined}
                onChange={(next) => set(key, next ?? undefined)}
              />
            ) : prop.type === 'object' || prop.type === 'array' ? (
              <JsonField
                value={current}
                disabled={disabled}
                onChange={(next) => set(key, next)}
              />
            ) : (
              <Input
                disabled={disabled}
                value={(current as string | undefined) ?? ''}
                onChange={(event) => set(key, event.target.value)}
              />
            )}
            {prop.description && (
              <div style={{ color: '#6B6F76', fontSize: 12, marginTop: 4 }}>
                {prop.description}
              </div>
            )}
          </div>
        );
      })}
    </div>
  );
}
