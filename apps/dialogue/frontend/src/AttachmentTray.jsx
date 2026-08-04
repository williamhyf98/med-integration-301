import { useEffect, useMemo, useRef, useState } from 'react';
import { Button, Dropdown, Modal, Progress, Spin, Tooltip } from 'antd';
import {
  CompassOutlined,
  DeleteOutlined,
  DownOutlined,
  EyeOutlined,
  FileAddOutlined,
  FolderOpenOutlined,
  LeftOutlined,
  LoadingOutlined,
  PaperClipOutlined,
  PictureOutlined,
  PlusOutlined,
  RightOutlined,
  UpOutlined,
  WarningOutlined,
} from '@ant-design/icons';
import axios from 'axios';
import {
  ATTACHMENT_ACCEPT,
  safeFilename,
  uploadAttachmentFiles,
  warningList,
} from './attachmentUpload.js';
import {
  previewKind,
  typeLabel,
  useAttachmentPreview,
} from './attachmentPreview.js';

const STATUS_META = {
  uploading: { text: '上传中', color: '#1677ff', background: '#e6f4ff' },
  parsing: { text: '解析中', color: '#722ed1', background: '#f9f0ff' },
  ready: { text: 'ready', color: '#237804', background: '#f6ffed' },
  degraded: { text: 'degraded', color: '#ad6800', background: '#fffbe6' },
  failed: { text: 'failed', color: '#cf1322', background: '#fff1f0' },
};

function artifactStatus(artifact = {}) {
  const raw = String(artifact.status || '').toLowerCase();
  if (['failed', 'error', 'invalid'].includes(raw)) return 'failed';
  if (['degraded', 'partial', 'warning', 'unsupported'].includes(raw)) return 'degraded';
  if (['uploading', 'pending'].includes(raw)) return 'uploading';
  if (['parsing', 'processing'].includes(raw)) return 'parsing';
  if (artifact.included === false || warningList(artifact.warnings).length > 0) return 'degraded';
  return 'ready';
}

function batchStatus(batch = {}) {
  if (['uploading', 'parsing', 'failed'].includes(batch.phase)) return batch.phase;
  const artifacts = Array.isArray(batch.artifacts) ? batch.artifacts : [];
  const statuses = artifacts.map(artifactStatus);
  if (statuses.length > 0 && statuses.every((status) => status === 'failed')) return 'failed';
  if (
    statuses.some((status) => status === 'failed' || status === 'degraded')
    || warningList(batch.warnings).length > 0
  ) {
    return 'degraded';
  }
  return 'ready';
}

function StatusBadge({ status }) {
  const meta = STATUS_META[status] || STATUS_META.degraded;
  return (
    <span
      style={{
        display: 'inline-flex',
        alignItems: 'center',
        gap: 4,
        flexShrink: 0,
        padding: '2px 7px',
        borderRadius: 999,
        color: meta.color,
        background: meta.background,
        fontSize: 10,
        fontWeight: 700,
      }}
    >
      {(status === 'uploading' || status === 'parsing') && <LoadingOutlined spin />}
      {meta.text}
    </span>
  );
}

