import { message } from 'antd';
import axios from 'axios';

export const ATTACHMENT_ACCEPT = [
  '.cda', '.xml', '.xml1', '.json', '.txt', '.md', '.markdown', '.pdf',
  '.png', '.jpg', '.jpeg', '.bmp',
  '.dcm', '.dicom',
  '.ecg', '.wfdb', '.hea', '.dat', '.atr', '.qrs', '.edf', '.scp',
  'application/xml', 'text/xml', 'application/json', 'text/plain',
  'text/markdown', 'application/pdf', 'image/png', 'image/jpeg',
  'image/bmp', 'application/dicom',
].join(',');

export const ATTACHMENT_MAX_FILES = 64;
export const ATTACHMENT_MAX_DIRECTORY_DEPTH = 8;

const MAX_DROPPED_FILES = ATTACHMENT_MAX_FILES * 4;
const IMAGE_EXTENSIONS = new Set(['png', 'jpg', 'jpeg', 'bmp']);
const SUPPORTED_FILE_EXTENSIONS = new Set([
  'cda', 'xml', 'xml1', 'json', 'txt', 'md', 'markdown', 'pdf',
  'png', 'jpg', 'jpeg', 'bmp', 'dcm', 'dicom',
  'ecg', 'wfdb', 'hea', 'dat', 'atr', 'qrs', 'edf', 'scp',
]);
const MAX_COLLECTION_WARNINGS = 5;

export function safeFilename(value) {
  const parts = String(value || '').split(/[\\/]/);
  return parts[parts.length - 1] || '未命名文件';
}

export function fileExtension(filename) {
  const name = safeFilename(filename).toLowerCase();
  const dot = name.lastIndexOf('.');
  return dot >= 0 ? name.slice(dot + 1) : '';
}

export function sanitizeWarning(value) {
  return String(value || '')
    .replace(/[A-Za-z]:\\(?:[^\\\s]+\\)+[^\\\s]*/g, '[路径已隐藏]')
    .replace(/\/(?:[^/\s]+\/){2,}[^,;\s)]*/g, '/[路径已隐藏]');
}

export function warningList(value) {
  const raw = Array.isArray(value) ? value : (value ? [value] : []);
  return raw
    .map((item) => sanitizeWarning(typeof item === 'string' ? item : JSON.stringify(item)))
    .filter(Boolean);
}

function sourceFile(value) {
  return value?.file || value;
}

export function isImageFile(value) {
  const file = sourceFile(value);
  const mimeType = String(file?.type || '').toLowerCase();
  return mimeType.startsWith('image/')
    || IMAGE_EXTENSIONS.has(fileExtension(file?.name || value?.relativePath));
}

export function isSupportedAttachmentFile(value) {
  const file = sourceFile(value);
  return SUPPORTED_FILE_EXTENSIONS.has(
    fileExtension(file?.name || value?.relativePath),
  );
}

function normalizeRelativePath(value, fallbackName) {
  const parts = String(value || fallbackName || '')
    .replace(/\\/g, '/')
    .split('/')
    .filter((part) => part && part !== '.' && part !== '..');
  return parts.join('/') || safeFilename(fallbackName);
}

function normalizeFileEntry(value) {
  const file = sourceFile(value);
  if (!file || typeof file.name !== 'string') return null;
  return {
    file,
    relativePath: normalizeRelativePath(
      value?.relativePath || file.webkitRelativePath,
      file.name,
    ),
  };
}

function normalizeFileEntries(values) {
  return Array.from(values || [])
    .map(normalizeFileEntry)
    .filter(Boolean);
}

function makeClientId() {
  if (globalThis.crypto?.randomUUID) return globalThis.crypto.randomUUID();
  return `attachment-${Date.now()}-${Math.random().toString(16).slice(2)}`;
}

