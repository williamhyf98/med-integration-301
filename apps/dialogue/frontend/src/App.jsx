import React, { useState, useRef, useEffect } from 'react';
import {
  Layout, Input, List, Avatar, message,
  Typography, Dropdown, Modal, Image, Select // <--- 添加 Image
} from 'antd';
import { 
  PlusOutlined, ArrowUpOutlined, UserOutlined, RobotOutlined, 
  MoreOutlined, EditOutlined, DeleteOutlined,
  CompassOutlined, CloseCircleFilled, CopyOutlined, SettingOutlined
} from '@ant-design/icons';
import axios from 'axios';
import { v4 as uuidv4 } from 'uuid';
import ReactMarkdown from 'react-markdown';
import remarkGfm from 'remark-gfm';
import TableDigitizer from './TableDigitizer.jsx';
import Gallery3D, { SliceViewer } from './Gallery3D.jsx';
import { Slideshow3D, Picker3D } from './MedSlideshow.jsx';
import AttachmentTray, {
  MessageAttachmentSummary,
  UnifiedInputButton,
} from './AttachmentTray.jsx';
import {
  collectDroppedFiles,
  getClipboardFileEntries,
  isImageFile,
  isSupportedAttachmentFile,
  sanitizeWarning,
  uploadAttachmentFiles,
} from './attachmentUpload.js';
import { copyText } from './clipboard.js';
import useThemePreference from './hooks/useThemePreference';
import BrandWordmark from './components/BrandWordmark';
import SidebarMark from './components/SidebarMark';
import SystemConfigDrawer from './SystemConfigDrawer.jsx';
import {
  THEME_OPTIONS,
  DIALOGUE_SYSTEM_NAME,
  DIALOGUE_SYSTEM_TAGLINE,
} from './theme/constants';
// remarkBreaks 已移除：模型输出使用规范 Markdown 列表语法，remarkBreaks 会在列表项间
// 插入多余 <br>，破坏列表结构。仅保留 remarkGfm 即可正确渲染。
// 旧内嵌 WarTraumaDemo.jsx 已弃用入口；战创伤演示改为跳转独立 apps/med-trauma（/med-trauma/）
// DiagnosisWorkspace 已迁至 apps/med-mas；侧栏「多源输入」→ openMedMasApp()

const { Header, Sider, Content } = Layout;

/** FastAPI API base（网关前缀 /api/dialogue；直连 Vite 时同样可用） */
const API_BASE = (import.meta.env.VITE_API_BASE && String(import.meta.env.VITE_API_BASE).trim())
  ? String(import.meta.env.VITE_API_BASE).trim().replace(/\/$/, '')
  : '/api/dialogue';
const ANTAFU_URL = (import.meta.env.VITE_ANTAFU_URL && String(import.meta.env.VITE_ANTAFU_URL).trim())
  ? String(import.meta.env.VITE_ANTAFU_URL).trim()
  : 'https://chat.antafu.com';
const ANTAFU_PAGE_PATH = '/antafu';
const ENABLE_ANTAFU_COMPARE = String(import.meta.env.VITE_ENABLE_ANTAFU_COMPARE || '').toLowerCase() === 'true';
const ENABLE_RAG_DEMO = String(import.meta.env.VITE_ENABLE_RAG_DEMO || '').toLowerCase() === 'true';
/** 系统配置「RAG 模式」持久化键；打开后对话请求会带 enable_rag=true */
const RAG_MODE_STORAGE_KEY = 'dlg-rag-mode:v1';

function readStoredRagMode() {
  if (typeof window === 'undefined') return false;
  try {
    return localStorage.getItem(RAG_MODE_STORAGE_KEY) === '1';
  } catch {
    return false;
  }
}
/** offline 构建设 VITE_ENABLE_MED_MAS=false；301 默认保留重症入口 */
const ENABLE_MED_MAS = import.meta.env.VITE_ENABLE_MED_MAS !== 'false';
// 稳定版（5173 部署）：只保留「健康问答 / 战创伤诊断」两个任务，隐藏报告解读/药盒识别/深度搜索/表格电子化与 3D 影像画廊
const STABLE_DEMO = String(import.meta.env.VITE_STABLE_DEMO || '').toLowerCase() === 'true';
// 军版 offline（assemble.sh）：仅暴露战创伤诊断，隐藏健康问答 Tab 与配置下拉项
const WAR_TRAUMA_ONLY = String(import.meta.env.VITE_WAR_TRAUMA_ONLY || '').toLowerCase() === 'true';
// 稳定版保留的任务白名单
const STABLE_TASK_IDS = WAR_TRAUMA_ONLY
  ? ['war_trauma_diag']
  : ['general', 'war_trauma_diag'];
const DEFAULT_TASK_MODE = WAR_TRAUMA_ONLY ? 'war_trauma_diag' : 'general';

/** 战创伤演示入口。网关同域用 /med-trauma/；直连 dialogue Vite(:5140) 时改跳 trauma Vite(:5141) */
const WAR_TRAUMA_APP_URL = (import.meta.env.VITE_WAR_TRAUMA_APP_URL && String(import.meta.env.VITE_WAR_TRAUMA_APP_URL).trim())
  ? String(import.meta.env.VITE_WAR_TRAUMA_APP_URL).trim()
  : '';

function openWarTraumaApp() {
  if (WAR_TRAUMA_APP_URL) {
    window.location.assign(WAR_TRAUMA_APP_URL);
    return;
  }
  const { protocol, hostname, port } = window.location;
  // :80/:443/:4080（Node 网关回退）走同域路径；:5140 直连对话前端时必须跨到 :5141
  const onGateway = !port || port === '80' || port === '443' || port === '4080';
  const target = onGateway
    ? '/med-trauma/'
    : `${protocol}//${hostname}:5141/med-trauma/`;
  window.location.assign(target);
}

/** 多源输入辅助诊疗（med-mas）。网关同域 /med-mas/；直连 dialogue 时跳 :5142 */
function openMedMasApp() {
  if (!ENABLE_MED_MAS) return;
  const configured = (import.meta.env.VITE_MED_MAS_APP_URL && String(import.meta.env.VITE_MED_MAS_APP_URL).trim())
    ? String(import.meta.env.VITE_MED_MAS_APP_URL).trim()
    : '';
  if (configured) {
    window.location.assign(configured);
    return;
  }
  const { protocol, hostname, port } = window.location;
  const onGateway = !port || port === '80' || port === '443' || port === '4080';
  const target = onGateway
    ? '/med-mas/'
    : `${protocol}//${hostname}:5142/med-mas/`;
  window.location.assign(target);
}

const DEMO_SESSION_PREFIX = '[DEMO]';
const CHAT_SESSION_PREFIX = '[CHAT]';
const MODEL_NAME_ALIAS = {
  'Qwen3.5-9B': 'G9-V-Med',
  'G9-V-Med-0417-49000': 'G9-V-Med',
  'Qwen3.5-122B-A10B-stage3-16k-ckpt212': 'G9-V-Med',
  '0516-13000': 'G9-V-Med',
  '9B-burn-continue': 'G9-V-Med',
  'Burn-4B': 'G9-V-Med',
  'G9-V-Med_260320': 'G9-V-Med',
  'G9-V-Med-0320': 'G9-V-Med',
};
if (ENABLE_MED_MAS) {
  MODEL_NAME_ALIAS['med-mas'] = 'G9-V-Med';
}
/** 页面展示用模型名：后端显示名优先，其次使用已知别名，最后保留真实名称。 */
function aliasModelName(name, models = []) {
  if (!name) return '';
  const modelInfo = models.find((model) => model?.name === name);
  return modelInfo?.display_name || MODEL_NAME_ALIAS[name] || name;
}

const FALLBACK_INSTRUCT_PRESET = {
  temperature: 0,
  top_p: 0.8,
  top_k: 20,
  min_p: 0.0,
  presence_penalty: 1.5,
  frequency_penalty: 0.0,
  repetition_penalty: 1.0,
};

// 结合 qwen3.5-stage2 与基座模型实测：thinking 默认采用更稳健参数，降低重复风险
const FALLBACK_THINK_PRESET = {
  temperature: 0.6,
  top_p: 0.95,
  top_k: 20,
  min_p: 0.0,
  presence_penalty: 0.0,
  frequency_penalty: 0.0,
  repetition_penalty: 1.0,
};

const FALLBACK_MAX_TOKENS = 131072; // 128K
const FALLBACK_MAX_TOKENS_THINK = 131072;

function safeNumber(value, fallback) {
  const n = Number(value);
  return Number.isFinite(n) ? n : fallback;
}

function markdownElementProps(props, omitInline = false) {
  const elementProps = { ...props };
  delete elementProps.node;
  if (omitInline) delete elementProps.inline;
  return elementProps;
}



/** 只把 3+ 个连续空行压成 2 个，保留 Markdown 段落分隔所需的 \n\n */
function optimizeBlankLines(text) {
  if (!text || typeof text !== 'string') return text;
  return text.replace(/\n{3,}/g, '\n\n');
}

const CJK_RE = /[\u4e00-\u9fff\u3400-\u4dbf\u3000-\u303f\uf900-\ufaff]/;
const PUNCT_RE = /\p{P}/u;

/**
 * remark/micromark emphasis 算法在 "标点**CJK" 模式下会误判 flanking delimiter，
 * 导致 **text）** 后紧跟中文字符时加粗解析失败。
 * 修复：在闭合 ** 与紧随的 CJK 字符之间插入 hair space (U+200A，宽度约 1/6 空格)。
 */
function fixCJKBoldParsing(text) {
  if (!text || typeof text !== 'string') return text;
  const re = /\*\*([^*]+?)\*\*/g;
  let result = '';
  let lastIndex = 0;
  let m;
  while ((m = re.exec(text)) !== null) {
    result += text.slice(lastIndex, m.index + m[0].length);
    lastIndex = m.index + m[0].length;
    const afterChar = text[lastIndex];
    if (afterChar && CJK_RE.test(afterChar)) {
      const lastContentChar = m[1][m[1].length - 1];
      if (lastContentChar && PUNCT_RE.test(lastContentChar)) {
        result += '\u200A';
      }
    }
  }
  result += text.slice(lastIndex);
  return result;
}
/** 去掉 <answer>...</answer> 标签，只保留内容 */
function stripAnswerTags(text) {
  if (!text) return text;
  return text.replace(/<answer>([\s\S]*?)<\/answer>/g, '$1').trim();
}

/** 在未闭合 think 的情况下，尝试定位最终回答起点 */
function findAnswerStartInThink(text) {
  if (!text || typeof text !== 'string') return -1;
  const patterns = [
    /^\s*###\s*(核心结论|影像所见|结论|最终回答|详细分析与鉴别|建议与下一步)/m,
    /^\s*##\s*(核心结论|影像所见|结论|最终回答|详细分析与鉴别|建议与下一步)/m,
    /^\s*(核心结论|影像所见|结论|最终回答|建议与下一步)\s*[:：]/m,
    /^\s*1\.\s*\*\*(核心结论|影像所见|结论)\*\*/m,
    /^\s*Final\s+Polish\s*[:：]/im,
    /^\s*Final\s+Answer\s*[:：]/im,
    /^\s*Final\s+Response\s*[:：]/im,
    /^\s*<output>\s*$/im,
  ];
  const indexes = patterns
    .map((p) => {
      const m = text.match(p);
      return m ? m.index : -1;
    })
    .filter((idx) => typeof idx === 'number' && idx >= 0);
  if (indexes.length === 0) return -1;
  return Math.min(...indexes);
}

/** 解析思维链：支持 <think>...</think>、以及远端 Qwen 常见的「正文...</think>答案」无开标签格式 */
function parseThinkBlock(text, opts = {}) {
  if (!text || typeof text !== 'string') return { thinking: null, answer: text };
  const raw = text.trimStart();
  const openTag = '<think>';
  const closeTag = '</think>';
  const openIdx = raw.indexOf(openTag);
  const closeIdxAny = raw.indexOf(closeTag);
  const enableThink = !!opts.enableThink;
  const streaming = !!opts.streaming;

  // 无开标签、无闭标签：Think 流式中尚未结束 → 整段当思考过程
  if (openIdx < 0 && closeIdxAny < 0) {
    if (enableThink && streaming) {
      return { thinking: raw, answer: '' };
    }
    return { thinking: null, answer: stripAnswerTags(raw) };
  }

  // 无开标签、有 </think>：远端模型常见格式（思考正文...</think>\n答案）
  if (openIdx < 0 && closeIdxAny >= 0) {
    const thinking = raw.slice(0, closeIdxAny).trim();
    const answerRaw = raw.slice(closeIdxAny + closeTag.length).trim();
    return {
      thinking: thinking || null,
      answer: stripAnswerTags(answerRaw),
    };
  }

  const prefixAnswer = raw.slice(0, openIdx).trim();
  const thinkBodyStart = openIdx + openTag.length;
  const closeIdx = raw.indexOf(closeTag, thinkBodyStart);

  // 标准格式：<think>...</think> + answer
  if (closeIdx >= 0) {
    const thinking = raw.slice(thinkBodyStart, closeIdx).trim();
    const answerRaw = raw.slice(closeIdx + closeTag.length).trim();
    const mergedAnswer = [prefixAnswer, answerRaw].filter(Boolean).join('\n\n');
    if (mergedAnswer) {
      return { thinking, answer: stripAnswerTags(mergedAnswer) };
    }
    // </think> 后无内容 — 模型把最终回答也放在了 think 块内，尝试启发式切分
    const splitIdx = findAnswerStartInThink(thinking);
    if (splitIdx >= 0) {
      return {
        thinking: thinking.slice(0, splitIdx).trim(),
        answer: stripAnswerTags(thinking.slice(splitIdx).trim()),
      };
    }
    return { thinking, answer: '' };
  }

  // 非标准格式：只有 <think>，没有 </think>；尝试从思考正文中切分最终回答
  const thinkBody = raw.slice(thinkBodyStart);
  const answerStart = findAnswerStartInThink(thinkBody);
  if (answerStart >= 0) {
    const thinking = thinkBody.slice(0, answerStart).trim();
    const answerRaw = thinkBody.slice(answerStart).trim();
    const mergedAnswer = [prefixAnswer, answerRaw].filter(Boolean).join('\n\n');
    return { thinking, answer: stripAnswerTags(mergedAnswer) };
  }

  // 仍然无法切分，全部按思考过程展示
  return { thinking: thinkBody.trim(), answer: '' };
}

