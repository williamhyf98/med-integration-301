import { useEffect, useMemo, useRef, useState } from 'react';
import { Button, Dropdown, Modal, Progress, Spin, Tooltip, message } from 'antd';
import {
  CompassOutlined,
  DeleteOutlined,
  EyeOutlined,
  FileAddOutlined,
  FolderOpenOutlined,
  LoadingOutlined,
  PaperClipOutlined,
  PictureOutlined,
  PlusOutlined,
  WarningOutlined,
} from '@ant-design/icons';
import axios from 'axios';
import {
  ATTACHMENT_ACCEPT,
  fileExtension,
  safeFilename,
  sanitizeWarning,
  uploadAttachmentFiles,
  warningList,
} from './attachmentUpload.js';

const STATUS_META = {
  uploading: { text: '上传中', color: '#1677ff', background: '#e6f4ff' },
  parsing: { text: '解析中', color: '#722ed1', background: '#f9f0ff' },
  ready: { text: 'ready', color: '#237804', background: '#f6ffed' },
  degraded: { text: 'degraded', color: '#ad6800', background: '#fffbe6' },
  failed: { text: 'failed', color: '#cf1322', background: '#fff1f0' },
};

const TEXT_EXTENSIONS = new Set(['cda', 'xml', 'xml1', 'json', 'txt', 'md']);
const IMAGE_EXTENSIONS = new Set(['png', 'jpg', 'jpeg', 'bmp']);
const DICOM_EXTENSIONS = new Set(['dcm', 'dicom']);
const ECG_EXTENSIONS = new Set(['ecg', 'wfdb', 'hea', 'dat', 'atr', 'qrs', 'edf', 'scp']);

function typeLabel(artifact = {}) {
  const filename = artifact.filename || artifact.name;
  const ext = fileExtension(filename);
  const combined = `${artifact.kind || ''} ${artifact.subtype || ''} ${ext}`.toLowerCase();

  if (combined.includes('dicom') || DICOM_EXTENSIONS.has(ext)) return 'DICOM';
  if (combined.includes('wfdb') || combined.includes('ecg') || ECG_EXTENSIONS.has(ext)) return 'ECG/WFDB';
  if (combined.includes('cda')) return 'CDA/XML';
  if (combined.includes('json') || ext === 'json') return 'JSON';
  if (combined.includes('markdown') || ext === 'md') return 'Markdown';
  if (combined.includes('xml') || ext === 'xml' || ext === 'xml1') return 'XML';
  if (combined.includes('pdf') || ext === 'pdf') return 'PDF';
  if (combined.includes('image') || IMAGE_EXTENSIONS.has(ext)) return '图像';
  if (combined.includes('text') || ext === 'txt') return '文本';
  return artifact.subtype || artifact.kind || (ext ? ext.toUpperCase() : '文件');
}

function previewKind(artifact = {}) {
  const declaredKind = String(artifact.preview_kind || '').toLowerCase();
  if (declaredKind === 'image' || declaredKind === 'text') return declaredKind;

  const metadataKind = String(
    artifact.metadata?.preview_type || artifact.metadata?.preview_kind || '',
  ).toLowerCase();
  if (metadataKind === 'image' || metadataKind === 'text') return metadataKind;

  const ext = fileExtension(artifact.filename || artifact.name);
  const combined = `${artifact.kind || ''} ${artifact.subtype || ''}`.toLowerCase();
  if (artifact.preview_url) {
    if (
      combined.includes('dicom')
      || combined.includes('image')
      || combined.includes('pdf_scanned')
      || IMAGE_EXTENSIONS.has(ext)
      || DICOM_EXTENSIONS.has(ext)
    ) return 'image';
    return 'text';
  }
  if (combined.includes('dicom') || DICOM_EXTENSIONS.has(ext)) return null;
  if (combined.includes('wfdb') || combined.includes('ecg') || ECG_EXTENSIONS.has(ext)) return null;
  if (combined.includes('pdf') || ext === 'pdf') return null;
  if (combined.includes('image') || IMAGE_EXTENSIONS.has(ext)) return 'image';
  if (
    combined.includes('text')
    || combined.includes('cda')
    || combined.includes('xml')
    || combined.includes('json')
    || combined.includes('markdown')
    || TEXT_EXTENSIONS.has(ext)
  ) {
    return 'text';
  }
  return null;
}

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