function provisionalArtifact(entry, index) {
  const { file, relativePath } = entry;
  return {
    artifact_id: `local-${index}`,
    filename: safeFilename(file.name),
    relative_path: relativePath,
    kind: isImageFile(file) ? 'image' : 'document',
    subtype: fileExtension(file.name),
    status: 'uploading',
    included: true,
    byte_size: file.size,
    warnings: [],
  };
}

function attachmentErrorMessage(error) {
  const detail = error?.response?.data?.detail ?? error?.response?.data?.message;
  if (typeof detail === 'string') return sanitizeWarning(detail);
  if (detail) return sanitizeWarning(JSON.stringify(detail));
  return sanitizeWarning(error?.message || '上传或解析失败');
}

function patchAttachmentBatch(onBatchesChange, clientId, patch) {
  onBatchesChange((current) => current.map((batch) => (
    batch.client_id === clientId
      ? { ...batch, ...(typeof patch === 'function' ? patch(batch) : patch) }
      : batch
  )));
}

/**
 * 上传并解析一批多源资料。按钮选择、粘贴与拖拽统一调用此函数。
 * files 可为 FileList、File[]，也可为 { file, relativePath }[]。
 */
export async function uploadAttachmentFiles({
  apiBase,
  files,
  onBatchesChange,
  source = 'files',
}) {
  const selectedEntries = normalizeFileEntries(files);
  if (selectedEntries.length === 0) {
    return { ok: false, reason: 'empty' };
  }

  const supportedEntries = selectedEntries.filter(isSupportedAttachmentFile);
  const unsupportedCount = selectedEntries.length - supportedEntries.length;
  const uniqueEntries = [];
  const relativePaths = new Set();
  let duplicateCount = 0;
  supportedEntries.forEach((entry) => {
    if (relativePaths.has(entry.relativePath)) {
      duplicateCount += 1;
      return;
    }
    relativePaths.add(entry.relativePath);
    uniqueEntries.push(entry);
  });

  const uploadEntries = uniqueEntries.slice(0, ATTACHMENT_MAX_FILES);
  const overflowCount = uniqueEntries.length - uploadEntries.length;
  const notices = [];
  if (unsupportedCount > 0) notices.push(`已跳过 ${unsupportedCount} 个暂不支持的文件`);
  if (duplicateCount > 0) notices.push(`已跳过 ${duplicateCount} 个相对路径重复的文件`);
  if (overflowCount > 0) notices.push(`单批最多上传 ${ATTACHMENT_MAX_FILES} 个文件，已跳过其余文件`);
  if (notices.length > 0) message.warning(notices.join('；'));

  if (uploadEntries.length === 0) {
    message.error('所选内容中没有可解析的多源资料');
    return {
      ok: false,
      reason: 'unsupported',
      unsupportedCount,
      duplicateCount,
      overflowCount,
    };
  }
  if (typeof onBatchesChange !== 'function') {
    message.error('附件状态回调未配置');
    return { ok: false, reason: 'missing-state-handler' };
  }

  const clientId = makeClientId();
  onBatchesChange((current) => [
    ...current,
    {
      client_id: clientId,
      source,
      phase: 'uploading',
      progress: 0,
      batch_id: null,
      artifacts: uploadEntries.map(provisionalArtifact),
      warnings: [],
      error: '',
    },
  ]);

  const formData = new FormData();
  uploadEntries.forEach(({ file }) => formData.append('files', file, file.name));
  formData.append(
    'rel_paths',
    JSON.stringify(uploadEntries.map(({ relativePath }) => relativePath)),
  );

  try {
    const response = await axios.post(`${apiBase}/attachments/parse`, formData, {
      onUploadProgress: (event) => {
        const hasTotal = Number.isFinite(event.total) && event.total > 0;
        const progress = hasTotal
          ? Math.min(100, Math.round((event.loaded / event.total) * 100))
          : 0;
        const uploaded = hasTotal && event.loaded >= event.total;
        patchAttachmentBatch(onBatchesChange, clientId, (current) => {
          if (current.phase === 'ready' || current.phase === 'failed') return {};
          return {
            phase: uploaded ? 'parsing' : 'uploading',
            progress,
          };
        });
      },
    });
    const payload = response.data;
    if (!payload?.batch_id || !Array.isArray(payload.artifacts)) {
      throw new Error('附件解析响应缺少 batch_id 或 artifacts');
    }
    patchAttachmentBatch(onBatchesChange, clientId, {
      ...payload,
      client_id: clientId,
      source,
      phase: 'ready',
      progress: 100,
      artifacts: payload.artifacts,
      warnings: warningList(payload.warnings),
      error: '',
    });
    return { ok: true, clientId, ...payload };
  } catch (error) {
    const detail = attachmentErrorMessage(error);
    patchAttachmentBatch(onBatchesChange, clientId, (current) => ({
      phase: 'failed',
      error: detail,
      warnings: [...warningList(current.warnings), detail],
      artifacts: (current.artifacts || []).map((artifact) => ({
        ...artifact,
        status: 'failed',
        included: false,
        warnings: [...warningList(artifact.warnings), detail],
      })),
    }));
    message.error(`多源资料解析失败：${detail}`);
    return { ok: false, reason: 'request-failed', error: detail, clientId };
  }
}