export function PreviewModal({
  preview,
  onClose,
  onPrevFrame,
  onNextFrame,
}) {
  const frameCount = Math.max(1, Number(preview.frameCount) || 1);
  const frameIndex = Math.max(0, Number(preview.frameIndex) || 0);
  const canNavigate = preview.kind === 'image' && frameCount > 1;
  const canPrev = canNavigate && frameIndex > 0 && !preview.loading;
  const canNext = canNavigate && frameIndex < frameCount - 1 && !preview.loading;

  useEffect(() => {
    if (!preview.open || !canNavigate) return undefined;
    const onKeyDown = (event) => {
      if (event.key === 'ArrowLeft' && canPrev) {
        event.preventDefault();
        onPrevFrame?.();
      } else if (event.key === 'ArrowRight' && canNext) {
        event.preventDefault();
        onNextFrame?.();
      }
    };
    window.addEventListener('keydown', onKeyDown);
    return () => window.removeEventListener('keydown', onKeyDown);
  }, [preview.open, canNavigate, canPrev, canNext, onPrevFrame, onNextFrame]);

  return (
    <Modal
      open={preview.open}
      title={`附件预览 · ${preview.title}`}
      footer={null}
      width={preview.kind === 'image' ? 860 : 760}
      onCancel={onClose}
    >
      <div
        style={{
          minHeight: 180,
          maxHeight: '70vh',
          overflow: 'auto',
          display: 'flex',
          flexDirection: 'column',
          gap: 12,
        }}
      >
        {canNavigate && (
          <div
            style={{
              display: 'flex',
              alignItems: 'center',
              justifyContent: 'center',
              gap: 12,
              flexShrink: 0,
            }}
          >
            <Button
              type="default"
              icon={<LeftOutlined />}
              disabled={!canPrev}
              onClick={() => onPrevFrame?.()}
              aria-label="上一帧"
            />
            <span
              style={{
                minWidth: 72,
                textAlign: 'center',
                fontVariantNumeric: 'tabular-nums',
                color: 'var(--t07, #262626)',
                fontWeight: 600,
              }}
            >
              {frameIndex + 1} / {frameCount}
            </span>
            <Button
              type="default"
              icon={<RightOutlined />}
              disabled={!canNext}
              onClick={() => onNextFrame?.()}
              aria-label="下一帧"
            />
          </div>
        )}
        <div
          style={{
            minHeight: 160,
            flex: 1,
            display: 'flex',
            alignItems: preview.loading ? 'center' : 'stretch',
            justifyContent: preview.loading ? 'center' : 'stretch',
          }}
        >
          {preview.loading && <Spin tip="正在读取安全预览…" />}
          {!preview.loading && preview.error && (
            <div
              style={{
                width: '100%',
                padding: 16,
                borderRadius: 8,
                color: '#cf1322',
                background: '#fff1f0',
                whiteSpace: 'pre-wrap',
              }}
            >
              {preview.error}
            </div>
          )}
          {!preview.loading && !preview.error && preview.kind === 'image' && preview.imageUrl && (
            <img
              src={preview.imageUrl}
              alt={preview.title}
              style={{ display: 'block', maxWidth: '100%', maxHeight: '66vh', margin: '0 auto', objectFit: 'contain' }}
            />
          )}
          {!preview.loading && !preview.error && preview.kind === 'text' && (
            <pre
              style={{
                width: '100%',
                margin: 0,
                padding: 16,
                borderRadius: 8,
                background: 'var(--t11, #f5f5f5)',
                color: 'var(--t07, #262626)',
                whiteSpace: 'pre-wrap',
                overflowWrap: 'anywhere',
                fontFamily: 'Menlo, Monaco, Consolas, monospace',
                fontSize: 13,
                lineHeight: 1.65,
              }}
            >
              {preview.text || '预览内容为空'}
            </pre>
          )}
        </div>
      </div>
    </Modal>
  );
}

