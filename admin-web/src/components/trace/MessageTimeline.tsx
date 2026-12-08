import { Collapse, Empty, Tag, Typography } from 'antd';

import type { TraceContentBlock, TraceMessage } from '@/api/traces';
import { ToolCallCard } from './ToolCallCard';

function formatTime(value?: string | null) {
  if (!value) return '';
  return value.replace('T', ' ').slice(0, 19);
}

export function MessageTimeline({ messages }: { messages: TraceMessage[] }) {
  if (messages.length === 0) {
    return <Empty description="暂无消息" />;
  }

  const results = new Map<string, TraceContentBlock>();
  const calls = new Set<string>();
  messages.forEach((message) => {
    message.content.forEach((block) => {
      if (block.type === 'tool_result' && block.id) {
        results.set(block.id, block);
      }
      if (block.type === 'tool_call' && block.id) {
        calls.add(block.id);
      }
    });
  });

  return (
    <div>
      {messages.map((message) => (
        <div key={message.id} style={{ marginBottom: 20 }}>
          <Typography.Text strong>
            {message.name || message.role}
          </Typography.Text>
          <Tag style={{ marginLeft: 8 }}>{message.role}</Tag>
          <Typography.Text type="secondary" style={{ marginLeft: 8 }}>
            {formatTime(message.created_at)}
          </Typography.Text>
          <div style={{ marginTop: 8 }}>
            {message.content.map((block, index) => {
              const key = block.id ?? `${message.id}-${index}`;
              if (block.type === 'text') {
                return (
                  <Typography.Paragraph
                    key={key}
                    style={{ whiteSpace: 'pre-wrap' }}
                  >
                    {block.text}
                  </Typography.Paragraph>
                );
              }
              if (block.type === 'thinking') {
                return (
                  <Collapse
                    key={key}
                    size="small"
                    ghost
                    items={[
                      {
                        key: 'thinking',
                        label: '思考过程',
                        children: (
                          <div
                            style={{
                              whiteSpace: 'pre-wrap',
                              color: '#888',
                            }}
                          >
                            {block.thinking}
                          </div>
                        ),
                      },
                    ]}
                  />
                );
              }
              if (block.type === 'tool_call') {
                return (
                  <ToolCallCard
                    key={key}
                    call={block}
                    result={block.id ? results.get(block.id) : undefined}
                  />
                );
              }
              if (block.type === 'tool_result') {
                if (block.id && calls.has(block.id)) return null;
                return (
                  <ToolCallCard
                    key={key}
                    call={{
                      type: 'tool_call',
                      name: block.name,
                      state: block.state,
                    }}
                    result={block}
                  />
                );
              }
              if (block.type === 'data') {
                return (
                  <Tag key={key}>
                    附件 {block.source?.media_type ?? ''}{' '}
                    {block.source?.name ?? ''}
                  </Tag>
                );
              }
              if (block.type === 'hint') {
                return (
                  <Collapse
                    key={key}
                    size="small"
                    ghost
                    items={[
                      {
                        key: 'hint',
                        label: '提示',
                        children: (
                          <pre style={{ whiteSpace: 'pre-wrap' }}>
                            {JSON.stringify(block.hint, null, 2)}
                          </pre>
                        ),
                      },
                    ]}
                  />
                );
              }
              return null;
            })}
          </div>
          {message.usage && (
            <Typography.Text type="secondary">
              tokens: {message.usage.input_tokens ?? 0} in /{' '}
              {message.usage.output_tokens ?? 0} out
            </Typography.Text>
          )}
          {message.error != null && (
            <Typography.Text type="danger">
              {' '}
              错误：{JSON.stringify(message.error)}
            </Typography.Text>
          )}
        </div>
      ))}
    </div>
  );
}