function useAttachmentPreview(apiBase) {
  const [preview, setPreview] = useState({
    open: false,
    loading: false,
    title: '',
    kind: null,
    text: '',
    imageUrl: '',
    error: '',
  });
  const objectUrlRef = useRef('');
  const requestRef = useRef(0);

  useEffect(() => () => {
    if (objectUrlRef.current) URL.revokeObjectURL(objectUrlRef.current);
  }, []);

  const clearObjectUrl = () => {
    if (objectUrlRef.current) {
      URL.revokeObjectURL(objectUrlRef.current);
      objectUrlRef.current = '';
    }
  };

  const closePreview = () => {
    requestRef.current += 1;
    clearObjectUrl();
    setPreview((current) => ({ ...current, open: false }));
  };

  const openPreview = async (batchId, artifact) => {
    const kind = previewKind(artifact);
    const filename = safeFilename(artifact?.filename || artifact?.name);
    if (!kind) {
      message.warning(`${typeLabel(artifact)} 暂无浏览器预览，请查看解析状态与警告`);
      return;
    }
    if (!batchId || !artifact?.artifact_id || String(artifact.artifact_id).startsWith('local-')) {
      message.warning('附件仍在解析，或历史记录未提供可预览标识');
      return;
    }

    clearObjectUrl();
    const requestId = requestRef.current + 1;
    requestRef.current = requestId;
    setPreview({
      open: true,
      loading: true,
      title: filename,
      kind,
      text: '',
      imageUrl: '',
      error: '',
    });

    try {
      const url = `${apiBase}/attachments/${encodeURIComponent(batchId)}/preview/${encodeURIComponent(artifact.artifact_id)}`;
      const response = await fetch(url, {
        headers: {
          Accept: kind === 'image' ? 'image/*' : 'text/plain, application/json',
        },
      });
      if (!response.ok) {
        const detail = await response.text();
        throw new Error(detail || `HTTP ${response.status}`);
      }
      if (requestRef.current !== requestId) return;

      const contentType = String(response.headers.get('content-type') || '').toLowerCase();
      if (contentType.startsWith('image/') || (kind === 'image' && !contentType.includes('json'))) {
        const blob = await response.blob();
        if (requestRef.current !== requestId) return;
        const imageUrl = URL.createObjectURL(blob);
        objectUrlRef.current = imageUrl;
        setPreview((current) => ({
          ...current,
          loading: false,
          kind: 'image',
          imageUrl,
        }));
        return;
      }

      let text;
      if (contentType.includes('application/json')) {
        const payload = await response.json();
        text = typeof payload === 'string'
          ? payload
          : (payload.text ?? payload.content ?? payload.preview ?? JSON.stringify(payload, null, 2));
      } else {
        text = await response.text();
      }
      if (requestRef.current !== requestId) return;
      setPreview((current) => ({
        ...current,
        loading: false,
        kind: 'text',
        text: String(text || ''),
      }));
    } catch (error) {
      if (requestRef.current !== requestId) return;
      setPreview((current) => ({
        ...current,
        loading: false,
        error: sanitizeWarning(error?.message || '预览加载失败'),
      }));
    }
  };

  return { preview, openPreview, closePreview };
}

function PreviewModal({ preview, onClose }) {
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
  const { preview, openPreview, closePreview } = useAttachmentPreview(apiBase);

  const removeBatch = (target) => {
    const targetId = target.client_id || target.batch_id;
    if (typeof onBatchesChange !== 'function') return;
    onBatchesChange((current) => current.filter((batch) => (
      (batch.client_id || batch.batch_id) !== targetId
    )));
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

                {warnings.length > 0 && (
                  <div
                    style={{
                      display: 'flex',
                      alignItems: 'flex-start',
                      gap: 5,
                      marginTop: 7,
                      color: '#ad6800',
                      fontSize: 11,
                      lineHeight: 1.45,
                    }}
                  >
                    <WarningOutlined style={{ marginTop: 2 }} />
                    <span>{warnings.join('；')}</span>
                  </div>
                )}
              </div>
            );
          })}
        </div>
      )}

      <PreviewModal preview={preview} onClose={closePreview} />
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
  if (!batch?.batch_id) return false;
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
  const { preview, openPreview, closePreview } = useAttachmentPreview(apiBase);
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
        {files.length > 0 ? (
          <div style={{ display: 'flex', flexWrap: 'wrap', gap: 5 }}>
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
      <PreviewModal preview={preview} onClose={closePreview} />
    </>
  );
}
