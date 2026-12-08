import type { CollapseProps } from 'antd';
import { Collapse, Tag, Typography } from 'antd';

import type { TraceContentBlock } from '@/api/traces';

const STATUS_COLORS: Record<string, string> = {
  success: 'green',
  finished: 'green',
  error: 'red',
  denied: 'red',
  interrupted: 'orange',
  running: 'blue',
  allowed: 'blue',
  submitted: 'blue',
  asking: 'gold',
  pending: 'default',
};

function pretty(value: unknown): string {
  if (typeof value === 'string') {
    try {
      return JSON.stringify(JSON.parse(value), null, 2);
    } catch {
      return value;
    }
  }
  try {
    return JSON.stringify(value, null, 2);
  } catch {
    return String(value);
  }
}

function durationMs(
  call: TraceContentBlock,
  result?: TraceContentBlock,
): number | null {
  const start = call.created_at ? Date.parse(call.created_at) : NaN;
  const endRaw = call.finished_at ?? result?.finished_at ?? null;
  const end = endRaw ? Date.parse(endRaw) : NaN;
  if (Number.isNaN(start) || Number.isNaN(end)) return null;
  return Math.max(0, end - start);
}

export function ToolCallCard({
  call,
  result,
}: {
  call: TraceContentBlock;
  result?: TraceContentBlock;
}) {
  const state = String(result?.state ?? call.state ?? 'pending');
  const ms = durationMs(call, result);
  const items: CollapseProps['items'] = [
    {
      key: 'input',
      label: '参数',
      children: (
        <pre style={{ margin: 0, whiteSpace: 'pre-wrap' }}>
          {pretty(call.input ?? '')}
        </pre>
      ),
    },
    {
      key: 'output',
      label: '输出',
      children: (
        <pre style={{ margin: 0, whiteSpace: 'pre-wrap' }}>
          {pretty(result?.output ?? '（无结果）')}
        </pre>
      ),
    },
  ];

  return (
    <div
      style={{
        border: '1px solid #f0f0f0',
        borderRadius: 8,
        padding: 12,
        margin: '8px 0',
      }}
    >
      <div
        style={{
          display: 'flex',
          gap: 8,
          alignItems: 'center',
          flexWrap: 'wrap',
        }}
      >
        <Tag color="blue">{call.name || 'tool'}</Tag>
        <Tag color={STATUS_COLORS[state] ?? 'default'}>{state}</Tag>
        {ms !== null && (
          <Typography.Text type="secondary">{ms} ms</Typography.Text>
        )}
      </div>
      <Collapse ghost size="small" items={items} style={{ marginTop: 8 }} />
    </div>
  );
}