export function UnifiedInputButton({
  apiBase,
  onBatchesChange,
  onImagesSelected,
  enable3d = false,
  onOpen3d,
  disabled = false,
}) {
  const imageInputRef = useRef(null);
  const filesInputRef = useRef(null);
  const folderInputRef = useRef(null);

  const handleImageInput = (event) => {
    const selectedFiles = Array.from(event.target.files || []);
    event.target.value = '';
    if (selectedFiles.length === 0 || typeof onImagesSelected !== 'function') return;
    onImagesSelected(
      selectedFiles.map((file) => ({ file, relativePath: file.name })),
      'upload',
    );
  };

  const handleAttachmentInput = (event, source) => {
    const selectedFiles = Array.from(event.target.files || []);
    event.target.value = '';
    void uploadAttachmentFiles({
      apiBase,
      files: selectedFiles,
      onBatchesChange,
      source,
    });
  };

  const menuItems = [
    {
      key: 'images',
      icon: <PictureOutlined />,
      label: '上传图片',
    },
    {
      key: 'files',
      icon: <FileAddOutlined />,
      label: (
        <div>
          <div>上传多源资料</div>
          <div style={{ color: '#8c8c8c', fontSize: 11 }}>DICOM、PDF、CDA/XML、JSON、文本/Markdown、ECG/WFDB 等</div>
        </div>
      ),
    },
    {
      key: 'folder',
      icon: <FolderOpenOutlined />,
      label: (
        <div>
          <div>上传资料文件夹</div>
          <div style={{ color: '#8c8c8c', fontSize: 11 }}>保留浏览器提供的相对目录结构</div>
        </div>
      ),
    },
    ...(enable3d ? [{
      key: '3d',
      icon: <CompassOutlined />,
      label: '添加 3D 影像',
    }] : []),
  ];

  const menu = {
    items: menuItems,
    onClick: ({ key }) => {
      if (key === 'images') imageInputRef.current?.click();
      else if (key === 'files') filesInputRef.current?.click();
      else if (key === 'folder') folderInputRef.current?.click();
      else if (key === '3d') onOpen3d?.();
    },
  };

  return (
    <>
      <Tooltip title={enable3d ? '添加图片、多源资料、资料文件夹或 3D 影像' : '添加图片、多源资料或资料文件夹'}>
        <Dropdown menu={menu} trigger={['click']} disabled={disabled}>
          <Button
            htmlType="button"
            aria-label="添加输入"
            title="添加输入"
            disabled={disabled}
            icon={<PlusOutlined />}
            shape="circle"
            className="wt-hit wt-hit--icon"
            style={{
              width: 32,
              height: 32,
              border: '1px solid var(--t08)',
              color: 'var(--t22)',
              background: 'var(--t11)',
            }}
          />
        </Dropdown>
      </Tooltip>
      <input
        ref={imageInputRef}
        type="file"
        multiple
        accept="image/*"
        disabled={disabled}
        style={{ display: 'none' }}
        onChange={handleImageInput}
      />
      <input
        ref={filesInputRef}
        type="file"
        multiple
        accept={ATTACHMENT_ACCEPT}
        disabled={disabled}
        style={{ display: 'none' }}
        onChange={(event) => handleAttachmentInput(event, 'files')}
      />
      <input
        ref={folderInputRef}
        type="file"
        multiple
        webkitdirectory=""
        disabled={disabled}
        style={{ display: 'none' }}
        onChange={(event) => handleAttachmentInput(event, 'folder')}
      />
    </>
  );
}

export function AttachmentPickerButton({
  apiBase,
  onBatchesChange,
  disabled = false,
}) {
  const filesInputRef = useRef(null);
  const folderInputRef = useRef(null);

  const handleInput = (event, source) => {
    const selectedFiles = Array.from(event.target.files || []);
    event.target.value = '';
    void uploadAttachmentFiles({
      apiBase,
      files: selectedFiles,
      onBatchesChange,
      source,
    });
  };

  const menu = {
    items: [
      {
        key: 'files',
        icon: <FileAddOutlined />,
        label: (
          <div>
            <div>选择多份资料</div>
            <div style={{ color: '#8c8c8c', fontSize: 11 }}>图片、DICOM、PDF、CDA/XML、JSON、文本/Markdown、ECG/WFDB 等</div>
          </div>
        ),
      },
      {
        key: 'folder',
        icon: <FolderOpenOutlined />,
        label: (
          <div>
            <div>选择资料文件夹</div>
            <div style={{ color: '#8c8c8c', fontSize: 11 }}>保留浏览器提供的相对目录结构</div>
          </div>
        ),
      },
    ],
    onClick: ({ key }) => {
      if (key === 'folder') folderInputRef.current?.click();
      else filesInputRef.current?.click();
    },
  };

  return (
    <>
      <Tooltip title="支持选择、粘贴或拖入文件/资料文件夹；多源资料解析后作为本轮上下文">
        <Dropdown menu={menu} trigger={['click']} disabled={disabled}>
          <Button
            htmlType="button"
            disabled={disabled}
            icon={<PaperClipOutlined />}
            className="wt-hit wt-hit--outline"
            style={{
              height: 32,
              padding: '0 10px',
              borderRadius: 9,
              border: '1px solid var(--brand-line)',
              color: 'var(--brand-ink)',
              background: 'var(--brand-soft)',
              fontSize: 12,
              fontWeight: 650,
            }}
          >
            多源资料
          </Button>
        </Dropdown>
      </Tooltip>
      <input
        ref={filesInputRef}
        type="file"
        multiple
        accept={ATTACHMENT_ACCEPT}
        style={{ display: 'none' }}
        onChange={(event) => handleInput(event, 'files')}
      />
      <input
        ref={folderInputRef}
        type="file"
        multiple
        webkitdirectory=""
        style={{ display: 'none' }}
        onChange={(event) => handleInput(event, 'folder')}
      />
    </>
  );
}