function isDemoSession(session) {
  return !!session?.title && session.title.startsWith(DEMO_SESSION_PREFIX);
}

function isChatSession(session) {
  return !!session?.title && session.title.startsWith(CHAT_SESSION_PREFIX);
}

function formatSessionTitle(title) {
  if (!title) return '';
  if (title.startsWith(DEMO_SESSION_PREFIX)) return title.slice(DEMO_SESSION_PREFIX.length).trim();
  if (title.startsWith(CHAT_SESSION_PREFIX)) return title.slice(CHAT_SESSION_PREFIX.length).trim();
  return title;
}

function getSessionTitlePrefix(title) {
  if (!title) return '';
  if (title.startsWith(DEMO_SESSION_PREFIX)) return DEMO_SESSION_PREFIX;
  if (title.startsWith(CHAT_SESSION_PREFIX)) return CHAT_SESSION_PREFIX;
  return '';
}

function looksEnglishForTranslation(text) {
  const trimmed = String(text || '').trim();
  if (!trimmed) return false;
  const englishWordCount = (trimmed.match(/[A-Za-z]{3,}/g) || []).length;
  const chineseCount = (trimmed.match(/[\u4e00-\u9fff]/g) || []).length;
  if (englishWordCount >= 8) return true;
  return /^[A-Za-z]/.test(trimmed) && chineseCount < 8;
}

function replaceBoxedWithBold(text) {
  if (!text || typeof text !== 'string') return text;
  return text
    .replace(/\\boxed\s*\{([^{}]+)\}/g, '**$1**')
    .replace(/\bboxed\s*\{([^{}]+)\}/g, '**$1**')
    .replace(/(^|[\s\n])\*\*[ \t]+/gm, '$1**')
    .replace(/[ \t]+\*\*([\s\n]|$)/gm, '**$1');
}

/**
 * 把模型「证据化卡片」格式的 `【XXX】` 标题行转换为 Markdown h3，
 * 便于 ReactMarkdown 走 h3 渲染（再在组件里给 h3 加卡片头样式）。
 * 仅匹配「整行就是【...】」的情况，避免误伤行内出现的【...】引用。
 *
 * 同时确保：
 *   - 标题前有空行（视觉分块）
 *   - 标题后紧跟内容时插入空行，避免列表/段落被吞
 */
const CARD_HEADER_RE = /^[ \t]*【([^】\n]{1,20})】[ \t]*$/gm;

function formatCardHeaders(text) {
  if (!text || typeof text !== 'string') return text;
  let out = text.replace(CARD_HEADER_RE, (_m, title) => `\n\n### 【${title.trim()}】\n`);
  out = out.replace(/\n{3,}/g, '\n\n');
  return out;
}

/** 可折叠的思考过程组件
 *  streaming=true 时自动展开并实时滚到底部；结束后自动折叠 */
function ThinkingBlock({ content, streaming = false }) {
  const [manualToggle, setManualToggle] = React.useState(null);
  const scrollRef = React.useRef(null);

  const isExpanded = manualToggle !== null ? manualToggle : streaming;

  React.useEffect(() => {
    if (streaming) setManualToggle(null);
  }, [streaming]);

  React.useEffect(() => {
    if (isExpanded && scrollRef.current) {
      scrollRef.current.scrollTop = scrollRef.current.scrollHeight;
    }
  }, [content, isExpanded]);

  if (!content) return null;
  return (
    <div style={{
      marginBottom: '10px',
      border: '1px solid var(--t08)',
      borderRadius: '8px',
      overflow: 'hidden',
      background: 'var(--surface-subtle)',
    }}>
      <div
        onClick={() => setManualToggle(prev => prev !== null ? !prev : !isExpanded)}
        style={{
          padding: '8px 14px',
          cursor: 'pointer',
          display: 'flex',
          alignItems: 'center',
          gap: '6px',
          fontSize: '13px',
          color: 'var(--t04)',
          userSelect: 'none',
        }}
      >
        <span style={{
          display: 'inline-block',
          transition: 'transform 0.2s',
          transform: isExpanded ? 'rotate(90deg)' : 'rotate(0deg)',
        }}>&#9654;</span>
        <span>{streaming ? '思考中...' : '思考过程'}</span>
        {!streaming && (
          <span style={{ fontSize: '11px', color: 'var(--t47)' }}>
            {isExpanded ? '点击收起' : '点击展开'}
          </span>
        )}
      </div>
      {isExpanded && (
        <div ref={scrollRef} style={{
          padding: '10px 14px',
          borderTop: '1px solid var(--t08)',
          fontSize: '13px',
          color: 'var(--t07)',
          lineHeight: '1.7',
          maxHeight: '400px',
          overflowY: 'auto',
          whiteSpace: 'pre-wrap',
          wordBreak: 'break-word',
        }}>
          {content}
        </div>
      )}
    </div>
  );
}

const { TextArea } = Input;
const { Text } = Typography;

// --- 样式配置 ---
const styles = {
  splitShell: {
    width: '100vw',
    height: '100vh',
    display: 'grid',
    gridTemplateColumns: 'minmax(720px, 1fr) minmax(520px, 1fr)',
    background: '#f5f7fb',
    overflow: 'hidden',
  },
  leftDemoPane: {
    minWidth: 0,
    height: '100vh',
    borderRight: '1px solid #d9e0ea',
    overflow: 'hidden',
  },
  externalPanel: {
    minWidth: 0,
    height: '100vh',
    display: 'flex',
    flexDirection: 'column',
    background: '#fff',
    overflow: 'hidden',
  },
  externalHeader: {
    height: '52px',
    padding: '0 18px',
    borderBottom: '1px solid #edf0f5',
    display: 'flex',
    alignItems: 'center',
    justifyContent: 'space-between',
    gap: '12px',
    flexShrink: 0,
    background: '#fff',
  },
  externalFrame: {
    width: '100%',
    flex: 1,
    minHeight: 0,
    border: 'none',
    background: '#fff',
  },
  externalLink: {
    color: '#1677ff',
    fontSize: '13px',
    textDecoration: 'none',
    whiteSpace: 'nowrap',
  },
  externalHeaderActions: {
    display: 'flex',
    alignItems: 'center',
    gap: '12px',
    flexShrink: 0,
  },
  comparePageLink: {
    display: 'block',
    margin: '-4px 16px 12px 16px',
    padding: '10px 16px',
    borderRadius: '12px',
    background: 'var(--brand-soft)',
    color: 'var(--brand-ink)',
    border: '1px solid var(--brand-line)',
    textDecoration: 'none',
    fontSize: '13px',
    fontWeight: 500,
    textAlign: 'center',
    flexShrink: 0,
  },
  layout: { height: '100%', background: 'transparent', display: 'flex', overflow: 'hidden' },
  sider: {
    background: 'transparent',
    height: '100%',
    display: 'flex',
    flexDirection: 'column',
    flexShrink: 0,
    overflow: 'hidden',
  },
  /** 与 med-trauma / med-mas `S.sidebarTop` 对齐 */
  sidebarTop: {
    display: 'flex',
    alignItems: 'center',
    justifyContent: 'space-between',
    gap: 8,
    padding: '14px 12px',
    borderBottom: '1px solid var(--t08)',
    height: 64,
    minHeight: 64,
    boxSizing: 'border-box',
    flexShrink: 0,
  },
  sidebarBrand: { display: 'flex', alignItems: 'center', gap: 10, minWidth: 0, flex: 1 },
  sidebarLogo: {
    width: 36,
    height: 36,
    borderRadius: 10,
    display: 'grid',
    placeItems: 'center',
    flexShrink: 0,
    overflow: 'hidden',
  },
  logoImg: {
    width: '100%',
    height: '100%',
    objectFit: 'cover',
    borderRadius: 10,
    display: 'block',
  },
  sidebarBrandText: { minWidth: 0, overflow: 'hidden' },
  sidebarBrandTitle: {
    fontSize: 14,
    fontWeight: 800,
    color: 'var(--t10)',
    letterSpacing: 0.3,
    lineHeight: 1.2,
    whiteSpace: 'nowrap',
    overflow: 'hidden',
    textOverflow: 'ellipsis',
  },
  sidebarBrandSub: {
    fontSize: 11,
    color: 'var(--t03)',
    marginTop: 2,
    lineHeight: 1.3,
    whiteSpace: 'nowrap',
    overflow: 'hidden',
    textOverflow: 'ellipsis',
  },
  sidebarToggle: {
    width: 30,
    height: 30,
    borderRadius: 8,
    border: '1px solid var(--t08)',
    background: 'var(--t11)',
    color: 'var(--t22)',
    cursor: 'pointer',
    fontSize: 16,
    lineHeight: 1,
    flexShrink: 0,
    display: 'grid',
    placeItems: 'center',
    padding: 0,
  },

  newChatBtn: {
    margin: '10px 16px 10px 16px',
    width: 'calc(100% - 32px)',
    height: '42px',
    borderRadius: 12,
    boxShadow: 'var(--shadow)',
    border: '1px solid var(--brand-line)',
    background: 'linear-gradient(135deg, var(--accent-teal), var(--accent))',
    color: 'var(--on-accent)',
    textAlign: 'left',
    paddingLeft: 16,
    display: 'flex',
    alignItems: 'center',
    gap: 10,
    cursor: 'pointer',
    flexShrink: 0,
  },
  newChatBtnCollapsed: {
    margin: '10px 10px 8px',
    width: 'calc(100% - 20px)',
    height: 40,
    justifyContent: 'center',
    paddingLeft: 0,
    borderRadius: 10,
  },

  gallery3dBtn: {
    margin: '0 16px 10px 16px',
    width: 'calc(100% - 32px)',
    height: 40,
    borderRadius: 12,
    border: '1px solid var(--t08)',
    background: 'var(--surface-action)',
    color: 'var(--t21)',
    textAlign: 'left',
    paddingLeft: 16,
    display: 'flex',
    alignItems: 'center',
    gap: 10,
    cursor: 'pointer',
    fontSize: 13.5,
    flexShrink: 0,
  },
  gallery3dBtnCollapsed: {
    margin: '0 10px 8px',
    width: 'calc(100% - 20px)',
    justifyContent: 'center',
    paddingLeft: 0,
  },

  listItem: {
    padding: '12px 14px',
    cursor: 'pointer',
    transition: 'all 0.2s',
    margin: '4px 10px',
    borderRadius: '10px',
    display: 'flex',
    flexDirection: 'column',
    alignItems: 'stretch',
    gap: '4px',
    fontSize: '14px',
    color: 'var(--t23)',
    border: '1px solid transparent',
  },

  // 右侧主内容区：占满剩余空间，列布局；对话台占满整页
  content: {
    display: 'flex',
    flexDirection: 'column',
    background: 'transparent',
    flex: 1,
    minWidth: 0,
    minHeight: 0,
    overflow: 'hidden',
  },
  // 单一滚动栏：消息 + 输入同栏占满整页，右侧拉条覆盖整页
  // 对话轨宽度：答案气泡与输入框同宽、同轴居中
  chatStage: {
    flex: 1,
    minHeight: 0,
    overflowY: 'auto',
    display: 'flex',
    flexDirection: 'column',
    alignItems: 'center',
    padding: '20px 20px 0',
  },
  chatColumn: {
    width: '100%',
    maxWidth: 720,
    minHeight: '100%',
    display: 'flex',
    flexDirection: 'column',
  },
  chatThread: {
    flex: '1 0 auto',
    width: '100%',
    display: 'flex',
    flexDirection: 'column',
  },
  emptyHeroWrap: {
    flex: 1,
    display: 'flex',
    alignItems: 'center',
    justifyContent: 'center',
    width: '100%',
    minHeight: 200,
    padding: '24px 12px 12px',
  },
  emptyHero: {
    textAlign: 'center',
    padding: '10px 12px 4px',
    width: '100%',
    display: 'flex',
    flexDirection: 'column',
    alignItems: 'center',
  },
  emptyHeroLogo: {
    width: 258,
    height: 64,
    marginBottom: 20,
    flexShrink: 0,
  },
  emptyHeroTitle: {
    margin: 0,
    fontSize: 30,
    fontWeight: 850,
    color: 'var(--t10)',
    lineHeight: 1.32,
    letterSpacing: 0.4,
  },
  emptyHeroAccent: {
    background: 'linear-gradient(135deg,var(--brand),var(--accent-teal))',
    WebkitBackgroundClip: 'text',
    WebkitTextFillColor: 'transparent',
    backgroundClip: 'text',
  },
  emptyHeroSub: {
    margin: '12px auto 0',
    maxWidth: 560,
    fontSize: 15,
    lineHeight: 1.72,
    color: 'var(--t23)',
    fontWeight: 500,
  },
  msgRow: {
    position: 'relative',
    width: '100%',
  },
  msgAvatar: {
    position: 'absolute',
    top: 4,
    flexShrink: 0,
    objectFit: 'cover',
  },
  msgAvatarAi: { left: -58 },
  msgAvatarUser: { right: -58 },
  // 输入槽：同栏 sticky 贴底，与答案同宽居中
  composerSlot: {
    position: 'sticky',
    bottom: 0,
    zIndex: 2,
    flexShrink: 0,
    marginTop: 'auto',
    width: '100%',
    padding: '8px 0 20px',
    display: 'flex',
    justifyContent: 'center',
  },
  
  inputWrapper: {
    width: '100%',
    background: 'var(--surface-input)',
    border: '1px solid var(--t08)', 
    borderRadius: '20px',         
    padding: '4px 16px 14px',
    boxShadow: 'var(--shadow)',
    display: 'flex', flexDirection: 'column',
    position: 'relative',
    transition: 'all 0.2s',
  },

  taskTabsBar: {
    display: 'flex',
    alignItems: 'center',
    gap: 8,
    padding: '6px 2px 8px',
    marginLeft: '-4px',
    marginRight: '-4px',
    borderBottom: '1px solid var(--t08)',
    marginBottom: '10px',
  },
  taskTabsScroll: {
    display: 'flex',
    alignItems: 'center',
    gap: '4px',
    overflowX: 'auto',
    flex: 1,
    minWidth: 0,
    paddingTop: 2,
  },
  composerCheck: {
    display: 'inline-flex',
    alignItems: 'center',
    gap: 4,
    fontSize: 12,
    color: 'var(--t22)',
    cursor: 'pointer',
    userSelect: 'none',
    whiteSpace: 'nowrap',
  },
  taskTab: {
    display: 'inline-flex',
    alignItems: 'center',
    gap: '6px',
    padding: '6px 14px',
    borderRadius: '14px',
    cursor: 'pointer',
    fontSize: '13px',
    color: 'var(--t04)',
    background: 'transparent',
    border: '1px solid transparent',
    transition: 'all 0.18s',
    whiteSpace: 'nowrap',
    userSelect: 'none',
  },
  taskTabActive: {
    color: 'var(--brand-ink)',
    background: 'var(--brand-soft)',
    border: '1px solid var(--brand-line)',
    fontWeight: 600,
  },
  taskTabDot: {
    width: '6px',
    height: '6px',
    borderRadius: '50%',
    background: 'var(--accent)',
  },
  
  // 拖拽激活时的样式
  inputWrapperActive: {
    borderColor: 'var(--brand)',
    background: 'var(--brand-soft)',
    boxShadow: '0 0 0 4px var(--brand-line)',
  },

  // 预览图容器
  previewArea: {
    display: 'flex',
    gap: '12px',
    marginBottom: '8px',
    flexWrap: 'wrap'
  },
  
  // 预览缩略图样式
  thumbnailWrapper: {
    position: 'relative',
    width: '64px',
    height: '64px',
    borderRadius: '8px',
    overflow: 'visible', // 允许删除按钮超出
    border: '1px solid var(--t08)'
  },
  thumbnail: {
    width: '100%',
    height: '100%',
    objectFit: 'cover',
    borderRadius: '8px'
  },
  removeBtn: {
    position: 'absolute',
    top: '-6px',
    right: '-6px',
    color: 'var(--t04)',
    background: 'var(--surface-card)',
    borderRadius: '50%',
    cursor: 'pointer',
    fontSize: '16px',
    zIndex: 10,
    boxShadow: '0 2px 4px rgba(0,0,0,0.1)'
  },

  textArea: {
    border: 'none',
    boxShadow: 'none', 
    background: 'transparent',
    padding: '0',
    fontSize: '16px',
    lineHeight: '1.5',
    resize: 'none',
    minHeight: '24px',
    marginBottom: '12px'
  },

  actionBar: {
    display: 'flex',
    justifyContent: 'space-between',
    alignItems: 'center'
  },

  actionTag: {
    display: 'inline-flex', alignItems: 'center', gap: '6px',
    color: 'var(--t22)', fontSize: '13px',
    padding: '6px 10px', borderRadius: '8px',
    cursor: 'pointer', fontWeight: 500,
    background: 'var(--t11)',
    border: '1px solid var(--t08)',
  },

  sendBtn: {
    width: '36px', height: '36px',
    borderRadius: '50%',
    background: 'linear-gradient(135deg, var(--accent-teal), var(--accent))', 
    color: 'var(--on-accent)',
    border: 'none',
    display: 'flex', alignItems: 'center', justifyContent: 'center',
    cursor: 'pointer',
    transition: 'opacity 0.2s',
    boxShadow: '0 4px 12px color-mix(in srgb, var(--accent) 35%, transparent)',
  },

  // 气泡样式（与输入框同宽：占满 720 对话轨）
  bubbleUser: { 
    background: 'var(--surface-card)', padding: '12px 18px', borderRadius: '18px',
    borderBottomRightRadius: '4px', width: '100%', maxWidth: '100%', boxSizing: 'border-box',
    color: 'var(--t07)', fontSize: '15px',
    border: '1px solid var(--brand-line)',
  },
  bubbleAi: { 
    background: 'var(--surface-card)', border: '1px solid var(--t08)',
    padding: '12px 18px', borderRadius: '18px', borderBottomLeftRadius: '4px', 
    width: '100%', maxWidth: '100%', boxSizing: 'border-box',
    color: 'var(--t07)', fontSize: '15px', lineHeight: '1.6',
    boxShadow: 'var(--shadow)',
  },
  chatImage: { maxHeight: '300px', maxWidth: '100%', borderRadius: '12px', border: '1px solid var(--t08)', marginBottom: '8px' },

  sidebarFooter: {
    flexShrink: 0,
    padding: '8px 10px 14px',
    borderTop: '1px solid var(--t08)',
    background: 'color-mix(in srgb, var(--glass) 88%, transparent)',
  },
};

