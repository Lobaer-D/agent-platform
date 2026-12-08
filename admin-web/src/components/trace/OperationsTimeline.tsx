import { Collapse, Empty, Tag, Timeline, Typography } from 'antd';

import type { TraceOperation } from '@/api/traces';

function formatTime(value?: string | null) {
  if (!value) return '-';
  return value.replace('T', ' ').slice(0, 19);
}

interface OperationsTimelineProps {
  items: TraceOperation[];
  total: number;
  truncated: boolean;
}

export function OperationsTimeline({
  items,
  total,
  truncated,
}: OperationsTimelineProps) {
  if (items.length === 0) {
    return <Empty description="暂无平台操作" />;
  }

  return (
    <div>
      {truncated && (
        <Typography.Text
          type="secondary"
          style={{ display: 'block', marginBottom: 12 }}
        >
          仅展示前 500 条，共 {total} 条
        </Typography.Text>
      )}
      <Timeline
        items={items.map((operation) => ({
          key: operation.id,
          color: operation.correlation === 'time_window' ? 'gray' : 'blue',
          children: (
            <div>
              <Typography.Text strong>{operation.action}</Typography.Text>
              {operation.correlation === 'time_window' && (
                <Tag style={{ marginLeft: 8 }}>时间窗口</Tag>
              )}
              <Typography.Text type="secondary" style={{ marginLeft: 8 }}>
                {formatTime(operation.created_at)}
              </Typography.Text>
              {operation.resource_id && (
                <div>
                  <Typography.Text type="secondary">
                    {operation.resource_type
                      ? `${operation.resource_type}:${operation.resource_id}`
                      : operation.resource_id}
                  </Typography.Text>
                </div>
              )}
              {operation.detail != null && (
                <Collapse
                  size="small"
                  ghost
                  style={{ marginTop: 4 }}
                  items={[
                    {
                      key: 'detail',
                      label: '详情',
                      children: (
                        <pre style={{ whiteSpace: 'pre-wrap', margin: 0 }}>
                          {JSON.stringify(operation.detail, null, 2)}
                        </pre>
                      ),
                    },
                  ]}
                />
              )}
            </div>
          ),
        }))}
      />
    </div>
  );
}