function batchKey(batch, index) {
  return batch.client_id || batch.batch_id || `attachment-batch-${index}`;
}

export default function AttachmentTray({
  apiBase,
  batches = [],
  onBatchesChange,
}) {
  const {
    preview,
    openPreview,
    closePreview,
    showPrevFrame,
    showNextFrame,
  } = useAttachmentPreview(apiBase);
  const [expandedWarningKeys, setExpandedWarningKeys] = useState(() => new Set());

  const removeBatch = (target) => {
    const targetId = target.client_id || target.batch_id;
    if (typeof onBatchesChange !== 'function') return;
    onBatchesChange((current) => current.filter((batch) => (
      (batch.client_id || batch.batch_id) !== targetId
    )));
  };

  const toggleWarningExpanded = (key) => {
    setExpandedWarningKeys((current) => {
      const next = new Set(current);
      if (next.has(key)) next.delete(key);
      else next.add(key);
      return next;
    });
  };

  return (
    <>
      <div
        style={{
          margin: '0 0 10px',
          color: 'var(--t04)',
          fontSize: 11,
          lineHeight: 1.5,
        }}
      >
        可通过左下角“+”选择图片、DICOM、PDF、CDA/XML、JSON、文本/Markdown、ECG/WFDB 等资料，也可直接粘贴或拖入
      </div>

      {batches.length > 0 && (
        <div
          style={{
            display: 'flex',
            flexDirection: 'column',
            gap: 8,
            marginBottom: 12,
            maxHeight: 230,
            overflowY: 'auto',
          }}
        >
          {batches.map((batch, batchIndex) => {
            const status = batchStatus(batch);
            const artifacts = Array.isArray(batch.artifacts) ? batch.artifacts : [];
            const warnings = warningList(batch.warnings);
            return (
              <div
                key={batchKey(batch, batchIndex)}
                style={{
                  padding: '9px 10px',
                  border: '1px solid var(--t08)',
                  borderRadius: 10,
                  background: 'color-mix(in srgb, var(--t11) 72%, transparent)',
                }}
              >
                <div
                  style={{
                    display: 'flex',
                    alignItems: 'center',
                    justifyContent: 'space-between',
                    gap: 10,
                    marginBottom: 7,
                  }}
                >
                  <div style={{ display: 'flex', alignItems: 'center', gap: 7, minWidth: 0 }}>
                    <PaperClipOutlined style={{ color: 'var(--brand-ink)' }} />
                    <span style={{ color: 'var(--t21)', fontSize: 12, fontWeight: 700 }}>
                      资料批次 {batchIndex + 1}
                    </span>
                    <span style={{ color: 'var(--t04)', fontSize: 11 }}>
                      {artifacts.length} 个文件
                    </span>
                    <StatusBadge status={status} />
                  </div>
                  <Tooltip title="仅从本轮引用移除，不删除服务端解析结果">
                    <button
                      type="button"
                      aria-label={`移除资料批次 ${batchIndex + 1}`}
                      onClick={() => removeBatch(batch)}
                      style={{
                        border: 0,
                        background: 'transparent',
                        color: 'var(--t04)',
                        cursor: 'pointer',
                        padding: 3,
                        lineHeight: 1,
                      }}
                    >
                      <DeleteOutlined />
                    </button>
                  </Tooltip>
                </div>

                {(batch.phase === 'uploading' || batch.phase === 'parsing') && (
                  <Progress
                    percent={batch.progress || 0}
                    size="small"
                    status="active"
                    showInfo={batch.phase === 'uploading'}
                    format={(percent) => `${percent}%`}
                    style={{ marginBottom: 7 }}
                  />
                )}

                <div style={{ display: 'flex', gap: 6, flexWrap: 'wrap' }}>
                  {artifacts.map((artifact, artifactIndex) => {
                    const pending = batch.phase === 'uploading' || batch.phase === 'parsing';
                    const itemStatus = pending ? batch.phase : artifactStatus(artifact);
                    const itemWarnings = warningList(artifact.warnings);
                    const canPreview = !!previewKind(artifact) && !pending && itemStatus !== 'failed';
                    return (
                      <button
                        type="button"
                        key={artifact.artifact_id || `${safeFilename(artifact.filename)}-${artifactIndex}`}
                        onClick={() => openPreview(batch.batch_id, artifact)}
                        title={canPreview ? '点击安全预览' : '点击查看预览说明'}
                        style={{
                          display: 'inline-flex',
                          alignItems: 'center',
                          gap: 5,
                          maxWidth: '100%',
                          padding: '5px 7px',
                          border: '1px solid var(--t08)',
                          borderRadius: 8,
                          background: 'var(--t-card)',
                          color: 'var(--t23)',
                          cursor: 'pointer',
                          fontSize: 11,
                          textAlign: 'left',
                        }}
                      >
                        <span
                          style={{
                            maxWidth: 180,
                            overflow: 'hidden',
                            textOverflow: 'ellipsis',
                            whiteSpace: 'nowrap',
                            fontWeight: 600,
                          }}
                        >
                          {safeFilename(artifact.filename || artifact.name)}
                        </span>
                        <span style={{ color: 'var(--t04)' }}>{typeLabel(artifact)}</span>
                        <StatusBadge status={itemStatus} />
                        {itemWarnings.length > 0 && (
                          <Tooltip
                            title={(
                              <div>
                                {itemWarnings.map((warning, index) => (
                                  <div key={`${warning}-${index}`}>{warning}</div>
                                ))}
                              </div>
                            )}
                          >
                            <WarningOutlined style={{ color: '#d48806' }} />
                          </Tooltip>
                        )}
                        {canPreview && <EyeOutlined style={{ color: 'var(--brand-ink)' }} />}
                      </button>
                    );
                  })}
                </div>

                {warnings.length > 0 && (() => {
                  const warnKey = `${batchKey(batch, batchIndex)}-warnings`;
                  const expanded = expandedWarningKeys.has(warnKey);
                  return (
                    <div style={{ marginTop: 7 }}>
                      <button
                        type="button"
                        onClick={() => toggleWarningExpanded(warnKey)}
                        aria-expanded={expanded}
                        style={{
                          display: 'inline-flex',
                          alignItems: 'center',
                          gap: 5,
                          padding: '2px 0',
                          border: 0,
                          background: 'transparent',
                          color: '#ad6800',
                          cursor: 'pointer',
                          fontSize: 11,
                          lineHeight: 1.45,
                        }}
                      >
                        <WarningOutlined />
                        <span>
                          {expanded ? '收起解析提示' : `展开解析提示（${warnings.length}）`}
                        </span>
                        {expanded ? <UpOutlined style={{ fontSize: 10 }} /> : <DownOutlined style={{ fontSize: 10 }} />}
                      </button>
                      {expanded && (
                        <div
                          style={{
                            display: 'flex',
                            flexDirection: 'column',
                            gap: 4,
                            marginTop: 4,
                            padding: '6px 8px',
                            borderRadius: 8,
                            background: '#fffbe6',
                            border: '1px solid #ffe58f',
                            color: '#ad6800',
                            fontSize: 11,
                            lineHeight: 1.45,
                            maxHeight: 160,
                            overflowY: 'auto',
                            whiteSpace: 'pre-wrap',
                            wordBreak: 'break-word',
                          }}
                        >
                          {warnings.map((warning, warningIndex) => (
                            <div key={`${warnKey}-${warningIndex}`}>{warning}</div>
                          ))}
                        </div>
                      )}
                    </div>
                  );
                })()}
              </div>
            );
          })}
        </div>
      )}

      <PreviewModal
        preview={preview}
        onClose={closePreview}
        onPrevFrame={showPrevFrame}
        onNextFrame={showNextFrame}
      />
    </>
  );
}

