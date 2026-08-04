import remarkGfm from 'remark-gfm';
import { answerForSectionParse } from './modelThinking';

function countFindings(text) {
  if (!text) return 0;
  let t = text.replace(/分析\s*[:：]/, '');
  const idx = t.indexOf('结论');
  if (idx >= 0) t = t.slice(0, idx);
  const segs = t.split(/[，。；,;、\n]/).map((s) => s.trim()).filter((s) => s.length >= 4);
  return Math.max(1, segs.length);
}

/** 从结论文本派生「支持结论」短标签（真实流程无显式 support 字段时回退）。 */
function deriveSupport(text) {
  if (!text) return '';
  const tags = [];
  if (/出血|休克|失血/.test(text)) tags.push('失血风险');
  if (/室速|室颤|心律|循环|血压|心动过速/.test(text)) tags.push('循环不稳定');
  if (/气胸|血胸|呼吸|肋骨|窒息/.test(text)) tags.push('呼吸风险');
  if (/红色|紧急|危重|immediate/i.test(text)) tags.push('红色分诊');
  return tags.slice(0, 2).join('、') || '辅助研判';
}

/** 按真实输出的「一、二、三…」小节拆分（图像判读/阶段流程处置/伤情特异处置/分类伤标后送/安全禁忌）。 */
function parseSections(text) {
  if (!text) return [];
  const re = /(?:^|\n)\s*(?:\*\*)?([一二三四五六七八])[、.．]\s*([^\n*]+?)(?:\*\*)?(?=\s*(?:\n|$))/g;
  const secs = [];
  let m;
  let last = null;
  let lastIdx = 0;
  while ((m = re.exec(text)) !== null) {
    if (last) secs.push({ no: last.no, title: last.title, body: text.slice(lastIdx, m.index).trim() });
    last = { no: m[1], title: (m[2] || '').trim() };
    lastIdx = re.lastIndex;
  }
  if (last) secs.push({ no: last.no, title: last.title, body: text.slice(lastIdx).trim() });
  return secs;
}

/**
 * 研判页统一五段解析：支持「一、…」与 compare 模型输出的「## 图像/影像判读」两种格式。
 */
function parseBriefingSections(text) {
  if (!text) return [];
  const answerText = answerForSectionParse(text);
  if (!answerText.trim()) return [];
  const normalized = normalizeCompareReportText(answerText);
  if (findCompareHeaders(normalized).length >= 1) {
    return parseCompareReport(answerText).map((s) => ({
      no: s.no,
      title: s.label,
      body: s.body,
    }));
  }
  return parseSections(answerText);
}
const sectionByNo = (secs, no) => secs.find((s) => s.no === no);

/** 从文本中提取伤标颜色 key：red / yellow / green / black */
function parseTriageKey(text) {
  if (!text) return null;
  const t = String(text);

  const toKey = (word) => {
    if (!word) return null;
    if (word.includes('黑')) return 'black';
    if (word.includes('红')) return 'red';
    if (word.includes('黄')) return 'yellow';
    if (word.includes('绿')) return 'green';
    return null;
  };

  // 1) 「伤标…红色」「佩戴红色/重伤伤标」：颜色出现在伤标语境附近
  const nearTag = t.match(
    /(?:伤标|佩戴|填写|挂|戴)[^。\n；;]{0,32}?(黑色|黄色|绿色|红色|[黑黄绿红])/,
  );
  if (nearTag) {
    const key = toKey(nearTag[1]);
    if (key) return key;
  }

  // 2) 「红色伤标」「红色/重伤伤标」「红标」
  const explicit = t.match(
    /(?<![紫粉])(黑色|黄色|绿色|红色)\s*[\/·、]?\s*(?:重伤)?伤标|([黑黄绿红])标/,
  );
  if (explicit) {
    const key = toKey(explicit[1] || explicit[2]);
    if (key) return key;
  }

  // 3) 第四段内直接找红/黄/绿/黑（避开紫红色、粉红色）
  const plain = t.match(/(?<![紫粉])(黑色|黄色|绿色|红色)/);
  if (plain) return toKey(plain[1]);

  // 4) 无颜色词时的优先级语义兜底
  if (/expectant/i.test(t)) return 'black';
  if (
    /需紧急救治和优先后送|紧急救治\s*[\/·、]?\s*优先后送|优先后送伤员|紧急后送伤员|危重伤\s*[\/·]?\s*紧急|immediate/i.test(t)
    || /应归类为.{0,12}需紧急救治/.test(t)
  ) return 'red';
  if (/次优先后送|delayed/i.test(t)) return 'yellow';
  if (/常规后送|minor/i.test(t)) return 'green';
  return null;
}

