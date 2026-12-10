import {
  Alert,
  Button,
  Descriptions,
  Drawer,
  Form,
  Input,
  Modal,
  Space,
  Spin,
  Tabs,
  Tag,
  Tree,
  Upload,
  message,
} from 'antd';
import type { UploadFile } from 'antd/es/upload/interface';
import { useEffect, useMemo, useRef, useState } from 'react';

import { api, errorMessage } from '@/api/client';

interface SkillFile {
  path: string;
  size: number;
  is_dir: boolean;
}

interface SkillDetail {
  id: string;
  name: string;
  description: string;
  source: 'upload' | 'hub';
  version?: string | null;
  fmt?: string;
  archive_size?: number;
  created_at?: string;
}

interface FileContent {
  path: string;
  size: number;
  truncated: boolean;
  binary: boolean;
  content: string;
}

interface TreeNode {
  title: string;
  key: string;
  isLeaf?: boolean;
  children?: TreeNode[];
}

function buildTree(files: SkillFile[]): TreeNode[] {
  const root: TreeNode[] = [];
  const index = new Map<string, TreeNode>();
  for (const file of files) {
    const parts = file.path.split('/');
    let current = root;
    let prefix = '';
    parts.forEach((part, position) => {
      prefix = prefix ? `${prefix}/${part}` : part;
      let node = index.get(prefix);
      if (!node) {
        node = {
          title: part,
          key: prefix,
          isLeaf: position === parts.length - 1 && !file.is_dir,
          children: [],
        };
        index.set(prefix, node);
        current.push(node);
      }
      if (!node.children) node.children = [];
      current = node.children;
    });
  }
  return root;
}

