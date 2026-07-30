import { useCallback, useEffect, useMemo, useState } from 'react';
import {
  Alert,
  Button,
  Checkbox,
  Collapse,
  Empty,
  Input,
  Modal,
  Space,
  Spin,
  Tag,
  Tooltip,
  Typography,
  message,
} from 'antd';
import {
  DatabaseOutlined,
  DeleteOutlined,
  EyeOutlined,
  FileImageOutlined,
  FileOutlined,
  FilePdfOutlined,
  FileTextOutlined,
  ReloadOutlined,
} from '@ant-design/icons';
import axios from 'axios';
import { PreviewModal } from './AttachmentTray.jsx';
import {
  previewKind,
  typeLabel,
  useAttachmentPreview,
} from './attachmentPreview.js';

const { Text, Title } = Typography;

function formatBytes(value) {
  const bytes = Number(value);
  if (!Number.isFinite(bytes) || bytes < 0) return '—';
  if (bytes >= 1024 ** 3) return `${(bytes / (1024 ** 3)).toFixed(2)} GiB`;
  if (bytes >= 1024 ** 2) return `${(bytes / (1024 ** 2)).toFixed(1)} MiB`;
  if (bytes >= 1024) return `${(bytes / 1024).toFixed(1)} KiB`;
  return `${bytes} B`;
}

function formatSessionTitle(title) {
  const raw = String(title || '').trim();
  if (!raw) return '';
  if (raw.startsWith('[DEMO]')) return raw.slice(6).trim();
  if (raw.startsWith('[CHAT]')) return raw.slice(6).trim();
  return raw;
}

function shortSessionId(sessionId) {
  const id = String(sessionId || '');
  if (id.length <= 12) return id;
  return `${id.slice(0, 8)}…${id.slice(-4)}`;
}

function errorText(error, fallback) {
  const detail = error?.response?.data?.detail;
  if (typeof detail === 'string' && detail.trim()) return detail;
  return error?.message || fallback;
}

function artifactIcon(artifact) {
  const label = typeLabel(artifact);
  if (previewKind(artifact) === 'image') return <FileImageOutlined />;
  if (label === 'PDF') return <FilePdfOutlined />;
  if (['文本', 'Markdown', 'CDA/XML', 'XML', 'JSON'].includes(label)) {
    return <FileTextOutlined />;
  }
  return <FileOutlined />;
}

function uniqueBatches(sessions) {
  const batches = new Map();
  (sessions || []).forEach((session) => {
    (session.batches || []).forEach((batch) => {
      if (!batches.has(batch.batch_id)) batches.set(batch.batch_id, batch);
    });
  });
  return batches;
}