function addCollectionWarning(state, key, text) {
  if (state.warningKeys.has(key)) return;
  state.warningKeys.add(key);
  if (state.warnings.length < MAX_COLLECTION_WARNINGS) {
    state.warnings.push(sanitizeWarning(text));
  } else {
    state.suppressedWarningCount += 1;
  }
}

function addCollectedFile(state, file, relativePath) {
  const entry = normalizeFileEntry({ file, relativePath });
  if (!entry) return;

  const directoryDepth = entry.relativePath.split('/').length - 1;
  if (directoryDepth > state.maxDepth) {
    addCollectionWarning(
      state,
      'depth-limit',
      `目录层级超过 ${state.maxDepth} 层，过深内容已跳过`,
    );
    return;
  }
  if (state.files.length >= state.maxFiles) {
    addCollectionWarning(
      state,
      'file-limit',
      `已达到一次最多读取 ${state.maxFiles} 个文件的限制`,
    );
    return;
  }
  state.files.push(entry);
}

function readDirectoryEntries(reader) {
  return new Promise((resolve, reject) => {
    try {
      reader.readEntries(resolve, reject);
    } catch (error) {
      reject(error);
    }
  });
}

function readFileEntry(entry) {
  return new Promise((resolve, reject) => {
    try {
      entry.file(resolve, reject);
    } catch (error) {
      reject(error);
    }
  });
}

function joinRelativePath(parentPath, name) {
  return normalizeRelativePath(
    parentPath ? `${parentPath}/${name}` : name,
    name,
  );
}

async function walkFileSystemEntry(entry, parentPath, state) {
  const relativePath = joinRelativePath(parentPath, entry.name);
  if (entry.isFile) {
    try {
      const file = await readFileEntry(entry);
      addCollectedFile(state, file, relativePath);
    } catch (error) {
      addCollectionWarning(
        state,
        `file:${relativePath}`,
        `无法读取文件“${safeFilename(relativePath)}”：${error?.message || '未知错误'}`,
      );
    }
    return;
  }

  if (!entry.isDirectory) {
    addCollectionWarning(state, `entry:${relativePath}`, `无法识别拖入项目“${safeFilename(relativePath)}”`);
    return;
  }

  state.hasDirectory = true;
  const directoryDepth = relativePath.split('/').length;
  if (directoryDepth > state.maxDepth) {
    addCollectionWarning(
      state,
      'depth-limit',
      `目录层级超过 ${state.maxDepth} 层，过深内容已跳过`,
    );
    return;
  }

  try {
    const reader = entry.createReader();
    while (state.files.length < state.maxFiles) {
      const children = await readDirectoryEntries(reader);
      if (children.length === 0) break;
      for (const child of children) {
        await walkFileSystemEntry(child, relativePath, state);
        if (state.files.length >= state.maxFiles) break;
      }
    }
    if (state.files.length >= state.maxFiles) {
      addCollectionWarning(
        state,
        'file-limit',
        `已达到一次最多读取 ${state.maxFiles} 个文件的限制`,
      );
    }
  } catch (error) {
    addCollectionWarning(
      state,
      `directory:${relativePath}`,
      `无法读取目录“${safeFilename(relativePath)}”：${error?.message || '未知错误'}`,
    );
  }
}

