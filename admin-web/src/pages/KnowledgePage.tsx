import {
  DeleteOutlined,
  PlusOutlined,
  ReloadOutlined,
  UploadOutlined,
} from '@ant-design/icons';
import {
  Button,
  Card,
  Drawer,
  Form,
  Input,
  Modal,
  Popconfirm,
  Select,
  Space,
  Table,
  Tag,
  Upload,
  message,
} from 'antd';
import type { ColumnsType } from 'antd/es/table';
import { useEffect, useMemo, useState } from 'react';

import { api, errorMessage } from '@/api/client';

interface EmbeddingCard {
  name: string;
  label: string;
  dimensions: number;
  supported_dimensions: number[] | null;
}

interface EmbeddingProvider {
  credential: { id: string; data: { type?: string; name?: string } };
  models: EmbeddingCard[];
}

interface ChunkerInfo {
  type: string;
}

interface KnowledgeBase {
  id: string;
  name: string;
  description: string;
  embedding_model_config: { model: string; dimensions: number };
  document_count: number;
  chunk_count: number;
}

interface DocumentView {
  id: string;
  filename: string;
  status: string;
  chunk_count: number;
  error: string | null;
}

export function KnowledgePage() {
  const [rows, setRows] = useState<KnowledgeBase[]>([]);
  const [providers, setProviders] = useState<EmbeddingProvider[]>([]);
  const [chunkers, setChunkers] = useState<ChunkerInfo[]>([]);
  const [loading, setLoading] = useState(false);
  const [createOpen, setCreateOpen] = useState(false);
  const [form] = Form.useForm();

  const [documentsFor, setDocumentsFor] = useState<KnowledgeBase | null>(null);
  const [documents, setDocuments] = useState<DocumentView[]>([]);
  const [documentsLoading, setDocumentsLoading] = useState(false);

  const load = async () => {
    setLoading(true);
    try {
      const { data } = await api.get('/knowledge_bases/');
      setRows(data.knowledge_bases ?? []);
    } catch (error) {
      message.error(errorMessage(error));
    } finally {
      setLoading(false);
    }
  };

  const loadOptions = async () => {
    try {
      const [embeddingRes, chunkerRes] = await Promise.all([
        api.get('/knowledge_bases/embedding_models'),
        api.get('/knowledge_bases/chunkers'),
      ]);
      setProviders(embeddingRes.data.providers ?? []);
      setChunkers(chunkerRes.data.chunkers ?? []);
    } catch (error) {
      message.error(errorMessage(error));
    }
  };

  useEffect(() => {
    void load();
    void loadOptions();
  }, []);

  useEffect(() => {
    if (chunkers.length && !form.getFieldValue('chunker')) {
      form.setFieldsValue({ chunker: chunkers[0].type });
    }
  }, [chunkers, form]);

  const embeddingOptions = useMemo(
    () =>
      providers.flatMap((provider) =>
        provider.models.map((model) => ({
          value: `${provider.credential.id}|${model.name}`,
          label: `${provider.credential.data.name || provider.credential.id} / ${model.label}`,
        })),
      ),
    [providers],
  );

  const embeddingValue = Form.useWatch('embedding', form) as
    | string
    | undefined;

  const dimensionOptions = useMemo(() => {
    if (!embeddingValue) return [];
    const [credentialId, modelName] = embeddingValue.split('|');
    const card = providers
      .find((p) => p.credential.id === credentialId)
      ?.models.find((m) => m.name === modelName);
    if (!card) return [];
    const dimensions =
      card.supported_dimensions && card.supported_dimensions.length
        ? card.supported_dimensions
        : [card.dimensions];
    return dimensions.map((dimension) => ({
      value: dimension,
      label: `${dimension} 维`,
    }));
  }, [embeddingValue, providers]);

  const create = async () => {
    const values = await form.validateFields();
    const [credentialId, modelName] = (values.embedding as string).split('|');
    const provider = providers.find((p) => p.credential.id === credentialId);
    if (!provider) {
      message.error('请选择嵌入模型');
      return;
    }
    try {
      await api.post('/knowledge_bases/', {
        name: values.name,
        description: values.description ?? '',
        embedding_model_config: {
          type: provider.credential.data.type,
          credential_id: credentialId,
          model: modelName,
          dimensions: values.dimensions,
          parameters: {},
        },
        chunker_config: { type: values.chunker, parameters: {} },
      });
      message.success('知识库已创建');
      setCreateOpen(false);
      form.resetFields();
      await load();
    } catch (error) {
      message.error(errorMessage(error));
    }
  };

  const remove = async (kb: KnowledgeBase) => {
    try {
      await api.delete(`/knowledge_bases/${kb.id}`);
      await load();
    } catch (error) {
      message.error(errorMessage(error));
    }
  };

  const loadDocuments = async (kb: KnowledgeBase) => {
    setDocumentsLoading(true);
    try {
      const { data } = await api.get(
        `/knowledge_bases/${kb.id}/documents`,
        { params: { page: '1', page_size: '100' } },
      );
      setDocuments(data.documents ?? []);
    } catch (error) {
      message.error(errorMessage(error));
    } finally {
      setDocumentsLoading(false);
    }
  };

  const openDocuments = (kb: KnowledgeBase) => {
    setDocumentsFor(kb);
    setDocuments([]);
    void loadDocuments(kb);
  };

  // eslint-disable-next-line @typescript-eslint/no-explicit-any
  const uploadDocument = async (options: any) => {
    if (!documentsFor) return;
    const body = new FormData();
    body.append('file', options.file);
    try {
      await api.post(
        `/knowledge_bases/${documentsFor.id}/documents`,
        body,
      );
      options.onSuccess?.();
      message.success('文档已上传，正在解析索引');
      await loadDocuments(documentsFor);
    } catch (error) {
      const text = errorMessage(error);
      message.error(text);
      options.onError?.(new Error(text));
    }
  };

  const removeDocument = async (document: DocumentView) => {
    if (!documentsFor) return;
    try {
      await api.delete(
        `/knowledge_bases/${documentsFor.id}/documents/${document.id}`,
      );
      await loadDocuments(documentsFor);
    } catch (error) {
      message.error(errorMessage(error));
    }
  };

  const documentColumns: ColumnsType<DocumentView> = [
    { title: '文件', dataIndex: 'filename' },
    {
      title: '状态',
      dataIndex: 'status',
      render: (status: string, row) =>
        row.error ? (
          <Tag color="red" title={row.error}>
            {status}
          </Tag>
        ) : (
          <Tag color={status === 'ready' ? 'green' : 'blue'}>{status}</Tag>
        ),
    },
    { title: '分块数', dataIndex: 'chunk_count' },
    {
      title: '操作',
      key: 'actions',
      render: (_, row) => (
        <Popconfirm
          title={`删除文档「${row.filename}」？`}
          description="删除后该文档的分块会一并移除，且无法恢复。"
          okText="删除"
          okButtonProps={{ danger: true }}
          cancelText="取消"
          onConfirm={() => void removeDocument(row)}
        >
          <Button
            size="small"
            danger
            icon={<DeleteOutlined />}
            aria-label={`删除文档 ${row.filename}`}
          />
        </Popconfirm>
      ),
    },
  ];

  const columns: ColumnsType<KnowledgeBase> = [
    {
      title: '名称',
      dataIndex: 'name',
      sorter: (a, b) => a.name.localeCompare(b.name, 'zh'),
    },
    {
      title: '嵌入模型',
      key: 'embedding',
      render: (_, kb) =>
        `${kb.embedding_model_config.model} · ${kb.embedding_model_config.dimensions}d`,
    },
    {
      title: '文档',
      dataIndex: 'document_count',
      sorter: (a, b) => a.document_count - b.document_count,
    },
    {
      title: '分块',
      dataIndex: 'chunk_count',
      sorter: (a, b) => a.chunk_count - b.chunk_count,
    },
    {
      title: '操作',
      key: 'actions',
      width: 160,
      fixed: 'right',
      render: (_, kb) => (
        <Space>
          <Button size="small" onClick={() => openDocuments(kb)}>
            文档
          </Button>
          <Popconfirm
            title="删除知识库及其全部文档？"
            onConfirm={() => void remove(kb)}
          >
            <Button size="small" danger>
              删除
            </Button>
          </Popconfirm>
        </Space>
      ),
    },
  ];

  return (
    <Card
      title="知识库"
      extra={
        <Space>
          <Button icon={<ReloadOutlined />} onClick={() => void load()}>
            刷新
          </Button>
          <Button
            type="primary"
            icon={<PlusOutlined />}
            onClick={() => setCreateOpen(true)}
          >
            新建知识库
          </Button>
        </Space>
      }
    >
      <Table
        rowKey="id"
        loading={loading}
        columns={columns}
        dataSource={rows}
        scroll={{ x: 'max-content' }}
      />

      <Modal
        title="新建知识库"
        open={createOpen}
        onOk={() => void create()}
        onCancel={() => setCreateOpen(false)}
        width={620}
      >
        <Form form={form} layout="vertical">
          <Form.Item name="name" label="名称" rules={[{ required: true }]}>
            <Input />
          </Form.Item>
          <Form.Item name="description" label="描述">
            <Input.TextArea rows={3} />
          </Form.Item>
          <Form.Item
            name="embedding"
            label="嵌入模型"
            rules={[{ required: true, message: '请选择嵌入模型' }]}
          >
            <Select
              showSearch
              options={embeddingOptions}
              placeholder="使用管理员凭据下的嵌入模型"
            />
          </Form.Item>
          <Form.Item
            name="dimensions"
            label="向量维度"
            rules={[{ required: true, message: '请选择维度' }]}
          >
            <Select options={dimensionOptions} />
          </Form.Item>
          <Form.Item
            name="chunker"
            label="分块器"
            initialValue={chunkers[0]?.type}
            rules={[{ required: true }]}
          >
            <Select
              options={chunkers.map((chunker) => ({
                value: chunker.type,
                label: chunker.type,
              }))}
            />
          </Form.Item>
        </Form>
      </Modal>

      <Drawer
        title={`文档：${documentsFor?.name ?? ''}`}
        width={720}
        open={documentsFor !== null}
        onClose={() => setDocumentsFor(null)}
        extra={
          <Space>
            <Button
              icon={<ReloadOutlined />}
              onClick={() => documentsFor && void loadDocuments(documentsFor)}
            >
              刷新
            </Button>
            <Upload showUploadList={false} customRequest={uploadDocument}>
              <Button icon={<UploadOutlined />}>上传文档</Button>
            </Upload>
          </Space>
        }
      >
        <Table
          rowKey="id"
          size="small"
          loading={documentsLoading}
          columns={documentColumns}
          dataSource={documents}
          pagination={false}
        />
      </Drawer>
    </Card>
  );
}
