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

export function useAttachmentPreview(apiBase) {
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
        if (response.status === 404) throw new Error('附件不存在');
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