function BatchRow({
  batch,
  checked,
  deleting,
  onToggle,
  onPreview,
}) {
  const artifacts = batch.manifest?.artifacts || [];
  const sharedCount = batch.referenced_session_ids?.length || 0;
  return (
    <div
      style={{
        padding: '12px 0',
        borderTop: '1px solid var(--t08)',
      }}
    >
      <div
        style={{
          display: 'flex',
          alignItems: 'flex-start',
          justifyContent: 'space-between',
          gap: 12,
          marginBottom: 10,
        }}
      >
        <Space align="start" size={9} style={{ minWidth: 0 }}>
          <Checkbox
            checked={checked}
            disabled={deleting}
            aria-label={`选择附件批次 ${batch.batch_id}`}
            onChange={(event) => onToggle(batch.batch_id, event.target.checked)}
          />
          <div style={{ minWidth: 0 }}>
            <Text
              copyable
              style={{
                display: 'block',
                maxWidth: 430,
                overflow: 'hidden',
                textOverflow: 'ellipsis',
                whiteSpace: 'nowrap',
                fontFamily: 'monospace',
                fontSize: 12,
              }}
            >
              {batch.batch_id}
            </Text>
            <Space size={6} wrap style={{ marginTop: 4 }}>
              <Tag bordered={false}>{artifacts.length} 个文件</Tag>
              {sharedCount > 1 && (
                <Tooltip title={`被 ${sharedCount} 个对话共同引用`}>
                  <Tag color="warning">共享引用 × {sharedCount}</Tag>
                </Tooltip>
              )}
            </Space>
          </div>
        </Space>
        <Text strong style={{ flexShrink: 0 }}>{formatBytes(batch.size_bytes)}</Text>
      </div>

      <div style={{ display: 'flex', flexWrap: 'wrap', gap: 7, paddingLeft: 25 }}>
        {artifacts.map((artifact) => {
          const canPreview = Boolean(previewKind(artifact));
          return (
            <button
              key={artifact.artifact_id}
              type="button"
              onClick={() => onPreview(batch.batch_id, artifact)}
              title={canPreview ? '点击预览' : `${typeLabel(artifact)} 暂无浏览器预览`}
              style={{
                display: 'inline-flex',
                alignItems: 'center',
                gap: 6,
                maxWidth: 250,
                padding: '6px 8px',
                border: '1px solid var(--t08)',
                borderRadius: 8,
                background: 'var(--t-card)',
                color: 'var(--t23)',
                cursor: 'pointer',
                fontSize: 11,
                textAlign: 'left',
              }}
            >
              <span style={{ color: canPreview ? 'var(--brand-ink)' : 'var(--t04)' }}>
                {artifactIcon(artifact)}
              </span>
              <span
                style={{
                  overflow: 'hidden',
                  textOverflow: 'ellipsis',
                  whiteSpace: 'nowrap',
                  fontWeight: 600,
                }}
              >
                {artifact.filename || artifact.relative_path || '未命名文件'}
              </span>
              <span style={{ flexShrink: 0, color: 'var(--t04)' }}>
                {typeLabel(artifact)}
              </span>
              {canPreview && <EyeOutlined style={{ flexShrink: 0, color: 'var(--brand-ink)' }} />}
            </button>
          );
        })}
      </div>
    </div>
  );
}

