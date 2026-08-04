/** Helpers for routing live LLM stream into demo-compatible UI phases. */

import { splitModelThinking } from './modelThinking';

/** 兼容「一、图像判读」与 G9/GPT 常见的「## 图像/影像判读」 */
const SECTION1_HEADER = /(?:^|\n)\s*(?:#{1,3}\s*)?(?:\*\*)?(?:一[、.]?\s*)?(?:图像\/影像判读|图像判读)(?:\*\*)?\s*(?:\n|$)/;

const SECTION2_PATTERNS = [
  /(?:^|\n)\s*#{1,3}\s*(?:\*\*)?(?:二[、.]?\s*)?(?:本阶段处置措施|阶段流程处置|本阶段标准流程)(?:\*\*)?\s*(?:\n|$)/,
  /(?:^|\n)\s*(?:\*\*)?二[、.]?\s*(?:本阶段处置措施|阶段流程处置)(?:\*\*)?\s*(?:\n|$)/,
  /(?:^|\n)#+\s*二[、.]/,
  /(?:^|\n)二[、.]/,
];

function findSection2StartInAnswer(answerText) {
  if (!answerText) return -1;
  let best = -1;
  for (const re of SECTION2_PATTERNS) {
    const m = re.exec(answerText);
    if (m && (best < 0 || m.index < best)) best = m.index;
  }
  return best;
}

/** Index of section 二 in full stream text (after thinking close when present). */
export function findSection2Start(text) {
  if (!text) return -1;
  const split = splitModelThinking(text);
  if (!split.thinkingComplete && !split.answer) return -1;
  const target = split.answer || text;
  const base = split.answer ? split.answerStart : 0;
  const rel = findSection2StartInAnswer(target);
  return rel >= 0 ? base + rel : -1;
}

/** Strip preamble; return only section-1 body (图像/影像判读). */
export function extractSection1Body(text) {
  if (!text) return '';
  const split = splitModelThinking(text);
  if (!split.thinkingComplete && !split.answer) return '';
  const src = (split.answer || text).trimStart();
  const header = SECTION1_HEADER.exec(src);
  if (header) {
    const afterHeader = src.slice(header.index + header[0].length);
    const splitAt = findSection2StartInAnswer(afterHeader);
    const body = splitAt >= 0 ? afterHeader.slice(0, splitAt) : afterHeader;
    return body
      .replace(/^\s*\n+/, '')
      .replace(/\n?^---+\s*$/gm, '')
      .trim();
  }

  // 无标准段首：取「二、/## 本阶段…」之前的内容作为影像判读
  const splitAt = findSection2StartInAnswer(src);
  if (splitAt > 0) {
    return src
      .slice(0, splitAt)
      .replace(/^---+\s*/gm, '')
      .replace(/\n?^---+\s*$/gm, '')
      .trim();
  }
  return '';
}

/** Fusion card: 创面部位、伤类、伤型 (and 严重程度 when present). */
export function extractImageFusionSummary(sec1Body) {
  if (!sec1Body) return '';
  const pick = (labels, text) => {
    for (const label of labels) {
      const re = new RegExp(
        `(?:\\*\\*)?${label}(?:\\*\\*)?[：:]\\s*([^\\n*]+)`,
        'i',
      );
      const m = text.match(re);
      if (m?.[1]) return m[1].replace(/\*+/g, '').trim();
    }
    return '';
  };
  const parts = [];
  const site = pick(['创面部位', '伤部'], sec1Body);
  const cls = pick(['伤类'], sec1Body);
  const typ = pick(['伤型'], sec1Body);
  const sev = pick(['严重程度', '伤势'], sec1Body);
  if (site) parts.push(`创面部位：${site}`);
  if (cls) parts.push(`伤类：${cls}`);
  if (typ) parts.push(`伤型：${typ}`);
  if (sev) parts.push(`严重程度：${sev}`);
  if (parts.length) return parts.join('；');
  return firstSentence(sec1Body);
}

export function firstSentence(text) {
  const cleaned = (text || '').replace(/\*+/g, '').replace(/^#+\s*/gm, '').trim();
  const part = cleaned.split(/[。\n]/).filter(Boolean)[0];
  return part ? `${part.replace(/。$/, '')}。` : '';
}

export async function* readSSEJson(stream) {
  const reader = stream.getReader();
  const decoder = new TextDecoder();
  let buf = '';
  try {
    while (true) {
      const { done, value } = await reader.read();
      if (done) break;
      buf += decoder.decode(value, { stream: true });
      const lines = buf.split('\n');
      buf = lines.pop() || '';
      for (const line of lines) {
        const trimmed = line.trim();
        if (!trimmed.startsWith('data:')) continue;
        const payload = trimmed.slice(5).trim();
        if (!payload) continue;
        try {
          yield JSON.parse(payload);
        } catch {
          // ignore malformed chunks
        }
      }
    }
    if (buf.trim().startsWith('data:')) {
      const payload = buf.trim().slice(5).trim();
      if (payload) {
        try {
          yield JSON.parse(payload);
        } catch {
          // ignore
        }
      }
    }
  } finally {
    reader.releaseLock();
  }
}
