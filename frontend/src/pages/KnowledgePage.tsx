import React, { useState, useEffect } from 'react';
import {
  Card, Select, Table, Button, message, Tag, Space, Upload, Spin, Alert,
  Modal, InputNumber, Slider, Typography, Popconfirm,
} from 'antd';
import { DeleteOutlined, InboxOutlined, FileTextOutlined, SettingOutlined } from '@ant-design/icons';
import { uploadDocument, listDocuments, deleteDocument } from '../api/client';
import { refreshCurrentUser } from '../api/auth';
import { ForbiddenError } from '../api/http';
import { isAdmin } from '../auth/user';

const { Dragger } = Upload;
const { Text } = Typography;

const strategyOptions = [
  { value: 'chapter', label: '📖 按章节分块（规范、手册）' },
  { value: 'paragraph', label: '📝 按段落分块（说明书、方案）' },
  { value: 'fixed_token', label: '🔢 固定长度分块（按字符，混合内容）' },
];

// 单位是字符数，不是 token：后端 `_chunk_by_token` 按 len() 切分（代码审查 P1-3）
const TOKEN_PRESETS = [
  { label: '128', value: 128 },
  { label: '256', value: 256 },
  { label: '512', value: 512 },
  { label: '1024', value: 1024 },
  { label: '2048', value: 2048 },
];

