/**
 * 综合判读 → fusion card.
 * Accepts ##/### 综合判读、plain「综合判读」、以及 Prompt「- 综合判读」
 *（可独立成行，或接在句末标点后）。
 */
const SYNTHESIS_HEADING_RE = /(?:#{2,6}\s*(?:\*\*)?综合判读(?:\*\*)?|(?:^|[\n；;])\s*(?:[-*•]\s+)?(?:\*\*)?综合判读(?:\*\*)?|(?<=[。！？!?])\s*[-*•]\s+(?:\*\*)?综合判读(?:\*\*)?)\s*[：:]?\s*/;

/** ## / ### titles that are section chrome, not per-image readings. */
const NON_IMAGE_HEADING_RE = /^(?:图像\s*\/\s*影像判读|图像\/影像判读|图像判读|综合判读|本阶段处置措施|本阶段标准流程|阶段流程处置|伤情特异处置|分类[、,，／/]?伤标|安全禁忌|不得遗漏)/i;

export function briefingImageSources(item) {
  if (!item) return [];
  const sources = item.previews?.length
    ? item.previews
    : (item.preview ? [item.preview] : []);
  return sources.filter(Boolean);
}

function briefingImageFiles(item, length) {
  const files = Array.isArray(item?.files) ? [...item.files] : [];
  if (!files.length && item?.file) files[0] = item.file;
  while (files.length < length) files.push(null);
  return files.slice(0, length);
}

function packBriefingInput(item, sources, files, { live = false } = {}) {
  if (!sources.length) return null;
  const next = {
    ...(item || {}),
    preview: sources[0],
    previews: [...sources],
  };
  if (files.some(Boolean)) {
    next.files = [...files];
    if (files[0]) next.file = files[0];
    else delete next.file;
  } else {
    delete next.files;
    delete next.file;
  }
  if (live) {
    delete next.isMock;
  }
  return next;
}

export function makeBriefingInputsLive(inputs = {}) {
  return Object.fromEntries(Object.entries(inputs).flatMap(([key, item]) => {
    const sources = briefingImageSources(item);
    if (!sources.length) return [];
    const files = briefingImageFiles(item, sources.length);
    return [[key, packBriefingInput(item, sources, files, { live: true })]];
  }));
}

export function putBriefingInputImage(item, { preview, file = null, imageIndex = null }) {
  if (!preview) return item || null;
  const sources = briefingImageSources(item);
  const files = briefingImageFiles(item, sources.length);
  const replacing = Number.isInteger(imageIndex) && imageIndex >= 0 && imageIndex < sources.length;
  if (replacing) {
    sources[imageIndex] = preview;
    files[imageIndex] = file;
  } else {
    sources.push(preview);
    files.push(file);
  }
  return packBriefingInput(item, sources, files, { live: true });
}

export function removeBriefingInputImage(item, imageIndex) {
  const sources = briefingImageSources(item);
  if (!Number.isInteger(imageIndex) || imageIndex < 0 || imageIndex >= sources.length) return null;
  const files = briefingImageFiles(item, sources.length);
  sources.splice(imageIndex, 1);
  files.splice(imageIndex, 1);
  return packBriefingInput(item, sources, files, { live: true });
}

export function briefingImageResultId(modalityKey, imageIndex) {
  return `${modalityKey}-${imageIndex + 1}`;
}

export function buildBriefingImageItems(inputs = {}, uploadOrder = [], modalities = []) {
  const modalityByKey = new Map(modalities.map((item) => [item.key, item]));
  const orderedKeys = [...new Set([
    ...(uploadOrder || []),
    ...Object.keys(inputs || {}),
  ])];
  const items = [];

  orderedKeys.forEach((modalityKey) => {
    const modality = modalityByKey.get(modalityKey);
    if (!modality) return;
    const input = inputs[modalityKey];
    const sources = briefingImageSources(input);
    const files = briefingImageFiles(input, sources.length);
    sources.forEach((preview, imageIndex) => {
      const id = briefingImageResultId(modalityKey, imageIndex);
      items.push({
        id,
        imageId: id,
        ordinal: items.length + 1,
        modalityKey,
        modalityLabel: modality.label,
        imageIndex,
        imageCount: sources.length,
        label: `影像 ${items.length + 1}`,
        preview,
        file: files[imageIndex] || null,
      });
    });
  });

  return items;
}

export function createBriefingRunInput({
  caseId,
  scene,
  sceneLabel,
  description,
  inputs,
  uploadOrder,
  model,
  mockMode,
}, modalities = []) {
  const snapshotInputs = makeBriefingInputsLive(inputs);
  const snapshotOrder = [...(uploadOrder || [])].filter((key) => snapshotInputs[key]);
  return {
    caseId,
    scene,
    sceneLabel,
    description,
    inputs: snapshotInputs,
    uploadOrder: snapshotOrder,
    imageItems: buildBriefingImageItems(snapshotInputs, snapshotOrder, modalities),
    model,
    mockMode: !!mockMode,
  };
}

export function buildLiveBriefingRequest(runInput, images) {
  return {
    scene: runInput.scene,
    stage_label: runInput.sceneLabel,
    description: runInput.description,
    model: runInput.model || 'G9-V-Med',
    sample_id: '',
    images,
  };
}

function peelSynthesis(text) {
  const source = String(text || '');
  const match = SYNTHESIS_HEADING_RE.exec(source);
  if (!match) {
    return { body: source.trim(), synthesis: '' };
  }
  const headEnd = match.index + match[0].length;
  const body = source.slice(0, match.index).trim();
  const synthesis = source.slice(headEnd).replace(/^\s*\n+/, '').trim();
  return { body, synthesis };
}

function cleanSegment(value) {
  return String(value || '')
    // Streaming may leave a truncated next-heading tail like "###心电"
    .replace(/\n?\s*#{1,6}\s*[^\n]{0,40}$/, '')
    .trim();
}

/** Field-style labels that must not start a per-image card. */
const FIELD_LABEL_RE = /^(?:详细所见|所见|部位|伤类|伤型|严重程度|判读|综合提示|影像所见|临床表现)/i;

/** Reject titles that look like body sentences or field names, not section labels. */
function isImageSectionTitle(title) {
  const cleaned = String(title || '').replace(/\s+/g, ' ').trim();
  if (cleaned.length < 2 || cleaned.length > 40) return false;
  if (NON_IMAGE_HEADING_RE.test(cleaned)) return false;
  if (FIELD_LABEL_RE.test(cleaned)) return false;
  if (/[。！？!?]/.test(cleaned)) return false;
  if (/^(?:显示|可见|提示|判读|结合|未见|符合|考虑|建议)/.test(cleaned)) return false;
  return true;
}

/**
 * Per-image card markers (order-based):
 * 1) Primary — Prompt 锁定格式：「- 标题」
 * 2) Fallback — 「### / ## 标题」（兼容旧输出）
 */
function collectOrderedImageHeadings(text) {
  const primary = [];
  const fallback = [];

  const push = (bucket, match, title, end) => {
    if (!isImageSectionTitle(title)) return;
    bucket.push({
      start: match.index,
      end,
      title: String(title).replace(/\s+/g, ' ').trim(),
    });
  };

  // Primary: - 创面照片 / - 十二导联心电图（不要 - **加粗**）
  const dashPattern = /(?:^|[\n；;])\s*[-*•]\s+(?!\*\*)([^\n*：:]{2,40}?)\s*(?:[：:]\s*|(?=\n|$))/g;
  let match;
  while ((match = dashPattern.exec(text)) !== null) {
    push(primary, match, match[1], dashPattern.lastIndex);
    if (match[0].length === 0) dashPattern.lastIndex += 1;
  }

  // Fallback: ### 创面照片 / ## 心电图
  const mdPattern = /#{2,6}\s*(?:\*\*)?([^\n*：:\s]+(?:\s+[^\n*：:\s]+){0,6}?)(?:\*\*)?(?:\s*[（(][^）)\n]{0,40}[）)])?\s*(?:[：:]\s*)?(?=\n|$|\s+\S)/g;
  while ((match = mdPattern.exec(text)) !== null) {
    push(fallback, match, match[1], mdPattern.lastIndex);
    if (match[0].length === 0) mdPattern.lastIndex += 1;
  }

  // Prefer primary markers; only use ### where they don't overlap a「- 标题」.
  const headings = [];
  let lastEnd = -1;
  const ordered = [
    ...primary.map((item) => ({ ...item, rank: 0 })),
    ...fallback.map((item) => ({ ...item, rank: 1 })),
  ].sort((a, b) => a.start - b.start || a.rank - b.rank || b.end - a.end);

  ordered.forEach((item) => {
    if (item.start < lastEnd) return;
    headings.push({ start: item.start, end: item.end, title: item.title });
    lastEnd = item.end;
  });
  return headings;
}

/**
 * Split section-one body for「多模态分析过程」cards.
 * - Peel「综合判读」→ synthesis
 * - Primary markers「- 标题」, fallback「### 标题」→ 影像 1, 2, … by order
 * - Preamble before first marker → 影像 1; fewer markers than cards → shift onto later cards
 * @returns {{ parts: string[], synthesis: string }}
 */
export function splitImageAnalysisText(text, imageItems = [], { final = true } = {}) {
  const raw = String(text || '').trim();
  if (!imageItems.length) return { parts: [], synthesis: '' };

  const { body, synthesis } = peelSynthesis(raw);

  if (imageItems.length === 1) {
    return { parts: [body], synthesis };
  }
  if (!body) {
    return { parts: imageItems.map(() => ''), synthesis };
  }

  const headings = collectOrderedImageHeadings(body);
  const cardCount = imageItems.length;
  const parts = imageItems.map(() => '');

  if (!headings.length) {
    parts[0] = cleanSegment(body);
    void final;
    return { parts, synthesis };
  }

  const preamble = cleanSegment(body.slice(0, headings[0].start));
  const startCard = preamble && headings.length < cardCount ? 1 : 0;
  if (preamble) parts[0] = preamble;

  let overflowFrom = -1;
  headings.forEach((heading, index) => {
    const cardIndex = startCard + index;
    if (cardIndex >= cardCount) {
      if (overflowFrom < 0) overflowFrom = index;
      return;
    }
    const next = headings[index + 1];
    // Always stop at the next marker so later ### / - 标题 still get their own cards.
    const sliceEnd = next ? next.start : body.length;
    const chunk = cleanSegment(body.slice(heading.end, sliceEnd));
    parts[cardIndex] = (cardIndex === 0 && preamble && startCard === 0 && parts[0])
      ? `${parts[0]}\n${chunk}`
      : chunk;
  });

  if (overflowFrom >= 0) {
    const rest = cleanSegment(body.slice(headings[overflowFrom].end));
    if (rest) {
      const last = cardCount - 1;
      parts[last] = parts[last] ? `${parts[last]}\n${rest}` : rest;
    }
  }

  void final;
  return { parts, synthesis };
}