function normalizeMessageBatches(rawValue) {
  let raw = rawValue;
  if (typeof raw === 'string') {
    try {
      raw = JSON.parse(raw);
    } catch {
      return raw ? [{ batch_id: raw, artifacts: [] }] : [];
    }
  }
  if (!raw) return [];
  if (!Array.isArray(raw)) {
    if (Array.isArray(raw.batches)) return normalizeMessageBatches(raw.batches);
    if (Array.isArray(raw.attachments)) return normalizeMessageBatches(raw.attachments);
    if (Array.isArray(raw.artifacts) || Array.isArray(raw.files)) return [raw];
    return raw.batch_id ? [{ ...raw, artifacts: [] }] : [];
  }
  if (raw.length === 0) return [];

  const hasBatchObjects = raw.some((item) => (
    item && typeof item === 'object' && (Array.isArray(item.artifacts) || Array.isArray(item.files))
  ));
  if (hasBatchObjects) {
    return raw.map((batch) => ({
      ...batch,
      artifacts: Array.isArray(batch?.artifacts)
        ? batch.artifacts
        : (Array.isArray(batch?.files) ? batch.files : []),
    }));
  }

  const groups = new Map();
  raw.forEach((artifact, index) => {
    if (typeof artifact === 'string') {
      groups.set(`string-${index}`, { batch_id: artifact, artifacts: [] });
      return;
    }
    if (!artifact || typeof artifact !== 'object') return;
    const key = artifact.batch_id || 'attachments';
    if (!groups.has(key)) groups.set(key, { batch_id: artifact.batch_id || null, artifacts: [] });
    groups.get(key).artifacts.push(artifact);
  });
  return [...groups.values()];
}