function createCollectionState(maxDepth, maxFiles) {
  return {
    files: [],
    hasDirectory: false,
    warnings: [],
    warningKeys: new Set(),
    suppressedWarningCount: 0,
    maxDepth,
    maxFiles,
  };
}

function finalizeCollection(state, usedEntryApi) {
  const warnings = [...state.warnings];
  if (state.suppressedWarningCount > 0) {
    warnings.push(`另有 ${state.suppressedWarningCount} 个读取问题未逐项显示`);
  }
  return {
    files: state.files,
    hasDirectory: state.hasDirectory,
    warnings,
    usedEntryApi,
  };
}

/**
 * 读取拖入的文件与目录，并为目录中的文件保留相对路径。
 * 不支持 webkitGetAsEntry 的浏览器自动回退到 dataTransfer.files。
 */
export async function collectDroppedFiles(dataTransfer, {
  maxDepth = ATTACHMENT_MAX_DIRECTORY_DEPTH,
  maxFiles = MAX_DROPPED_FILES,
} = {}) {
  const state = createCollectionState(maxDepth, maxFiles);
  const fallbackEntries = normalizeFileEntries(dataTransfer?.files);
  const items = Array.from(dataTransfer?.items || [])
    .filter((item) => item.kind === 'file');
  const supportsEntryApi = items.some(
    (item) => typeof item.webkitGetAsEntry === 'function',
  );

  if (!supportsEntryApi) {
    fallbackEntries.forEach(({ file, relativePath }) => {
      if (relativePath.includes('/')) state.hasDirectory = true;
      addCollectedFile(state, file, relativePath);
    });
    return finalizeCollection(state, false);
  }

  // DataTransfer 只保证在 drop 事件期间可读，先同步抓取所有 entry/file，
  // 再开始异步遍历目录，避免多个顶层项目在首次 await 后失效。
  const capturedItems = items.map((item, index) => {
    let entry = null;
    let file = null;
    try {
      entry = typeof item.webkitGetAsEntry === 'function'
        ? item.webkitGetAsEntry()
        : null;
    } catch (error) {
      addCollectionWarning(
        state,
        `entry-api:${index}`,
        `浏览器无法读取部分拖入项目：${error?.message || '未知错误'}`,
      );
    }
    if (!entry) {
      try {
        file = item.getAsFile?.() || null;
      } catch (error) {
        addCollectionWarning(
          state,
          `file-api:${index}`,
          `浏览器无法读取部分拖入文件：${error?.message || '未知错误'}`,
        );
      }
    }
    return { entry, file };
  });

  for (const { entry, file } of capturedItems) {
    if (entry) {
      await walkFileSystemEntry(entry, '', state);
    } else if (file) {
      addCollectedFile(state, file, file.webkitRelativePath || file.name);
    }
  }

  if (state.files.length === 0) {
    fallbackEntries.forEach(({ file, relativePath }) => {
      if (relativePath.includes('/')) state.hasDirectory = true;
      addCollectedFile(state, file, relativePath);
    });
  }
  return finalizeCollection(state, true);
}

export function getClipboardFileEntries(clipboardData) {
  const directFiles = normalizeFileEntries(clipboardData?.files);
  if (directFiles.length > 0) return directFiles;

  const itemFiles = Array.from(clipboardData?.items || [])
    .filter((item) => item.kind === 'file')
    .map((item) => item.getAsFile?.())
    .filter(Boolean);
  return normalizeFileEntries(itemFiles);
}