export function MarketSkillDrawer({
  marketId,
  onClose,
  onChanged,
}: {
  marketId: string | null;
  onClose: () => void;
  onChanged: () => void;
}) {
  const [detail, setDetail] = useState<SkillDetail | null>(null);
  const [boundAgents, setBoundAgents] = useState(0);
  const [files, setFiles] = useState<SkillFile[]>([]);
  const [filesError, setFilesError] = useState('');
  const [activeTab, setActiveTab] = useState('overview');
  const [selectedPath, setSelectedPath] = useState('');
  const [content, setContent] = useState<FileContent | null>(null);
  const [loadingFile, setLoadingFile] = useState(false);
  const [editOpen, setEditOpen] = useState(false);
  const [reuploadOpen, setReuploadOpen] = useState(false);
  const [fileList, setFileList] = useState<UploadFile[]>([]);
  const [saving, setSaving] = useState(false);
  const [syncing, setSyncing] = useState(false);
  const [editForm] = Form.useForm();
  const marketIdRef = useRef<string | null>(marketId);
  const requestedPathRef = useRef('');

  const treeData = useMemo(() => buildTree(files), [files]);

  const loadDetail = async (id: string) => {
    const { data } = await api.get(`/api/admin/market/skills/${id}`);
    if (marketIdRef.current !== id) return;
    setDetail(data.skill);
    setBoundAgents(data.bound_agents ?? 0);
  };

  const loadFiles = async (id: string) => {
    try {
      const { data } = await api.get(
        `/api/admin/market/skills/${id}/files`,
      );
      if (marketIdRef.current !== id) return;
      if (data.error) {
        setFilesError(data.error);
      } else {
        setFiles(data.files ?? []);
        setFilesError('');
      }
    } catch (error) {
      if (marketIdRef.current === id) setFilesError(errorMessage(error));
    }
  };

  useEffect(() => {
    marketIdRef.current = marketId;
    if (!marketId) return;
    setDetail(null);
    setFiles([]);
    setFilesError('');
    setSelectedPath('');
    setContent(null);
    setActiveTab('overview');
    requestedPathRef.current = '';
    setLoadingFile(false);
    setSaving(false);
    setSyncing(false);
    void loadDetail(marketId).catch((error) => {
      if (marketIdRef.current === marketId) {
        message.error(errorMessage(error));
      }
    });
    void loadFiles(marketId);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [marketId]);

  const openFile = async (path: string) => {
    if (!marketId) return;
    const id = marketId;
    requestedPathRef.current = path;
    setSelectedPath(path);
    setContent(null);
    setLoadingFile(true);
    try {
      const { data } = await api.get(
        `/api/admin/market/skills/${id}/file`,
        { params: { path } },
      );
      if (marketIdRef.current !== id || requestedPathRef.current !== path) {
        return;
      }
      setContent(data);
    } catch (error) {
      if (marketIdRef.current !== id || requestedPathRef.current !== path) {
        return;
      }
      setContent(null);
      message.error(errorMessage(error));
    } finally {
      if (marketIdRef.current === id && requestedPathRef.current === path) {
        setLoadingFile(false);
      }
    }
  };

  const saveEdit = async () => {
    if (!marketId) return;
    const id = marketId;
    const values = await editForm.validateFields();
    setSaving(true);
    try {
      await api.put(`/api/admin/market/skills/${id}`, {
        name: values.name,
        description: values.description ?? '',
      });
      if (marketIdRef.current !== id) return;
      message.success('已保存');
      setEditOpen(false);
      await loadDetail(id);
      onChanged();
    } catch (error) {
      if (marketIdRef.current === id) {
        message.error(errorMessage(error));
      }
    } finally {
      if (marketIdRef.current === id) setSaving(false);
    }
  };

  const reupload = async () => {
    if (!marketId) return;
    const id = marketId;
    const file = fileList[0]?.originFileObj;
    if (!file) {
      message.error('请选择技能压缩包');
      return;
    }
    const body = new FormData();
    body.append('file', file);
    setSaving(true);
    try {
      await api.post(`/api/admin/market/skills/${id}/reupload`, body);
      if (marketIdRef.current !== id) return;
      message.success('已重新上传');
      setReuploadOpen(false);
      setFileList([]);
      setContent(null);
      setSelectedPath('');
      await loadDetail(id);
      await loadFiles(id);
      onChanged();
    } catch (error) {
      if (marketIdRef.current === id) {
        message.error(errorMessage(error));
      }
    } finally {
      if (marketIdRef.current === id) setSaving(false);
    }
  };

  const sync = async () => {
    if (!marketId) return;
    setSyncing(true);
    try {
      const { data } = await api.post(
        `/api/admin/market/skills/${marketId}/sync`,
      );
      message.success(
        `已同步 ${data.updated_agents} 个智能体、${data.updated_skills} 个技能；下次会话生效`,
      );
      onChanged();
    } catch (error) {
      message.error(errorMessage(error));
    } finally {
      setSyncing(false);
    }
  };

  return (
    <Drawer
      title={`技能详情：${detail?.name ?? ''}`}
      width="min(880px, 100vw)"
      open={marketId !== null}
      onClose={onClose}
      extra={
        <Space>
          <Button onClick={() => setEditOpen(true)} disabled={!detail}>
            编辑
          </Button>
          {detail?.source === 'upload' && (
            <Button onClick={() => setReuploadOpen(true)}>
              重新上传
            </Button>
          )}
          <Button
            loading={syncing}
            onClick={() =>
              Modal.confirm({
                title: '同步到已绑定智能体？',
                content: `将更新 ${boundAgents} 个智能体中的技能；下次会话生效。`,
                okText: '同步',
                cancelText: '取消',
                onOk: () => sync(),
              })
            }
            disabled={!detail}
          >
            同步到已绑定智能体
          </Button>
        </Space>
      }
    >
      {!detail ? (
        <Spin />
      ) : (
        <Tabs
          activeKey={activeTab}
          onChange={setActiveTab}
          items={[
            {
              key: 'overview',
              label: '概览',
              children: (
                <Descriptions column={1} size="small" bordered>
                  <Descriptions.Item label="名称">
                    {detail.name}
                  </Descriptions.Item>
                  <Descriptions.Item label="来源">
                    <Tag color={detail.source === 'hub' ? 'blue' : 'green'}>
                      {detail.source === 'hub' ? '社区' : '上传'}
                    </Tag>
                  </Descriptions.Item>
                  <Descriptions.Item label="版本">
                    {detail.version ? `v${detail.version}` : '—'}
                  </Descriptions.Item>
                  <Descriptions.Item label="描述">
                    {detail.description || '—'}
                  </Descriptions.Item>
                  <Descriptions.Item label="格式">
                    {detail.fmt ?? '—'}
                  </Descriptions.Item>
                  <Descriptions.Item label="压缩包大小">
                    {detail.archive_size
                      ? `${Math.round(detail.archive_size / 1024)} KB`
                      : '—'}
                  </Descriptions.Item>
                  <Descriptions.Item label="文件数">
                    {files.filter((file) => !file.is_dir).length}
                  </Descriptions.Item>
                  <Descriptions.Item label="绑定智能体">
                    {boundAgents}
                  </Descriptions.Item>
                </Descriptions>
              ),
            },
            {
              key: 'files',
              label: '文件',
              children: (
                <>
                  {filesError && (
                    <Alert
                      type="error"
                      showIcon
                      message="文件加载失败"
                      description={filesError}
                      action={
                        <Button
                          size="small"
                          onClick={() =>
                            marketId && void loadFiles(marketId)
                          }
                        >
                          重试
                        </Button>
                      }
                      style={{ marginBottom: 12 }}
                    />
                  )}
                  <div
                    style={{
                      display: 'grid',
                      gridTemplateColumns: '280px 1fr',
                      gap: 16,
                      minHeight: 320,
                    }}
                  >
                    <Tree
                      treeData={treeData}
                      onSelect={(keys, info) => {
                        if (!info.selected || keys.length === 0) return;
                        if (info.node.isLeaf) {
                          void openFile(String(info.node.key));
                        }
                      }}
                    />
                    <div>
                      {!selectedPath ? (
                        <div style={{ color: '#6B6F76' }}>
                          选择左侧文件查看内容
                        </div>
                      ) : loadingFile ? (
                        <Spin />
                      ) : content && content.path === selectedPath ? (
                        content.binary ? (
                          <Alert
                            type="info"
                            showIcon
                            message="二进制文件，不展示内容"
                            description={`${selectedPath} · ${content.size} 字节`}
                          />
                        ) : (
                          <>
                            <Space style={{ marginBottom: 8 }}>
                              <strong>{selectedPath}</strong>
                              <span style={{ color: '#6B6F76' }}>
                                {content.size} 字节
                              </span>
                              {content.truncated && <Tag>已截断</Tag>}
                            </Space>
                            <pre
                              style={{
                                background: '#F7F8F9',
                                padding: 12,
                                borderRadius: 8,
                                maxHeight: 420,
                                overflow: 'auto',
                                whiteSpace: 'pre-wrap',
                              }}
                            >
                              {content.content}
                            </pre>
                          </>
                        )
                      ) : (
                        <div style={{ color: '#6B6F76' }}>
                          选择左侧文件查看内容
                        </div>
                      )}
                    </div>
                  </div>
                </>
              ),
            },
          ]}
        />
      )}

      <Modal
        title="编辑技能"
        open={editOpen}
        onOk={() => void saveEdit()}
        confirmLoading={saving}
        onCancel={() => setEditOpen(false)}
        destroyOnClose
        afterOpenChange={(open) => {
          if (open && detail) {
            editForm.setFieldsValue({
              name: detail.name,
              description: detail.description,
            });
          }
        }}
      >
        <Form form={editForm} layout="vertical">
          <Form.Item
            name="name"
            label="名称"
            rules={[{ required: true, message: '请填写名称' }]}
          >
            <Input />
          </Form.Item>
          <Form.Item name="description" label="描述">
            <Input />
          </Form.Item>
        </Form>
      </Modal>

      <Modal
        title="重新上传技能压缩包"
        open={reuploadOpen}
        onOk={() => void reupload()}
        confirmLoading={saving}
        onCancel={() => setReuploadOpen(false)}
        destroyOnClose
      >
        <Alert
          type="info"
          showIcon
          message="名称保持不变，新压缩包会替换旧文件"
          style={{ marginBottom: 12 }}
        />
        <Upload
          accept=".zip,.tar,.tar.gz,.tgz"
          maxCount={1}
          fileList={fileList}
          beforeUpload={() => false}
          onChange={({ fileList: next }) => setFileList(next)}
        >
          <Button>选择压缩包</Button>
        </Upload>
      </Modal>
    </Drawer>
  );
}