export const KnowledgePage: React.FC = () => {
  const [docs, setDocs] = useState<
    Array<{ filename: string; chunks: number; updated_at: string }>
  >([]);
  const [strategy, setStrategy] = useState('paragraph');
  const [uploading, setUploading] = useState(false);
  const [uploadFileName, setUploadFileName] = useState('');

  // 权限边界：上传/删除属管理端能力，普通用户仅可查看知识库列表（只读）。
  // 后端 /api/knowledge/upload 与 /delete 已由 require_role("admin") 强制校验，
  // 此处仅在 UI 层收起管理操作，避免普通用户看到会 403 的按钮。
  //
  // 角色以**服务端**为准：本地缓存可被任意编辑，若只读缓存，篡改后界面会显示
  // 不该显示的上传入口（代码审查「缺陷 1」）。故挂载时同步一次，并在收到 403
  // 时立即按服务端角色收起入口。
  const [canManage, setCanManage] = useState(isAdmin());

  const syncRoleFromServer = async () => {
    await refreshCurrentUser();
    setCanManage(isAdmin());
  };

  // Token 分块配置
  const [showTokenModal, setShowTokenModal] = useState(false);
  const [chunkSize, setChunkSize] = useState(512);
  const [chunkOverlap, setChunkOverlap] = useState(64);

  const loadDocs = async () => {
    try {
      const result = await listDocuments();
      setDocs(result.documents);
    } catch {
      message.error('加载知识库失败，请确认后端服务已启动');
    }
  };

  useEffect(() => {
    void loadDocs();
    void syncRoleFromServer();
  }, []);

  // 策略切换：fixed_token 时弹出配置窗
  const handleStrategyChange = (value: string) => {
    setStrategy(value);
    if (value === 'fixed_token') {
      setShowTokenModal(true);
    }
  };

  const handleTokenOk = () => {
    setShowTokenModal(false);
    message.info(
      `固定长度分块已配置：每块 ${chunkSize} 字符，重叠 ${chunkOverlap} 字符`,
    );
  };

  const handleUpload = async (file: File) => {
    setUploading(true);
    setUploadFileName(file.name);

    // 不用伪造进度条：解析与向量化的耗时取决于文件大小，无法给出真实百分比，
    // 此前按固定步长模拟进度会误导用户（代码审查 P3-4）。改为不确定态。
    try {
      const result = strategy === 'fixed_token'
        ? await uploadDocument(file, strategy, chunkSize, chunkOverlap)
        : await uploadDocument(file, strategy);
      message.success(`✅ 上传成功！${file.name} → ${result.chunks} 个文档块`);
      loadDocs();
    } catch (err) {
      if (err instanceof ForbiddenError) {
        message.error('权限不足：知识库的上传与删除仅限管理员');
        void syncRoleFromServer(); // 按服务端角色收起管理入口
      } else {
        message.error(
          `❌ 上传失败：${err instanceof Error ? err.message : file.name}`,
        );
      }
    } finally {
      setUploading(false);
      setUploadFileName('');
    }
    return false;
  };

  const handleDelete = async (filename: string) => {
    try {
      await deleteDocument(filename);
      message.success(`已删除: ${filename}`);
      loadDocs();
    } catch (err) {
      if (err instanceof ForbiddenError) {
        message.error('权限不足：知识库的上传与删除仅限管理员');
        void syncRoleFromServer();
      } else {
        message.error(err instanceof Error ? err.message : '删除失败');
      }
    }
  };

  const totalChunks = docs.reduce((sum, d) => sum + d.chunks, 0);

  const columns = [
    {
      title: '文件名',
      dataIndex: 'filename',
      key: 'filename',
      render: (v: string) => (
        <Space>
          <FileTextOutlined style={{ color: 'var(--primary)' }} />
          <span>{v}</span>
        </Space>
      ),
    },
    {
      title: '文档块',
      dataIndex: 'chunks',
      key: 'chunks',
      width: 100,
      render: (v: number) => <Tag color="blue">{v} 块</Tag>,
    },
    {
      title: '更新时间',
      dataIndex: 'updated_at',
      key: 'updated_at',
      width: 200,
      render: (v: string) => v ? new Date(v).toLocaleString('zh-CN') : '-',
    },
    // 操作列仅对管理员可见
    ...(canManage
      ? [{
          title: '操作',
          key: 'action',
          width: 100,
          render: (_: unknown, record: { filename: string }) => (
            // 删除会同时移除分块向量与物理文件且不可恢复，必须二次确认
            <Popconfirm
              title="删除此文档？"
              description="将同时删除其全部知识块与已上传文件，且不可恢复。"
              okText="删除"
              okButtonProps={{ danger: true }}
              cancelText="取消"
              onConfirm={() => handleDelete(record.filename)}
            >
              <Button danger size="small" icon={<DeleteOutlined />}>
                删除
              </Button>
            </Popconfirm>
          ),
        }]
      : []),
  ];

  return (
    <div style={{ maxWidth: 960, margin: '0 auto' }}>
      <Card title="📚 知识库管理">
        <Space direction="vertical" style={{ width: '100%' }} size="large">
          {docs.length > 0 && (
            <Alert
              type="info"
              showIcon
              message={`共 ${docs.length} 篇文档，${totalChunks} 个知识块`}
              style={{ borderRadius: 'var(--radius-sm)' }}
            />
          )}

          {!canManage && (
            <Alert
              type="info"
              showIcon
              message="知识库为只读视图：文档上传与删除需管理员权限"
              style={{ borderRadius: 'var(--radius-sm)' }}
            />
          )}

          {canManage && (
            <div style={{ display: 'flex', gap: 16, flexWrap: 'wrap', alignItems: 'flex-start' }}>
              <div style={{ flex: 1, minWidth: 260 }}>
                <h4 style={{ marginBottom: 8 }}>
                  分块策略
                  {strategy === 'fixed_token' && (
                    <Button
                      type="link"
                      size="small"
                      icon={<SettingOutlined />}
                      onClick={() => setShowTokenModal(true)}
                      style={{ marginLeft: 8 }}
                    >
                      配置
                    </Button>
                  )}
                </h4>
                <Select
                  value={strategy}
                  onChange={handleStrategyChange}
                  options={strategyOptions}
                  style={{ width: '100%' }}
                  disabled={uploading}
                />
              </div>
              <div style={{ flex: 2, minWidth: 300 }}>
                <Dragger
                  beforeUpload={handleUpload as unknown as (file: File) => boolean}
                  showUploadList={false}
                  disabled={uploading}
                  style={{
                    border: uploading ? '2px dashed var(--primary)' : undefined,
                    background: uploading ? 'var(--primary-bg)' : undefined,
                  }}
                >
                  {uploading ? (
                    <div style={{ padding: 20 }}>
                      <Spin />
                      <p className="ant-upload-text" style={{ marginTop: 12 }}>
                        正在处理: {uploadFileName}
                      </p>
                      <p className="ant-upload-hint">
                        文档解析 + 向量化中，耗时取决于文件大小，请稍候...
                      </p>
                    </div>
                  ) : (
                    <>
                      <p className="ant-upload-drag-icon"><InboxOutlined /></p>
                      <p className="ant-upload-text">点击或拖拽文件到此处上传</p>
                      <p className="ant-upload-hint">
                        支持 PDF、Word(.docx)、Markdown、TXT（≤20MB）
                      </p>
                    </>
                  )}
                </Dragger>
              </div>
            </div>
          )}

          <Table
            dataSource={docs}
            columns={columns}
            rowKey="filename"
            pagination={docs.length > 10 ? { pageSize: 10 } : false}
            locale={{ emptyText: canManage ? '暂无文档，请上传弱电技术资料' : '暂无文档' }}
            style={{ width: '100%' }}
          />
        </Space>
      </Card>

      {/* 固定长度分块配置（单位：字符） */}
      <Modal
        title="🔢 固定长度分块配置"
        open={showTokenModal}
        onOk={handleTokenOk}
        onCancel={() => setShowTokenModal(false)}
        okText="确认"
        cancelText="取消"
        width={480}
      >
        <Space direction="vertical" style={{ width: '100%' }} size="middle">
          <div>
            <Text strong>每块字符数</Text>
            <Text style={{ float: 'right', color: 'var(--primary)', fontWeight: 600 }}>
              {chunkSize}
            </Text>
            <Slider
              min={64}
              max={2048}
              step={64}
              value={chunkSize}
              onChange={setChunkSize}
              marks={{ 128: '128', 256: '256', 512: '512', 1024: '1K', 2048: '2K' }}
            />
            <div style={{ display: 'flex', gap: 8, marginTop: 4 }}>
              {TOKEN_PRESETS.map(p => (
                <Tag
                  key={p.value}
                  color={chunkSize === p.value ? 'blue' : 'default'}
                  style={{ cursor: 'pointer' }}
                  onClick={() => setChunkSize(p.value)}
                >
                  {p.label}
                </Tag>
              ))}
            </div>
          </div>

          <div>
            <Text strong>块间重叠字符数</Text>
            <Text style={{ float: 'right', color: 'var(--text-secondary)' }}>
              {chunkOverlap}
            </Text>
            <Slider
              min={0}
              max={512}
              step={16}
              value={chunkOverlap}
              onChange={setChunkOverlap}
              marks={{ 0: '0', 64: '64', 128: '128', 256: '256' }}
            />
          </div>

          <Alert
            type="info"
            showIcon
            message={
              <span>
                当前配置：每块 <b>{chunkSize}</b> 字符，
                块间重叠 <b>{chunkOverlap}</b> 字符。
                较大的块适合长篇连续内容，较小的块适合精确检索。
              </span>
            }
            style={{ borderRadius: 'var(--radius-sm)' }}
          />
        </Space>
      </Modal>
    </div>
  );
};
