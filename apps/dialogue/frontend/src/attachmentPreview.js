import { useEffect, useRef, useState } from 'react';
import { message } from 'antd';
import { fileExtension, safeFilename, sanitizeWarning } from './attachmentUpload.js';

const TEXT_EXTENSIONS = new Set(['cda', 'xml', 'xml1', 'json', 'txt', 'md']);
const IMAGE_EXTENSIONS = new Set(['png', 'jpg', 'jpeg', 'bmp']);
const DICOM_EXTENSIONS = new Set(['dcm', 'dicom']);
const ECG_EXTENSIONS = new Set(['ecg', 'wfdb', 'hea', 'dat', 'atr', 'qrs', 'edf', 'scp']);

export function typeLabel(artifact = {}) {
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

export function previewKind(artifact = {}) {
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

export function estimatePreviewFrameCount(artifact = {}) {
  if (previewKind(artifact) !== 'image') return 1;
  const counts = [
    Number(artifact.preview_frame_count),
    Number(artifact.model_image_count),
    Number(artifact.metadata?.selected_frames),
    Number(artifact.metadata?.rendered_preview_pages),
  ].filter((value) => Number.isFinite(value) && value > 0);
  return counts.length > 0 ? Math.max(...counts) : 1;
}

function emptyPreviewState() {
  return {
    open: false,
    loading: false,
    title: '',
    kind: null,
    text: '',
    imageUrl: '',
    error: '',
    batchId: '',
    artifact: null,
    frameIndex: 0,
    frameCount: 1,
  };
}

export function useAttachmentPreview(apiBase) {
  const [preview, setPreview] = useState(emptyPreviewState);
  const objectUrlRef = useRef('');
  const requestRef = useRef(0);
  const previewRef = useRef(preview);
  previewRef.current = preview;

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

  const loadFrame = async (batchId, artifact, frameIndex, {
    open = true,
    title,
    kind,
    estimatedCount,
  } = {}) => {
    const filename = title || safeFilename(artifact?.filename || artifact?.name);
    const previewType = kind || previewKind(artifact) || 'image';
    const requestId = requestRef.current + 1;
    requestRef.current = requestId;
    clearObjectUrl();
    setPreview((current) => ({
      ...current,
      open,
      loading: true,
      title: filename,
      kind: previewType,
      text: '',
      imageUrl: '',
      error: '',
      batchId,
      artifact,
      frameIndex,
      frameCount: Math.max(
        Number(estimatedCount) || 0,
        Number(current.frameCount) || 0,
        frameIndex + 1,
        1,
      ),
    }));

    try {
      const url = `${apiBase}/attachments/${encodeURIComponent(batchId)}/preview/${encodeURIComponent(artifact.artifact_id)}?frame=${frameIndex}`;
      const response = await fetch(url, {
        headers: {
          Accept: previewType === 'image' ? 'image/*' : 'text/plain, application/json',
        },
      });
      if (!response.ok) {
        if (response.status === 404) throw new Error('附件不存在');
        const detail = await response.text();
        throw new Error(detail || `HTTP ${response.status}`);
      }
      if (requestRef.current !== requestId) return;

      const parseHeaderInt = (name) => {
        const raw = response.headers.get(name);
        if (raw == null || raw === '') return null;
        const value = Number(raw);
        return Number.isFinite(value) ? value : null;
      };
      const headerFrame = parseHeaderInt('X-Preview-Frame');
      const headerCount = parseHeaderInt('X-Preview-Count');
      const contentType = String(response.headers.get('content-type') || '').toLowerCase();
      if (contentType.startsWith('image/') || (previewType === 'image' && !contentType.includes('json'))) {
        const blob = await response.blob();
        if (requestRef.current !== requestId) return;
        const imageUrl = URL.createObjectURL(blob);
        objectUrlRef.current = imageUrl;
        setPreview((current) => ({
          ...current,
          loading: false,
          kind: 'image',
          imageUrl,
          frameIndex: headerFrame != null ? headerFrame : frameIndex,
          frameCount: headerCount != null && headerCount > 0
            ? headerCount
            : Math.max(current.frameCount || 1, frameIndex + 1),
        }));
        return;
      }

      let text;
      let payloadFrame = frameIndex;
      let payloadCount = 1;
      if (contentType.includes('application/json')) {
        const payload = await response.json();
        text = typeof payload === 'string'
          ? payload
          : (payload.text ?? payload.content ?? payload.preview ?? JSON.stringify(payload, null, 2));
        if (Number.isFinite(Number(payload?.frame_index))) payloadFrame = Number(payload.frame_index);
        if (Number.isFinite(Number(payload?.frame_count)) && Number(payload.frame_count) > 0) {
          payloadCount = Number(payload.frame_count);
        }
      } else {
        text = await response.text();
      }
      if (requestRef.current !== requestId) return;
      setPreview((current) => ({
        ...current,
        loading: false,
        kind: 'text',
        text: String(text || ''),
        frameIndex: payloadFrame,
        frameCount: payloadCount,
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
    await loadFrame(batchId, artifact, 0, {
      open: true,
      title: filename,
      kind,
      estimatedCount: estimatePreviewFrameCount(artifact),
    });
  };

  const showAdjacentFrame = async (delta) => {
    const current = previewRef.current;
    if (!current.open || current.kind !== 'image' || !current.batchId || !current.artifact) return;
    const nextIndex = current.frameIndex + delta;
    if (nextIndex < 0 || nextIndex >= current.frameCount) return;
    await loadFrame(current.batchId, current.artifact, nextIndex, {
      open: true,
      title: current.title,
      kind: 'image',
      estimatedCount: current.frameCount,
    });
  };

  return {
    preview,
    openPreview,
    closePreview,
    showPrevFrame: () => showAdjacentFrame(-1),
    showNextFrame: () => showAdjacentFrame(1),
  };
}