function batchNeedsManifestDetails(batch) {
  if (!batch?.batch_id || batch.cache_deleted) return false;
  const artifacts = Array.isArray(batch.artifacts) ? batch.artifacts : [];
  if (artifacts.length === 0) return true;
  return artifacts.some((artifact) => (
    artifact?.artifact_id
    && !String(artifact.artifact_id).startsWith('local-')
    && artifact.status !== 'failed'
    && !artifact.preview_kind
    && !artifact.preview_url
  ));
}

export function MessageAttachmentSummary({ attachments, apiBase }) {
  const {
    preview,
    openPreview,
    closePreview,
    showPrevFrame,
    showNextFrame,
  } = useAttachmentPreview(apiBase);
  const normalizedBatches = useMemo(
    () => normalizeMessageBatches(attachments),
    [attachments],
  );
  const [resolvedDetails, setResolvedDetails] = useState({});
  const requestedDetailsRef = useRef(new Set());

  useEffect(() => {
    let cancelled = false;
    const requestedDetails = requestedDetailsRef.current;
    const missingDetails = normalizedBatches
      .filter(batchNeedsManifestDetails)
      .map((batch) => ({
        batch,
        cacheKey: `${apiBase}:${batch.batch_id}`,
      }))
      .filter(({ cacheKey }) => !requestedDetails.has(cacheKey));
    if (missingDetails.length === 0 || !apiBase) return undefined;

    missingDetails.forEach(({ cacheKey }) => requestedDetails.add(cacheKey));
    Promise.all(missingDetails.map(async ({ batch, cacheKey }) => {
      try {
        const response = await axios.get(
          `${apiBase}/attachments/${encodeURIComponent(batch.batch_id)}`,
        );
        const payload = response.data;
        if (!payload || !Array.isArray(payload.artifacts)) return { cacheKey, payload: null };
        return { cacheKey, payload };
      } catch {
        return { cacheKey, payload: null };
      }
    })).then((resolved) => {
      if (cancelled) return;
      setResolvedDetails((current) => {
        const next = { ...current };
        resolved.forEach(({ cacheKey, payload }) => {
          next[cacheKey] = payload || false;
        });
        return next;
      });
    });

    return () => {
      cancelled = true;
      missingDetails.forEach(({ cacheKey }) => requestedDetails.delete(cacheKey));
    };
  }, [apiBase, normalizedBatches]);

  const batches = normalizedBatches.map((batch) => (
    resolvedDetails[`${apiBase}:${batch.batch_id}`] || batch
  ));
  const missingCount = normalizedBatches.filter((batch) => (
    batch.cache_deleted
    || resolvedDetails[`${apiBase}:${batch.batch_id}`] === false
  )).length;
  const hydrating = normalizedBatches.some((batch) => (
    batchNeedsManifestDetails(batch)
    && resolvedDetails[`${apiBase}:${batch.batch_id}`] === undefined
  ));

  if (batches.length === 0) return null;

  const files = batches.flatMap((batch) => (
    (batch.artifacts || []).map((artifact) => ({ batch, artifact }))
  ));

  return (
    <>
      <div
        style={{
          margin: '8px 0',
          padding: '8px 10px',
          border: '1px solid var(--brand-line)',
          borderRadius: 9,
          background: 'color-mix(in srgb, var(--brand-soft) 60%, transparent)',
        }}
      >
        <div style={{ color: 'var(--brand-ink)', fontSize: 11, fontWeight: 700, marginBottom: files.length ? 6 : 0 }}>
          多源资料 · {batches.length} 批{files.length ? ` · ${files.length} 个文件` : ''}
        </div>
        {files.length > 0 || missingCount > 0 ? (
          <div style={{ display: 'flex', flexWrap: 'wrap', gap: 5 }}>
            {missingCount > 0 && (
              <span
                style={{
                  display: 'inline-flex',
                  alignItems: 'center',
                  padding: '4px 7px',
                  border: '1px solid var(--t08)',
                  borderRadius: 7,
                  color: 'var(--t04)',
                  background: 'var(--t11)',
                  fontSize: 11,
                }}
              >
                附件不存在
              </span>
            )}
            {files.map(({ batch, artifact }, index) => {
              const warnings = warningList(artifact.warnings);
              const status = artifactStatus(artifact);
              return (
                <button
                  type="button"
                  key={artifact.artifact_id || `${safeFilename(artifact.filename || artifact.name)}-${index}`}
                  onClick={() => openPreview(batch.batch_id || artifact.batch_id, artifact)}
                  style={{
                    display: 'inline-flex',
                    alignItems: 'center',
                    gap: 5,
                    maxWidth: '100%',
                    padding: '4px 7px',
                    border: '1px solid var(--t08)',
                    borderRadius: 7,
                    background: 'var(--t-card)',
                    color: 'var(--t23)',
                    cursor: 'pointer',
                    fontSize: 11,
                  }}
                >
                  <span
                    style={{
                      maxWidth: 160,
                      overflow: 'hidden',
                      textOverflow: 'ellipsis',
                      whiteSpace: 'nowrap',
                      fontWeight: 600,
                    }}
                  >
                    {safeFilename(artifact.filename || artifact.name)}
                  </span>
                  <span style={{ color: 'var(--t04)' }}>{typeLabel(artifact)}</span>
                  <StatusBadge status={status} />
                  {warnings.length > 0 && (
                    <Tooltip title={warnings.join('；')}>
                      <WarningOutlined style={{ color: '#d48806' }} />
                    </Tooltip>
                  )}
                </button>
              );
            })}
          </div>
        ) : (
          <span style={{ color: 'var(--t04)', fontSize: 11 }}>
            {hydrating ? '正在读取附件明细…' : '历史记录未返回文件明细'}
          </span>
        )}
      </div>
      <PreviewModal
        preview={preview}
        onClose={closePreview}
        onPrevFrame={showPrevFrame}
        onNextFrame={showNextFrame}
      />
    </>
  );
}
