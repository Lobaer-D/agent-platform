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
  // The call's finished_at marks the end of argument streaming. Actual
  // execution is the paired result's created_at -> finished_at window.
  const resultStart = result?.created_at
    ? Date.parse(result.created_at)
    : NaN;
  const resultEnd = result?.finished_at
    ? Date.parse(result.finished_at)
    : NaN;
  if (!Number.isNaN(resultStart) && !Number.isNaN(resultEnd)) {
    return Math.max(0, resultEnd - resultStart);
  }
  const start = call.created_at ? Date.parse(call.created_at) : NaN;
  const end = call.finished_at ? Date.parse(call.finished_at) : NaN;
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
  const failed = ['error', 'denied', 'interrupted'].includes(state);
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
        <pre
          style={{
            margin: 0,
            whiteSpace: 'pre-wrap',
            ...(failed ? { color: '#cf1322' } : {}),
          }}
        >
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