const SIDEBAR_WIDTH_OPEN = 248;
const SIDEBAR_WIDTH_COLLAPSED = 68;

const App = () => {
  const [theme, setTheme] = useThemePreference();
  const [sidebarOpen, setSidebarOpen] = useState(() => (
    typeof window === 'undefined' ? true : window.innerWidth >= 1240
  ));
  const [sessions, setSessions] = useState([]);
  const [activeSessionId, setActiveSessionId] = useState(null);
  const [inputVal, setInputVal] = useState('');
  const [loading, setLoading] = useState(false);
  const [fileList, setFileList] = useState([]); // 存储上传的文件对象
  const [attachmentBatches, setAttachmentBatches] = useState([]); // 本轮多源资料解析批次
  const [isDragging, setIsDragging] = useState(false); // 拖拽状态
  const [availableModels, setAvailableModels] = useState([]); // 可用模型列表
  const availableModelsRef = useRef([]);
  const [selectedModel, setSelectedModel] = useState('G9-V-Med-0417-49000'); // 当前选择的模型
  const [useSystemPrompt, setUseSystemPrompt] = useState(true); // System Prompt 开关：默认开启证据化卡片 prompt
  const [enableThink, setEnableThink] = useState(false); // Think 模式开关
  const [enableRag, setEnableRag] = useState(readStoredRagMode); // 系统配置「RAG 模式」
  const [ragTopK] = useState(3);
  const [ragCorpus] = useState('war_trauma'); // 当前选中的 RAG 语料库
  const [, setRagCorpora] = useState([]); // 后端 /rag/corpora 返回的语料库列表
  const [taskModes, setTaskModes] = useState([]); // 后端 /task-modes 返回的模式列表
  const [taskMode, setTaskMode] = useState(DEFAULT_TASK_MODE); // 当前选中的任务模式
  const [systemPromptText, setSystemPromptText] = useState('');
  const [showSystemConfig, setShowSystemConfig] = useState(false);
  const [temperature, setTemperature] = useState(0.7);
  const [topP, setTopP] = useState(0.8);
  const [topK, setTopK] = useState(20);
  const [minP, setMinP] = useState(0.0);
  const [presencePenalty, setPresencePenalty] = useState(1.5);
  const [frequencyPenalty, setFrequencyPenalty] = useState(0.0);
  const [repetitionPenalty, setRepetitionPenalty] = useState(1.0);
  const [maxTokens, setMaxTokens] = useState(FALLBACK_MAX_TOKENS);
  const [stoppingThink, setStoppingThink] = useState(false);
  const [modelLoading, setModelLoading] = useState(false);
  const [translationCache, setTranslationCache] = useState({});
  const [showTableWorkspace, setShowTableWorkspace] = useState(false); // 表格电子化工作台
  const [tableInitialDocId, setTableInitialDocId] = useState(null); // 深链 ?view=sheets&doc=xxx
  const [showGallery3D, setShowGallery3D] = useState(false); // 3D 影像画廊
  // 多源输入 → openMedMasApp() 跳转 apps/med-mas（不再内嵌）
  const [batch3d, setBatch3d] = useState([]); // 本轮对话的 3D 影像批次（聊天顶部幻灯片）
  const [show3dPicker, setShow3dPicker] = useState(false); // 3D 影像选择器
  const [viewer3dCase, setViewer3dCase] = useState(null); // 点击幻灯片卡片放大的病例

  const currentSession = sessions.find(s => s.id === activeSessionId) || sessions[0] || { msgs: [] };
  const selectedModelInfo = availableModels.find(m => m.name === selectedModel);
  const attachmentParsing = attachmentBatches.some(
    batch => batch.phase === 'uploading' || batch.phase === 'parsing'
  );
  const readyAttachmentBatches = attachmentBatches.filter(
    batch => (
      batch.phase === 'ready'
      && batch.batch_id
      && (batch.artifacts || []).some(artifact => (
        artifact.included !== false
        && !['failed', 'error', 'invalid'].includes(String(artifact.status || '').toLowerCase())
      ))
    )
  );
  const hasSelectedVolume = batch3d.some(item => item?.vid);
  const composerCanSend = !modelLoading
    && !attachmentParsing
    && Boolean(
      inputVal.trim()
      || fileList.length > 0
      || hasSelectedVolume
      || readyAttachmentBatches.length > 0
    );
  const chatContainerRef = useRef(null);
  const textAreaRef = useRef(null);
  const abortControllerRef = useRef(null);
  const modelPollRef = useRef(null);

  // useEffect(() => {
  //   if (chatContainerRef.current) {
  //     chatContainerRef.current.scrollTop = chatContainerRef.current.scrollHeight;
  //   }
  // }, [currentSession.msgs, activeSessionId]);

  // --- 初始化加载 ---
  useEffect(() => {
    fetchSessions();
    fetchAvailableModels();
    fetchSystemPrompt();
    fetchTaskModes();
    fetchRagCorpora();
    // 深链支持：?view=sheets[&doc=xxx] 直接进入表格电子化工作台
    try {
      const sp = new URLSearchParams(window.location.search);
      if (sp.get('view') === 'sheets') {
        setTableInitialDocId(sp.get('doc') || null);
        setShowTableWorkspace(true);
      }
      if (sp.get('view') === 'gallery3d' && !STABLE_DEMO) {
        setShowGallery3D(true);
      }
      if (sp.get('view') === 'war-trauma') {
        openWarTraumaApp();
        return;
      }
      if (sp.get('view') === 'diagnosis') {
        if (ENABLE_MED_MAS) {
          openMedMasApp();
          return;
        }
      }
    } catch {
      // 忽略无效的页面查询参数，继续加载默认对话页。
    }
    // 初始化请求与深链处理只需在首次挂载时执行。
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  const FALLBACK_TASK_MODES = [
    { id: 'general', label: '健康问答', description: '通用文字健康咨询', default_enable_rag: false },
    { id: 'war_trauma_diag', label: '战创伤诊断', description: '战创伤创面/影像伤情判读与救治处置建议', default_enable_rag: false },
    { id: 'report', label: '报告解读', description: '影像/报告结构化解读', default_enable_rag: false },
    { id: 'drug', label: '药盒识别', description: '药品包装识别与用药要点', default_enable_rag: false },
    { id: 'deep_search', label: '深度搜索', description: '检索证据 + 文献回指', default_enable_rag: true },
    { id: 'table_digitize', label: '表格电子化', description: '上传表格图片，OCR 为可编辑电子表格', default_enable_rag: false, kind: 'table' },
  ];

  // 过滤掉不应在当前入口暴露的任务模式：
  // - 稳定版：只保留 STABLE_TASK_IDS（普通：健康问答+战创伤；军版 WAR_TRAUMA_ONLY：仅战创伤）
  // - 完整版：透传后端任务列表（含深度搜索）；RAG 由系统配置「RAG 模式」控制
  const filterAvailableTaskModes = (modes) => {
    if (!Array.isArray(modes)) return [];
    if (STABLE_DEMO) {
      // 稳定版：按白名单固定顺序取任务；后端未注册的用前端 fallback 补
      return STABLE_TASK_IDS
        .map(id => modes.find(m => m.id === id) || FALLBACK_TASK_MODES.find(m => m.id === id))
        .filter(Boolean);
    }
    return modes;
  };

  const fetchTaskModes = async () => {
    try {
      const res = await axios.get(`${API_BASE}/task-modes`);
      const modes = Array.isArray(res.data?.modes) ? res.data.modes : null;
      if (modes && modes.length > 0) {
        setTaskModes(filterAvailableTaskModes(modes));
        return;
      }
    } catch (e) {
      console.error('加载任务模式失败，使用前端 fallback', e);
    }
    setTaskModes(filterAvailableTaskModes(FALLBACK_TASK_MODES));
  };

  const FALLBACK_RAG_CORPORA = [
    { id: 'war_trauma', label: '战创伤教材', description: '《中华战创伤学》第 1-11 卷结构化正文', ready: true, default_top_k: 3 },
    { id: 'general_med', label: '通用医学知识库', description: '建设中，暂不可用', ready: false, default_top_k: 3 },
  ];

  const fetchRagCorpora = async () => {
    try {
      const res = await axios.get(`${API_BASE}/rag/corpora`);
      const list = Array.isArray(res.data?.corpora) ? res.data.corpora : null;
      if (list && list.length) { setRagCorpora(list); return; }
    } catch (e) {
      console.error('加载语料库列表失败，使用 fallback', e);
    }
    setRagCorpora(FALLBACK_RAG_CORPORA);
  };

  const persistEnableRag = (checked) => {
    setEnableRag(checked);
    try {
      localStorage.setItem(RAG_MODE_STORAGE_KEY, checked ? '1' : '0');
    } catch {
      // ignore quota / privacy mode
    }
  };

  // 切换任务模式：深度搜索等任务默认建议开启 RAG；刷新边栏 System Prompt
  const handleTaskModeChange = (modeId) => {
    setTaskMode(modeId);
    const meta = taskModes.find(m => m.id === modeId);
    if (meta?.default_enable_rag) {
      persistEnableRag(true);
    }
    fetchSystemPrompt(modeId);
  };

  const getTranslationKey = (sessionId, index, role) => `${sessionId}:${index}:${role}`;

  const renderInlineTranslation = (sessionId, index, role, text, existingTranslation = null) => {
    if (!looksEnglishForTranslation(text)) return null;
    const key = getTranslationKey(sessionId, index, role);
    const translated = existingTranslation || translationCache[key];
    if (!translated) return null;

    return (
      <div className="report-markdown" style={{
        marginTop: '8px',
        padding: '10px 12px',
        background: '#f7faff',
        border: '1px solid #dbeafe',
        borderRadius: '10px',
        fontSize: '14px',
      }}>
        <div style={{ fontSize: '11px', color: '#7ba0d4', marginBottom: '4px', fontWeight: 500 }}>中文翻译</div>
        <ReactMarkdown
          remarkPlugins={[remarkGfm]}
          components={{
            h1: (props) => <h1 style={{ margin: '12px 0 6px 0', fontWeight: 700, fontSize: '20px', borderBottom: '1px solid #dbeafe', paddingBottom: '4px' }} {...markdownElementProps(props)} />,
            h2: (props) => <h2 style={{ margin: '10px 0 4px 0', fontWeight: 700, fontSize: '17px' }} {...markdownElementProps(props)} />,
            h3: (props) => <h3 style={{ margin: '8px 0 4px 0', fontWeight: 600, fontSize: '15px' }} {...markdownElementProps(props)} />,
            strong: (props) => <strong style={{ fontWeight: 600 }} {...markdownElementProps(props)} />,
            p: (props) => <p style={{ margin: '4px 0', lineHeight: '1.75' }} {...markdownElementProps(props)} />,
            ul: (props) => <ul style={{ margin: '4px 0', paddingLeft: '1.5em' }} {...markdownElementProps(props)} />,
            ol: (props) => <ol style={{ margin: '4px 0', paddingLeft: '1.5em' }} {...markdownElementProps(props)} />,
            li: (props) => <li style={{ margin: '2px 0', lineHeight: '1.7' }} {...markdownElementProps(props)} />,
            hr: (props) => <hr style={{ border: 'none', borderTop: '1px solid #dbeafe', margin: '8px 0' }} {...markdownElementProps(props)} />,
          blockquote: (props) => <blockquote style={{ margin: '6px 0', paddingLeft: '10px', borderLeft: '3px solid var(--brand-line)', color: 'var(--t22)' }} {...markdownElementProps(props)} />,
            code: (props) => props.inline
              ? <code style={{ background: '#e8f0fe', padding: '1px 5px', borderRadius: '3px', fontSize: '0.9em' }} {...markdownElementProps(props, true)} />
              : <code style={{ display: 'block', background: '#e8f0fe', padding: '8px 12px', borderRadius: '4px', fontSize: '0.9em', overflowX: 'auto', lineHeight: '1.5', margin: '6px 0' }} {...markdownElementProps(props, true)} />,
            table: (props) => <div style={{ overflowX: 'auto', margin: '6px 0' }}><table style={{ borderCollapse: 'collapse', width: '100%', fontSize: '13px' }} {...markdownElementProps(props)} /></div>,
            th: (props) => <th style={{ border: '1px solid #dbeafe', padding: '6px 10px', background: '#eef4ff', fontWeight: 600, textAlign: 'left' }} {...markdownElementProps(props)} />,
            td: (props) => <td style={{ border: '1px solid #dbeafe', padding: '6px 10px' }} {...markdownElementProps(props)} />,
          }}
        >
          {fixCJKBoldParsing(optimizeBlankLines(formatCardHeaders(replaceBoxedWithBold(translated))))}
        </ReactMarkdown>
      </div>
    );
  };

  useEffect(() => {
    if (!activeSessionId || !currentSession?.msgs?.length) return;
    const seedCache = {};
    currentSession.msgs.forEach((msg, idx) => {
      if (!msg.translation) return;
      const key = getTranslationKey(activeSessionId, idx, msg.role);
      seedCache[key] = msg.translation;
    });
    if (Object.keys(seedCache).length > 0) {
      setTranslationCache(prev => ({ ...prev, ...seedCache }));
    }
  }, [activeSessionId, currentSession?.msgs]);

  const getModelSamplingPreset = (modelInfo, thinkEnabled) => {
    const fallbackPreset = thinkEnabled ? FALLBACK_THINK_PRESET : FALLBACK_INSTRUCT_PRESET;
    const backendPreset = thinkEnabled
      ? (modelInfo?.recommended_params_think || {})
      : (modelInfo?.recommended_params_instruct || {});
    const merged = { ...fallbackPreset, ...backendPreset };
    // 前端默认 Max Tokens 固定 128K（不跟随模型 recommended，避免被 4096 等覆盖）
    return {
      ...merged,
      max_tokens: FALLBACK_MAX_TOKENS,
    };
  };

  const applyModelSamplingPreset = (modelInfo, thinkEnabled) => {
    const preset = getModelSamplingPreset(modelInfo, thinkEnabled);
    setTemperature(safeNumber(preset.temperature, FALLBACK_INSTRUCT_PRESET.temperature));
    setTopP(safeNumber(preset.top_p, FALLBACK_INSTRUCT_PRESET.top_p));
    setTopK(Math.max(1, Math.floor(safeNumber(preset.top_k, FALLBACK_INSTRUCT_PRESET.top_k))));
    setMinP(Math.max(0, safeNumber(preset.min_p, 0.0)));
    setPresencePenalty(safeNumber(preset.presence_penalty, FALLBACK_INSTRUCT_PRESET.presence_penalty));
    setFrequencyPenalty(safeNumber(preset.frequency_penalty, FALLBACK_INSTRUCT_PRESET.frequency_penalty));
    setRepetitionPenalty(safeNumber(preset.repetition_penalty, FALLBACK_INSTRUCT_PRESET.repetition_penalty));
    setMaxTokens(Math.max(64, Math.floor(safeNumber(preset.max_tokens, FALLBACK_MAX_TOKENS))));
  };

  const handleThinkChange = (enabled) => {
    const nextEnabled = Boolean(enabled && selectedModelInfo?.supports_think);
    setEnableThink(nextEnabled);
    applyModelSamplingPreset(selectedModelInfo, nextEnabled);
  };

  const handleSamplingParamChange = (key, value) => {
    switch (key) {
      case 'temperature': setTemperature(value); break;
      case 'topP': setTopP(value); break;
      case 'topK': setTopK(Math.max(1, Math.floor(value))); break;
      case 'minP': setMinP(value); break;
      case 'presencePenalty': setPresencePenalty(value); break;
      case 'frequencyPenalty': setFrequencyPenalty(value); break;
      case 'repetitionPenalty': setRepetitionPenalty(value); break;
      case 'maxTokens': setMaxTokens(Math.max(64, Math.floor(value))); break;
      default: break;
    }
  };

  const handleRestoreModelDefaults = () => {
    applyModelSamplingPreset(
      selectedModelInfo,
      Boolean(enableThink && selectedModelInfo?.supports_think),
    );
  };

  // 初始化 activeSessionId
  // useEffect(() => {
  //   if (sessions.length > 0 && !activeSessionId) {
  //     setActiveSessionId(sessions[0].id);
  //   }
  // }, [sessions, activeSessionId]);

  const fetchSystemPrompt = async (modeId) => {
    const mode = modeId || taskMode || DEFAULT_TASK_MODE;
    try {
      const res = await axios.get(`${API_BASE}/system-prompt`, { params: { task_mode: mode } });
      if (res.data && res.data.prompt != null) {
        setSystemPromptText(res.data.prompt);
      }
    } catch (e) {
      console.error("加载 System Prompt 失败", e);
    }
  };

  const openSystemConfig = async () => {
    await fetchSystemPrompt(taskMode);
    setShowSystemConfig(true);
  };

  const saveSystemPrompt = async () => {
    try {
      const formData = new URLSearchParams();
      formData.append('prompt', systemPromptText);
      // 按当前任务模式保存为该任务的完整生效 SP（避免只改基础 SP 却丢任务追加）
      if (taskMode) formData.append('task_mode', taskMode);
      await axios.put(`${API_BASE}/system-prompt`, formData);
      message.success(`System Prompt 已保存（任务：${taskModes.find(m => m.id === taskMode)?.label || taskMode}）`);
    } catch (e) {
      console.error("保存 System Prompt 失败", e);
      message.error('保存失败，请检查后端连接');
    }
  };

  const preloadModel = async (modelName) => {
    setModelLoading(true);
    try {
      const formData = new URLSearchParams();
      formData.append('model', modelName);
      const res = await axios.post(`${API_BASE}/models/load`, formData);
      if (res.data.status === 'ready') {
        setModelLoading(false);
        return;
      }
      if (modelPollRef.current) clearInterval(modelPollRef.current);
      modelPollRef.current = setInterval(async () => {
        try {
          const st = await axios.get(`${API_BASE}/vllm/status`);
          if (!st.data.loading && st.data.current_model === modelName) {
            setModelLoading(false);
            clearInterval(modelPollRef.current);
            modelPollRef.current = null;
          }
          if (st.data.error) {
            setModelLoading(false);
            clearInterval(modelPollRef.current);
            modelPollRef.current = null;
            message.error('模型加载失败: ' + st.data.error);
          }
        } catch {
          // 轮询期间的瞬时请求错误交由下一轮重试。
        }
      }, 3000);
    } catch {
      setModelLoading(false);
    }
  };

  const handleModelSelect = async (modelName) => {
    const modelInfo = availableModelsRef.current.find((model) => model.name === modelName);
    if (!modelInfo) {
      message.error('未找到所选模型配置');
      return;
    }
    setSelectedModel(modelName);
    setEnableThink(false);
    applyModelSamplingPreset(modelInfo, false);
    await preloadModel(modelName);
  };

  useEffect(() => {
    return () => { if (modelPollRef.current) clearInterval(modelPollRef.current); };
  }, []);

  // 获取可用模型列表（从后端 GET /models；失败时用备用列表并提示）
  const fetchAvailableModels = async () => {
    const apiHost = `${API_BASE}/models`;
    const hadAvailableModels = availableModelsRef.current.length > 0;
    try {
      const res = await axios.get(apiHost);
      if (res.data && res.data.models && res.data.models.length > 0) {
        const models = res.data.models
          .map((m) => ({
            ...m,
            display_name: m.display_name || MODEL_NAME_ALIAS[m.name] || m.name,
          }));
        if (models.length === 0) {
          throw new Error('No visible models');
        }
        availableModelsRef.current = models;
        setAvailableModels(models);
        const dm = res.data.default_model;
        const names = models.map((m) => m.name);
        // 默认优先远程 122B（node47:8000，不占本机 GPU，启动秒级就绪）；后端 default_model / 列表首项兜底
        const REMOTE_122B = 'Qwen3.5-122B-A10B-stage3-16k-ckpt212';
        const preferredDefault = REMOTE_122B;
        const defaultPick = names.includes(preferredDefault)
          ? preferredDefault
          : (dm && names.includes(dm) ? dm : models[0].name);
        const pick = hadAvailableModels && names.includes(selectedModel)
          ? selectedModel
          : defaultPick;
        if (!hadAvailableModels || pick !== selectedModel) {
          await handleModelSelect(pick);
        } else if (!models.find((model) => model.name === pick)?.supports_think) {
          setEnableThink(false);
        }
        return;
      }
    } catch (e) {
      console.error("加载模型列表失败", e);
      message.warning(`模型列表加载失败，请确认后端已启动（${API_BASE}）。当前显示备用列表。`);
    }
    // 备用列表：与 model_config.py 中注册的模型保持一致，仅在后端不可用时显示
    const fallbackModelBase = {
      supports_think: true,
      default_think: false,
      recommended_params_instruct: FALLBACK_INSTRUCT_PRESET,
      recommended_params_think: FALLBACK_THINK_PRESET,
      recommended_max_tokens: FALLBACK_MAX_TOKENS,
      recommended_max_tokens_think: FALLBACK_MAX_TOKENS_THINK,
      benchmark_max_tokens: 81920,
    };
    const fallbackModels = [
      { ...fallbackModelBase, name: 'G9-V-Med-0417-49000', display_name: 'G9-V-Med' },
      { ...fallbackModelBase, name: '0516-13000', display_name: 'G9-V-Med' },
      { ...fallbackModelBase, name: '9B-burn-continue', display_name: 'G9-V-Med' },
      { ...fallbackModelBase, name: 'Burn-4B', display_name: 'G9-V-Med' },
      { ...fallbackModelBase, name: 'Qwen3.5-9B', display_name: 'G9-V-Med' },
      { ...fallbackModelBase, name: 'Qwen3.5-122B-A10B-stage3-16k-ckpt212', display_name: 'G9-V-Med', recommended_max_tokens: 4096, recommended_max_tokens_think: 4096 },
    ];
    availableModelsRef.current = fallbackModels;
    setAvailableModels(fallbackModels);
    const firstModel = fallbackModels.find((m) => m.name === 'Qwen3.5-122B-A10B-stage3-16k-ckpt212') || fallbackModels[0];
    const pick = hadAvailableModels && fallbackModels.some((model) => model.name === selectedModel)
      ? selectedModel
      : firstModel.name;
    if (!hadAvailableModels || pick !== selectedModel) {
      await handleModelSelect(pick);
    }
  };

  const fetchSessions = async () => {
    try {
      const apiHost = `${API_BASE}/sessions`;
      const res = await axios.get(apiHost);
      const rawData = Array.isArray(res.data) ? res.data : [];
      const data = rawData.filter((s) => isDemoSession(s) || isChatSession(s));
      
      if (data && Array.isArray(data) && data.length > 0) {
        setSessions(prev => {
          const prevMap = {};
          prev.forEach(s => { prevMap[s.id] = s; });
          return data.map(s => ({
            ...s,
            msgs: prevMap[s.id]?.msgs || s.msgs || [],
            first_model: prevMap[s.id]?.first_model ?? s.first_model,
          }));
        });
        if (!activeSessionId || !data.some((s) => s.id === activeSessionId)) {
          setActiveSessionId(data[0].id);
          setAttachmentBatches([]);
          fetchHistory(data[0].id);
        }
      } else {
        setSessions([]);
        setActiveSessionId(null);
      }
    } catch (e) {
      console.error("加载历史失败", e);
      setSessions([]);
      setActiveSessionId(null);
    }
  };

  // 从消息列表里取第一条带 model 的消息，用于侧栏展示
  const getFirstModelFromMsgs = (msgs) => {
    if (!msgs || !msgs.length) return null;
    const first = msgs.find((m) => m.model);
    return first ? first.model : null;
  };

  // 加载具体消息（支持渐进式加载：先缩略图，后高清图）
  const fetchHistory = async (sessId) => {
    try {
      const apiBase = `${API_BASE}/history/${sessId}`;

      // --- 第一步：先请求缩略图 (极速响应) ---
      const resThumb = await axios.get(`${apiBase}?thumb=true`);
      const msgsThumb = resThumb.data || [];
      
      // 获取第一条消息的模型名称用于侧栏显示
      const firstModel = getFirstModelFromMsgs(msgsThumb);

      // 立即更新 UI，让用户先看到东西
      setSessions(prev => prev.map(s =>
        s.id === sessId ? { 
          ...s, 
          msgs: msgsThumb, 
          first_model: s.first_model != null ? s.first_model : firstModel 
        } : s
      ));

      // --- 第二步：静默请求高清图 (后台进行) ---
      // 只有当消息里包含图片时，才需要去加载高清版本，节省流量
      const hasImage = msgsThumb.some(m => (m.images && m.images.length > 0) || m.image);
      
      if (hasImage) {
        // 使用 .then() 异步处理，不阻塞当前的函数执行
        axios.get(`${apiBase}?thumb=false`).then(resHD => {
          const msgsHD = resHD.data || [];
          
          // 再次更新状态，替换为高清图
          // 注意：这里要做个判断，防止用户已经切到别的会话去了，还在更新旧会话的 UI (虽不报错但没必要)
          setSessions(prev => prev.map(s => {
            if (s.id === sessId) {
              return {
                ...s,
                msgs: msgsHD, // 替换为高清消息列表
                first_model: s.first_model != null ? s.first_model : getFirstModelFromMsgs(msgsHD)
              };
            }
            return s;
          }));
        }).catch(err => {
          console.warn("高清图加载失败，保留缩略图显示", err);
        });
      }

    } catch (e) {
      console.error("加载消息失败", e);
    }
  };


  // --- 核心逻辑 ---

  const handleNewChat = () => {
    if (activeSessionId && currentSession && currentSession.msgs.length === 0 && isChatSession(currentSession)) return;
    const newId = uuidv4();
    setSessions([{ id: newId, title: `${CHAT_SESSION_PREFIX} 新对话`, msgs: [] }, ...sessions]);
    setActiveSessionId(newId);
    setFileList([]);
    setAttachmentBatches([]);
    if(textAreaRef.current) textAreaRef.current.focus();
  };

  const handleSend = async () => {
    if (!activeSessionId) {
      message.warning('请先新建对话');
      return;
    }
    if (attachmentParsing) {
      message.warning('多源资料仍在上传或解析，请等待完成后再发送');
      return;
    }
    const volumeIdsToSend = batch3d.filter(item => item?.vid).map(item => item.vid);
    const attachmentBatchIds = readyAttachmentBatches.map(batch => batch.batch_id);
    const promptToSend = inputVal.trim()
      || (volumeIdsToSend.length > 0
        ? '请分析这份3D医学影像'
        : (attachmentBatchIds.length > 0 ? '请结合本轮多源资料进行分析' : ''));
    if (!promptToSend && fileList.length === 0) return;

    // 复制当前的文件列表，用于本次请求；之后立即清空预览
    const filesToSend = [...fileList];
    const attachmentsToDisplay = readyAttachmentBatches.map(batch => ({
      batch_id: batch.batch_id,
      artifacts: (batch.artifacts || []).map(artifact => ({
        artifact_id: artifact.artifact_id,
        filename: artifact.filename,
        relative_path: artifact.relative_path,
        kind: artifact.kind,
        subtype: artifact.subtype,
        preview_kind: artifact.preview_kind,
        preview_url: artifact.preview_url,
        metadata: artifact.metadata,
        status: artifact.status,
        included: artifact.included,
        byte_size: artifact.byte_size,
        warnings: artifact.warnings,
        model_image_count: artifact.model_image_count,
      })),
    }));

    const userMsg = {
      role: 'user',
      content: promptToSend,
      model: selectedModel,
      enable_rag: enableRag,
      // 遍历 fileList，为每张图生成预览 URL（优先已有 thumbUrl，便于再次「复用输入」）
      images: filesToSend.map(f => {
        if (f.thumbUrl) return f.thumbUrl;
        if (f.url && typeof f.url === 'string' && !f.url.startsWith('http')) return f.url;
        if (f.originFileObj) return URL.createObjectURL(f.originFileObj);
        return null;
      }).filter(Boolean),
      attachments: attachmentsToDisplay,
    };

    const isFirstTurn = currentSession.msgs.length === 0;

    setSessions(prev => prev.map(s => {
      if (s.id === activeSessionId) {
        const isFirstMsg = s.msgs.length === 0;
        const newTitle = isFirstMsg ? `${CHAT_SESSION_PREFIX} ${promptToSend.slice(0, 10) || "图片对话"}` : s.title;
        return { ...s, title: newTitle, msgs: [...s.msgs, userMsg] };
      }
      return s;
    }));

    setInputVal('');
    // 立即清空输入框下方的图片预览
    setFileList([]);
    setLoading(true);

    const formData = new FormData();
    formData.append('prompt', promptToSend || '请分析图片'); 
    formData.append('session_id', activeSessionId);
    formData.append('model', selectedModel);
    formData.append('stream', 'true');
    formData.append('temperature', String(temperature));
    formData.append('top_p', String(topP));
    formData.append('top_k', String(topK));
    formData.append('min_p', String(minP));
    formData.append('presence_penalty', String(presencePenalty));
    formData.append('frequency_penalty', String(frequencyPenalty));
    formData.append('repetition_penalty', String(repetitionPenalty));
    formData.append('max_tokens', String(maxTokens));
    formData.append('use_system_prompt', useSystemPrompt ? 'true' : 'false');
    const thinkEnabled = enableThink && (selectedModelInfo?.supports_think ?? false);
    formData.append('enable_think', thinkEnabled ? 'true' : 'false');
    const ragEnabled = !!enableRag;
    formData.append('enable_rag', ragEnabled ? 'true' : 'false');
    formData.append('rag_top_k', String(ragTopK));
    formData.append('rag_corpus', ragCorpus);
    formData.append('seed', '42');
    formData.append('task_mode', taskMode || DEFAULT_TASK_MODE);
    if (volumeIdsToSend.length > 0) {
      formData.append('volume_vids', JSON.stringify(volumeIdsToSend));
    }
    if (attachmentBatchIds.length > 0) {
      formData.append('attachment_batch_ids', JSON.stringify(attachmentBatchIds));
    }
    filesToSend.forEach((file) => {
        if (file?.originFileObj) {
          formData.append('image', file.originFileObj);
        }
    });

    const aiMsgInit = {
      role: 'assistant',
      content: '',
      model: selectedModel,
      isStreaming: true,
      use_system_prompt: useSystemPrompt,
      enable_think: thinkEnabled,
      enable_rag: ragEnabled,
      task_mode: taskMode || DEFAULT_TASK_MODE,
      rag_sources: [],
    };
    setSessions(prev => prev.map(s =>
      s.id === activeSessionId ? { ...s, msgs: [...s.msgs, aiMsgInit] } : s
    ));

    const controller = new AbortController();
    abortControllerRef.current = controller;

    try {
      const apiHost = `${API_BASE}/chat`;
      const response = await fetch(apiHost, { method: 'POST', body: formData, signal: controller.signal });

      if (!response.ok) {
        const errText = await response.text();
        throw new Error(errText || response.statusText);
      }

      const reader = response.body.getReader();
      const decoder = new TextDecoder();
      let fullContent = '';
      let buffer = '';

      while (true) {
        const { done, value } = await reader.read();
        if (done) break;
        buffer += decoder.decode(value, { stream: true });

        const lines = buffer.split('\n');
        buffer = lines.pop();

        for (const line of lines) {
          if (!line.startsWith('data: ')) continue;
          const payload = line.slice(6);
          if (payload === '[DONE]') continue;
          try {
            const parsed = JSON.parse(payload);
            if (parsed.error) { message.error(`推理错误: ${parsed.error}`); continue; }
            if (parsed.rag_sources !== undefined) {
              setSessions(prev => prev.map(s => {
                if (s.id !== activeSessionId) return s;
                const msgs = [...s.msgs];
                msgs[msgs.length - 1] = { ...msgs[msgs.length - 1], rag_sources: parsed.rag_sources || [] };
                return { ...s, msgs };
              }));
              continue;
            }
            if (parsed.token !== undefined) {
              fullContent += parsed.token;
              setSessions(prev => prev.map(s => {
                if (s.id !== activeSessionId) return s;
                const msgs = [...s.msgs];
                msgs[msgs.length - 1] = { ...msgs[msgs.length - 1], content: fullContent };
                return { ...s, msgs };
              }));
            }
          } catch {
            // 忽略单条格式异常的流式事件，继续处理后续事件。
          }
        }
      }

      setSessions(prev => prev.map(s => {
        if (s.id !== activeSessionId) return s;
        const msgs = [...s.msgs];
        msgs[msgs.length - 1] = { ...msgs[msgs.length - 1], content: fullContent, isStreaming: false };
        return { ...s, msgs };
      }));
      setAttachmentBatches([]);

      if (isFirstTurn) {
        try {
          const visibleTitle = `${CHAT_SESSION_PREFIX} ${promptToSend.slice(0, 10) || "图片对话"}`;
          const renameForm = new FormData();
          renameForm.append('new_title', visibleTitle);
          await axios.put(`${API_BASE}/session/${activeSessionId}/rename`, renameForm);
        } catch (e) {
          console.warn('首轮会话重命名失败', e);
        }
        setTimeout(() => { fetchSessions(); }, 1200);
      }
    } catch (error) {
      if (error.name === 'AbortError') {
        setSessions(prev => prev.map(s => {
          if (s.id !== activeSessionId) return s;
          const msgs = [...s.msgs];
          const lastMsg = msgs[msgs.length - 1];
          if (lastMsg && lastMsg.isStreaming) {
            msgs[msgs.length - 1] = { ...lastMsg, isStreaming: false };
          }
          return { ...s, msgs };
        }));
      } else {
        console.error('[ERROR] 请求失败:', error);
        message.error(`请求失败: ${error.message}`);
        setSessions(prev => prev.map(s => {
          if (s.id !== activeSessionId) return s;
          const msgs = s.msgs.filter(m => !(m.role === 'assistant' && m.isStreaming && !m.content));
          return { ...s, msgs };
        }));
      }
    } finally {
      abortControllerRef.current = null;
      setLoading(false);
      setStoppingThink(false);
    }
  };

  const handleStopGeneration = async () => {
    if (abortControllerRef.current) {
      abortControllerRef.current.abort();
    }
    if (activeSessionId) {
      try {
        await axios.post(`${API_BASE}/chat/stop/${activeSessionId}`);
      } catch {
        // 终止请求为尽力而为，本地 AbortController 已先行停止响应。
      }
    }
  };

  const handleStopThink = async () => {
    if (!activeSessionId || stoppingThink) return;
    setStoppingThink(true);
    try {
      await axios.post(`${API_BASE}/chat/stop-think/${activeSessionId}`);
    } catch (e) {
      console.error('Stop think failed:', e);
    }
  };

  const isThinkingPhase = loading && (() => {
    const msgs = currentSession.msgs || [];
    if (msgs.length === 0) return false;
    const lastMsg = msgs[msgs.length - 1];
    if (lastMsg.role !== 'assistant' || !lastMsg.isStreaming) return false;
    if (!lastMsg.enable_think) return false;
    const text = lastMsg.content || '';
    // 尚未出现 </think>：标准 <think> 未闭合，或远端无开标签仍在思考段
    return !text.includes('</think>');
  })();

  const handleReuseInput = async (msg) => {
    setInputVal(msg.content || '');
    const imgs = (msg.images && msg.images.length > 0)
      ? msg.images
      : (msg.image ? [msg.image] : []);
    if (imgs.length === 0) {
      setFileList([]);
      if (textAreaRef.current) textAreaRef.current.focus();
      return;
    }
    const newFiles = [];
    for (let i = 0; i < imgs.length; i++) {
      const src = imgs[i];
      if (!src || typeof src !== 'string') continue;
      try {
        // 当前会话预览用 blob:，历史回放用 data:（缩略图），都要能复用
        if (!(src.startsWith('data:') || src.startsWith('blob:') || src.startsWith('http'))) {
          continue;
        }
        const res = await fetch(src);
        const blob = await res.blob();
        if (!blob || blob.size === 0) {
          console.warn('图片复用失败: empty blob', i);
          continue;
        }
        const mime = blob.type || 'image/jpeg';
        const ext = (mime.split('/')[1] || 'jpg').replace('jpeg', 'jpg');
        const file = new File([blob], `reuse-image-${i}.${ext}`, { type: mime });
        const preview = URL.createObjectURL(file);
        newFiles.push({
          uid: `reuse-${uuidv4()}`,
          name: file.name,
          status: 'done',
          originFileObj: file,
          thumbUrl: preview,
          url: preview,
        });
      } catch (err) {
        console.warn('图片复用失败:', err);
      }
    }
    setFileList(newFiles);
    if (newFiles.length < imgs.length) {
      message.warning(`仅成功复用 ${newFiles.length}/${imgs.length} 张图片`);
    }
    if (textAreaRef.current) textAreaRef.current.focus();
  };

  const handleDeleteSession = (e, id) => {
    e.stopPropagation();
    Modal.confirm({
      title: '确认删除',
      onOk: async () => {
        try {
          await axios.delete(`${API_BASE}/session/${id}`);
          // ... 原有的前端删除逻辑 ...
           const newSessions = sessions.filter(s => s.id !== id);
           setSessions(newSessions);
           if (id === activeSessionId && newSessions.length > 0) {
               setActiveSessionId(newSessions[0].id);
               setAttachmentBatches([]);
               fetchHistory(newSessions[0].id);
           } else if (newSessions.length === 0) {
               handleNewChat();
           }
        } catch { message.error('删除失败'); }
      }
    });
  };

  const handleRenameSession = (e, session) => {
    e.stopPropagation(); // 阻止冒泡，防止触发点击切换会话
    
    let newTitle = session.title; // 临时变量存储新标题
    
    Modal.confirm({
      title: '重命名对话',
      icon: <EditOutlined />,
      content: (
        <div onClick={e => e.stopPropagation()}>
            <Input 
              defaultValue={session.title} 
              onChange={(e) => { newTitle = e.target.value; }} 
              placeholder="请输入新标题"
            />
        </div>
      ),
      onOk: async () => {
        if (!newTitle.trim()) return; // 防止空标题
        
        try {
            const prefix = getSessionTitlePrefix(session.title);
            const finalTitle = prefix ? `${prefix} ${newTitle.trim()}` : newTitle.trim();
            const formData = new FormData();
            formData.append('new_title', finalTitle);
            
            // 发送请求给后端更新数据库
            await axios.put(`${API_BASE}/session/${session.id}/rename`, formData);
            
            // 更新前端状态
            setSessions(prev => prev.map(s => 
              s.id === session.id ? { ...s, title: finalTitle } : s
            ));
            message.success('重命名成功');
        } catch(e) { 
            console.error(e);
            message.error('重命名失败，请检查后端'); 
        }
      }
    });
  };

  // --- 拖拽 & 粘贴处理 ---

  // 1. 拖拽进入
  const handleDragOver = (e) => {
    e.preventDefault();
    setIsDragging(true);
  };

  // 2. 拖拽离开
  const handleDragLeave = (e) => {
    e.preventDefault();
    setIsDragging(false);
  };

  const appendImageEntries = (entries, source) => {
    const pastedAt = Date.now();
    const newFiles = entries.map(({ file }, index) => {
      const extension = String(file.type || '').split('/')[1]?.replace('jpeg', 'jpg') || 'png';
      return {
        uid: uuidv4(),
        name: source === 'paste'
          ? `pasted-image-${pastedAt}-${index}.${extension}`
          : file.name,
        status: 'done',
        originFileObj: file,
      };
    });
    if (newFiles.length > 0) {
      setFileList((current) => [...current, ...newFiles]);
    }
  };

  const showCollectionWarnings = (warnings) => {
    const uniqueWarnings = [...new Set((warnings || []).filter(Boolean))];
    if (uniqueWarnings.length > 0) message.warning(uniqueWarnings.join('；'));
  };

  // 3. 放下文件：纯图片保持视觉输入，目录或支持的非图片整批进入多源解析
  const handleDrop = async (e) => {
    e.preventDefault();
    setIsDragging(false);
    const dataTransfer = e.dataTransfer;

    try {
      const {
        files: droppedEntries,
        hasDirectory,
        warnings,
      } = await collectDroppedFiles(dataTransfer);
      showCollectionWarnings(warnings);
      if (droppedEntries.length === 0) {
        if (hasDirectory) message.warning('拖入的资料文件夹中没有可读取文件');
        return;
      }

      const hasSupportedNonImage = droppedEntries.some((entry) => (
        isSupportedAttachmentFile(entry) && !isImageFile(entry)
      ));
      if (hasDirectory || hasSupportedNonImage) {
        await uploadAttachmentFiles({
          apiBase: API_BASE,
          files: droppedEntries,
          onBatchesChange: setAttachmentBatches,
          source: hasDirectory ? 'drop-folder' : 'drop',
        });
        return;
      }

      const imageEntries = droppedEntries.filter(isImageFile);
      const skippedCount = droppedEntries.length - imageEntries.length;
      if (skippedCount > 0) {
        message.warning(`已跳过 ${skippedCount} 个暂不支持的文件`);
      }
      if (imageEntries.length === 0) {
        message.error('拖入内容中没有可使用的图片或多源资料');
        return;
      }
      appendImageEntries(imageEntries, 'drop');
    } catch (error) {
      message.error(`读取拖入内容失败：${sanitizeWarning(error?.message || '未知错误')}`);
    }
  };

  // 4. 粘贴：文件管理器复制的资料走多源解析，纯图片保持原视觉输入
  const handlePaste = async (e) => {
    const clipboardEntries = getClipboardFileEntries(e.clipboardData);
    if (clipboardEntries.length === 0) return;

    e.preventDefault();
    const hasSupportedNonImage = clipboardEntries.some((entry) => (
      isSupportedAttachmentFile(entry) && !isImageFile(entry)
    ));
    if (hasSupportedNonImage) {
      await uploadAttachmentFiles({
        apiBase: API_BASE,
        files: clipboardEntries,
        onBatchesChange: setAttachmentBatches,
        source: 'paste',
      });
      return;
    }

    const imageEntries = clipboardEntries.filter(isImageFile);
    const skippedCount = clipboardEntries.length - imageEntries.length;
    if (skippedCount > 0) {
      message.warning(`已跳过 ${skippedCount} 个暂不支持的文件`);
    }
    if (imageEntries.length > 0) {
      appendImageEntries(imageEntries, 'paste');
    } else {
      message.error('剪贴板文件中没有可使用的图片或多源资料');
    }
  };

  // 从会话消息中取第一条带 model 的消息作为该会话的“首次使用模型”（用于侧边栏展示）
  const getFirstModel = (msgs) => {
    if (!msgs || !msgs.length) return null;
    const firstWithModel = msgs.find((m) => m.model);
    return firstWithModel ? firstWithModel.model : null;
  };

  const sidebarList = sessions;
  const isAntafuSplitPage = ENABLE_ANTAFU_COMPARE
    && typeof window !== 'undefined'
    && (
      window.location.pathname.replace(/\/$/, '') === ANTAFU_PAGE_PATH
      || new URLSearchParams(window.location.search).get('view') === 'antafu'
    );

  const demoLayout = (
    <div className="wt-root dlg-page" data-theme={theme}>
    <Layout style={styles.layout}>
      <Sider
        width={SIDEBAR_WIDTH_OPEN}
        collapsedWidth={SIDEBAR_WIDTH_COLLAPSED}
        collapsed={!sidebarOpen}
        trigger={null}
        collapsible
        style={styles.sider}
        className="dlg-sider-glass wt-app-sidebar"
        theme="light"
      >
        {/* 包裹层：保证高度 100% 且为 flex 列，使下方历史区域能正确获得可滚动高度 */}
        <div style={{ display: 'flex', flexDirection: 'column', height: '100%', minHeight: 0 }}>
        <div style={styles.sidebarTop}>
          {sidebarOpen ? (
            <div style={styles.sidebarBrand}>
              <div style={styles.sidebarLogo}>
                <SidebarMark />
              </div>
              <div style={styles.sidebarBrandText}>
                <div style={styles.sidebarBrandTitle}>九格医学对话助手</div>
                <div style={styles.sidebarBrandSub}>{DIALOGUE_SYSTEM_TAGLINE}</div>
              </div>
            </div>
          ) : (
            <div style={styles.sidebarLogo}>
              <SidebarMark />
            </div>
          )}
          <button
            type="button"
            className="wt-hit wt-hit--icon"
            style={styles.sidebarToggle}
            title={sidebarOpen ? '收起菜单' : '展开菜单'}
            aria-label={sidebarOpen ? '收起菜单' : '展开菜单'}
            onClick={() => setSidebarOpen((v) => !v)}
          >
            {sidebarOpen ? '‹' : '›'}
          </button>
        </div>

        <button
          className="wt-hit wt-hit--primary"
          style={{
            ...styles.newChatBtn,
            ...(!sidebarOpen ? styles.newChatBtnCollapsed : {}),
          }}
          onClick={handleNewChat}
          title="新对话"
        >
          <PlusOutlined />
          {sidebarOpen && <span style={{ fontWeight: 600 }}>新对话</span>}
        </button>

        {sidebarOpen && (
          <div style={{ padding: '8px 16px 6px' }} className="dlg-section-label">工作入口</div>
        )}

        {!STABLE_DEMO && (
          <button
            className="dlg-nav-btn wt-hit wt-hit--nav"
            style={{
              ...styles.gallery3dBtn,
              ...(!sidebarOpen ? styles.gallery3dBtnCollapsed : {}),
            }}
            onClick={() => setShowGallery3D(true)}
            title="3D 影像画廊"
          >
            <CompassOutlined style={{ color: 'var(--brand)' }} />
            {sidebarOpen && <span style={{ fontWeight: 500 }}>3D 影像画廊</span>}
          </button>
        )}

        <button
          className="dlg-nav-btn dlg-nav-btn--primary wt-hit wt-hit--nav"
          style={{
            ...styles.gallery3dBtn,
            ...(!sidebarOpen ? styles.gallery3dBtnCollapsed : {}),
          }}
          onClick={openWarTraumaApp}
          title="打开创伤辅助救治助手（/med-trauma/）"
        >
          <CompassOutlined style={{ color: 'var(--accent)' }} />
          {sidebarOpen && <span style={{ fontWeight: 500 }}>创伤辅助救治助手</span>}
        </button>

        {ENABLE_MED_MAS && (
        <button
          className="dlg-nav-btn wt-hit wt-hit--nav"
          style={{
            ...styles.gallery3dBtn,
            ...(!sidebarOpen ? styles.gallery3dBtnCollapsed : {}),
          }}
          onClick={openMedMasApp}
          title="重症辅助诊疗助手（/med-mas/）"
        >
          <CompassOutlined style={{ color: 'var(--accent-teal)' }} />
          {sidebarOpen && <span style={{ fontWeight: 500 }}>重症辅助诊疗助手</span>}
        </button>
        )}

        <button
          className="dlg-nav-btn wt-hit wt-hit--nav"
          style={{
            ...styles.gallery3dBtn,
            ...(!sidebarOpen ? styles.gallery3dBtnCollapsed : {}),
          }}
          onClick={openSystemConfig}
          title="系统配置"
        >
          <SettingOutlined style={{ color: 'var(--brand-ink)' }} />
          {sidebarOpen && <span style={{ fontWeight: 500 }}>系统配置</span>}
        </button>

        {ENABLE_ANTAFU_COMPARE && sidebarOpen && (
          <a href={ANTAFU_PAGE_PATH} style={styles.comparePageLink}>
            打开阿福对照页
          </a>
        )}

        {/* 历史对话：单独滚动区域；内层 div 负责滚动，保证 List 能正常滚动 */}
        {sidebarOpen && (
        <div
          style={{
            flex: 1,
            minHeight: 0,
            display: 'flex',
            flexDirection: 'column',
            overflow: 'hidden',
          }}
        >
          <div style={{ padding: '0 18px 8px' }} className="dlg-section-label">精选示例</div>
          <div
            className="sidebar-history-scroll"
            style={{
              flex: 1,
              minHeight: 0,
              overflowY: 'scroll',
              overflowX: 'hidden',
            }}
          >
            <List
              dataSource={sidebarList}
              split={false}
              style={{ border: 'none', paddingBottom: 16 }}
              renderItem={(item) => {
              const isActive = item.id === activeSessionId;
              // 优先用后端返回的 first_model（会话第一条消息的模型），否则从已加载的 msgs 里取
              const firstModel = item.first_model != null ? item.first_model : getFirstModel(item.msgs);
              return (
                <div 
                  className="wt-hit wt-hit--row"
                  style={{
                    ...styles.listItem,
                    background: isActive ? 'var(--t-card)' : 'transparent',
                    borderColor: isActive ? 'var(--brand-line)' : 'transparent',
                    boxShadow: isActive ? 'var(--shadow)' : 'none',
                  }}
                  onClick={() => {
                    if (item.id !== activeSessionId) setAttachmentBatches([]);
                    setActiveSessionId(item.id);
                    if (!item.msgs || item.msgs.length === 0) {
                      fetchHistory(item.id);
                    }
                  }}
                >
                  <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', gap: 8 }}>
                    <Text ellipsis style={{ color: isActive ? 'var(--t16)' : 'var(--t23)', fontWeight: isActive ? 600 : 400, flex: 1, minWidth: 0 }}>
                      {formatSessionTitle(item.title)}
                    </Text>
                    <Dropdown 
                      menu={{ 
                        items: [
                          { label: '重命名', key: '1', icon: <EditOutlined />, onClick: (e) => handleRenameSession(e.domEvent, item) },
                          { label: '删除', key: '2', icon: <DeleteOutlined />, danger: true, onClick: (e) => handleDeleteSession(e.domEvent, item.id) }
                        ] 
                      }} 
                      trigger={['click']}
                    >
                      <MoreOutlined style={{ color: 'var(--t04)', padding: 4, flexShrink: 0 }} onClick={(e) => e.stopPropagation()} />
                    </Dropdown>
                  </div>
                  <div
                    style={{
                      display: 'flex',
                      alignItems: 'center',
                      gap: 4,
                      marginTop: 2,
                    }}
                  >
                    <span
                      title={item.id}
                      style={{
                        minWidth: 0,
                        flex: 1,
                        fontSize: 10,
                        lineHeight: 1.3,
                        color: 'var(--t04)',
                        fontFamily: 'Menlo, Monaco, Consolas, monospace',
                        overflow: 'hidden',
                        textOverflow: 'ellipsis',
                        whiteSpace: 'nowrap',
                      }}
                    >
                      {item.id}
                    </span>
                    <button
                      type="button"
                      title="复制对话 ID"
                      aria-label={`复制对话 ID ${item.id}`}
                      onClick={async (event) => {
                        event.stopPropagation();
                        const ok = await copyText(item.id);
                        if (ok) {
                          message.success('对话 ID 已复制');
                        } else {
                          message.error('复制失败，请手动复制');
                        }
                      }}
                      style={{
                        display: 'inline-grid',
                        placeItems: 'center',
                        width: 18,
                        height: 18,
                        flexShrink: 0,
                        padding: 0,
                        border: 0,
                        borderRadius: 4,
                        background: 'transparent',
                        color: 'var(--t04)',
                        cursor: 'pointer',
                      }}
                    >
                      <CopyOutlined style={{ fontSize: 10 }} />
                    </button>
                  </div>
                  <div style={{ display: 'flex', gap: '6px', alignItems: 'center', flexWrap: 'wrap', marginTop: 2 }}>
                    {firstModel && (
                      <div style={{ fontSize: '11px', color: 'var(--t04)' }}>
                        {aliasModelName(firstModel, availableModels)}
                      </div>
                    )}
                    {item.has_images && (
                      <span style={{ fontSize: '10px', color: 'var(--brand-ink)', background: 'var(--brand-soft)', borderRadius: '10px', padding: '1px 6px' }}>
                        图片输入
                      </span>
                    )}
                  </div>
                </div>
              );
            }}
            />
          </div>
        </div>
        )}
        {!sidebarOpen && <div style={{ flex: 1, minHeight: 0 }} />}

        <div style={styles.sidebarFooter}>
          {sidebarOpen && <div className="dlg-section-label">界面风格</div>}
          <div
            className="dlg-theme-row"
            style={!sidebarOpen ? { flexDirection: 'column', alignItems: 'stretch' } : undefined}
          >
            {THEME_OPTIONS.map((t) => (
              <button
                key={t.id}
                type="button"
                className={`dlg-theme-btn wt-hit wt-hit--nav${theme === t.id ? ' dlg-theme-btn--active wt-hit--active' : ''}`}
                title={t.label}
                style={!sidebarOpen ? { flex: 'none', padding: '8px 6px' } : undefined}
                onClick={() => setTheme(t.id)}
              >
                {sidebarOpen ? t.label : t.short}
              </button>
            ))}
          </div>
        </div>
        </div>
      </Sider>

      <Layout className="dlg-content-panel wt-app-main" style={{ flex: 1, minWidth: 0, height: '100%', display: 'flex', flexDirection: 'column', overflow: 'hidden', background: 'transparent' }}>
        <Content style={styles.content}>
          {ENABLE_RAG_DEMO && batch3d.length > 0 && (
            <Slideshow3D
              apiBase={API_BASE}
              items={batch3d}
              onOpenSlice={(vol, sliceIndex) => setViewer3dCase({ ...vol, startIndex: sliceIndex })}
              onRemove={(idx) => setBatch3d(prev => prev.filter((_, i) => i !== idx))}
              onAdd={() => setShow3dPicker(true)}
              onClear={() => setBatch3d([])}
            />
          )}
          <div
            className="dlg-chat-stage dlg-chat-scroll"
            style={styles.chatStage}
            ref={chatContainerRef}
          >
            <div style={styles.chatColumn}>
              <div style={styles.chatThread}>
              {currentSession.msgs.length === 0 ? (
                <div style={styles.emptyHeroWrap}>
                  <div className="dlg-empty-hero" style={styles.emptyHero}>
                    <BrandWordmark theme={theme} style={styles.emptyHeroLogo} />
                    <h2 style={styles.emptyHeroTitle}>
                      您好，我是<span style={styles.emptyHeroAccent}>{DIALOGUE_SYSTEM_NAME}</span>
                    </h2>
                    <p style={styles.emptyHeroSub}>
                      {WAR_TRAUMA_ONLY
                        ? '可理解伤情描述与创面/医学影像，为您进行战创伤诊断，并支持从左侧进入其它工作台。'
                        : '可理解症状描述与医学影像，为您进行健康问答、战创伤诊断，并支持从左侧进入其它工作台。'}
                    </p>
                  </div>
                </div>
              ) : (
              <>
              <List
                dataSource={currentSession.msgs}
                split={false}
                locale={{ emptyText: null }}
                renderItem={(msg, msgIdx) => (
                  <List.Item style={{ border: 'none', padding: '16px 0', display: 'block' }}>
                    <div
                      className={`dlg-msg-row${msg.role === 'user' ? ' dlg-msg-row--user' : ' dlg-msg-row--ai'}`}
                      style={styles.msgRow}
                    >
                      <Avatar 
                        src={msg.role === 'user' ? null : `${import.meta.env.BASE_URL}logo.png`}
                        icon={msg.role === 'user' ? <UserOutlined /> : <RobotOutlined />} 
                        className={msg.role === 'user' ? 'dlg-msg-avatar-user' : 'dlg-msg-avatar-ai'}
                        style={{ 
                          ...styles.msgAvatar,
                          ...(msg.role === 'user' ? styles.msgAvatarUser : styles.msgAvatarAi),
                          backgroundColor: msg.role === 'user' ? 'var(--brand-soft)' : 'var(--t11)',
                          border: msg.role === 'user' ? '1px solid var(--brand-line)' : '1px solid var(--t08)',
                          color: msg.role === 'user' ? 'var(--brand-ink)' : undefined,
                          boxShadow: msg.role === 'user' ? 'var(--shadow)' : undefined,
                        }}
                        size={42}
                      />
                      <div style={msg.role === 'user' ? styles.bubbleUser : styles.bubbleAi}>
                        {/* 显示本轮使用的模型名称及开关状态 */}
                        {msg.model && (
                          <div style={{ fontSize: '11px', color: 'var(--t04)', marginBottom: '4px', display: 'flex', gap: '8px', flexWrap: 'wrap' }}>
                            <span>模型：{aliasModelName(msg.model, availableModels)}</span>
                            {msg.use_system_prompt != null && (
                              <span style={{ color: msg.use_system_prompt ? 'var(--accent-teal)' : 'var(--t47)' }}>
                                {msg.use_system_prompt ? '✦ SP' : '○ SP'}
                              </span>
                            )}
                            {msg.enable_think != null && (
                              <span style={{ color: msg.enable_think ? 'var(--teal-ink)' : 'var(--t47)' }}>
                                {msg.enable_think ? '✦ Think' : '○ Think'}
                              </span>
                            )}
                            {msg.enable_rag != null && (
                              <span style={{ color: msg.enable_rag ? 'var(--brand-ink)' : 'var(--t47)' }}>
                                {msg.enable_rag ? `✦ RAG${msg.rag_sources?.length ? `(${msg.rag_sources.length})` : ''}` : '○ RAG'}
                              </span>
                            )}
                            {msg.task_mode && (() => {
                              const meta = taskModes.find(tm => tm.id === msg.task_mode);
                              const label = meta?.label || msg.task_mode;
                              return (
                                <span style={{
                                  color: 'var(--brand-ink)',
                                  background: 'var(--brand-soft)',
                                  border: '1px solid var(--brand-line)',
                                  borderRadius: '6px',
                                  padding: '0 6px',
                                  fontSize: '11px',
                                }}>{label}</span>
                              );
                            })()}
                          </div>
                        )}

                        {/* 1. 如果有图片列表 (User 发送的多图) */}
                        {msg.images && msg.images.map((imgSrc, idx) => (
                          <Image 
                            key={idx} 
                            src={imgSrc} 
                            width={200}              // 设置预览图宽度
                            height={200}             // 设置预览图高度
                            style={{                 // 样式只写一次，合并写在这里
                              objectFit: 'cover', 
                              borderRadius: '8px', 
                              marginBottom: '8px',
                              border: '1px solid var(--t08)'
                            }}
                          />
                        ))}

                        {/* 2. 兼容旧逻辑或 AI 返回的单张图 (Assistant 回复) */}
                        {msg.image && !msg.images && (
                          <Image 
                            src={msg.image} 
                            width={300} // AI 回复的图可以稍微大一点
                            style={{ borderRadius: '12px', marginBottom: '8px', maxWidth: '100%' }}
                          />
                        )}
                        {msg.role === 'user' && msg.attachments && (
                          <MessageAttachmentSummary
                            attachments={msg.attachments}
                            apiBase={API_BASE}
                          />
                        )}

                        {msg.role === 'user' && !msg.isStreaming && (
                          <div style={{ display: 'flex', justifyContent: 'flex-end', marginTop: '6px' }}>
                            <button
                              onClick={() => handleReuseInput(msg)}
                              style={{
                                background: 'none', border: '1px solid var(--t08)', borderRadius: '12px',
                                padding: '2px 8px', cursor: 'pointer', fontSize: '11px', color: 'var(--t04)',
                                display: 'flex', alignItems: 'center', gap: '3px',
                                transition: 'all 0.2s',
                              }}
                              onMouseEnter={(e) => { e.currentTarget.style.borderColor = 'var(--brand-line)'; e.currentTarget.style.color = 'var(--brand-ink)'; }}
                              onMouseLeave={(e) => { e.currentTarget.style.borderColor = 'var(--t08)'; e.currentTarget.style.color = 'var(--t04)'; }}
                              title="复制此输入到输入框，可切换模型后重新发送"
                            >
                              <CopyOutlined style={{ fontSize: '11px' }} />
                              复用输入
                            </button>
                          </div>
                        )}
                        {msg.role === 'assistant' ? (() => {
                          const { thinking, answer } = parseThinkBlock(msg.content || '', {
                            enableThink: !!msg.enable_think,
                            streaming: !!msg.isStreaming,
                          });
                          const isStreaming = !!msg.isStreaming;
                          return (
                            <div className="report-markdown">
                              <ThinkingBlock content={thinking} streaming={isStreaming && !answer} />
                              {answer && (
                                <>
                                <ReactMarkdown
                                  remarkPlugins={[remarkGfm]}
                                  components={{
                                    h1: (props) => <h1 style={{ margin: '16px 0 8px 0', fontWeight: 700, fontSize: '22px', borderBottom: '1px solid #f0f0f0', paddingBottom: '6px' }} {...markdownElementProps(props)} />,
                                    h2: (props) => <h2 style={{ margin: '14px 0 6px 0', fontWeight: 700, fontSize: '18px' }} {...markdownElementProps(props)} />,
                                    h3: (props) => {
                                      const { children } = props;
                                      const elementProps = markdownElementProps(props);
                                      // 把【XXX】卡片标题渲染成视觉卡片头
                                      const text = React.Children.toArray(children).map(c => typeof c === 'string' ? c : (c?.props?.children || '')).join('');
                                      const isCard = /^【[^】]+】$/.test((text || '').trim());
                                      if (isCard) {
                                        return (
                                          <h3 style={{
                                            margin: '18px 0 8px 0',
                                            fontWeight: 700,
                                            fontSize: '15px',
                                            color: '#531dab',
                                            padding: '8px 14px',
                                            background: 'linear-gradient(90deg, #f9f0ff 0%, #fffafd 100%)',
                                            border: '1px solid #efdbff',
                                            borderLeft: '4px solid #722ed1',
                                            borderRadius: '8px',
                                            lineHeight: 1.4,
                                          }} {...elementProps}>{children}</h3>
                                        );
                                      }
                                      return <h3 style={{ margin: '10px 0 4px 0', fontWeight: 600, fontSize: '16px' }} {...elementProps}>{children}</h3>;
                                    },
                                    h4: (props) => <h4 style={{ margin: '8px 0 4px 0', fontWeight: 600, fontSize: '15px' }} {...markdownElementProps(props)} />,
                                    strong: (props) => <strong style={{ fontWeight: 600 }} {...markdownElementProps(props)} />,
                                    p: (props) => <p style={{ margin: '6px 0', lineHeight: '1.75' }} {...markdownElementProps(props)} />,
                                    ul: (props) => <ul style={{ margin: '6px 0', paddingLeft: '1.5em' }} {...markdownElementProps(props)} />,
                                    ol: (props) => <ol style={{ margin: '6px 0', paddingLeft: '1.5em' }} {...markdownElementProps(props)} />,
                                    li: (props) => <li style={{ margin: '3px 0', lineHeight: '1.7' }} {...markdownElementProps(props)} />,
                                    hr: (props) => <hr style={{ border: 'none', borderTop: '1px solid var(--t08)', margin: '12px 0' }} {...markdownElementProps(props)} />,
                                    blockquote: (props) => <blockquote style={{ margin: '8px 0', paddingLeft: '12px', borderLeft: '3px solid var(--brand-line)', color: 'var(--t22)' }} {...markdownElementProps(props)} />,
                                    code: (props) => props.inline
                                      ? <code style={{ background: 'var(--surface-subtle)', color: 'var(--t05)', padding: '2px 6px', borderRadius: '4px', fontSize: '0.9em', fontFamily: 'Menlo, Monaco, Consolas, monospace' }} {...markdownElementProps(props, true)} />
                                      : <code style={{ display: 'block', background: 'var(--surface-subtle)', color: 'var(--t05)', padding: '12px 16px', borderRadius: '6px', fontSize: '0.9em', fontFamily: 'Menlo, Monaco, Consolas, monospace', overflowX: 'auto', lineHeight: '1.5', margin: '8px 0' }} {...markdownElementProps(props, true)} />,
                                    pre: (props) => <pre style={{ margin: '8px 0', background: 'var(--surface-subtle)', borderRadius: '6px', overflow: 'auto' }} {...markdownElementProps(props)} />,
                                    table: (props) => <div style={{ overflowX: 'auto', margin: '8px 0' }}><table style={{ borderCollapse: 'collapse', width: '100%', fontSize: '14px' }} {...markdownElementProps(props)} /></div>,
                                    th: (props) => <th style={{ border: '1px solid var(--t08)', padding: '8px 12px', background: 'var(--surface-panel)', fontWeight: 600, textAlign: 'left' }} {...markdownElementProps(props)} />,
                                    td: (props) => <td style={{ border: '1px solid var(--t08)', padding: '8px 12px' }} {...markdownElementProps(props)} />,
                                  }}
                                >
                                  {fixCJKBoldParsing(optimizeBlankLines(formatCardHeaders(replaceBoxedWithBold(answer))))}
                                </ReactMarkdown>
                                {msg.enable_rag && msg.rag_sources && msg.rag_sources.length > 0 && (
                                  <details style={{
                                    marginTop: '12px',
                                    padding: '10px 12px',
                                    border: '1px solid var(--t08)',
                                    borderRadius: '8px',
                                    background: 'var(--surface-subtle)',
                                  }}>
                                    <summary style={{ cursor: 'pointer', color: 'var(--brand-ink)', fontSize: '13px', fontWeight: 600 }}>
                                      检索来源（{msg.rag_sources.length}）
                                    </summary>
                                    <div style={{ marginTop: '8px', display: 'flex', flexDirection: 'column', gap: '8px' }}>
                                      {msg.rag_sources.map((source, idx) => (
                                        <div key={`${source.chunk_id || idx}-${idx}`} style={{
                                          padding: '8px',
                                          borderRadius: '6px',
                                          background: 'var(--surface-card)',
                                          border: '1px solid var(--t08)',
                                          fontSize: '12px',
                                          color: 'var(--t07)',
                                        }}>
                                          <div style={{ color: 'var(--t05)', fontWeight: 600, marginBottom: '4px' }}>
                                            [{idx + 1}] {source.volume || '未知卷'} / {source.chapter_path || '未知章节'}
                                          </div>
                                          <div style={{ color: 'var(--t04)', marginBottom: '4px' }}>
                                            score={typeof source.score === 'number' ? source.score.toFixed(4) : source.score}
                                          </div>
                                          <div style={{ lineHeight: 1.6 }}>{source.preview || source.text}</div>
                                        </div>
                                      ))}
                                    </div>
                                  </details>
                                )}
                                {!msg.isStreaming && renderInlineTranslation(activeSessionId, msgIdx, 'assistant', answer, msg.translation)}
                                </>
                              )}
                              {thinking && !answer && (
                                <div style={{ color: 'var(--t04)', fontSize: '13px', fontStyle: 'italic' }}>
                                  模型仍在思考中，未生成最终回答（可能需要增大 max_tokens）
                                </div>
                              )}
                            </div>
                          );
                        })() : (
                          <>
                            <div style={{ whiteSpace: 'pre-wrap' }}>{msg.content}</div>
                            {!msg.isStreaming && renderInlineTranslation(activeSessionId, msgIdx, 'user', msg.content, msg.translation)}
                          </>
                        )}
                      </div>
                    </div>
                  </List.Item>
                )}
              />
              {loading && (
                <div style={{ textAlign: 'center', padding: '12px 0' }}>
                  {isThinkingPhase ? (
                    <button
                      onClick={handleStopThink}
                      disabled={stoppingThink}
                      style={{
                        padding: '8px 20px', borderRadius: '20px', cursor: stoppingThink ? 'not-allowed' : 'pointer',
                        border: '1px solid var(--brand-line)', background: stoppingThink ? 'var(--surface-subtle)' : 'var(--surface-card)',
                        color: 'var(--brand-ink)', fontSize: '13px', fontWeight: 500,
                        transition: 'all 0.2s',
                      }}
                    >
                      {stoppingThink ? '正在终止思考...' : '⏩ 终止思考，直接回答'}
                    </button>
                  ) : (
                    <div style={{ color: 'var(--t04)' }}>生成中...</div>
                  )}
                </div>
              )}
              </>
              )}
              </div>

          {/* 输入嵌在同一滚动栏底部，sticky 贴底与消息融为一体 */}
          <div className="dlg-composer-slot" style={styles.composerSlot}>
            <div 
              className="dlg-composer"
              style={{
                ...styles.inputWrapper,
                ...(isDragging ? styles.inputWrapperActive : {})
              }}
              onDragOver={handleDragOver}
              onDragLeave={handleDragLeave}
              onDrop={handleDrop}
            >

              {/* (0) 任务 Tab；详细模型、Prompt 与推理开关统一在左侧系统配置中管理 */}
              <div style={styles.taskTabsBar}>
                <div style={styles.taskTabsScroll}>
                  {taskModes.map(m => {
                    const active = m.id === taskMode;
                    const showRagBadge = !!m.default_enable_rag;
                    return (
                      <div
                        key={m.id}
                        style={{ ...styles.taskTab, ...(active ? styles.taskTabActive : {}) }}
                        title={m.description || m.label}
                        onClick={() => {
                          if (m.kind === 'table' || m.id === 'table_digitize') {
                            setTableInitialDocId(null);
                            setShowTableWorkspace(true);
                          } else {
                            handleTaskModeChange(m.id);
                          }
                        }}
                      >
                        {active && <span style={styles.taskTabDot} />}
                        <span>{m.label}</span>
                        {showRagBadge && (
                          <span style={{
                            fontSize: '10px',
                            padding: '1px 6px',
                            borderRadius: '6px',
                            background: active ? 'var(--brand)' : 'var(--brand-soft)',
                            color: active ? 'var(--on-accent)' : 'var(--brand-ink)',
                          }}>RAG</span>
                        )}
                      </div>
                    );
                  })}
                </div>
              </div>

              <AttachmentTray
                apiBase={API_BASE}
                batches={attachmentBatches}
                onBatchesChange={setAttachmentBatches}
              />

              {/* (A) 图片预览区域 (当 fileList 有内容时显示) */}
              {fileList.length > 0 && (
                <div style={styles.previewArea}>
                  {fileList.map(file => (
                    <div key={file.uid} style={styles.thumbnailWrapper}>
                      <img 
                        src={file.thumbUrl || file.url || (file.originFileObj ? URL.createObjectURL(file.originFileObj) : '')} 
                        style={styles.thumbnail} 
                        alt="preview" 
                      />
                      <CloseCircleFilled 
                        style={styles.removeBtn}
                        onClick={() => {
                          // 只删除当前这一张
                          setFileList(prev => prev.filter(item => item.uid !== file.uid))
                        }}
                      />
                    </div>
                  ))}
                </div>
              )}

              {/* (B) 文本输入 */}
              <TextArea
                ref={textAreaRef}
                value={inputVal}
                onChange={e => setInputVal(e.target.value)}
                onPaste={handlePaste} // 支持粘贴图片与多源资料
                placeholder={(() => {
                  switch (taskMode) {
                    case 'report': return '描述症状或直接上传影像/报告截图，进行结构化解读';
                    case 'drug': return '上传药盒/说明书照片，识别药品并查看用药要点';
                    case 'deep_search': return '提问，将检索战创伤教材证据并回指来源';
                    default: return '问一问九格医学辅助对话助手';
                  }
                })()}
                autoSize={{ minRows: 1, maxRows: 8 }}
                style={styles.textArea}
                bordered={false}
                onPressEnter={(e) => {
                  if (!e.shiftKey) {
                    e.preventDefault();
                    handleSend();
                  }
                }}
              />

              {/* (C) 底部工具栏 */}
              <div style={styles.actionBar}>
                <div style={{ display: 'flex', gap: 10, alignItems: 'center' }}>
                  <UnifiedInputButton
                    apiBase={API_BASE}
                    onBatchesChange={setAttachmentBatches}
                    onImagesSelected={appendImageEntries}
                    enable3d={ENABLE_RAG_DEMO}
                    onOpen3d={() => setShow3dPicker(true)}
                    disabled={loading}
                  />
                </div>

                <div style={{ display: 'flex', alignItems: 'center', gap: 8 }}>
                  <Select
                    size="small"
                    value={selectedModel}
                    onChange={handleModelSelect}
                    options={availableModels.map((model) => ({
                      value: model.name,
                      label: model.display_name,
                      title: model.display_name,
                    }))}
                    loading={modelLoading}
                    disabled={loading || modelLoading || availableModels.length === 0}
                    placeholder="选择模型"
                    popupMatchSelectWidth={false}
                    style={{ width: 220, maxWidth: '36vw' }}
                    aria-label="选择聊天模型"
                  />
                  <span style={{
                    fontSize: 11,
                    color: modelLoading ? '#fa8c16' : '#52c41a',
                    whiteSpace: 'nowrap',
                    flexShrink: 0,
                  }}>
                    {modelLoading ? '⏳ 正在加载模型...' : '✓ 已就绪'}
                  </span>
                  {loading ? (
                    <button
                      style={{
                        ...styles.sendBtn,
                        background: '#ff4d4f',
                        cursor: 'pointer',
                      }}
                      onClick={handleStopGeneration}
                      title="终止生成"
                    >
                      <span style={{ fontSize: '12px', fontWeight: 'bold', lineHeight: 1 }}>■</span>
                    </button>
                  ) : (
                    <button 
                      style={{
                        ...styles.sendBtn, 
                        opacity: composerCanSend ? 1 : 0.3,
                        cursor: composerCanSend ? 'pointer' : 'not-allowed'
                      }} 
                      onClick={modelLoading ? undefined : handleSend}
                      title={
                        modelLoading
                          ? '模型加载中，请稍候'
                          : (attachmentParsing ? '多源资料正在解析，请稍候' : '发送')
                      }
                    >
                      <ArrowUpOutlined style={{fontSize: '16px', fontWeight: 'bold'}} />
                    </button>
                  )}
                </div>
              </div>
            </div>
          </div>
            </div>
          </div>
        </Content>
      </Layout>

      {show3dPicker && (
        <Picker3D
          apiBase={API_BASE}
          initialSelected={batch3d}
          onClose={() => setShow3dPicker(false)}
          onConfirm={(items) => { setBatch3d(items); setShow3dPicker(false); }}
        />
      )}
      {viewer3dCase && (
        <SliceViewer
          apiBase={API_BASE}
          card={viewer3dCase}
          onClose={() => setViewer3dCase(null)}
        />
      )}
    </Layout>
    <SystemConfigDrawer
      apiBase={API_BASE}
      open={showSystemConfig}
      onClose={() => setShowSystemConfig(false)}
      themeMode={theme}
      models={availableModels}
      onModelsChanged={fetchAvailableModels}
      selectedModel={selectedModel}
      modelLoading={modelLoading}
      onModelSelect={handleModelSelect}
      samplingParams={{
        temperature,
        topP,
        topK,
        minP,
        presencePenalty,
        frequencyPenalty,
        repetitionPenalty,
        maxTokens,
      }}
      onSamplingChange={handleSamplingParamChange}
      onRestoreDefaults={handleRestoreModelDefaults}
      enableThink={enableThink}
      onEnableThinkChange={handleThinkChange}
      enableRag={enableRag}
      onEnableRagChange={persistEnableRag}
      useSystemPrompt={useSystemPrompt}
      onUseSystemPromptChange={setUseSystemPrompt}
      taskModes={taskModes}
      taskMode={taskMode}
      onTaskModeChange={handleTaskModeChange}
      systemPromptText={systemPromptText}
      onSystemPromptTextChange={setSystemPromptText}
      onSaveSystemPrompt={saveSystemPrompt}
    />
    </div>
  );

  if (showGallery3D) {
    return (
      <Gallery3D
        apiBase={API_BASE}
        onExit={() => setShowGallery3D(false)}
      />
    );
  }

  if (showTableWorkspace) {
    return (
      <TableDigitizer
        apiBase={API_BASE}
        models={availableModels}
        defaultModel={selectedModel}
        initialDocId={tableInitialDocId}
        onExit={() => setShowTableWorkspace(false)}
      />
    );
  }

  if (!isAntafuSplitPage) return demoLayout;

  return (
    <div style={styles.splitShell}>
      <div style={styles.leftDemoPane}>{demoLayout}</div>
      <section style={styles.externalPanel}>
        <div style={styles.externalHeader}>
          <div>
            <div style={{ fontSize: '15px', fontWeight: 600, color: '#1f2937' }}>蚂蚁阿福医学问答</div>
            <div style={{ fontSize: '12px', color: '#8c8c8c' }}>右侧为阿福网站嵌入页面，可与左侧九格模型结果并排对照。</div>
          </div>
          <div style={styles.externalHeaderActions}>
            <a href="/" style={styles.externalLink}>
              九格单独页
            </a>
            <a href={ANTAFU_URL} target="_blank" rel="noreferrer" style={styles.externalLink}>
              新窗口打开
            </a>
          </div>
        </div>
        <iframe
          src={ANTAFU_URL}
          title="蚂蚁阿福医学问答"
          style={styles.externalFrame}
        />
      </section>
    </div>
  );
};

export default App;