/** 从全文中切出「四、分类/伤标…」正文（分段失败时的兜底） */
function extractTriageSectionBody(text) {
  if (!text) return '';
  const src = String(text);
  const startRe = /(?:^|\n)\s*(?:#{1,3}\s*)?(?:\*\*)?(?:四[、.．]?\s*)?(?:分类[、,，]?\s*伤标|伤标[、,，]?\s*分类|分类、伤标、后送)[^\n]*\n?/i;
  const m = startRe.exec(src);
  if (!m) return '';
  const start = m.index + m[0].length;
  const rest = src.slice(start);
  const endRe = /(?:^|\n)\s*(?:#{1,3}\s*)?(?:\*\*)?(?:五[、.．]|安全禁忌)/;
  const end = endRe.exec(rest);
  return (end ? rest.slice(0, end.index) : rest).trim();
}

const KNOWN_DEST_NAMES = ['野战分类场', '重伤救治组', '手术组', '收容处置组', '洗消组', '后方医院'];

function parseDest(text) {
  if (!text) return '';
  let m = text.match(/建议去向[：:]\s*([^\n。；;,]+)/);
  if (m) return m[1].trim();
  m = text.match(/分流至[：:]?\s*([^\n。；;,]+)/);
  if (m) return m[1].trim();
  m = text.match(/后送(?:目标|去向)?[：:为]\s*([^\n。；;,]+)/);
  if (m) {
    const raw = m[1].trim();
    const hit = KNOWN_DEST_NAMES.find((n) => raw.includes(n));
    return hit || raw;
  }
  for (const name of KNOWN_DEST_NAMES) {
    if (text.includes(name) && /后送|分流|转送|送往|去向/.test(text)) return name;
  }
  return '';
}

/** 从研判全文 / 分段 / 演示样本中解析伤标与后送去向 */
function resolveBriefingTriage({ assessment = '', sections = [], sample = null } = {}) {
  const sectionFour = (sections.find((s) => s.no === '四')?.body || '').trim()
    || extractTriageSectionBody(assessment);

  // 只先看第四段颜色词；没有再退回二段 / 全文 / 样本
  const texts = [
    sectionFour,
    sections.find((s) => s.no === '二')?.body,
    assessment,
    sample?.output,
  ].filter(Boolean);

  for (const t of texts) {
    const key = parseTriageKey(t);
    if (key) return key;
  }
  if (sample?.triage) return sample.triage;
  return null;
}

function resolveBriefingDest({ assessment = '', sections = [], sample = null } = {}) {
  const sectionFour = (sections.find((s) => s.no === '四')?.body || '').trim()
    || extractTriageSectionBody(assessment);
  const texts = [
    sectionFour,
    assessment,
    sample?.output,
  ].filter(Boolean);
  for (const t of texts) {
    const d = parseDest(t);
    if (d) return d;
  }
  if (sample?.dest) return sample.dest;
  return '';
}

function stripMdInline(s) {
  return String(s || '')
    .replace(/\*\*([^*]+)\*\*/g, '$1')
    .replace(/`([^`]+)`/g, '$1')
    .trim();
}

function isLikelyTopicLine(line) {
  if (!line || line.length > 32 || line.length < 2) return false;
  if (/^[-*•\d]/.test(line)) return false;
  if (/[。；;]/.test(line)) return false;
  if (/[：:].{4,}/.test(line)) return false;
  return /^[\u4e00-\u9fa5A-Za-z0-9/、（）()+\-\s]+$/.test(line);
}

/**
 * 从研判段正文提取要点标题（不含 `-` 子项解释与长段说明）。
 * 支持 compare markdown（### 小标题、1. **标题**）与 rubric（1. 要点：解释）。
 */
function extractBriefingKeyPoints(body) {
  if (!body) return [];
  const points = [];
  const lines = body.replace(/\r\n/g, '\n').split('\n');

  lines.forEach((raw) => {
    const line = raw.trim();
    if (!line) return;
    if (/^[-*•]\s+/.test(line)) return;
    if (/^\s{2,}[-*•]/.test(raw)) return;

    const heading = line.match(/^#{1,4}\s+(.+)$/);
    if (heading) {
      const title = stripMdInline(heading[1]);
      if (title) points.push(title);
      return;
    }

    if (isLikelyTopicLine(line)) {
      points.push(stripMdInline(line));
      return;
    }

    const boldNum = line.match(/^\d+[.、．]\s*\*\*([^*]+)\*\*/);
    if (boldNum) {
      points.push(stripMdInline(boldNum[1]));
      return;
    }

    const colonNum = line.match(/^\d+[.、．]\s*([^：:\n]{2,80})[：:]/);
    if (colonNum) {
      points.push(stripMdInline(colonNum[1]));
      return;
    }

    const plainNum = line.match(/^\d+[.、．]\s*(.+)$/);
    if (plainNum) {
      const rest = stripMdInline(plainNum[1]);
      const short = rest.split(/[。；;]/)[0].trim();
      if (short.length > 0 && short.length <= 56) points.push(short);
    }
  });

  return points;
}

const BRIEFING_THEME_LABELS = {
  一: '图像/影像判读',
  二: '本阶段处置措施',
  三: '伤情特异处置',
  四: '分类、伤标、后送/分流和交接记录',
  五: '安全禁忌和不得遗漏事项',
};

function briefingThemeLabel(section) {
  if (!section) return '';
  return BRIEFING_THEME_LABELS[section.no] || section.title || section.label || '';
}

const toReportMd = (t) => (t || '')
  .replace(/【([^】]+)】/g, '\n\n### $1\n')
  .replace(/(?:^|\n)\s*([一二三四五六七八])、\s*([^\n]+)/g, '\n\n### $1、$2\n');

/** 模型对比页固定五段结构 */
const COMPARE_REPORT_SECTIONS = [
  { no: '一', label: '图像/影像判读' },
  { no: '二', label: '本阶段处置措施' },
  { no: '三', label: '伤情特异处置' },
  { no: '四', label: '分类、伤标、后送/分流和交接记录' },
  { no: '五', label: '安全禁忌和不得遗漏事项' },
];

/** 清理对比报告中的分隔线与多余空行 */
function normalizeCompareReportText(t) {
  return (t || '')
    .replace(/\r\n/g, '\n')
    .replace(/^---\s*$/gm, '')
    .replace(/\n{3,}/g, '\n\n')
    .trim();
}

function compactTitle(t) {
  return String(t || '')
    .replace(/^#+\s*/, '')
    .replace(/\s+/g, '')
    .replace(/^[一二三四五][、.．]/, '');
}

function sectionIndexFromHeader(rawTitle, sectionNum) {
  if (sectionNum) {
    const map = { 一: 0, 二: 1, 三: 2, 四: 3, 五: 4 };
    const idx = map[sectionNum];
    if (idx !== undefined) return idx;
  }
  const t = compactTitle(rawTitle);
  if (/图像|影像/.test(t) && /判读/.test(t)) return 0;
  if (/本阶段/.test(t) || (/处置措施/.test(t) && !/特异|安全/.test(t))) return 1;
  if (/特异处置/.test(t) || (/伤情/.test(t) && /处置/.test(t))) return 2;
  if (/分类|伤标|后送|交接|分流/.test(t)) return 3;
  if (/安全|禁忌|遗漏/.test(t)) return 4;
  return -1;
}

function stripMdBoldWrap(s) {
  return String(s || '').trim().replace(/^\*\*(.+)\*\*$/, '$1').trim();
}

function parseSectionHeaderLine(line) {
  const trimmed = line.trim();
  if (!trimmed) return null;
  const bare = stripMdBoldWrap(trimmed);

  let m;
  if ((m = bare.match(/^##\s+(.+)$/))) {
    return { sectionNum: null, title: m[1].trim() };
  }
  if ((m = bare.match(/^###\s*([一二三四五])[、.．]?\s*(.+)$/))) {
    return { sectionNum: m[1], title: m[2].trim() };
  }
  if ((m = bare.match(/^([一二三四五])[、.．]\s*(.+)$/)) && !trimmed.startsWith('###')) {
    return { sectionNum: m[1], title: m[2].replace(/\*\*$/, '').trim() };
  }
  return null;
}

function findCompareHeaders(src) {
  const hits = [];
  const lines = src.split('\n');
  let offset = 0;
  lines.forEach((line) => {
    const parsed = parseSectionHeaderLine(line);
    if (parsed) {
      const idx = sectionIndexFromHeader(parsed.title, parsed.sectionNum);
      if (idx >= 0) {
        hits.push({
          index: idx,
          start: offset,
          bodyStart: offset + line.length + 1,
          title: parsed.title,
        });
      }
    }
    offset += line.length + 1;
  });
  return hits;
}

/**
 * 将各模型输出统一拆为五段式结构。
 * @returns {{ no: string, label: string, body: string }[]}
 */
function parseCompareReport(text) {
  const src = normalizeCompareReportText(text);
  const bodies = COMPARE_REPORT_SECTIONS.map(() => '');

  if (!src) {
    return COMPARE_REPORT_SECTIONS.map((s) => ({ ...s, body: '' }));
  }

  const hits = findCompareHeaders(src);
  if (!hits.length) {
    bodies[0] = src;
    return COMPARE_REPORT_SECTIONS.map((s, i) => ({ ...s, body: bodies[i] }));
  }

  if (hits[0].start > 0) {
    const lead = src.slice(0, hits[0].start).trim();
    if (lead) bodies[0] = lead;
  }

  hits.forEach((hit, i) => {
    const bodyEnd = i + 1 < hits.length ? hits[i + 1].start : src.length;
    const chunk = src.slice(hit.bodyStart, bodyEnd).trim();
    if (!chunk) return;
    if (bodies[hit.index]) bodies[hit.index] += `\n\n${chunk}`;
    else bodies[hit.index] = chunk;
  });

  return COMPARE_REPORT_SECTIONS.map((s, i) => ({
    ...s,
    body: prepareCompareSectionBody(bodies[i]),
  }));
}

/**
 * 段内正文：整理 GPT 等多级编号 Markdown，避免 ### N. 被拍平成超长有序列表。
 */
function formatCompareSectionMarkdown(body) {
  let s = (body || '').replace(/\r\n/g, '\n');

  // 数字小标题（### 1. / ## 2.）→ 加粗小节，不再进入 <ol>
  s = s.replace(/^#{1,3}\s*(\d+[.、．])\s*(.+)$/gm, '\n\n**$1 $2**\n\n');
  // 非五段式 ## 小标题 → 加粗
  s = s.replace(/^##\s+([^#\n].+)$/gm, (line, title) => {
    if (/^[一二三四五][、.．]/.test(title.trim())) return line;
    return `\n\n**${title.trim()}**\n\n`;
  });
  // 括号子步骤 1) / 2）→ 圆点列表，避免与顶层 1. 2. 混排
  s = s.replace(/^(\s{2,})(\d+[)）])\s+/gm, '$1- ');
  // 加粗数字小节前插空行，打断上一段 <ol> 的连续编号
  s = s.replace(/([^\n])\n(\*\*\d+[.、．][^*\n]+\*\*)/g, '$1\n\n$2');

  return s
    .replace(/^---\s*$/gm, '')
    .replace(/\n{3,}/g, '\n\n')
    .trim();
}

/** 段内正文：格式化后供 CompareReportView 渲染 */
function prepareCompareSectionBody(body) {
  return formatCompareSectionMarkdown(body);
}

function fileToDataUrl(file) {
  return new Promise((resolve) => {
    const r = new FileReader();
    r.onload = () => resolve(r.result);
    r.onerror = () => resolve(null);
    r.readAsDataURL(file);
  });
}

function blobToDataUrl(blob) {
  return new Promise((resolve, reject) => {
    const r = new FileReader();
    r.onload = () => resolve(r.result);
    r.onerror = () => reject(new Error('影像读取失败'));
    r.readAsDataURL(blob);
  });
}

/** 各云端/本地 VLM 普遍支持的影像 MIME（Gemini 不支持 GIF 等） */
const LLM_ACCEPTED_IMAGE_MIMES = new Set([
  'image/jpeg',
  'image/jpg',
  'image/png',
  'image/webp',
]);

function parseDataUrlMime(dataUrl) {
  const match = /^data:([^;,]+)/i.exec(String(dataUrl || '').trim());
  return match ? match[1].toLowerCase() : '';
}

function mimeNeedsConversion(mime) {
  if (!mime) return false;
  return !LLM_ACCEPTED_IMAGE_MIMES.has(mime.toLowerCase());
}

function canvasConvertDataUrl(dataUrl, targetMime = 'image/jpeg', quality = 0.92) {
  if (typeof document === 'undefined') return Promise.resolve(dataUrl);
  return new Promise((resolve, reject) => {
    const img = new Image();
    img.onload = () => {
      try {
        const w = img.naturalWidth || img.width || 1;
        const h = img.naturalHeight || img.height || 1;
        const canvas = document.createElement('canvas');
        canvas.width = w;
        canvas.height = h;
        const ctx = canvas.getContext('2d');
        if (!ctx) {
          reject(new Error('影像格式转换失败'));
          return;
        }
        ctx.drawImage(img, 0, 0);
        resolve(canvas.toDataURL(targetMime, quality));
      } catch (err) {
        reject(err);
      }
    };
    img.onerror = () => reject(new Error('影像格式转换失败'));
    img.src = dataUrl;
  });
}

/** GIF / 其他非通用格式 → JPEG，供模型 API 使用 */
async function ensureModelSafeImageDataUrl(dataUrl) {
  const src = String(dataUrl || '').trim();
  if (!src.startsWith('data:')) return src;
  const mime = parseDataUrlMime(src);
  if (!mimeNeedsConversion(mime)) return src;
  try {
    return await canvasConvertDataUrl(src, 'image/jpeg', 0.92);
  } catch {
    return canvasConvertDataUrl(src, 'image/png');
  }
}

async function fetchPathToDataUrl(fetchUrl) {
  const resp = await fetch(fetchUrl);
  if (!resp.ok) {
    throw new Error(`影像加载失败 (${resp.status}): ${fetchUrl}`);
  }
  return blobToDataUrl(await resp.blob());
}

/**
 * 远程 LLM 只接受 http(s) / data / file URL，且 Gemini 等不支持 GIF。
 * 站内相对路径（/war_trauma/eval/...）与 GIF 等会先转为 model-safe data URL。
 */
async function resolveToLlmImageUrl(src, { file } = {}) {
  if (file instanceof Blob) {
    const fromFile = await fileToDataUrl(file);
    return fromFile ? ensureModelSafeImageDataUrl(fromFile) : '';
  }

  const s = String(src || '').trim();
  if (!s) return '';
  if (s.startsWith('file:')) {
    return ensureModelSafeImageDataUrl(s);
  }
  if (s.startsWith('data:')) {
    return ensureModelSafeImageDataUrl(s);
  }

  let fetchUrl = s;
  if (/^https?:\/\//i.test(s)) {
    try {
      const u = new URL(s);
      const sameOrigin = typeof window !== 'undefined' && u.origin === window.location.origin;
      if (!sameOrigin) return s;
      fetchUrl = s;
    } catch {
      return s;
    }
  } else {
    fetchUrl = s.startsWith('/') ? s : `/${s}`;
  }

  const dataUrl = await fetchPathToDataUrl(fetchUrl);
  return ensureModelSafeImageDataUrl(dataUrl);
}

async function buildLlmImagePayload(inputs, uploadOrder) {
  const images = [];
  for (const entry of uploadOrder || []) {
    const descriptor = typeof entry === 'object' && entry ? entry : null;
    const key = descriptor?.modalityKey || entry;
    const item = descriptor || inputs?.[key];
    if (!item) continue;
    const hasImg = !!(item.file || item.isMock || item.preview || item.previews?.length);
    if (!hasImg) continue;
    const sources = descriptor
      ? [descriptor.preview || '']
      : (item.previews?.length ? item.previews : [item.preview || '']);
    const files = descriptor
      ? [descriptor.file || null]
      : (Array.isArray(item.files) ? item.files : [item.file || null]);
    for (let index = 0; index < sources.length; index += 1) {
      const dataUrl = await resolveToLlmImageUrl(sources[index], {
        file: files[index] || undefined,
      });
      if (dataUrl) {
        images.push({
          key,
          ...(descriptor ? {
            image_id: descriptor.imageId,
            image_label: descriptor.label,
            image_index: descriptor.imageIndex,
          } : {}),
          data_url: dataUrl,
        });
      }
    }
  }
  return images;
}

const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

/** Stable remark plugin list — avoids new array identity each render. */
export const REMARK_PLUGINS = [remarkGfm];

export {
  countFindings,
  deriveSupport,
  parseSections,
  parseBriefingSections,
  extractBriefingKeyPoints,
  briefingThemeLabel,
  BRIEFING_THEME_LABELS,
  sectionByNo,
  parseTriageKey,
  parseDest,
  resolveBriefingTriage,
  resolveBriefingDest,
  toReportMd,
  normalizeCompareReportText,
  parseCompareReport,
  prepareCompareSectionBody,
  COMPARE_REPORT_SECTIONS,
  fileToDataUrl,
  resolveToLlmImageUrl,
  ensureModelSafeImageDataUrl,
  buildLlmImagePayload,
  sleep,
};