export default function AttachmentCacheManager({ apiBase, active }) {
  const [cache, setCache] = useState(null);
  const [loading, setLoading] = useState(false);
  const [deleting, setDeleting] = useState(false);
  const [error, setError] = useState('');
  const [selected, setSelected] = useState(() => new Set());
  const [searchQuery, setSearchQuery] = useState('');
  const {
    preview,
    openPreview,
    closePreview,
    showPrevFrame,
    showNextFrame,
  } = useAttachmentPreview(apiBase);

  const filteredSessions = useMemo(() => {
    const query = searchQuery.trim().toLowerCase();
    const sessions = cache?.sessions || [];
    if (!query) return sessions;
    return sessions.filter(
      (session) => String(session.session_id || '').toLowerCase().includes(query),
    );
  }, [cache?.sessions, searchQuery]);
  const batchesById = useMemo(
    () => uniqueBatches(cache?.sessions),
    [cache?.sessions],
  );
  const visibleBatchIds = useMemo(
    () => [...uniqueBatches(filteredSessions).keys()],
    [filteredSessions],
  );
  const selectedCount = selected.size;
  const visibleSelectedCount = visibleBatchIds.reduce(
    (count, batchId) => count + (selected.has(batchId) ? 1 : 0),
    0,
  );
  const allSelected = visibleBatchIds.length > 0
    && visibleSelectedCount === visibleBatchIds.length;
  const partiallySelected = visibleSelectedCount > 0 && !allSelected;
  const selectedBytes = useMemo(
    () => [...selected].reduce(
      (total, batchId) => total + Number(batchesById.get(batchId)?.size_bytes || 0),
      0,
    ),
    [batchesById, selected],
  );

  const refresh = useCallback(async () => {
    setLoading(true);
    setError('');
    try {
      const response = await axios.get(`${apiBase}/attachments/cache`);
      setCache(response.data);
      const availableIds = new Set(
        (response.data?.sessions || []).flatMap(
          (session) => (session.batches || []).map((batch) => batch.batch_id),
        ),
      );
      setSelected((current) => new Set(
        [...current].filter((batchId) => availableIds.has(batchId)),
      ));
    } catch (requestError) {
      setError(errorText(requestError, '附件缓存读取失败'));
    } finally {
      setLoading(false);
    }
  }, [apiBase]);

  useEffect(() => {
    if (!active) return undefined;
    refresh();
    return undefined;
  }, [active, refresh]);

  const toggleBatch = useCallback((batchId, checked) => {
    setSelected((current) => {
      const next = new Set(current);
      if (checked) next.add(batchId);
      else next.delete(batchId);
      return next;
    });
  }, []);

  const toggleAll = useCallback((checked) => {
    setSelected((current) => {
      const next = new Set(current);
      visibleBatchIds.forEach((batchId) => {
        if (checked) next.add(batchId);
        else next.delete(batchId);
      });
      return next;
    });
  }, [visibleBatchIds]);

  const deleteSelected = useCallback(() => {
    const batchIds = [...selected];
    if (batchIds.length === 0) return;
    const shared = batchIds
      .map((batchId) => batchesById.get(batchId))
      .filter((batch) => (batch?.referenced_session_ids?.length || 0) > 1);
    Modal.confirm({
      title: `确认删除 ${batchIds.length} 个附件批次？`,
      content: (
        <Space direction="vertical" size={8}>
          <Text>
            预计释放 {formatBytes(selectedBytes)}。删除后历史记录将显示“附件不存在”，且无法恢复。
          </Text>
          {shared.length > 0 && (
            <Alert
              type="warning"
              showIcon
              message={`${shared.length} 个批次仍被多个对话引用`}
              description="确认后会从所有相关对话中同时移除这些缓存引用。"
            />
          )}
        </Space>
      ),
      okText: '确认删除',
      okType: 'danger',
      cancelText: '取消',
      async onOk() {
        setDeleting(true);
        try {
          const response = await axios.post(`${apiBase}/attachments/cache/delete`, {
            batch_ids: batchIds,
          });
          setCache(response.data?.cache || null);
          setSelected(new Set());
          message.success(
            `已删除 ${response.data?.deleted_count || 0} 个批次，释放 ${formatBytes(response.data?.deleted_bytes || 0)}`,
          );
        } catch (requestError) {
          message.error(errorText(requestError, '附件缓存删除失败'));
          throw requestError;
        } finally {
          setDeleting(false);
        }
      },
    });
  }, [apiBase, batchesById, selected, selectedBytes]);

  const collapseItems = filteredSessions.map((session) => {
    const displayTitle = formatSessionTitle(session.title) || '未命名对话';
    return {
      key: session.session_id,
      label: (
        <Space size={8} wrap style={{ maxWidth: '100%' }}>
          <Text
            strong
            style={{
              maxWidth: 360,
              overflow: 'hidden',
              textOverflow: 'ellipsis',
              whiteSpace: 'nowrap',
            }}
            title={displayTitle}
          >
            {displayTitle}
          </Text>
          <Tooltip title={`对话 ID：${session.session_id}`}>
            <Text type="secondary" copyable={{ text: session.session_id }} style={{ fontSize: 12 }}>
              {shortSessionId(session.session_id)}
            </Text>
          </Tooltip>
          <Tag bordered={false}>{session.batch_count} 个批次</Tag>
        </Space>
      ),
      extra: <Text type="secondary">{formatBytes(session.size_bytes)}</Text>,
      children: (
        <div style={{ padding: '0 2px' }}>
          {(session.batches || []).map((batch) => (
            <BatchRow
              key={`${session.session_id}-${batch.batch_id}`}
              batch={batch}
              checked={selected.has(batch.batch_id)}
              deleting={deleting}
              onToggle={toggleBatch}
              onPreview={openPreview}
            />
          ))}
        </div>
      ),
    };
  });

  return (
    <>
      <Space direction="vertical" size={16} style={{ width: '100%' }}>
        <div
          style={{
            padding: 16,
            border: '1px solid var(--t08)',
            borderRadius: 12,
            background: 'var(--t-card)',
          }}
        >
          <div
            style={{
              display: 'flex',
              alignItems: 'center',
              justifyContent: 'space-between',
              gap: 16,
              flexWrap: 'wrap',
            }}
          >
            <Space size={12}>
              <DatabaseOutlined style={{ color: 'var(--brand-ink)', fontSize: 22 }} />
              <div>
                <Text type="secondary">附件缓存总占用</Text>
                <Title level={3} style={{ margin: '2px 0 0' }}>
                  {cache ? formatBytes(cache.total_bytes) : '—'}
                </Title>
              </div>
            </Space>
            <Space wrap>
              <Button
                icon={<ReloadOutlined />}
                loading={loading}
                disabled={deleting}
                onClick={refresh}
              >
                刷新并重新计算
              </Button>
              <Button
                danger
                type="primary"
                icon={<DeleteOutlined />}
                loading={deleting}
                disabled={selectedCount === 0}
                onClick={deleteSelected}
              >
                删除选中{selectedCount > 0 ? `（${selectedCount}）` : ''}
              </Button>
            </Space>
          </div>
          {cache && (
            <Space size={8} wrap style={{ marginTop: 12 }}>
              <Tag>{cache.batch_count} 个批次</Tag>
              <Tag>{cache.session_count} 个关联对话</Tag>
              {cache.orphans_deleted?.deleted_count > 0 && (
                <Tag color="success">
                  已自动清理 {cache.orphans_deleted.deleted_count} 个未关联批次
                </Tag>
              )}
              {cache.protected_orphan_count > 0 && (
                <Tooltip title="新上传但尚未发送的批次会短暂保留，避免误删正在使用的附件">
                  <Tag color="processing">
                    暂时保护 {cache.protected_orphan_count} 个新批次
                  </Tag>
                </Tooltip>
              )}
            </Space>
          )}
        </div>

        {error && (
          <Alert
            type="error"
            showIcon
            message="附件缓存不可用"
            description={error}
            action={<Button size="small" onClick={refresh}>重试</Button>}
          />
        )}

        {loading && !cache ? (
          <div style={{ padding: 48, textAlign: 'center' }}>
            <Spin tip="正在扫描附件缓存…" />
          </div>
        ) : error && !cache ? null : (
          <div
            style={{
              padding: 16,
              border: '1px solid var(--t08)',
              borderRadius: 12,
              background: 'var(--t-card)',
            }}
          >
            <Input.Search
              allowClear
              value={searchQuery}
              placeholder="输入完整或部分对话 ID"
              aria-label="按对话 ID 搜索附件缓存"
              onChange={(event) => setSearchQuery(event.target.value)}
              style={{ maxWidth: 420, marginBottom: 14 }}
            />
            <div
              style={{
                display: 'flex',
                alignItems: 'center',
                justifyContent: 'space-between',
                gap: 12,
                marginBottom: 12,
              }}
            >
              <Checkbox
                checked={allSelected}
                indeterminate={partiallySelected}
                disabled={visibleBatchIds.length === 0 || deleting}
                onChange={(event) => toggleAll(event.target.checked)}
              >
                {searchQuery.trim() ? '全选搜索结果中的批次' : '全选全部对话中的批次'}
              </Checkbox>
              {selectedCount > 0 && (
                <Text type="secondary">
                  已选 {selectedCount} 个，约 {formatBytes(selectedBytes)}
                </Text>
              )}
            </div>
            {collapseItems.length > 0 ? (
              <Collapse
                items={collapseItems}
                defaultActiveKey={collapseItems.map((item) => item.key)}
                bordered={false}
                style={{ background: 'transparent' }}
              />
            ) : (
              <Empty
                image={Empty.PRESENTED_IMAGE_SIMPLE}
                description={searchQuery.trim()
                  ? '未找到匹配该对话 ID 的附件缓存'
                  : '暂无关联对话的附件缓存'}
              />
            )}
          </div>
        )}
      </Space>
      <PreviewModal
        preview={preview}
        onClose={closePreview}
        onPrevFrame={showPrevFrame}
        onNextFrame={showNextFrame}
      />
    </>
  );
}
