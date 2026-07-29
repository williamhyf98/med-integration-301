import React, { useEffect, useMemo, useRef, useState } from 'react';
import ReactMarkdown from 'react-markdown';
import remarkGfm from 'remark-gfm';
import PromptSettingsModal from './PromptSettingsModal.jsx';
import {
  SAMPLE_CASES,
  SOURCE_TYPES,
  SOURCE_TYPE_ALIAS,
  PLAN_SECTIONS,
  PLAN_RISK_SECTIONS,
} from './diagnosisSampleData';

const API_BASE = (import.meta.env.VITE_API_BASE && String(import.meta.env.VITE_API_BASE).trim())
  ? String(import.meta.env.VITE_API_BASE).trim().replace(/\/$/, '')
  : '/api';

// 全局状态机（颜色走主题语义 token，暗色下可读）
const STATUS = {
  EMPTY: { id: 'EMPTY', label: '待选择病例', color: 'var(--t01)', bg: 'var(--t11)' },
  INPUT_READY: { id: 'INPUT_READY', label: '资料就绪', color: 'var(--brand-ink)', bg: 'var(--brand-soft)' },
  PARSING: { id: 'PARSING', label: '资料解析中', color: 'var(--warn)', bg: 'var(--warn-soft)' },
  SUMMARY_READY: { id: 'SUMMARY_READY', label: '分源摘要完成', color: 'var(--teal-ink)', bg: 'color-mix(in srgb, var(--accent-teal) 14%, var(--t-card))' },
  GENERATING: { id: 'GENERATING', label: '方案生成中', color: 'var(--mas-violet)', bg: 'var(--mas-violet-soft)' },
  DONE: { id: 'DONE', label: '已完成', color: 'var(--ok)', bg: 'var(--ok-soft)' },
  ERROR: { id: 'ERROR', label: '生成失败', color: 'var(--danger)', bg: 'var(--danger-soft)' },
};

const SOURCE_TYPE_MAP = Object.fromEntries(SOURCE_TYPES.map((t) => [t.id, t]));
const normType = (t) => SOURCE_TYPE_ALIAS[t] || t || 'other';
const typeInfo = (t) => SOURCE_TYPE_MAP[normType(t)] || { label: '资料', color: 'var(--t01)', icon: '📄' };
const labelOf = (t) => typeInfo(t).label;

const SRC_STATUS = {
  uploaded: { label: '待解析', color: 'var(--t01)' },
  parsing: { label: '解析中', color: 'var(--warn)' },
  parsed: { label: '已解析', color: 'var(--ok)' },
  failed: { label: '解析失败', color: 'var(--danger)' },
  excluded: { label: '已跳过', color: 'var(--t04)' },
};

let _uid = 0;
const genId = () => `u${Date.now().toString(36)}_${_uid++}`;

// SSE POST helper —— 支持 POST 请求 + text/event-stream 解析，逐事件触发 onEvent。
// 用于 /api/diagnosis/generate-plan/stream。EventSource 只支持 GET，故手写解析。
async function sseFetch(url, { method = 'POST', body, onEvent, onError, signal }) {
  const res = await fetch(url, {
    method,
    body,
    headers: { Accept: 'text/event-stream' },
    signal,
    cache: 'no-store',
  });
  if (!res.ok || !res.body) {
    const text = await res.text().catch(() => '');
    throw new Error(`HTTP ${res.status} ${text.slice(0, 160)}`);
  }
  const reader = res.body.getReader();
  const decoder = new TextDecoder('utf-8');
  let buf = '';
  let eventCount = 0;

  // 把已积累到 buf 里的完整事件全部抽出并派发；返回处理的事件数。
  // 兼容 SSE spec：event 之间可能是 \n\n、\r\n\r\n、或 \r\r。
  const drain = (finalFlush = false) => {
    // 把 \r\n 与孤立 \r 统一成 \n，简化 split
    if (buf.indexOf('\r') !== -1) buf = buf.replace(/\r\n?/g, '\n');
    let processed = 0;
    while (true) {
      const idx = buf.indexOf('\n\n');
      if (idx === -1) {
        // finalFlush 时把剩余单个事件（缺失末尾 \n\n）也 flush 出去
        if (finalFlush && buf.trim().length > 0) {
          const raw = buf;
          buf = '';
          _dispatch(raw);
          processed++;
        }
        break;
      }
      const raw = buf.slice(0, idx);
      buf = buf.slice(idx + 2);
      _dispatch(raw);
      processed++;
    }
    return processed;
  };

  const _dispatch = (raw) => {
    const lines = raw.split('\n');
    let evtName = 'message';
    const dataParts = [];
    for (const line of lines) {
      if (!line) continue;
      // 兼容有/无空格两种： "field:value" 与 "field: value"
      if (line.startsWith('event:')) evtName = line.slice(6).trim();
      else if (line.startsWith('data:')) dataParts.push(line.slice(5).replace(/^\s/, ''));
      // 其他字段（id: / retry: / comment `: xxx`）忽略
    }
    if (!dataParts.length) return;
    let payload = null;
    try { payload = JSON.parse(dataParts.join('\n')); } catch (_) { payload = { raw: dataParts.join('\n') }; }
    eventCount++;
    // 开发者工具可见的调试日志：便于诊断 SSE 事件流转
    // 只打印 kind + 概览大小，避免刷屏
    try {
      const kb = (dataParts.reduce((a, s) => a + s.length, 0) / 1024).toFixed(1);
      // eslint-disable-next-line no-console
      console.debug('[SSE]', evtName, `~${kb}KB`);
    } catch (_) { /* ignore */ }
    try { onEvent?.(evtName, payload); } catch (e) { onError?.(e); }
  };

  try {
    while (true) {
      const { value, done } = await reader.read();
      if (done) break;
      buf += decoder.decode(value, { stream: true });
      drain(false);
    }
    // reader done：flush TextDecoder 剩余多字节 + 抽最后残余事件
    buf += decoder.decode();
    drain(true);
    // eslint-disable-next-line no-console
    console.debug('[SSE] closed, total events =', eventCount);
  } catch (e) {
    onError?.(e);
    throw e;
  }
}

// 事件 → 单例整体进度百分比估算（0-100）
// 用固定权重表把 SSE 事件粗略映射到 % ——不追求精确，只让用户看到"在走"
function estimateSseProgress(kind, payload) {
  const p = payload?.payload || payload || {};
  switch (kind) {
    case 'workflow.begin':          return 1;
    case 'orchestrator.begin':      return 3;
    case 'orchestrator.dicom.begin':return 5;
    case 'orchestrator.dicom.src.begin': {
      const idx = p.idx || 0, total = p.total || 1;
      return 5 + (idx - 0.5) / total * 25; // 5% → 30%（这是最慢的阶段）
    }
    case 'orchestrator.dicom.src.done': {
      const idx = p.idx || 0, total = p.total || 1;
      return 5 + idx / total * 25;
    }
    case 'orchestrator.dicom.done': return 30;
    case 'orchestrator.ecg.begin':  return 31;
    case 'orchestrator.ecg.done':   return 33;
    case 'orchestrator.done':       return 35;
    case 'specialist.begin':        return 36;
    case 'specialist.done':         return 45;
    case 'vision.begin':            return 46;
    case 'vision.series.begin': {
      const idx = p.idx || 0, total = p.total || 1;
      return 46 + (idx - 0.5) / total * 15;
    }
    case 'vision.series.done': {
      const idx = p.idx || 0, total = p.total || 1;
      return 46 + (idx + 1) / total * 15;
    }
    case 'vision.done':             return 62;
    case 'rag.begin':
      if (p.skipped) return null;
      return 63;
    case 'rag.done':
      if (p.skipped) return null;
      return 65;
    case 'plan.prepare':            return 65;
    case 'scribe.iter.begin': {
      const iter = p.iteration || 1, mx = p.max || 3;
      return 65 + (iter - 1) / mx * 20; // 65% → 85%
    }
    case 'scribe.done':             return 88;
    case 'critique.iter.begin':     return 90;
    case 'critique.iter.done':      return 95;
    case 'workflow.done':           return 100;
    case 'report.final':            return 99;
    default: return null;
  }
}

// 事件 → 简洁中文进度描述
function formatSseProgress(kind, payload) {
  const p = payload?.payload || payload || {};
  switch (kind) {
    case 'orchestrator.begin': return '整理原始数据…';
    case 'orchestrator.dicom.begin': return `影像转码开始（${p.n_series_pending || 0} 个 series）`;
    case 'orchestrator.dicom.src.begin': return `影像转码 ${p.idx || 0}/${p.total || 0} · ${p.label || ''}`;
    case 'orchestrator.dicom.src.done': return p.error ? `影像转码 ${p.idx || 0}/${p.total || 0} 失败：${p.error}` : `影像转码 ${p.idx || 0}/${p.total || 0} 完成`;
    case 'orchestrator.dicom.done': return `影像转码完成（图 ${p.n_images_total || 0}·视频 ${p.n_videos_total || 0}）`;
    case 'orchestrator.ecg.begin': return `心电波形渲染开始（${p.n_pending || 0} 条）`;
    case 'orchestrator.ecg.rec.begin': return `心电渲染 ${p.idx || 0}/${p.total || 0} 中…`;
    case 'orchestrator.ecg.rec.done': return `心电渲染 ${p.idx || 0}/${p.total || 0} 完成`;
    case 'orchestrator.ecg.done': return '心电波形渲染完成';
    case 'orchestrator.done': return '原始数据已整理';
    case 'specialist.begin': return '专家智能体分析中…';
    case 'specialist.done': return `专家智能体完成（${p.feature_count || 0} 项特征）`;
    case 'vision.begin': return `影像判读开始（${p.n_series || 0} 个 series）`;
    case 'vision.series.begin': return `影像判读 ${p.idx || 0}/${p.total || 0} 中…`;
    case 'vision.series.done': return `影像判读 ${p.idx || 0}/${p.total || 0} 完成`;
    case 'vision.ecg.begin': return `心电图判读 ${p.idx || 0}/${p.total || 0} 中…`;
    case 'vision.ecg.done': return `心电图判读 ${p.idx || 0}/${p.total || 0} 完成`;
    case 'vision.done': return '影像判读完成';
    case 'rag.begin':
      if (p.skipped) return null;
      return 'RAG 检索证据…';
    case 'rag.done':
      if (p.skipped) return null;
      return `RAG 检索完成（命中 ${p.hit_count || 0}）`;
    case 'plan.prepare': return '开始撰写方案…';
    case 'scribe.iter.begin': return `方案撰写 第 ${p.iteration || 1}/${p.max || '?'} 次…`;
    case 'scribe.done': return `方案撰写完成（共 ${p.final_iteration || 1} 次）`;
    case 'critique.iter.begin': return `质控审查 第 ${p.iteration || 1}/${p.max || '?'} 次…`;
    case 'critique.iter.done':
      return p.passed
        ? '质控通过'
        : (p.reroute_to ? `质控要求回改 → ${p.reroute_to}` : '质控提示（已合入）');
    case 'workflow.begin': return '工作流启动…';
    case 'workflow.done': return '完成';
    case 'workflow.error': return `失败：${p.message || 'unknown'}`;
    default: return null;
  }
}

// 把方案 markdown 按 "### 【小标题】" 拆成分节卡片
function parsePlanSections(markdown) {
  if (!markdown || typeof markdown !== 'string') return [];
  // 宽松匹配：允许 "### 【标题】" 后有任意附加文字（例如医生手动补 "（已复核）"）
  // 只要行首以 # 开头且含【..】就当分节标题
  const re = /^#{1,4}\s*【\s*([^】\n]+?)\s*】([^\n]*)$/gm;
  const marks = [];
  let m;
  while ((m = re.exec(markdown)) !== null) {
    // title 只取【】里的核心；suffix 若非空追加到标题后展示（如"（已复核）"）
    const core = m[1].trim();
    const suffix = (m[2] || '').trim();
    const title = suffix ? `${core}${suffix}` : core;
    marks.push({ title, start: m.index, bodyStart: m.index + m[0].length });
  }
  if (marks.length === 0) {
    return [{ title: '诊疗方案', body: markdown.trim() }];
  }
  const out = [];
  for (let i = 0; i < marks.length; i++) {
    const end = i + 1 < marks.length ? marks[i + 1].start : markdown.length;
    out.push({ title: marks[i].title, body: markdown.slice(marks[i].bodyStart, end).trim() });
  }
  return out;
}

const isRiskSection = (title) => PLAN_RISK_SECTIONS.some((r) => title.includes(r));

const MD_COMPONENTS = {
  p: ({ node, ...props }) => <p style={{ margin: '4px 0', lineHeight: 1.7, color: 'var(--t16)' }} {...props} />,
  ul: ({ node, ...props }) => <ul style={{ margin: '4px 0', paddingLeft: '1.4em', color: 'var(--t16)' }} {...props} />,
  ol: ({ node, ...props }) => <ol style={{ margin: '4px 0', paddingLeft: '1.4em', color: 'var(--t16)' }} {...props} />,
  li: ({ node, ...props }) => <li style={{ margin: '2px 0', lineHeight: 1.65 }} {...props} />,
  // 正文强调走品牌色；临床危险语义留给 risk chip / planCardRisk（--danger），暖诊下不与 brand 混淆
  strong: ({ node, ...props }) => <strong style={{ fontWeight: 600, color: 'var(--brand-ink)' }} {...props} />,
  em: ({ node, ...props }) => <em style={{ color: 'var(--t21)' }} {...props} />,
  code: ({ node, ...props }) => (
    <code style={{
      background: 'var(--t11)', color: 'var(--t10)',
      padding: '1px 5px', borderRadius: 4, fontSize: '0.92em',
      border: '1px solid var(--t08)',
    }} {...props} />
  ),
  blockquote: ({ node, ...props }) => (
    <blockquote style={{
      margin: '6px 0', padding: '6px 10px',
      borderLeft: '3px solid var(--brand)',
      background: 'var(--brand-soft)', color: 'var(--t21)',
    }} {...props} />
  ),
  h3: ({ node, ...props }) => <h3 style={{ margin: '8px 0 4px', fontSize: 14, color: 'var(--t10)' }} {...props} />,
};

export default function DiagnosisWorkspace({ onExit, models = [], defaultModel = '', onRailStatusChange }) {
  // ============================================================
  // 病例队列（C4-C5）—— 多病例同时装载，activeId 切换当前视图
  // ------------------------------------------------------------
  // 每条 queue item 结构：
  //   {
  //     id (前端本地 uid, 稳定 key),
  //     backendCaseId (upload_<uuid> 或服务器 case_id),
  //     title, chiefComplaint,
  //     sources: [], summaries: [], plan: '', ragEvidence: [],
  //     status: STATUS.*,
  //     subStatus, humanReviewNeeded, humanReviewReason,
  //     planFromModel, error, planPreset, ragCorpusHint, enableRagHint,
  //     checked (批量勾选)
  //   }
  // ============================================================
  const emptyCase = (patch = {}) => ({
    id: genId(),
    backendCaseId: '',
    title: '未命名病例',
    chiefComplaint: '',
    sources: [],
    summaries: [],
    plan: '',
    ragEvidence: [],
    status: STATUS.EMPTY,
    subStatus: '',
    humanReviewNeeded: false,
    humanReviewReason: '',
    planFromModel: false,
    error: '',
    planPreset: '',
    checked: false,
    // 中间结果快照（G·5 tab）
    features: [],
    imagingReferences: [],
    ecgReferences: [],
    critiqueFeedback: [],
    planWarnings: [],
    scribeIterations: 0,
    critiqueIterations: 0,
    fallbackLevel: 'json',
    durationMs: 0,
    // 上传/解析阶段进度（PARSING 状态时用）
    parseProgress: null,
    // 生成阶段进度百分比（GENERATING 状态时用）；0-100
    progressPct: 0,
    // 新版核心输出（会议 2026-07-15）
    diagnoses: [],
    uncertainties: [],
    perSourceNarrative: {},
    ...patch,
  });
  const [queue, setQueue] = useState([]);
  const [activeId, setActiveId] = useState(null);
  const [batchRunning, setBatchRunning] = useState(false);
  const [batchProgress, setBatchProgress] = useState({ total: 0, done: 0, failed: 0 });
  // 2026-07-18 修 bug：清空全部后批量进度条不重置。用 ref 让 pollOnce/POST 早退，
  // 避免后端结果回来后又把 batchProgress 加满一次。
  const batchCancelRef = useRef(false);

  const activeCase = useMemo(
    () => queue.find((c) => c.id === activeId) || null,
    [queue, activeId],
  );

  // 派生：让下面 render 保留原命名，几乎不改
  const caseData = activeCase
    ? {
        case_id: activeCase.backendCaseId || activeCase.id,
        title: activeCase.title,
        chief_complaint: activeCase.chiefComplaint,
        planPreset: activeCase.planPreset,
        rag_evidence: activeCase.ragEvidence,
        server_case_id: activeCase.backendCaseId || undefined,
      }
    : null;
  const sources = activeCase?.sources || [];
  const summaries = activeCase?.summaries || [];
  const plan = activeCase?.plan || '';
  const ragEvidence = activeCase?.ragEvidence || [];
  const status = activeCase?.status || STATUS.EMPTY;
  const error = activeCase?.error || '';
  const planFromModel = !!activeCase?.planFromModel;
  const subStatus = activeCase?.subStatus || '';
  const humanReviewNeeded = !!activeCase?.humanReviewNeeded;
  const humanReviewReason = activeCase?.humanReviewReason || '';
  const parseProgress = activeCase?.parseProgress || null;
  const progressPct = activeCase?.progressPct || 0;
  // 中间结果快照
  const features = activeCase?.features || [];
  const imagingReferences = activeCase?.imagingReferences || [];
  const ecgReferences = activeCase?.ecgReferences || [];
  const critiqueFeedback = activeCase?.critiqueFeedback || [];
  const planWarnings = activeCase?.planWarnings || [];
  const scribeIterations = activeCase?.scribeIterations || 0;
  const critiqueIterations = activeCase?.critiqueIterations || 0;
  const fallbackLevel = activeCase?.fallbackLevel || 'json';
  const durationMs = activeCase?.durationMs || 0;
  // 新版结构化输出（会议 2026-07-15）
  const diagnoses = activeCase?.diagnoses || [];
  const uncertainties = activeCase?.uncertainties || [];
  const perSourceNarrative = activeCase?.perSourceNarrative || {};

  // 同步当前病例进度到左侧 chrome 状态条
  useEffect(() => {
    if (typeof onRailStatusChange !== 'function') return;
    let phase = 'idle';
    if (status.id === 'GENERATING') phase = 'generating';
    else if (status.id === 'DONE') phase = 'done';
    else if (status.id === 'ERROR') phase = 'error';
    onRailStatusChange({
      phase,
      subStatus,
      progressPct,
    });
  }, [onRailStatusChange, status.id, subStatus, progressPct]);

  // 更新指定 case（若 id 缺失则更新 activeId 那条）
  const updateCase = (id, patch) => {
    if (!id) return;
    setQueue((prev) => prev.map((c) => (c.id === id
      ? { ...c, ...(typeof patch === 'function' ? patch(c) : patch) }
      : c)));
  };
  const updateActive = (patch) => activeId && updateCase(activeId, patch);
  const removeCaseFromQueue = (id) => {
    setQueue((prev) => {
      const next = prev.filter((c) => c.id !== id);
      // 若删的是当前 active，切到下一条
      if (id === activeId) {
        const nextActive = next[0] ? next[0].id : null;
        setActiveId(nextActive);
      }
      return next;
    });
  };
  const toggleChecked = (id) => updateCase(id, (c) => ({ checked: !c.checked }));

  // 全局（非 per-case）UI state
  const [model, setModel] = useState(defaultModel || (models[0]?.name ?? ''));
  useEffect(() => {
    if (!models.length) return;
    setModel((prev) => {
      if (prev && models.some((m) => m.name === prev)) return prev;
      if (defaultModel && models.some((m) => m.name === defaultModel)) return defaultModel;
      return models[0].name;
    });
  }, [models, defaultModel]);
  // 与后端 RAG_ENABLED 对齐；关闭时不展示任何 RAG 进度/配置文案
  const [ragEnabled, setRagEnabled] = useState(false);
  const ragEnabledRef = useRef(false);
  const [enableRag, setEnableRag] = useState(false);
  const [ragCorpus, setRagCorpus] = useState('medras');
  const [editingId, setEditingId] = useState(null);
  const [editText, setEditText] = useState('');
  const [loadingServer, setLoadingServer] = useState(false);
  const [viewer, setViewer] = useState(null); // {kind, title, text?, files?, cid}
  const [viewerLoading, setViewerLoading] = useState(false);
  const [bigImg, setBigImg] = useState(null); // {cid, rel, name, frames, frame}
  const [promptModalOpen, setPromptModalOpen] = useState(false);
  const [reportEditOpen, setReportEditOpen] = useState(false);   // 保留但已不再使用（旧弹窗，已移除入口）
  const [toast, setToast] = useState('');
  // T4 内联编辑（2026-07-17）：右栏诊断/治疗方案分区可内联修改
  const [diagText, setDiagText] = useState('');
  const [treatText, setTreatText] = useState('');
  const [diagEditing, setDiagEditing] = useState(false);
  const [treatEditing, setTreatEditing] = useState(false);
  const [regenLoading, setRegenLoading] = useState(false);
  const [inlineSaving, setInlineSaving] = useState(false);
  // 中间栏当前 tab：'summary' | 'features' | 'imaging' | 'rag' | 'critique'
  const [midTab, setMidTab] = useState('summary');
  const fileInputRef = useRef(null);
  const folderInputRef = useRef(null);
  const pendingTypeRef = useRef('other');

  const modelLabel = (value) => {
    const hit = models.find((m) => m.name === value);
    return hit?.display_name || hit?.name || value || '未选择模型';
  };

  // 启动时读 healthz.rag_enabled（经 /api/med-mas 前缀；网关会 rewrite 到 /healthz）
  useEffect(() => {
    let cancelled = false;
    fetch(`${API_BASE}/healthz`)
      .then((r) => (r.ok ? r.json() : null))
      .then((d) => {
        if (cancelled || !d) return;
        const on = !!d.rag_enabled;
        ragEnabledRef.current = on;
        setRagEnabled(on);
        setEnableRag(on);
      })
      .catch(() => { /* 后端未就绪时保持关闭展示 */ });
    return () => { cancelled = true; };
  }, []);

  // RAG 关闭后若仍停在 rag tab，自动切回摘要
  useEffect(() => {
    if (!ragEnabled && midTab === 'rag') setMidTab('summary');
  }, [ragEnabled, midTab]);

  const includedSummaries = useMemo(() => {
    const includedSrcIds = new Set(sources.filter((s) => s.included && s.status === 'parsed').map((s) => s.id));
    return summaries.filter((sm) => includedSrcIds.has(sm.source_id));
  }, [sources, summaries]);

  const planSections = useMemo(() => parsePlanSections(plan), [plan]);

  // ── T4 右栏改造（2026-07-17 会议）─────────────────────────────────
  //   诊断（可内联编辑） + 治疗方案（可内联编辑），中间加"重新生成治疗方案"
  //   按钮。文本层去掉所有 [1][1,2] 引用；普通文本，不带彩色富文本。
  // 
  //   数据优先级：
  //     A) diagnoses[] 非空 → 从结构化字段组装诊断/治疗文本
  //     B) 兜底 → 从 planSections 里按 9 段标题分类
  const _cleanCitations = (t) => (t || '').replace(/\[\d+(?:\s*[,，、\s]\s*\d+)*\]/g, '').trim();

  const initialDiagText = useMemo(() => {
    if (diagnoses.length > 0) {
      // 2026-07-18 修 bug（老师反馈"少了这么多"）：
      //   ① 保留 parent_id 层级缩进（子诊断嵌套在父下面）
      //   ② 诊断栏聚焦"诊断本身 + 依据"；治疗方案 4 段全放到治疗栏
      const byId = {};
      diagnoses.forEach((d) => { byId[d.id] = d; });
      const children = {};
      const roots = [];
      for (const d of diagnoses) {
        const pid = d.parent_id;
        if (pid && byId[pid]) {
          if (!children[pid]) children[pid] = [];
          children[pid].push(d);
        } else {
          roots.push(d);
        }
      }
      const lines = [];
      const renderOne = (d, depth) => {
        const indent = '  '.repeat(depth);
        const prio = d.priority ? `【P${d.priority}】` : '';
        const cat = d.category ? `　·　${d.category}` : '';
        lines.push(`${indent}${prio}${d.name || ''}${cat}`);
        const ev = (d.evidence || []).filter(Boolean);
        if (ev.length) lines.push(`${indent}  依据：${ev.join('；')}`);
        lines.push('');
        (children[d.id] || []).forEach((c) => renderOne(c, depth + 1));
      };
      roots.forEach((d) => renderOne(d, 0));
      if (uncertainties.length > 0) {
        lines.push('【待确认项】');
        for (const u of uncertainties) lines.push(`  · ${u}`);
      }
      return _cleanCitations(lines.join('\n').replace(/\n{3,}/g, '\n\n').trim());
    }
    const wanted = ['建议诊断方向', '主要问题列表', '风险分层与危急提示', '待确认项'];
    return _cleanCitations(
      planSections
        .filter((s) => wanted.some((w) => (s.title || '').includes(w)))
        .map((s) => `【${s.title}】\n${s.body}`)
        .join('\n\n')
    );
  }, [diagnoses, uncertainties, planSections]);

  const initialTreatText = useMemo(() => {
    if (diagnoses.length > 0) {
      // 2026-07-18 修 bug：每条诊断显示完整 4 段方案（老师反馈"少了这么多"）
      //   状态评估 / 建议补充检查 / 并发症风险 / 治疗建议
      // 之前只拼了 2 段（checks + treatment），另 2 段跑到诊断栏了，
      // 医生看治疗方案栏觉得少一半。
      const blocks = [];
      for (const d of diagnoses) {
        const tp = d.treatment_plan || {};
        const se = (tp.status_eval || '').trim();
        const rc = (tp.recommended_checks || []).filter(Boolean);
        const cr = (tp.complication_risks || []).filter(Boolean);
        const tr = (tp.treatment || []).filter(Boolean);
        if (!se && !rc.length && !cr.length && !tr.length) continue;

        const prio = d.priority ? `【P${d.priority}】` : '';
        const lines = [`${prio}${d.name || ''}`];
        if (se) lines.push(`  · 当前状态评估：${se}`);
        if (rc.length) {
          lines.push('  · 建议补充检查：');
          rc.forEach((x) => lines.push(`      - ${x}`));
        }
        if (cr.length) lines.push(`  · 需警惕的并发症：${cr.join('；')}`);
        if (tr.length) {
          lines.push('  · 初步治疗建议：');
          tr.forEach((x) => lines.push(`      - ${x}`));
        }
        blocks.push(lines.join('\n'));
      }
      return _cleanCitations(blocks.join('\n\n'));
    }
    const wanted = ['建议检查与补充资料', '初步治疗与处置建议', '转诊/分级救治建议'];
    return _cleanCitations(
      planSections
        .filter((s) => wanted.some((w) => (s.title || '').includes(w)))
        .map((s) => `【${s.title}】\n${s.body}`)
        .join('\n\n')
    );
  }, [diagnoses, planSections]);

  // T4 useEffect: 每次 case 或初始文本变化，同步到编辑 state（重置编辑状态）
  useEffect(() => {
    setDiagText(initialDiagText);
    setDiagEditing(false);
    setTreatText(initialTreatText);
    setTreatEditing(false);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [activeId, initialDiagText, initialTreatText]);

  const missingTypes = useMemo(() => {
    const present = new Set(sources.filter((s) => s.included).map((s) => normType(s.type)));
    return SOURCE_TYPES.filter((t) => !present.has(t.id) && t.id !== 'other').map((t) => t.label);
  }, [sources]);

  // 批量可选：所有 checked 且 status 处于可跑状态的 case
  const checkedCases = queue.filter((c) => c.checked);
  const canBatchRun = checkedCases.some(
    (c) => c.status.id !== 'GENERATING' && c.backendCaseId,
  );

  // 全选：只勾"未跑/失败/完成/摘要就绪"，跳过正在跑的
  const selectableIds = queue
    .filter((c) => c.status.id !== 'GENERATING')
    .map((c) => c.id);
  const allSelected = selectableIds.length > 0
    && selectableIds.every((id) => queue.find((c) => c.id === id)?.checked);
  const toggleSelectAll = () => {
    const want = !allSelected;
    setQueue((prev) => prev.map((c) => (c.status.id === 'GENERATING'
      ? c
      : { ...c, checked: want })));
  };
  const removeCompleted = () => {
    setQueue((prev) => {
      const kept = prev.filter((c) => c.status.id !== 'DONE');
      if (!kept.find((c) => c.id === activeId)) {
        setActiveId(kept[0]?.id || null);
      }
      return kept;
    });
  };
  const clearQueue = () => {
    if (queue.some((c) => c.status.id === 'GENERATING')) {
      if (!window.confirm('有病例正在生成中，确认清空队列？（正在跑的后端请求不会被取消，但前端进度会立即重置）')) return;
    } else if (!window.confirm(`确认清空 ${queue.length} 例病例队列？`)) {
      return;
    }
    // 关键：告诉正在跑的 pollOnce 早退，别再更新已被清空的 queue
    batchCancelRef.current = true;
    setQueue([]);
    setActiveId(null);
    // 立即重置批量按钮 / 进度条状态（否则老师看到进度条卡满、按钮 disabled）
    setBatchRunning(false);
    setBatchProgress({ total: 0, done: 0, failed: 0 });
  };

  // ---- 病例操作 ----
  const loadSample = (sample) => {
    const item = emptyCase({
      backendCaseId: sample.case_id,
      title: sample.title,
      chiefComplaint: sample.chief_complaint,
      planPreset: sample.planPreset,
      ragEvidence: sample.rag_evidence || [],
      sources: sample.sources.map((s) => ({ ...s })),
      summaries: sample.summaries.map((s) => ({ ...s })),
      status: STATUS.SUMMARY_READY,
    });
    setQueue((prev) => [...prev, item]);
    setActiveId(item.id);
    setEnableRag(!!sample.enable_rag);
    setRagCorpus(sample.rag_corpus || 'medras');
    setEditingId(null);
  };

  const newCase = () => {
    const item = emptyCase({
      backendCaseId: `case_${Date.now().toString(36)}`,
      status: STATUS.EMPTY,
    });
    setQueue((prev) => [...prev, item]);
    setActiveId(item.id);
    setEditingId(null);
    return item;
  };

  // ---- 加载服务器端真实病例 ----
  // 若传入 targetCaseId，则加载指定 case；否则默认弹选择列表（保留当前"取第一条"逻辑）。
  const loadServerCase = async (targetCaseId = null) => {
    setLoadingServer(true);
    try {
      let cid = targetCaseId;
      if (!cid) {
        const listRes = await fetch(`${API_BASE}/diagnosis/cases`);
        if (!listRes.ok) throw new Error(`列举病例失败 HTTP ${listRes.status}`);
        const listData = await listRes.json();
        const cases = listData.cases || [];
        if (cases.length === 0) throw new Error('服务器上未找到病例目录');
        cid = cases[0].case_id;
      }
      // 若队列已有同 backendCaseId 的，直接切到那条
      const existing = queue.find((c) => c.backendCaseId === cid);
      if (existing) {
        setActiveId(existing.id);
        return existing;
      }
      const res = await fetch(`${API_BASE}/diagnosis/sample-case?case_id=${encodeURIComponent(cid)}`);
      if (!res.ok) throw new Error(`加载病例失败 HTTP ${res.status}`);
      const data = await res.json();
      const item = emptyCase({
        backendCaseId: data.case_id,
        title: data.title || `真实病例 ${data.case_id}`,
        chiefComplaint: data.chief_complaint || '',
        sources: data.sources || [],
        summaries: data.summaries || [],
        status: (data.summaries || []).length ? STATUS.SUMMARY_READY : STATUS.INPUT_READY,
      });
      setQueue((prev) => [...prev, item]);
      setActiveId(item.id);
      setEditingId(null);
      setEnableRag(false);
      return item;
    } catch (e) {
      // 若已 active 一条，把 error 挂它上；否则新建一个空 case 显示错误
      const msg = `加载服务器病例失败：${e.message}`;
      if (activeId) updateActive({ error: msg });
      else {
        const item = emptyCase({ error: msg, status: STATUS.ERROR });
        setQueue((prev) => [...prev, item]);
        setActiveId(item.id);
      }
      return null;
    } finally {
      setLoadingServer(false);
    }
  };

  // ---- 一键加载服务器所有病例（快速填满队列，配合批量生成）----
  const loadAllServerCases = async () => {
    setLoadingServer(true);
    try {
      const listRes = await fetch(`${API_BASE}/diagnosis/cases`);
      if (!listRes.ok) throw new Error(`列举病例失败 HTTP ${listRes.status}`);
      const listData = await listRes.json();
      const cases = listData.cases || [];
      if (cases.length === 0) throw new Error('服务器上未找到病例目录');
      // 已在队列的不重复加
      const existingIds = new Set(queue.map((c) => c.backendCaseId).filter(Boolean));
      const toLoad = cases.filter((c) => !existingIds.has(c.case_id));
      for (const c of toLoad) {
        // 顺序拉，避免瞬间打爆 sample-case（其内部会缓存，二次很快）
        // eslint-disable-next-line no-await-in-loop
        await loadServerCase(c.case_id);
      }
    } catch (e) {
      if (activeId) updateActive({ error: `批量加载失败：${e.message}` });
    } finally {
      setLoadingServer(false);
    }
  };

  // ---- 服务器路径配置：一次性把指定目录下所有子文件夹作为 case 入队（服务器病例目录）----
  const [serverPath, setServerPath] = useState('');
  const [scanError, setScanError] = useState('');
  const loadFromServerPath = async () => {
    const root = (serverPath || '').trim();
    if (!root) { setScanError('请填写服务器绝对路径（例如 /home/qiaoshijiao/med-mas/data/_bench20）'); return; }
    setLoadingServer(true);
    setScanError('');
    try {
      const res = await fetch(`${API_BASE}/diagnosis/scan-path`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ root }),
      });
      if (!res.ok) {
        const detail = await res.text().catch(() => '');
        throw new Error(`HTTP ${res.status} ${detail.slice(0, 200)}`);
      }
      const data = await res.json();
      if (data.warning && (!data.cases || data.cases.length === 0)) {
        setScanError(data.warning);
        return;
      }
      const existingIds = new Set(queue.map((c) => c.backendCaseId).filter(Boolean));
      const toLoad = (data.cases || []).filter((c) => !existingIds.has(c.case_id));
      // 每例走 sample-case 拉解析摘要（走缓存快）；这里并发跑，setTimeout 让 setState 有时间刷
      let addedCount = 0;
      for (const c of toLoad) {
        // eslint-disable-next-line no-await-in-loop
        await loadServerCase(c.case_id);
        addedCount++;
      }
      if (data.warning) setScanError(`已入队 ${addedCount} 例。${data.warning}`);
    } catch (e) {
      setScanError(`扫描失败：${e.message}`);
    } finally {
      setLoadingServer(false);
    }
  };

  // ---- 上传（单类 / 文件夹，统一走后端解析 CDA/DICOM）----
  const triggerUpload = (typeId) => {
    pendingTypeRef.current = typeId;
    if (fileInputRef.current) { fileInputRef.current.value = ''; fileInputRef.current.click(); }
  };
  const triggerFolderUpload = () => {
    if (folderInputRef.current) { folderInputRef.current.value = ''; folderInputRef.current.click(); }
  };

  // entries: [{ file, rel }]
  // med-mas 后端 (backend/api/diagnosis_service.save_upload_case) 会把所有文件按
  // rel_paths 保留原目录结构落盘到 data/uploads/upload_<uuid>/，包括 DICOM。
  // 于是完整病例目录会在服务器磁盘上 mirror 一份，后续 generate-plan 时后端
  // 能像访问 APP_DATA_ROOT 下的服务器病例一样跑完整 workflow（含影像判读）。
  // ingestFiles 语义：
  //   - forceNewCase=true（文件夹上传/loadAllServerCases）：每次总是新建 case，
  //     多个文件夹依次上传会得到多个独立队列项（并行进度条）
  //   - forceNewCase=false（单类型"+ 上传"追加）：追加到当前 activeId
  const ingestFiles = async (entries, { forceNewCase = false } = {}) => {
    // 决定写入哪个 case
    let workingId = activeId;
    if (forceNewCase || !workingId) {
      const item = newCase();
      workingId = item.id;
    }
    if (!entries.length) return;

    // 汇总总字节数供进度条使用
    let totalBytes = 0;
    for (const { file } of entries) totalBytes += file.size || 0;

    updateCase(workingId, {
      status: STATUS.PARSING,
      error: '',
      parseProgress: {
        phase: 'uploading',
        loaded: 0,
        total: totalBytes,
        n_files: entries.length,
        started_at: Date.now(),
        elapsed_ms: 0,
      },
    });

    const uploadForm = new FormData();
    const rels = [];
    for (const { file, rel } of entries) {
      uploadForm.append('files', file);
      rels.push(rel);
    }
    uploadForm.append('rel_paths', JSON.stringify(rels));

    // fetch 没有 upload progress，用 XMLHttpRequest；后端 parse 阶段用
    // setInterval 递增 elapsed_ms（后端目前没有中间进度事件，只能显示"已等待 x.xs"）。
    let backend = { sources: [], summaries: [] };
    let parsingTimer = null;
    try {
      backend = await new Promise((resolve, reject) => {
        const xhr = new XMLHttpRequest();
        xhr.open('POST', `${API_BASE}/diagnosis/parse-sources`, true);
        xhr.responseType = 'json';
        // 卡死修复（2026-07-16）：xhr.upload.onprogress 每 KB 触发（100+ 次/秒），
        // 每次都 setState 会拖垮 React（每次都 re-render 全部 20 张队列卡）。
        // throttle 到 500ms 只更 1 次；进度条平滑度足够。
        let lastProgressT = 0;
        xhr.upload.onprogress = (ev) => {
          if (!ev.lengthComputable) return;
          const now = Date.now();
          if (now - lastProgressT < 500) return;
          lastProgressT = now;
          updateCase(workingId, (c) => ({
            parseProgress: {
              ...(c.parseProgress || {}),
              phase: 'uploading',
              loaded: ev.loaded,
              total: ev.total,
              elapsed_ms: now - ((c.parseProgress || {}).started_at || now),
            },
          }));
        };
        xhr.upload.onload = () => {
          // 上传完成，切到"后端解析中"，timer 每 1s 刷 elapsed（原来 300ms 太频繁）
          updateCase(workingId, (c) => ({
            parseProgress: {
              ...(c.parseProgress || {}),
              phase: 'parsing',
              loaded: (c.parseProgress || {}).total || 0,
              elapsed_ms: Date.now() - ((c.parseProgress || {}).started_at || Date.now()),
            },
          }));
          if (parsingTimer == null) {
            parsingTimer = setInterval(() => {
              updateCase(workingId, (c) => (c.parseProgress ? ({
                parseProgress: {
                  ...c.parseProgress,
                  elapsed_ms: Date.now() - (c.parseProgress.started_at || Date.now()),
                },
              }) : {}));
            }, 1000);
          }
        };
        xhr.onload = () => {
          if (xhr.status >= 200 && xhr.status < 300) {
            resolve(xhr.response || {});
          } else {
            reject(new Error(`HTTP ${xhr.status} ${(xhr.statusText || '').slice(0, 120)}`));
          }
        };
        xhr.onerror = () => reject(new Error('网络错误：上传中断'));
        xhr.onabort = () => reject(new Error('上传已取消'));
        xhr.send(uploadForm);
      });
      // 后端返回的 case_id 是新建的 upload_<uuid>；写回 queue
      if (backend.case_id) {
        updateCase(workingId, (c) => ({
          backendCaseId: backend.case_id,
          title: c.title && c.title !== '未命名病例'
            ? c.title
            : `上传病例 ${backend.case_id.slice(-8)}`,
        }));
      }
    } catch (e) {
      if (parsingTimer) { clearInterval(parsingTimer); parsingTimer = null; }
      updateCase(workingId, {
        error: `资料解析失败：${e.message}`, status: STATUS.ERROR, parseProgress: null,
      });
      return;
    }
    if (parsingTimer) { clearInterval(parsingTimer); parsingTimer = null; }

    const nextSources = backend.sources || [];
    const nextSummaries = backend.summaries || [];

    if (backend.warning) {
      updateCase(workingId, (c) => ({
        error: backend.warning,
        sources: [...(c.sources || []), ...nextSources],
        summaries: [...(c.summaries || []), ...nextSummaries],
        status: STATUS.ERROR,
        parseProgress: null,
      }));
      return;
    }
    if (nextSources.length === 0) {
      updateCase(workingId, {
        error: '后端未识别出任何病例资料，请检查所上传文件夹是否含 医学影像/检查报告/检验报告/文书资料 至少一类子目录。',
        status: STATUS.ERROR,
        parseProgress: null,
      });
      return;
    }

    updateCase(workingId, (c) => ({
      sources: [...(c.sources || []), ...nextSources],
      summaries: [...(c.summaries || []), ...nextSummaries],
      status: (c.status.id === 'GENERATING' || c.status.id === 'DONE') ? c.status : STATUS.SUMMARY_READY,
      parseProgress: null,
    }));
  };

  // 单类上传：用类别中文名作为相对路径前缀，便于后端归类；追加到当前 case
  const handleFiles = async (fileList) => {
    const typeId = pendingTypeRef.current;
    const cat = labelOf(typeId);
    const entries = Array.from(fileList || []).map((file) => ({ file, rel: `${cat}/${file.name}` }));
    await ingestFiles(entries, { forceNewCase: false });
  };
  // 文件夹上传：每个文件夹 = 一个新病例（多次触发会得到多个独立队列项）
  const handleFolder = async (fileList) => {
    const entries = Array.from(fileList || []).map((file) => ({ file, rel: file.webkitRelativePath || file.name }));
    await ingestFiles(entries, { forceNewCase: true });
  };

  // ---- 拖拽多文件夹（批量拖入多文件夹）--------------------------
  const [dragActive, setDragActive] = useState(false);
  const [dropCount, setDropCount] = useState(0);
  const dragCounterRef = useRef(0);

  // 递归读取 FileSystemDirectoryEntry 下所有文件（跳过 .DS_Store 等隐藏文件）
  // 关键约定：返回的 rel 是相对于 dirEntry 的路径（不含 dirEntry.name 本身）
  //   例如 dirEntry=FA001_01，含 文书资料/入院记录.xml，返回 rel="文书资料/入院记录.xml"
  // 之前的 bug：递归子目录时上层又把子目录名拼一次，导致 rel="文书资料/FA001_01/文书资料/入院记录.xml"，
  // 后端 save_upload_case 剥前缀后剩残缺路径，parse_case_dir 找不到 4 类子目录 → sources 为空。
  // 修复：只用 entry.fullPath（相对 drop 根的绝对路径），剥掉 "/dirEntry.name/" 前缀。
  const readAllFilesInEntry = async (dirEntry) => {
    const out = [];
    const rootPrefix = '/' + dirEntry.name + '/'; // "/FA001_01/"
    const walk = async (entry) => {
      if (entry.isFile) {
        if (entry.name.startsWith('.')) return;
        const file = await new Promise((res, rej) => entry.file(res, rej));
        let rel = entry.fullPath || '';
        if (rel.startsWith(rootPrefix)) rel = rel.slice(rootPrefix.length);
        else if (rel.startsWith('/')) rel = rel.slice(1);
        out.push({ file, rel });
      } else if (entry.isDirectory) {
        const reader = entry.createReader();
        // eslint-disable-next-line no-constant-condition
        while (true) {
          const batch = await new Promise((res, rej) => reader.readEntries(res, rej));
          if (!batch || batch.length === 0) break;
          for (const child of batch) {
            // eslint-disable-next-line no-await-in-loop
            await walk(child);
          }
        }
      }
    };
    await walk(dirEntry);
    return out;
  };

  // 处理 drop：分离出所有顶层 directory entries，每个 → 一个新 case
  const handleDrop = async (ev) => {
    ev.preventDefault();
    ev.stopPropagation();
    dragCounterRef.current = 0;
    setDragActive(false);
    setDropCount(0);
    const items = ev.dataTransfer?.items;
    if (!items || items.length === 0) return;

    const folderEntries = [];
    const looseFiles = [];
    for (let i = 0; i < items.length; i++) {
      const item = items[i];
      const entry = item.webkitGetAsEntry?.();
      if (entry && entry.isDirectory) {
        folderEntries.push(entry);
      } else if (entry && entry.isFile) {
        // 拖入的散文件：拼成一个"未命名 drop"case
        const file = await new Promise((res, rej) => entry.file(res, rej));
        looseFiles.push({ file, rel: file.name });
      }
    }

    // 大量文件夹场景（>= 6 个）建议先弹提示，让用户改用"服务器路径"入口
    if (folderEntries.length >= 6) {
      const ok = window.confirm(
        `检测到 ${folderEntries.length} 个文件夹拖入。\n\n` +
        `大批量上传会消耗 ${folderEntries.length * 90} MB+ 网络带宽，浏览器可能卡顿。\n\n` +
        `⚡ 强烈建议改用左栏「服务器数据集绝对路径」入口（秒扫入队 0 上传流量）\n` +
        `如果数据已在服务器上，请点击"取消"并使用该入口。\n\n` +
        `点击"确定"仍要走拖拽上传路径。`
      );
      if (!ok) return;
    }

    // 限流：同时最多 4 个 case 走 ingestFiles，避免 40 个 FormData 同时构建
    // 拖垮浏览器（每个 FormData 持有 48 个 File 引用；40 × 48 = 1920 引用）
    const CONCURRENCY = 4;
    let idx = 0;
    const runNext = async () => {
      while (idx < folderEntries.length) {
        const my = idx++;
        const dir = folderEntries[my];
        try {
          const files = await readAllFilesInEntry(dir);
          if (files.length === 0) continue;
          // 每个 case 内部又是 await XHR 结束才 return；这里 await 让并发窗口不超过 4
          await ingestFiles(files, { forceNewCase: true });
        } catch (e) {
          // 单个失败不阻止其他
          console.warn('[drop] one folder failed:', dir.name, e);
        }
      }
    };
    const workers = [];
    for (let k = 0; k < Math.min(CONCURRENCY, folderEntries.length); k++) {
      workers.push(runNext());
    }
    // 不 await，让 UI 立即响应；后台并发跑
    Promise.all(workers).catch(() => {});
    if (looseFiles.length > 0) {
      void ingestFiles(looseFiles, { forceNewCase: true });
    }
  };

  // dragenter/leave 计数（子元素冒泡不会误触）
  const handleDragEnter = (ev) => {
    ev.preventDefault();
    ev.stopPropagation();
    dragCounterRef.current += 1;
    // 只对含 items 的拖拽反应
    if (ev.dataTransfer && ev.dataTransfer.types && ev.dataTransfer.types.includes('Files')) {
      setDragActive(true);
      setDropCount(ev.dataTransfer.items ? ev.dataTransfer.items.length : 0);
    }
  };
  const handleDragOver = (ev) => {
    ev.preventDefault();
    ev.stopPropagation();
    if (ev.dataTransfer) ev.dataTransfer.dropEffect = 'copy';
  };
  const handleDragLeave = (ev) => {
    ev.preventDefault();
    ev.stopPropagation();
    dragCounterRef.current -= 1;
    if (dragCounterRef.current <= 0) {
      dragCounterRef.current = 0;
      setDragActive(false);
      setDropCount(0);
    }
  };

  const removeSource = (id) => {
    updateActive((c) => ({
      sources: (c.sources || []).filter((s) => s.id !== id),
      summaries: (c.summaries || []).filter((s) => s.source_id !== id),
    }));
  };

  const toggleInclude = (id) => {
    updateActive((c) => ({
      sources: (c.sources || []).map((s) => (s.id === id && s.status !== 'failed'
        ? { ...s, included: !s.included }
        : s)),
    }));
  };

  // ---- 查看原始资料（CDA 全文 / DICOM 影像）----
  const openViewer = async (sm) => {
    const src = sources.find((s) => s.id === sm.source_id);
    const cid = caseData?.server_case_id;
    // 服务器病例：走后端查看原文件
    if (src?.rel && cid) {
      setViewerLoading(true);
      setViewer({ kind: src.view_kind === 'image_series' ? 'image' : 'text', title: sm.label, files: [], cid });
      try {
        const res = await fetch(`${API_BASE}/diagnosis/source-view?case_id=${encodeURIComponent(cid)}&rel=${encodeURIComponent(src.rel)}`);
        const d = await res.json();
        if (d.kind === 'image_series') setViewer({ kind: 'image', title: sm.label, files: d.files || [], cid });
        else if (d.kind === 'text') setViewer({ kind: 'text', title: sm.label, text: d.full_text || sm.summary, cid });
        else setViewer({ kind: 'text', title: sm.label, text: d.note || sm.summary, cid });
      } catch (e) {
        setViewer({ kind: 'text', title: sm.label, text: `查看失败：${e.message}\n\n${sm.summary || ''}`, cid });
      } finally {
        setViewerLoading(false);
      }
      return;
    }
    // 上传/样例：展示已解析摘要文本（影像无像素则提示）
    if (src?.view_kind === 'image_series' || normType(sm.source_type) === 'medical_image') {
      setViewer({ kind: 'text', title: sm.label, text: (sm.summary || '') + '\n\n（影像像素未上传，如需浏览 DICOM 请用「加载服务器真实病例」）' });
    } else {
      setViewer({ kind: 'text', title: sm.label, text: sm.summary || '（无内容）' });
    }
  };
  const dicomFrameUrl = (cid, rel, frame, max) =>
    `${API_BASE}/diagnosis/dicom-frame?case_id=${encodeURIComponent(cid)}&rel=${encodeURIComponent(rel)}&frame=${frame || 0}&max_side=${max || 1024}`;

  // ---- 摘要编辑 ----
  const startEdit = (sm) => { setEditingId(sm.source_id); setEditText(sm.summary || ''); };
  const saveEdit = () => {
    updateActive((c) => ({
      summaries: (c.summaries || []).map((s) => (s.source_id === editingId ? { ...s, summary: editText } : s)),
    }));
    setEditingId(null);
  };

  // ---- 生成方案（单例）----
  // 支持传入 caseId 单独跑某一条队列项（批量模式复用）
  const generatePlanFor = async (targetId = activeId) => {
    if (!targetId) return;
    const item = queue.find((c) => c.id === targetId);
    if (!item) return;
    const backendCaseId = item.backendCaseId;
    // 计算 includedSummaries（对该 case）
    const includedSrcIds = new Set(
      (item.sources || []).filter((s) => s.included && s.status === 'parsed').map((s) => s.id),
    );
    const includedSum = (item.summaries || []).filter((sm) => includedSrcIds.has(sm.source_id));
    if (includedSum.length === 0) {
      updateCase(targetId, { error: '没有已纳入且解析完成的资料，无法生成方案。' });
      return;
    }
    if (!backendCaseId) {
      updateCase(targetId, { error: '后端 case_id 缺失（可能上传流程未完成）。请重新上传病例文件夹。' });
      return;
    }
    updateCase(targetId, {
      status: STATUS.GENERATING,
      error: '',
      plan: '',
      subStatus: '工作流启动…',
      progressPct: 1,
      humanReviewNeeded: false,
      humanReviewReason: '',
    });
    try {
      const fd = new FormData();
      fd.append('case_id', backendCaseId);
      fd.append('chief_complaint', item.chiefComplaint || '');
      if (model) fd.append('model', model);

      let finalPayload = null;
      let sseErr = null;
      await sseFetch(`${API_BASE}/diagnosis/generate-plan/stream`, {
        method: 'POST',
        body: fd,
        onEvent: (kind, evt) => {
          const p = evt?.payload || {};
          if (kind === 'report.final') {
            finalPayload = p;
          } else if (kind === 'workflow.error') {
            sseErr = new Error(p.message || 'workflow.error');
          } else {
            // 配置关闭时忽略 rag.*，避免进度条出现「RAG 检索…」
            if ((kind === 'rag.begin' || kind === 'rag.done')
                && (!ragEnabledRef.current || p.skipped)) {
              return;
            }
            const label = formatSseProgress(kind, evt);
            const pct = estimateSseProgress(kind, evt);
            const patch = {};
            if (label) patch.subStatus = label;
            if (pct !== null) patch.progressPct = pct;
            if (Object.keys(patch).length) updateCase(targetId, patch);
          }
        },
      });
      if (sseErr) throw sseErr;
      if (!finalPayload) throw new Error('SSE 流未返回 report.final');
      const data = finalPayload;
      const md = (data.plan_markdown || '').trim();
      if (!md) throw new Error('模型未返回方案内容');
      const ev = Array.isArray(data.rag_evidence) && data.rag_evidence.length
        ? data.rag_evidence
        : (item.ragEvidence || []);
      const hr = data.human_review || {};
      const needsHuman = !!(hr.needed || data.human_review_needed);
      updateCase(targetId, {
        plan: md,
        ragEvidence: ev,
        planFromModel: true,
        humanReviewNeeded: needsHuman,
        humanReviewReason: hr.reason || data.human_review_reason || '',
        subStatus: needsHuman ? '完成（需人工复核）' : '完成',
        status: STATUS.DONE,
        progressPct: 100,
        // 中间结果快照
        features: Array.isArray(data.features) ? data.features : [],
        imagingReferences: Array.isArray(data.imaging_references) ? data.imaging_references : [],
        ecgReferences: Array.isArray(data.ecg_references) ? data.ecg_references : [],
        critiqueFeedback: Array.isArray(data.critique_feedback) ? data.critique_feedback : [],
        planWarnings: Array.isArray(data.warnings) ? data.warnings : [],
        scribeIterations: Number(data.scribe_iterations || 0),
        critiqueIterations: Number(data.critique_iterations || 0),
        fallbackLevel: String(data.fallback_level || 'json'),
        durationMs: Number(data.duration_ms || 0),
        // 新版结构化输出（会议 2026-07-15）
        diagnoses: Array.isArray(data.diagnoses) ? data.diagnoses : [],
        uncertainties: Array.isArray(data.uncertainties) ? data.uncertainties : [],
        perSourceNarrative: data.per_source_narrative || {},
      });
    } catch (e) {
      if (item.planPreset) {
        updateCase(targetId, {
          plan: item.planPreset,
          ragEvidence: item.ragEvidence || [],
          planFromModel: false,
          status: STATUS.DONE,
          subStatus: '已回退到样例预设',
          error: `模型生成失败，已回退到样例预设方案：${e.message}`,
        });
      } else {
        updateCase(targetId, {
          status: STATUS.ERROR,
          subStatus: '',
          error: `生成失败：${e.message}`,
        });
      }
    }
  };

  // 单例入口（顶栏按钮）
  const generatePlan = () => generatePlanFor(activeId);

  // 批量生成 · 后端并发 + 前端轮询模式
  // ~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~
  // 后端 vLLM 全速并发跑（可通过 LLM_MAX_CONCURRENT_REQUESTS env 调整，
  // 默认 6，可提高到 8+）；前端只用 2 个 HTTP slot：
  //   · 1 个长 POST /api/diagnosis/batch（等所有 case 跑完才返回）
  //   · 1 个每 1.5s POST /api/diagnosis/batch-status 短轮询（拿实时进度）
  // 剩下 4 个 slot 完全空闲给「查看影像/编辑报告/Prompt 设置/DICOM 缩略图」
  //
  // 单例（顶栏"生成诊疗方案"按钮）仍走 SSE 保持极致实时，只占 1 slot。
  const generatePlanBatch = async () => {
    const targets = queue.filter(
      (c) => c.checked && c.backendCaseId && c.status.id !== 'GENERATING',
    );
    if (targets.length === 0) return;
    const caseIds = targets.map((c) => c.backendCaseId);
    const idMap = new Map(targets.map((c) => [c.backendCaseId, c.id]));

    setBatchRunning(true);
    setBatchProgress({ total: targets.length, done: 0, failed: 0 });
    // 重置取消信号（前一轮 clearQueue 可能置为 true）
    batchCancelRef.current = false;
    // 立即把所有 target 标 GENERATING
    for (const c of targets) {
      updateCase(c.id, {
        status: STATUS.GENERATING,
        error: '',
        subStatus: '排队中…',
        progressPct: 1,
      });
    }

    const finished = new Set();
    let pollingActive = true;

    const pollOnce = async () => {
      // 用户点了"清空全部" → 直接放弃后续更新
      if (batchCancelRef.current) return;
      try {
        const res = await fetch(`${API_BASE}/diagnosis/batch-status`, {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ case_ids: caseIds }),
        });
        if (!res.ok) return;
        if (batchCancelRef.current) return;
        const data = await res.json();
        for (const it of (data.items || [])) {
          const cid = it.case_id;
          const qid = idMap.get(cid);
          if (!qid) continue;

          // 1. 更新实时子进度（每次轮询都刷新，即使还没完成）
          if (!finished.has(cid)) {
            const patch = {};
            const sub = it.sub_status || '';
            // 配置关闭时过滤掉后端偶发的 RAG 进度文案
            if (sub && !( !ragEnabledRef.current && /RAG/.test(sub) )) {
              patch.subStatus = sub;
            }
            if (typeof it.progress_pct === 'number') patch.progressPct = it.progress_pct;
            if (Object.keys(patch).length) updateCase(qid, patch);
          }

          // 2. 完成落库后：拉 report 回填 plan_markdown 与全部字段
          // 关键：用 progress_tracker.stage='done' 判定"本次批量已完成"，
          // 不用 has_report（那是"SQLite 里有过任何一次报告"，第二次跑同一批
          // case 时旧 report 还没被覆盖，has_report 一直是 true 会导致前端
          // 立即误判为完成、显示旧数据）。后端 generate_plan_for_case 入口
          // 会 start_case(cid) 把 stage 从 done 重置为 running，跑完 mark_done
          // 才置 done → 前端只在 stage=done 时才判定完成。
          if (!finished.has(cid) && it.stage === 'done') {
            finished.add(cid);
            try {
              const r = await fetch(`${API_BASE}/diagnosis/report/${encodeURIComponent(cid)}`);
              if (r.ok) {
                const rep = await r.json();
                const md = (rep.report_md || '').trim();
                const needs = !!it.human_review_needed;
                updateCase(qid, {
                  plan: md,
                  planFromModel: true,
                  status: STATUS.DONE,
                  progressPct: 100,
                  subStatus: needs ? '完成（需人工复核）' : '完成',
                  humanReviewNeeded: needs,
                  humanReviewReason: it.human_review_reason || '',
                  features: Array.isArray(rep.features) ? rep.features : [],
                  imagingReferences: Array.isArray(rep.imaging_references) ? rep.imaging_references : [],
                  ecgReferences: Array.isArray(rep.ecg_references) ? rep.ecg_references : [],
                  critiqueFeedback: [],
                  planWarnings: Array.isArray(rep.warnings) ? rep.warnings : [],
                  scribeIterations: Number(rep.scribe_iterations || 0),
                  critiqueIterations: Number(rep.critique_iterations || 0),
                  fallbackLevel: String(rep.fallback_level || 'json'),
                  durationMs: Number(rep.duration_ms || 0),
                  ragEvidence: Array.isArray(rep.rag_evidence) ? rep.rag_evidence : [],
                  // 新版核心输出
                  diagnoses: Array.isArray(rep.diagnoses) ? rep.diagnoses : [],
                  uncertainties: Array.isArray(rep.uncertainties) ? rep.uncertainties : [],
                  perSourceNarrative: rep.per_source_narrative || {},
                });
              } else {
                updateCase(qid, { status: STATUS.DONE, progressPct: 100, subStatus: '完成' });
              }
            } catch (_) {
              updateCase(qid, { status: STATUS.DONE, progressPct: 100, subStatus: '完成' });
            }
            setBatchProgress((p) => ({
              ...p,
              done: p.done + 1,
              failed: p.failed + (it.status === 'failed' ? 1 : 0),
            }));
          } else if (!finished.has(cid) && it.stage === 'failed') {
            // 后端 workflow 内部异常 → progress_tracker mark_failed 会置 stage=failed
            finished.add(cid);
            updateCase(qid, {
              status: STATUS.ERROR,
              progressPct: 100,
              subStatus: it.sub_status || '失败',
              error: it.progress_error || it.sub_status || '生成失败',
            });
            setBatchProgress((p) => ({
              ...p,
              done: p.done + 1,
              failed: p.failed + 1,
            }));
          }
        }
      } catch (_) { /* 轮询失败不阻塞主 POST */ }
    };

    const pollTimer = setInterval(() => {
      if (!pollingActive || batchCancelRef.current) { clearInterval(pollTimer); return; }
      pollOnce();
    }, 1500);
    pollOnce();

    try {
      // 主长 POST：等后端全部跑完才返回
      const res = await fetch(`${API_BASE}/diagnosis/batch`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ case_ids: caseIds }),
      });
      if (!res.ok) {
        const t = await res.text().catch(() => '');
        throw new Error(`HTTP ${res.status} ${t.slice(0, 200)}`);
      }
      if (!batchCancelRef.current) await pollOnce();  // 兜底最后一次
    } catch (e) {
      if (!batchCancelRef.current) {
        for (const c of targets) {
          if (!finished.has(c.backendCaseId)) {
            updateCase(c.id, { status: STATUS.ERROR, error: `批量失败：${e.message}` });
          }
        }
      }
    } finally {
      pollingActive = false;
      clearInterval(pollTimer);
      // 若期间用户点了清空，clearQueue 已经把 batchRunning/batchProgress 归零，
      // 这里就不要再改动（防止最后一刻覆盖成"3s 后归零"覆盖用户的即时清空）
      if (!batchCancelRef.current) {
        setBatchRunning(false);
        setTimeout(() => setBatchProgress({ total: 0, done: 0, failed: 0 }), 3000);
      }
    }
  };

  // ---- 导出 / 复制 ----
  // 正式病历文书：与 PDF 同源，由后端 /diagnosis/export-md 生成（不再本地拼装）
  const fetchExportMdText = async () => {
    const cid = activeCase?.backendCaseId || caseData?.case_id;
    if (!cid) throw new Error('无有效病例');
    const res = await fetch(
      `${API_BASE}/diagnosis/export-md?case_id=${encodeURIComponent(cid)}`,
    );
    if (!res.ok) {
      const detail = await res.text().catch(() => '');
      throw new Error(`HTTP ${res.status} ${detail.slice(0, 160)}`);
    }
    // 去掉 UTF-8 BOM（若有）
    const raw = await res.text();
    return raw.replace(/^\uFEFF/, '');
  };

  const copyResult = async () => {
    let text = '';
    try {
      text = await fetchExportMdText();
    } catch (e) {
      setToast(`复制失败：${e.message}`);
      setTimeout(() => setToast(''), 3500);
      return;
    }
    let ok = false;
    // 优先 Clipboard API（要求 HTTPS 或 localhost；普通 HTTP 不满足）
    try {
      if (navigator.clipboard && window.isSecureContext) {
        await navigator.clipboard.writeText(text);
        ok = true;
      }
    } catch (_) { /* fallthrough */ }
    // fallback：临时 textarea + execCommand('copy')（HTTP 场景可用）
    if (!ok) {
      try {
        const ta = document.createElement('textarea');
        ta.value = text;
        ta.setAttribute('readonly', '');
        ta.style.position = 'fixed';
        ta.style.top = '-9999px';
        ta.style.opacity = '0';
        document.body.appendChild(ta);
        ta.focus();
        ta.select();
        ta.setSelectionRange(0, text.length);
        ok = document.execCommand('copy');
        document.body.removeChild(ta);
      } catch (_) {}
    }
    setToast(ok
      ? `已复制到剪贴板（${text.length} 字符）`
      : '复制失败，请手动 Ctrl+A 全选后 Ctrl+C');
    setTimeout(() => setToast(''), 2500);
  };
  const exportResult = async () => {
    const cid = activeCase?.backendCaseId || caseData?.case_id;
    if (!cid) {
      setToast('无有效病例，无法导出 MD');
      setTimeout(() => setToast(''), 2500);
      return;
    }
    try {
      const res = await fetch(
        `${API_BASE}/diagnosis/export-md?case_id=${encodeURIComponent(cid)}`,
      );
      if (!res.ok) {
        const detail = await res.text().catch(() => '');
        throw new Error(`HTTP ${res.status} ${detail.slice(0, 160)}`);
      }
      const blob = await res.blob();
      const url = URL.createObjectURL(blob);
      const a = document.createElement('a');
      a.href = url;
      a.download = `${cid}_诊断报告.md`;
      a.click();
      URL.revokeObjectURL(url);
      setToast('MD 已开始下载');
      setTimeout(() => setToast(''), 2500);
    } catch (e) {
      setToast(`MD 导出失败：${e.message}`);
      setTimeout(() => setToast(''), 3500);
    }
  };

  const exportPdf = async () => {
    const cid = activeCase?.backendCaseId || caseData?.case_id;
    if (!cid) {
      setToast('无有效病例，无法导出 PDF');
      setTimeout(() => setToast(''), 2500);
      return;
    }
    try {
      const res = await fetch(
        `${API_BASE}/diagnosis/export-pdf?case_id=${encodeURIComponent(cid)}`,
      );
      if (!res.ok) {
        const detail = await res.text().catch(() => '');
        throw new Error(`HTTP ${res.status} ${detail.slice(0, 160)}`);
      }
      const blob = await res.blob();
      const url = URL.createObjectURL(blob);
      const a = document.createElement('a');
      a.href = url;
      a.download = `${cid}_诊断报告.pdf`;
      a.click();
      URL.revokeObjectURL(url);
      setToast('PDF 已开始下载');
      setTimeout(() => setToast(''), 2500);
    } catch (e) {
      setToast(`PDF 导出失败：${e.message}`);
      setTimeout(() => setToast(''), 3500);
    }
  };

  // 保存医生编辑后的报告：调后端 PUT /api/diagnosis/report/{case_id} 覆盖 report_md
  // 并同步更新本地 activeCase.plan（这样中间栏立刻反映最新）
  const saveEditedReport = async (newReportMd) => {
    if (!activeCase || !activeCase.backendCaseId) throw new Error('无有效 case');
    const res = await fetch(`${API_BASE}/diagnosis/report/${encodeURIComponent(activeCase.backendCaseId)}`, {
      method: 'PUT',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ report_md: newReportMd }),
    });
    if (!res.ok) {
      const t = await res.text().catch(() => '');
      throw new Error(`HTTP ${res.status} ${t.slice(0, 200)}`);
    }
    updateCase(activeCase.id, { plan: newReportMd });
    return await res.json();
  };

  // T4.5 内联"重新生成治疗方案"：把当前诊断文本发给后端，让 LLM 只重生治疗部分
  const handleRegenTreatment = async () => {
    if (!activeCase?.backendCaseId) {
      setToast('无有效 case_id'); setTimeout(() => setToast(''), 2000); return;
    }
    if (!diagText.trim()) {
      setToast('诊断文本为空，无法生成治疗方案'); setTimeout(() => setToast(''), 2000); return;
    }
    setRegenLoading(true);
    try {
      const fd = new FormData();
      fd.append('case_id', activeCase.backendCaseId);
      fd.append('diagnosis_text', diagText);
      const res = await fetch(`${API_BASE}/diagnosis/regenerate-treatment`, {
        method: 'POST',
        body: fd,
      });
      if (!res.ok) {
        const t = await res.text().catch(() => '');
        throw new Error(`HTTP ${res.status} ${t.slice(0, 200)}`);
      }
      const d = await res.json();
      const newTreat = _cleanCitations(d.treatment_text || '');
      setTreatText(newTreat);
      setTreatEditing(false);
      setToast('已根据修改后的诊断重新生成治疗方案');
      setTimeout(() => setToast(''), 3000);
    } catch (e) {
      setToast(`重新生成失败：${e.message}`);
      setTimeout(() => setToast(''), 3500);
    } finally {
      setRegenLoading(false);
    }
  };

  // 内联保存：把诊断 + 治疗方案组装成新 markdown 存回后端
  const handleSaveInline = async () => {
    if (!activeCase?.backendCaseId) return;
    setInlineSaving(true);
    try {
      const combined = `### 【诊断】\n\n${diagText.trim()}\n\n### 【治疗方案】\n\n${treatText.trim()}\n`;
      await saveEditedReport(combined);
      setDiagEditing(false);
      setTreatEditing(false);
      setToast('报告已保存到服务器');
      setTimeout(() => setToast(''), 2000);
    } catch (e) {
      setToast(`保存失败：${e.message}`);
      setTimeout(() => setToast(''), 3500);
    } finally {
      setInlineSaving(false);
    }
  };

  // Excel 导出：勾选的 case 中 status.DONE 的一行一例
  const exportCheckedToExcel = async () => {
    const targets = queue.filter((c) => c.checked && c.status.id === 'DONE' && (c.plan || '').trim());
    if (targets.length === 0) {
      alert('请先勾选至少一个已完成的病例。');
      return;
    }
    // 动态 import xlsx（体积大，仅在导出时加载）
    try {
      const XLSX = await import('xlsx');
      const rows = [['病例ID', '诊疗报告全文']];
      for (const c of targets) {
        rows.push([c.backendCaseId || c.id, c.plan || '']);
      }
      const ws = XLSX.utils.aoa_to_sheet(rows);
      // 设列宽：ID 25 char，报告 120 char
      ws['!cols'] = [{ wch: 30 }, { wch: 120 }];
      const wb = XLSX.utils.book_new();
      XLSX.utils.book_append_sheet(wb, ws, '诊疗报告');
      const ts = new Date().toISOString().replace(/[:.]/g, '-').slice(0, 19);
      XLSX.writeFile(wb, `med-mas_reports_${ts}.xlsx`);
      setToast(`已导出 ${targets.length} 例诊疗报告`);
      setTimeout(() => setToast(''), 2500);
    } catch (e) {
      setToast(`Excel 导出失败：${e.message}`);
      setTimeout(() => setToast(''), 3500);
    }
  };

  const grouped = SOURCE_TYPES.map((t) => ({ type: t, items: sources.filter((s) => normType(s.type) === t.id) }));

  return (
    <div
      style={S.shell}
      onDragEnter={handleDragEnter}
      onDragOver={handleDragOver}
      onDragLeave={handleDragLeave}
      onDrop={handleDrop}
    >
      <style>{`@keyframes medmas_spin { to { transform: rotate(360deg); } }`}</style>
      {dragActive && (
        <div style={S.dropOverlay}>
          <div style={S.dropCard}>
            <div style={S.dropIcon}>📂</div>
            <div style={S.dropTitle}>释放以批量导入病例</div>
            <div style={S.dropHint}>
              检测到 <b>{dropCount}</b> 个拖拽项<br />
              每个文件夹将新建 1 个病例，并发上传（可继续拖入其他文件夹）
            </div>
          </div>
        </div>
      )}
      <input ref={fileInputRef} type="file" multiple style={{ display: 'none' }} onChange={(e) => handleFiles(e.target.files)} />
      <input
        ref={(el) => { folderInputRef.current = el; if (el) { el.webkitdirectory = true; el.directory = true; } }}
        type="file" multiple style={{ display: 'none' }} onChange={(e) => handleFolder(e.target.files)}
      />

      {/* 顶部栏 */}
      <header style={S.header}>
        <div style={S.headLeft}>
          <div style={S.sysName}>重症辅助诊疗智能体助手</div>
        </div>
        <div style={S.headRight}>
          {/* 需人工复核蓝牌 */}
          {humanReviewNeeded && status.id === 'DONE' && (
            <div style={S.humanReviewBadge} title={humanReviewReason || '模型建议由主治医生复核'}>
              🩺 需人工复核
            </div>
          )}
          <select style={S.modelSel} value={model} onChange={(e) => setModel(e.target.value)} title="模型版本">
            {models.length === 0 && <option value="">暂无可用模型</option>}
            {models.map((m) => (
              <option key={m.name} value={m.name}>
                {m.display_name || m.name}
              </option>
            ))}
          </select>
          <button style={S.btnGhost} onClick={() => setPromptModalOpen(true)} title="配置各 agent 的 prompt 模板">⚙ Prompt 设置</button>
          <button
            style={{ ...S.btnGhost, borderColor: 'var(--ok)', color: 'var(--ok)' }}
            onClick={exportCheckedToExcel}
            disabled={queue.filter((c) => c.checked && c.status.id === 'DONE').length === 0}
            title="导出所有勾选且已完成病例的诊疗报告为 Excel（一行一例：id + 报告全文）"
          >
            📊 导出选中（{queue.filter((c) => c.checked && c.status.id === 'DONE').length}）
          </button>
          <button style={S.btnPrimary} disabled={status.id === 'GENERATING' || !caseData} onClick={generatePlan}>
            {status.id === 'GENERATING' ? `生成中 ${Math.round(progressPct)}%` : '生成诊疗方案'}
          </button>
        </div>
      </header>

      {/* Prompt 配置弹层 */}
      {promptModalOpen && (
        <PromptSettingsModal apiBase={API_BASE} onClose={() => setPromptModalOpen(false)} />
      )}
      {/* T4 (2026-07-17): ReportEditModal 已停用；右栏改内联编辑 */}

      {/* toast 提示（复制/保存/导出反馈） */}
      {toast && <div style={S.toast}>{toast}</div>}

      {error && <div style={S.errorBar}>{error}</div>}

      {/* 三栏工作台 */}
      <div style={S.body}>
        {/* 左：多源输入 + 病例队列 */}
        <aside style={S.colLeft}>
          {/* 队列面板：任何时候都显示 */}
          <div style={S.queueBox}>
            <div style={S.queueHead}>
              <span style={S.queueTitle}>
                {queue.length > 0 && (
                  <input
                    type="checkbox"
                    checked={allSelected}
                    onChange={toggleSelectAll}
                    style={{ ...S.queueCheck, marginRight: 6, verticalAlign: 'middle' }}
                    title={allSelected ? '取消全选' : '全选（跳过正在跑的）'}
                  />
                )}
                病例队列
              </span>
              <span style={S.queueCount}>
                {checkedCases.length > 0 && (
                  <span style={{ marginRight: 6, color: 'var(--brand-ink)' }}>已选 {checkedCases.length}</span>
                )}
                共 {queue.length} 例
              </span>
            </div>
            {queue.length === 0 && (
              <div style={S.queueEmpty}>暂无病例，请选择加载方式 ↓</div>
            )}
            {queue.map((c) => {
              const isActive = c.id === activeId;
              return (
                <div
                  key={c.id}
                  style={{
                    ...S.queueItem,
                    ...(isActive ? S.queueItemActive : {}),
                  }}
                  onClick={() => setActiveId(c.id)}
                  title={c.title}
                >
                  <input
                    type="checkbox"
                    checked={!!c.checked}
                    disabled={c.status.id === 'GENERATING'}
                    onChange={(e) => { e.stopPropagation(); toggleChecked(c.id); }}
                    onClick={(e) => e.stopPropagation()}
                    style={S.queueCheck}
                    title="纳入批量生成"
                  />
                  <div style={{ flex: 1, minWidth: 0 }}>
                    <div style={S.queueItemTitle}>{c.title}</div>
                    <div style={S.queueItemMeta}>
                      <span style={{ ...S.queueItemStatus, color: c.status.color, background: c.status.bg }}>
                        {c.status.label}
                      </span>
                      {c.humanReviewNeeded && c.status.id === 'DONE' && (
                        <span style={S.queueItemHR}>🩺 复核</span>
                      )}
                      {c.status.id === 'GENERATING' && c.subStatus && (
                        <span style={S.queueItemSub} title={c.subStatus}>{c.subStatus}</span>
                      )}
                      {c.status.id === 'PARSING' && c.parseProgress && (
                        <span style={S.queueItemSub} title="上传/解析进度">
                          {c.parseProgress.phase === 'uploading'
                            ? `↑ ${c.parseProgress.total ? Math.round((c.parseProgress.loaded / c.parseProgress.total) * 100) : 0}%`
                            : `解析 ${((c.parseProgress.elapsed_ms || 0) / 1000).toFixed(1)}s`}
                        </span>
                      )}
                    </div>
                    {c.status.id === 'PARSING' && c.parseProgress && (
                      <div style={S.queueItemBar}>
                        <div style={{
                          ...S.queueItemBarFill,
                          width: c.parseProgress.phase === 'uploading'
                            ? `${c.parseProgress.total ? (c.parseProgress.loaded / c.parseProgress.total) * 100 : 0}%`
                            : '100%',
                          background: c.parseProgress.phase === 'uploading' ? 'var(--brand)' : 'var(--accent-teal)',
                        }} />
                      </div>
                    )}
                    {c.status.id === 'GENERATING' && (
                      <div style={S.queueItemBar}>
                        <div style={{
                          ...S.queueItemBarFill,
                          width: `${Math.max(1, c.progressPct || 0)}%`,
                          background: 'var(--brand-grad)',
                        }} />
                      </div>
                    )}
                  </div>
                  <button
                    style={S.queueDel}
                    onClick={(e) => { e.stopPropagation(); removeCaseFromQueue(c.id); }}
                    title="移出队列"
                  >×</button>
                </div>
              );
            })}
            {queue.length > 0 && (
              <div style={S.queueActions}>
                <button
                  style={{
                    ...S.batchBtn,
                    opacity: canBatchRun && !batchRunning ? 1 : 0.5,
                    cursor: canBatchRun && !batchRunning ? 'pointer' : 'not-allowed',
                  }}
                  disabled={!canBatchRun || batchRunning}
                  onClick={generatePlanBatch}
                  title="批量后台跑：后端并发 + 前端只用 2 个 HTTP 连接（长 POST + 1.5s 轮询进度），期间自由查看影像/编辑报告/Prompt 设置不受影响"
                >
                  {batchRunning
                    ? `批量生成中 ${batchProgress.done}/${batchProgress.total}${batchProgress.failed ? `（失败 ${batchProgress.failed}）` : ''}`
                    : `⚡ 批量生成（${checkedCases.length} 例）`}
                </button>
              </div>
            )}
            {/* 批量整体进度条 */}
            {batchProgress.total > 0 && (
              <div style={S.batchBarWrap}>
                <div style={S.batchBarTrack}>
                  <div style={{
                    ...S.batchBarFill,
                    width: `${(batchProgress.done / batchProgress.total) * 100}%`,
                  }} />
                </div>
                <div style={S.batchBarText}>
                  已完成 {batchProgress.done} / {batchProgress.total}
                  {batchProgress.failed > 0 && (
                    <span style={{ color: 'var(--danger)', marginLeft: 6 }}>· 失败 {batchProgress.failed}</span>
                  )}
                  {batchRunning && batchProgress.done < batchProgress.total && (
                    <span style={{ color: 'var(--t01)', marginLeft: 6 }}>· 后端并发 · 1.5s 轮询</span>
                  )}
                </div>
              </div>
            )}
            {queue.length > 0 && (
              <div style={S.queueSubActions}>
                <button
                  style={S.queueSubBtn}
                  onClick={removeCompleted}
                  disabled={!queue.some((c) => c.status.id === 'DONE')}
                  title="从队列移除所有已完成的病例（不影响已保存的报告）"
                >🗑 移除已完成</button>
                <button
                  style={S.queueSubBtn}
                  onClick={clearQueue}
                  title="清空整个队列"
                >✕ 清空全部</button>
              </div>
            )}
          </div>

          <div style={S.colTitle}>病例数据源</div>

          {/* 主入口：服务器路径配置（服务器病例目录） */}
          <div style={S.pathBox}>
            <div style={S.pathLabel}>服务器数据集绝对路径</div>
            <input
              type="text"
              style={S.pathInput}
              value={serverPath}
              onChange={(e) => setServerPath(e.target.value)}
              placeholder="/home/qiaoshijiao/med-mas/data/_bench20"
              spellCheck={false}
              onKeyDown={(e) => { if (e.key === 'Enter') loadFromServerPath(); }}
            />
            <button
              style={{ ...S.serverCaseBtn, opacity: loadingServer ? 0.6 : 1 }}
              disabled={loadingServer}
              onClick={loadFromServerPath}
            >
              {loadingServer ? '扫描中…' : '⚡ 扫描路径 → 全部入队'}
            </button>
            {scanError && <div style={S.pathErr}>{scanError}</div>}
            <div style={S.pathHint}>
              该路径下每个直接子文件夹（含 <b>文书资料/检查报告/检验报告/医学影像</b> 至少一类）会作为独立病例入队。<br />
              服务器病例目录与本系统在同一台服务器 → 无需上传，秒扫描 20+ 例。
            </div>
          </div>

          {/* 次要入口（点击展开更多方式，避免主界面过多按钮） */}
          <details style={S.moreEntry}>
            <summary style={S.moreSummary}>其他方式：拖拽 / 上传 / 内置样例 / 空白</summary>
            <div style={S.sampleBox}>
              <button style={S.folderBtn} onClick={triggerFolderUpload}>
                📁 上传本地病例文件夹
              </button>
              <div style={S.dragHint}>
                💡 可把 <b>多个病例文件夹</b> 拖入本窗口任意位置。⚠️ 20+ 大数据量拖拽可能卡顿，请优先用上方"服务器路径"入口。
              </div>
              <button style={{ ...S.serverCaseBtn, background: 'var(--t03)', color: 'var(--t-card)' }} disabled={loadingServer} onClick={() => loadServerCase()}>
                🗂 加载 APP_DATA_ROOT 首例（调试）
              </button>
              <button style={{ ...S.serverCaseBtn, background: 'var(--t03)', color: 'var(--t-card)' }} disabled={loadingServer} onClick={loadAllServerCases}>
                📦 加载 APP_DATA_ROOT 全部（调试）
              </button>
              <div style={S.sampleHint}>或选择内置样例（离线演示）：</div>
              {SAMPLE_CASES.map((c) => (
                <button key={c.case_id} style={S.sampleBtn} onClick={() => loadSample(c)}>
                  <div style={S.sampleTitle}>{c.title}</div>
                  <div style={S.sampleTag}>{c.tag}</div>
                  <div style={S.sampleCC}>{c.chief_complaint}</div>
                </button>
              ))}
              <button style={S.newCaseBtn} onClick={newCase}>+ 新建空白病例</button>
            </div>
          </details>

          {caseData && grouped.map(({ type, items }) => (
            <div key={type.id} style={S.srcGroup}>
              <div style={S.srcGroupHead}>
                <span><span style={{ marginRight: 6 }}>{type.icon}</span><span style={{ color: type.color, fontWeight: 600 }}>{type.label}</span></span>
                <button style={S.srcAdd} onClick={() => triggerUpload(type.id)}>+ 上传</button>
              </div>
              {items.length === 0 && <div style={S.srcEmpty}>暂无</div>}
              {items.map((s) => {
                const sm = (summaries || []).find((x) => x.source_id === s.id) || { source_id: s.id, label: s.filename };
                return (
                <div
                  key={s.id}
                  style={{ ...S.srcCard, cursor: 'pointer' }}
                  onClick={() => openViewer(sm)}
                  title="点击查看原文"
                >
                  <label style={S.srcCheck} onClick={(e) => e.stopPropagation()}>
                    <input type="checkbox" checked={!!s.included} disabled={s.status === 'failed'} onChange={() => toggleInclude(s.id)} />
                  </label>
                  <div style={{ flex: 1, minWidth: 0 }}>
                    <div style={S.srcName} title={s.filename}>{s.filename}</div>
                    <div style={S.srcMeta}>
                      <span style={{ ...S.srcStatus, color: (SRC_STATUS[s.status] || {}).color }}>
                        {(SRC_STATUS[s.status] || {}).label || s.status}
                      </span>
                      {!s.included && s.status !== 'failed' && <span style={S.srcSkip}>未纳入</span>}
                    </div>
                    {s.degraded && <div style={S.srcDegraded}>⚠ {s.degraded}</div>}
                  </div>
                  <button style={S.srcDel} onClick={(e) => { e.stopPropagation(); removeSource(s.id); }} title="删除">×</button>
                </div>
                );
              })}
            </div>
          ))}
        </aside>

        {/* 中：多 tab 视图（解析摘要 / 专家特征 / 影像判读 / RAG 证据 / 质控迭代） */}
        <main style={S.colMid}>
          {/* 资料解析进度条（PARSING 状态时置顶显示） */}
          {status.id === 'PARSING' && parseProgress && (
            <ParseProgressPanel progress={parseProgress} />
          )}
          <div style={S.midTabsBar}>
            {[
              { id: 'summary',  label: '分源摘要',    count: summaries.length },
              { id: 'features', label: '专家特征',    count: features.length },
              { id: 'imaging',  label: '影像/ECG 判读', count: imagingReferences.length + ecgReferences.length },
              ...(ragEnabled
                ? [{ id: 'rag', label: 'RAG 证据', count: ragEvidence.length }]
                : []),
              { id: 'critique', label: '质控与告警',  count: critiqueFeedback.length + planWarnings.length },
            ].map((t) => (
              <button
                key={t.id}
                style={{ ...S.midTab, ...(midTab === t.id ? S.midTabActive : {}) }}
                onClick={() => setMidTab(t.id)}
              >
                {t.label}
                {t.count > 0 && <span style={S.midTabCount}>{t.count}</span>}
              </button>
            ))}
          </div>

          {midTab === 'summary' && (
            <SummaryPanel
              perSourceNarrative={perSourceNarrative}
              features={features}
              sources={sources}
              summaries={summaries}
              onOpenViewer={openViewer}
            />
          )}

          {midTab === 'features' && (
            <FeaturesPanel features={features} />
          )}
          {midTab === 'imaging' && (
            <ImagingPanel imaging={imagingReferences} ecg={ecgReferences} />
          )}
          {midTab === 'rag' && ragEnabled && (
            <RagEvidencePanel evidence={ragEvidence} />
          )}
          {midTab === 'critique' && (
            <CritiquePanel
              feedback={critiqueFeedback}
              warnings={planWarnings}
              scribeIter={scribeIterations}
              critiqueIter={critiqueIterations}
              fallback={fallbackLevel}
              durationMs={durationMs}
              humanReviewNeeded={humanReviewNeeded}
              humanReviewReason={humanReviewReason}
            />
          )}
        </main>

        {/* 右：方案 + 证据 */}
        <aside style={S.colRight}>
          <div style={S.colTitle}>诊疗方案与证据</div>

          {/* 生成前检查 */}
          {caseData && status.id !== 'DONE' && (
            <div style={S.precheck}>
              <div style={S.precheckTitle}>生成前检查</div>
              <div style={S.precheckRow}>已纳入资料：<b>{includedSummaries.length}</b> 项</div>
              <div style={S.precheckRow}>缺失资料类型：{missingTypes.length ? <span style={{ color: 'var(--warn)' }}>{missingTypes.join('、')}</span> : <span style={{ color: 'var(--ok)' }}>较完整</span>}</div>
              {ragEnabled && (
                <div style={S.precheckRow}>
                  RAG 检索：<span style={{ color: 'var(--mas-violet)' }}>已启用（MedRAS 医学指南）</span>
                </div>
              )}
              <div style={S.precheckRow}>模型版本：<b>{modelLabel(model)}</b></div>
            </div>
          )}

          {/* 方案卡片：T4 重构（2026-07-17）—— 分上下两部分，均可内联编辑；
              中间有"依据修改后的诊断重新生成治疗方案"按钮 */}
          {(plan || diagnoses.length > 0) && (
            <div style={S.planWrap}>
              <div style={S.planTop}>
                <span style={S.planFrom}>{planFromModel ? '● 模型实时生成' : '○ 样例预设方案'}</span>
                <div style={{ display: 'flex', gap: 6 }}>
                  <button style={S.miniBtn} onClick={handleSaveInline} disabled={inlineSaving} title="把当前诊断+治疗方案组装成新报告，覆盖保存到服务器">
                    {inlineSaving ? '保存中…' : '💾 保存'}
                  </button>
                  <button style={S.miniBtn} onClick={copyResult}>复制</button>
                  <button style={S.miniBtn} onClick={exportResult} title="导出 Markdown 诊疗方案">导出 MD</button>
                  <button style={S.miniBtn} onClick={exportPdf} title="导出医院风格辅助诊断报告 PDF">导出 PDF</button>
                </div>
              </div>

              {/* 上部分：诊断（可编辑） */}
              <div style={S.rxBlock}>
                <div style={S.rxBlockHead}>
                  <span style={{ fontWeight: 700, color: 'var(--brand-ink)' }}>🩺 诊断</span>
                  <button
                    style={S.miniBtnGhost}
                    onClick={() => setDiagEditing((v) => !v)}
                  >
                    {diagEditing ? '✔ 完成' : '✏ 修改诊断'}
                  </button>
                </div>
                {diagEditing ? (
                  <textarea
                    style={S.rxTextarea}
                    value={diagText}
                    onChange={(e) => setDiagText(e.target.value)}
                    placeholder="修改诊断内容后，点击下方「依据修改后的诊断重新生成治疗方案」"
                  />
                ) : (
                  <pre style={S.rxViewText}>{diagText || '（暂无诊断内容）'}</pre>
                )}
              </div>

              {/* 中间：重新生成治疗方案 */}
              <div style={S.rxRegenRow}>
                <button
                  style={{
                    ...S.rxRegenBtn,
                    opacity: regenLoading ? 0.6 : 1,
                    cursor: regenLoading ? 'not-allowed' : 'pointer',
                  }}
                  onClick={handleRegenTreatment}
                  disabled={regenLoading}
                  title="根据上方修改后的诊断 + 病例数据，重新生成下方治疗方案"
                >
                  {regenLoading ? '⏳ 生成中…' : '🔄 依据修改后的诊断重新生成治疗方案'}
                </button>
              </div>

              {/* 下部分：治疗方案（可编辑） */}
              <div style={S.rxBlock}>
                <div style={S.rxBlockHead}>
                  <span style={{ fontWeight: 700, color: 'var(--ok)' }}>💊 治疗方案</span>
                  <button
                    style={S.miniBtnGhost}
                    onClick={() => setTreatEditing((v) => !v)}
                  >
                    {treatEditing ? '✔ 完成' : '✏ 修改治疗方案'}
                  </button>
                </div>
                {treatEditing ? (
                  <textarea
                    style={S.rxTextarea}
                    value={treatText}
                    onChange={(e) => setTreatText(e.target.value)}
                    placeholder="修改治疗方案（不含 [引用]）"
                  />
                ) : (
                  <pre style={S.rxViewText}>{treatText || '（暂无治疗方案内容）'}</pre>
                )}
              </div>
            </div>
          )}

          {status.id === 'GENERATING' && <div style={S.generating}>模型生成中，请稍候…</div>}
          {!plan && status.id !== 'GENERATING' && caseData && (
            <div style={S.planPlaceholder}>点击右上「生成诊疗方案」，系统将整合多源摘要{ragEnabled ? ' + RAG 证据' : ''}生成方案。</div>
          )}

          {/* RAG 证据（仅 RAG_ENABLED 时展示） */}
          {ragEnabled && ragEvidence.length > 0 && (
            <div style={S.evWrap}>
              <div style={S.evTitle}>RAG 证据来源（{ragEvidence.length}）</div>
              {ragEvidence.map((e, i) => (
                <div key={i} style={S.evCard}>
                  <div style={S.evHead}>
                    <span style={S.evIdx}>#{e.index || i + 1}</span>
                    <span style={S.evName}>{e.title}</span>
                    {e.used_in_plan && <span style={S.evUsed}>已引用</span>}
                    {typeof e.score === 'number' && <span style={S.evScore}>{e.score.toFixed(2)}</span>}
                  </div>
                  <div style={S.evSnip}>{e.snippet}</div>
                </div>
              ))}
            </div>
          )}
        </aside>
      </div>

      {/* 资料查看器 */}
      {viewer && (
        <div style={S.modalMask} onClick={() => { setViewer(null); setBigImg(null); }}>
          <div style={S.modalBox} onClick={(e) => e.stopPropagation()}>
            <div style={S.modalHead}>
              <span style={{ fontWeight: 700, fontSize: 14 }}>{viewer.title}</span>
              <button style={S.modalClose} onClick={() => { setViewer(null); setBigImg(null); }}>×</button>
            </div>
            <div style={S.modalBody}>
              {viewerLoading && <div style={S.viewerHint}>加载中…</div>}
              {!viewerLoading && viewer.kind === 'text' && (
                <pre style={S.viewerText}>{viewer.text || '（无内容）'}</pre>
              )}
              {!viewerLoading && viewer.kind === 'image' && (
                (viewer.files || []).length === 0
                  ? <div style={S.viewerHint}>无可显示的 DICOM 文件</div>
                  : (
                    <div style={S.thumbGrid}>
                      {viewer.files.map((f) => (
                        <div key={f.rel} style={S.thumbItem} onClick={() => setBigImg({ cid: viewer.cid, rel: f.rel, name: f.name, frames: f.frames || 1, frame: 0, url: f.url || null })}>
                          <img
                            src={f.url ? f.url : dicomFrameUrl(viewer.cid, f.rel, 0, 256)}
                            style={S.thumbImg}
                            alt={f.name}
                            loading="lazy"
                          />
                          <div style={S.thumbCap}>
                            {f.modality || 'IMG'}{f.frames > 1 ? ` · ${f.frames}帧` : ''}
                            {f.series_desc ? ` · ${f.series_desc}` : ''}
                            {f.error ? ` · ⚠ ${f.error}` : ''}
                          </div>
                        </div>
                      ))}
                    </div>
                  )
              )}
            </div>
          </div>
        </div>
      )}

      {/* DICOM 大图 + 多帧滑块 */}
      {bigImg && (
        <div style={S.bigMask} onClick={() => setBigImg(null)}>
          <div style={S.bigBox} onClick={(e) => e.stopPropagation()}>
            <div style={S.modalHead}>
              <span style={{ fontWeight: 600, fontSize: 13 }}>{bigImg.name}{bigImg.frames > 1 ? ` · 第 ${bigImg.frame + 1}/${bigImg.frames} 帧` : ''}</span>
              <button style={S.modalClose} onClick={() => setBigImg(null)}>×</button>
            </div>
            <img
              src={bigImg.url ? bigImg.url : dicomFrameUrl(bigImg.cid, bigImg.rel, bigImg.frame, 1024)}
              style={S.bigImg}
              alt={bigImg.name}
            />
            {bigImg.frames > 1 && (
              <input type="range" min={0} max={bigImg.frames - 1} value={bigImg.frame}
                onChange={(e) => setBigImg((b) => ({ ...b, frame: parseInt(e.target.value) }))}
                style={{ width: '100%', marginTop: 10 }} />
            )}
          </div>
        </div>
      )}
    </div>
  );
}

function confLabel(c) { return c === 'high' ? '高可信' : c === 'low' ? '需人工确认' : '中等'; }
function confStyle(c) {
  if (c === 'high') return { color: 'var(--ok)', background: 'var(--ok-soft)' };
  if (c === 'low') return { color: 'var(--warn)', background: 'var(--warn-soft)' };
  return { color: 'var(--brand-ink)', background: 'var(--brand-soft)' };
}

// ---------------------------------------------------------------------------
// 中间栏 4 个子面板（G · tab 视图）
// ---------------------------------------------------------------------------

const SEVERITY_COLOR = {
  critical: { c: 'var(--danger)', bg: 'var(--danger-soft)' },
  high:     { c: 'var(--danger)', bg: 'var(--danger-soft)' },
  moderate: { c: 'var(--warn)', bg: 'var(--warn-soft)' },
  mild:     { c: 'var(--warn)', bg: 'var(--warn-soft)' },
  info:     { c: 'var(--brand-ink)', bg: 'var(--brand-soft)' },
};

function FeaturesPanel({ features }) {
  if (!features || features.length === 0) {
    return <div style={S.midEmpty}>暂无。方案生成后，Specialist Agent 抽取的临床特征将在此展示。</div>;
  }
  // 按 specialty 分组
  const grouped = features.reduce((acc, f) => {
    const k = f.specialty || 'other';
    (acc[k] = acc[k] || []).push(f);
    return acc;
  }, {});
  return (
    <div>
      <div style={S.midHint}>Specialist Agent 抽取的异常临床特征（{features.length} 项，按专科分组）</div>
      {Object.entries(grouped).map(([sp, list]) => (
        <div key={sp} style={S.featSpBlock}>
          <div style={S.featSpTitle}>{sp}（{list.length}）</div>
          <table style={S.featTable}>
            <thead>
              <tr>
                <th style={S.featTh}>名称</th>
                <th style={S.featTh}>值 / 单位</th>
                <th style={S.featTh}>参考范围</th>
                <th style={S.featTh}>异常</th>
                <th style={S.featTh}>严重度</th>
                <th style={S.featTh}>来源</th>
              </tr>
            </thead>
            <tbody>
              {list.map((f, i) => {
                const sev = SEVERITY_COLOR[f.severity] || SEVERITY_COLOR.info;
                return (
                  <tr key={i}>
                    <td style={S.featTd}><b>{f.name || '-'}</b></td>
                    <td style={S.featTd}>{f.value ?? '-'}{f.unit ? ` ${f.unit}` : ''}</td>
                    <td style={S.featTd}>{f.reference_range || '-'}</td>
                    <td style={S.featTd}>{f.abnormality || '-'}</td>
                    <td style={S.featTd}>
                      {f.severity ? <span style={{ ...S.sevChip, color: sev.c, background: sev.bg }}>{f.severity}</span> : '-'}
                    </td>
                    <td style={S.featTdSmall} title={f.evidence_anchor || ''}>{f.source || '-'}</td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      ))}
    </div>
  );
}

function ImagingPanel({ imaging, ecg }) {
  const total = (imaging?.length || 0) + (ecg?.length || 0);
  if (total === 0) {
    return <div style={S.midEmpty}>暂无。方案生成后，Vision Specialist 对 DICOM/ECG 的判读结果将在此展示。</div>;
  }
  return (
    <div>
      <div style={S.midHint}>Vision Specialist 的判读证据（影像 {imaging?.length || 0} · ECG {ecg?.length || 0}）</div>
      {(imaging || []).map((r, i) => (
        <div key={`img-${i}`} style={S.imgCard}>
          <div style={S.imgCardHead}>
            <span style={S.imgKind}>🩻 影像</span>
            <span style={S.imgId}>{r.finding_id || r.series_id || `#${i + 1}`}</span>
            <span style={S.imgModality}>{r.modality || '-'}</span>
            {r.retrieval_blocked && <span style={S.imgBlocked}>受限</span>}
          </div>
          {r.headline && <div style={S.imgHeadline}>{r.headline}</div>}
          {r.body_part && <div style={S.imgMeta}>部位：{r.body_part}</div>}
          {Array.isArray(r.quantitative) && r.quantitative.length > 0 && (
            <div style={S.imgMeta}>
              定量：{r.quantitative.map((q, j) => (
                <span key={j} style={S.qChip}>{q.name || q.metric}：{q.value}{q.unit || ''}</span>
              ))}
            </div>
          )}
          {Array.isArray(r.detected_findings) && r.detected_findings.length > 0 && (
            <ul style={S.imgList}>
              {r.detected_findings.map((d, j) => (
                <li key={j}>{typeof d === 'string' ? d : (d.description || JSON.stringify(d))}</li>
              ))}
            </ul>
          )}
          {r.consistency_with_xml_report && (
            <div style={S.imgMeta}>与 XML 报告：{r.consistency_with_xml_report}</div>
          )}
        </div>
      ))}
      {(ecg || []).map((r, i) => (
        <div key={`ecg-${i}`} style={S.imgCard}>
          <div style={S.imgCardHead}>
            <span style={{ ...S.imgKind, background: 'var(--brand-soft)', color: 'var(--brand-ink)' }}>📉 ECG</span>
            <span style={S.imgId}>{r.finding_id || r.record_id || `#${i + 1}`}</span>
            {r.retrieval_blocked && <span style={S.imgBlocked}>受限</span>}
          </div>
          {r.headline && <div style={S.imgHeadline}>{r.headline}</div>}
          {Array.isArray(r.quantitative) && r.quantitative.length > 0 && (
            <div style={S.imgMeta}>
              定量：{r.quantitative.map((q, j) => (
                <span key={j} style={S.qChip}>{q.name || q.metric}：{q.value}{q.unit || ''}</span>
              ))}
            </div>
          )}
          {Array.isArray(r.detected_findings) && r.detected_findings.length > 0 && (
            <ul style={S.imgList}>
              {r.detected_findings.map((d, j) => (
                <li key={j}>{typeof d === 'string' ? d : (d.description || JSON.stringify(d))}</li>
              ))}
            </ul>
          )}
        </div>
      ))}
    </div>
  );
}

function RagEvidencePanel({ evidence }) {
  const [expanded, setExpanded] = useState(() => new Set());
  // 2026-07-18 决策：只显示真指南证据（evidence_id 前缀 mr_ / ur_），
  // 跳过 DICOM/ECG 影像伪证据 (img_/ecg_)。跟 PDF 后端的过滤规则一致。
  // 顺带剥离 "转载：/【转载】" 等常见前缀 + 同名去重。
  const _isGuidelineEid = (eid) => {
    const s = String(eid || '');
    return s.startsWith('mr_') || s.startsWith('ur_');
  };
  const _cleanTitle = (raw) => {
    let s = String(raw || '').trim();
    if (!s || s === '-' || s === 'unknown' || s === 'MedRAS' || s === 'UltraRAG') return '';
    const prefixes = [
      '转载：', '转载:', '转贴：', '转贴:', '转自：', '转自:',
      '[转载]', '【转载】', '【转】', '[转]', '转 ', '转·', '转 · ',
    ];
    for (let i = 0; i < 3; i += 1) {
      let changed = false;
      for (const p of prefixes) {
        if (s.startsWith(p)) { s = s.slice(p.length).trim(); changed = true; break; }
      }
      if (!changed) break;
    }
    while (s.startsWith('转') && s.length > 1 && '·:： ，'.includes(s[1])) {
      s = s.slice(1).replace(/^[·:： ，]+/, '').trim();
    }
    return s;
  };

  const filtered = [];
  const seenTitles = new Set();
  for (const ev of (evidence || [])) {
    if (!ev || !_isGuidelineEid(ev.evidence_id || ev.id)) continue;
    const title = _cleanTitle(ev.title || ev.source_title);
    if (!title || seenTitles.has(title)) continue;
    seenTitles.add(title);
    filtered.push({ ...ev, title });
  }

  if (filtered.length === 0) {
    return (
      <div style={S.midEmpty}>
        暂无指南证据。方案生成后，检索到的 MedRAS/UltraRAG 指南将在此展示；
        影像/心电类 AI 判读所见不列在此。
      </div>
    );
  }
  const toggle = (idx) => {
    setExpanded((prev) => {
      const next = new Set(prev);
      if (next.has(idx)) next.delete(idx); else next.add(idx);
      return next;
    });
  };
  return (
    <div>
      <div style={S.midHint}>共 {filtered.length} 条指南证据（影像/心电 AI 判读不列此处）。</div>
      {filtered.map((ev, i) => {
        const hasNote = !!ev.citation_note;
        const isOpen = expanded.has(ev.index ?? i);
        return (
          <div key={i} style={{ ...S.evCard, opacity: ev.used_in_plan === false ? 0.6 : 1 }}>
            <div style={S.evCardHead}>
              <span style={S.evIdx}>#{i + 1}</span>
              <span style={S.evTitleBig}>{ev.title || '(无标题)'}</span>
              {ev.grade && <span style={S.evGrade}>Grade {ev.grade}</span>}
              {ev.retrieval_blocked && <span style={S.imgBlocked}>受限</span>}
              {ev.used_in_plan === false && <span style={S.evUnused}>未采用</span>}
            </div>
            {hasNote ? (
              <>
                <div style={S.evNote}>{ev.citation_note}</div>
                {ev.snippet && (
                  <>
                    <button
                      type="button"
                      style={S.evToggleBtn}
                      onClick={() => toggle(ev.index ?? i)}
                    >
                      {isOpen ? '收起原文 ▲' : '展开原文 ▼'}
                    </button>
                    {isOpen && <div style={S.evSnippet}>{ev.snippet}</div>}
                  </>
                )}
              </>
            ) : (
              ev.snippet && <div style={S.evSnippet}>{ev.snippet}</div>
            )}
          </div>
        );
      })}
    </div>
  );
}

// ---------------------------------------------------------------------------
// SummaryPanel · 分源精炼摘要（会议 2026-07-15 新格式）
// 展示 Specialist Agent 的 per_source_narrative（4 类固定：病史/检验/检查/影像）
// + 检验异常按 abnormality=high 标红、low 标蓝
// ---------------------------------------------------------------------------

const SOURCE_GROUP_META = [
  { key: 'history',  label: '病史 / 文书', icon: '📋', color: 'var(--mas-violet)', bg: 'var(--mas-violet-soft)' },
  { key: 'lab',      label: '检验报告',   icon: '🧪', color: 'var(--teal-ink)', bg: 'color-mix(in srgb, var(--accent-teal) 14%, var(--t-card))' },
  { key: 'exam',     label: '检查报告',   icon: '📊', color: 'var(--brand-ink)', bg: 'var(--brand-soft)' },
  { key: 'imaging',  label: '医学影像',   icon: '🩻', color: 'var(--accent)', bg: 'var(--brand-soft)' },
];

// Specialist 抽的 feature.source（lab/imaging/vital/ecg/history）→ 4 分组 key
function _sourceToGroup(src) {
  // 新方案：feature.source 收敛为 4 值，与四板块一一对应（直连）
  if (src === 'history') return 'history';
  if (src === 'lab') return 'lab';
  if (src === 'exam') return 'exam';
  if (src === 'imaging') return 'imaging';
  // 向后兼容：老记录里可能有 ecg/vital，归入检查报告
  if (src === 'ecg' || src === 'vital') return 'exam';
  return 'exam';
}
// 去重键：同名+同值+同异常方向视为同一条（模型偶发重复 / 跨源重复）
function _featDedupKey(f) {
  const norm = (x) => String(x == null ? '' : x).trim().toLowerCase();
  return [norm(f.name), norm(f.value), norm(f.abnormality)].join('|');
}
function _dedupeFeatures(feats) {
  const seen = new Set();
  const out = [];
  for (const f of (feats || [])) {
    const k = _featDedupKey(f);
    if (seen.has(k)) continue;
    seen.add(k);
    out.push(f);
  }
  return out;
}
// 前端 sources[].type（medical_record/exam_report/lab_report/medical_image）→ 4 分组 key
function _srcTypeToGroup(t) {
  if (!t) return 'exam';
  if (t.includes('lab')) return 'lab';
  if (t.includes('medical_record') || t.includes('history') || t.includes('文书')) return 'history';
  if (t.includes('medical_image') || t.includes('image')) return 'imaging';
  return 'exam';
}
// 高低颜色：high=红，low=蓝，critical=深红
function _abnColor(ab) {
  if (ab === 'high') return { color: 'var(--danger)', bg: 'var(--danger-soft)', border: 'var(--danger)' };
  if (ab === 'critical') return { color: 'var(--danger)', bg: 'var(--danger-soft)', border: 'var(--danger)' };
  if (ab === 'low') return { color: 'var(--brand-ink)', bg: 'var(--brand-soft)', border: 'var(--brand-line)' };
  return { color: 'var(--warn)', bg: 'var(--warn-soft)', border: 'var(--warn)' };
}

// ── 第②段：异常指标按严重度/方向分簇（同颜色聚拢，网格对齐）──────────
// 渲染顺序固定：危急 → 偏高 → 偏低 → 定性异常；只渲染有成员的簇。
const _CLUSTERS = [
  { key: 'critical', label: '⚠ 危急',     color: 'var(--danger)' },
  { key: 'high',     label: '↑ 偏高',     color: 'var(--danger)' },
  { key: 'low',      label: '↓ 偏低',     color: 'var(--brand-ink)' },
  { key: 'other',    label: '● 异常所见', color: 'var(--warn)' },
];
function _clusterFeatures(feats) {
  const buckets = { critical: [], high: [], low: [], other: [] };
  for (const f of (feats || [])) {
    const ab = f.abnormality;
    if (ab === 'critical') buckets.critical.push(f);
    else if (ab === 'high') buckets.high.push(f);
    else if (ab === 'low') buckets.low.push(f);
    else buckets.other.push(f); // abnormal / unknown / 其他定性所见
  }
  return buckets;
}
// 单个指标卡片：标题+冒号同一行，内容在下方（避免 flex-wrap 把「：」甩到下一行行首）
function _renderFeatCell(f, key) {
  const c = _abnColor(f.abnormality);
  const arrow = f.abnormality === 'high' ? '↑'
    : f.abnormality === 'low' ? '↓'
    : f.abnormality === 'critical' ? '⚠' : '';
  const hasValue = f.value != null && String(f.value).trim() !== '';
  const valueText = hasValue
    ? `${String(f.value).trim()}${f.unit ? ` ${f.unit}` : ''}`
    : '';

  return (
    <div
      key={key}
      style={{
        ...S.sumFeatCell,
        background: c.bg,
        borderColor: c.border,
      }}
    >
      <div style={S.sumFeatTitleRow}>
        <span style={{ ...S.sumFeatTitle, color: c.color }}>
          {f.name}{hasValue ? '：' : ''}
        </span>
        {arrow && (
          <span style={{ ...S.sumFeatArrow, color: c.color }} aria-hidden>
            {arrow}
          </span>
        )}
      </div>
      {hasValue && (
        <div style={{ ...S.sumFeatBody, color: c.color }}>
          {valueText}
        </div>
      )}
      {f.reference_range && (
        <div style={{ ...S.sumFeatRef, color: c.color }}>
          （参考 {f.reference_range}）
        </div>
      )}
    </div>
  );
}

// group key → 展示策略（会议 2026-07-15 讨论）
// - lab/exam: 主要展示 chip 颜色标注（高红/低蓝）；features=[] 时 fallback 到 narr
// - history: 长现病史归 narr 段落；短标签（主诉/既往诊断等 name+value ≤ 24 字）保留 chip
// - imaging: 与检验/检查一致（narr fallback + chip + 长行），保留完整展示
function _renderMode(groupKey) {
  if (groupKey === 'lab' || groupKey === 'exam' || groupKey === 'imaging') {
    return { showNarr: 'fallback', showChips: 'all', showLongLines: true };
  }
  if (groupKey === 'history') {
    return { showNarr: true, showChips: 'shortOnly', showLongLines: false };
  }
  return { showNarr: true, showChips: 'all', showLongLines: true };
}

// chip 是否"短"（决定是否走彩色 chip；长的降级为普通行）
function _isShortFeature(f) {
  const parts = [];
  if (f.name) parts.push(String(f.name));
  if (f.value != null && f.value !== '') parts.push(String(f.value));
  if (f.unit) parts.push(String(f.unit));
  return parts.join('').length <= 24;
}

// 长 feature：标题+冒号同行，正文换行在下
function _renderLongFeatureLine(f, i) {
  const c = _abnColor(f.abnormality);
  const arrow = f.abnormality === 'high' ? '↑'
    : f.abnormality === 'low' ? '↓'
    : f.abnormality === 'critical' ? '⚠'
    : '';
  const hasValue = f.value != null && String(f.value).trim() !== '';
  const valueText = hasValue
    ? `${String(f.value).trim()}${f.unit ? ` ${f.unit}` : ''}`
    : '';

  return (
    <div
      key={`long-${i}`}
      style={{ ...S.sumFeatLine, borderLeftColor: c.color, background: c.bg }}
    >
      <div style={S.sumFeatTitleRow}>
        <span style={{ ...S.sumFeatTitle, color: c.color }}>
          {f.name}{hasValue ? '：' : ''}
        </span>
        {arrow && <span style={{ ...S.sumFeatArrow, color: c.color }}>{arrow}</span>}
      </div>
      {hasValue && (
        <div style={{ ...S.sumFeatBody, color: 'var(--t16)' }}>{valueText}</div>
      )}
      {f.reference_range && (
        <div style={{ ...S.sumFeatRef, color: c.color }}>
          （参考 {f.reference_range}）
        </div>
      )}
    </div>
  );
}

function SummaryPanel({ perSourceNarrative, features, sources, summaries, onOpenViewer }) {
  const hasData = (features?.length || 0) > 0
    || Object.keys(perSourceNarrative || {}).length > 0
    || (summaries?.length || 0) > 0;

  if (!hasData) {
    return <div style={S.midEmpty}>
      加载病例后，这里会展示 <b>系统提炼的精简异常信息</b>（按病史/检验/检查/影像分类，检验高值标红、低值标蓝）。
    </div>;
  }

  // features 按 source 分组（分组后各组内去重，避免重复彩色标签）
  const featByGroup = {};
  for (const f of (features || [])) {
    const g = _sourceToGroup(f.source);
    if (!featByGroup[g]) featByGroup[g] = [];
    featByGroup[g].push(f);
  }
  for (const k of Object.keys(featByGroup)) {
    featByGroup[k] = _dedupeFeatures(featByGroup[k]);
  }

  // sources 按 group 归类（供"查看原文/影像"入口）
  const sourceByGroup = {};
  for (const s of (sources || [])) {
    const g = _srcTypeToGroup(s.type);
    if (!sourceByGroup[g]) sourceByGroup[g] = [];
    sourceByGroup[g].push(s);
  }

  // 判断当前是否已完成生成（含 features 或 narrative 才算已生成）
  const hasGenerated = (features?.length || 0) > 0
    || Object.keys(perSourceNarrative || {}).length > 0;

  return (
    <div>
      {hasGenerated ? (
        <div style={S.midHint}>
          📌 <b>系统提炼的精简信息</b>：
          病史与影像判读为凝练摘要 + 短标签；检验/检查为无序列表。点击底部「原文」查看医生视角完整原始报告。
        </div>
      ) : (
        <div style={{
          ...S.midHint,
          background: 'var(--warn-soft)', border: '1px dashed var(--warn)', color: 'var(--warn)',
          padding: '10px 12px', borderRadius: 8,
          lineHeight: 1.7,
        }}>
          ℹ️ 已识别到 {sources?.length || 0} 份原始资料。<b>点击右上「生成诊疗方案」</b>后，
          此处将显示 <b>4 类分组精炼信息</b>。
        </div>
      )}
      {SOURCE_GROUP_META.map((g) => {
        const narr = (perSourceNarrative || {})[g.key];
        const feats = featByGroup[g.key] || [];
        const srcs = sourceByGroup[g.key] || [];

        // 三段式：① 摘要 narr（恒显）；② features 渲染（依 group 差异化）；③ 原文按钮
        const shouldShowNarr = !!narr;
        const clusters = _clusterFeatures(feats);
        const empty = !narr && feats.length === 0 && srcs.length === 0;

        // group 差异化：
        //  - history：只显示 narr（不显示 features 色块，主诉/现病史/生命体征已在 narr 里）
        //  - lab/exam：显示无序列表异常项（去色块）
        //  - imaging：显示无序列表 AI 判读项（去色块，标签用 "🩻 AI 判读"）
        const showFeatList = feats.length > 0 && (g.key === 'lab' || g.key === 'exam' || g.key === 'imaging');

        return (
          <div key={g.key} style={{ ...S.sumGroup, borderLeftColor: g.color, opacity: empty ? 0.55 : 1 }}>
            <div style={S.sumGroupHead}>
              <span style={{ fontSize: 14, fontWeight: 700, color: g.color }}>
                {g.icon} {g.label}
              </span>
              {feats.length > 0 && (
                <span style={{ ...S.countTag, background: g.bg, color: g.color }}>
                  {g.key === 'imaging' ? `${feats.length} 项 AI 判读` : `${feats.length} 项异常`}
                </span>
              )}
              {feats.length === 0 && srcs.length > 0 && !hasGenerated && (
                <span style={{ ...S.countTag, background: 'var(--warn-soft)', color: 'var(--warn)', border: '1px solid var(--warn)' }}>
                  待生成
                </span>
              )}
            </div>
            {empty && <div style={S.sumEmpty}>本次未提供</div>}

            {shouldShowNarr && narr && (
              <div style={S.sumNarr}>
                {String(narr).split('\n').map((line) => line.trim()).filter(Boolean).map((line, i) => {
                  const idx = line.indexOf('：');
                  const label = idx > 0 && idx <= 12 ? line.slice(0, idx) : '';
                  const rest = label ? line.slice(idx + 1) : line;
                  return (
                    <div key={i} style={S.sumNarrItem}>
                      <span style={S.sumNarrDot}>•</span>
                      <span>
                        {label && <span style={S.sumNarrLabel}>{label}：</span>}
                        {rest}
                      </span>
                    </div>
                  );
                })}
              </div>
            )}

            {showFeatList && (
              <ul style={S.sumFeatList}>
                {_CLUSTERS.map((cl) => {
                  const items = clusters[cl.key];
                  if (!items.length) return null;
                  // imaging 组把 other 簇标签改成"AI 判读"，其他 3 簇保持
                  const label = (g.key === 'imaging' && cl.key === 'other') ? '🩻 AI 判读' : cl.label;
                  return items.map((f, i) => {
                    const arrow = f.abnormality === 'high' ? '↑'
                      : f.abnormality === 'low' ? '↓'
                      : f.abnormality === 'critical' ? '⚠' : '•';
                    const hasValue = f.value != null && String(f.value).trim() !== '';
                    const valueText = hasValue
                      ? `${String(f.value).trim()}${f.unit ? ' ' + f.unit : ''}`
                      : '';
                    return (
                      <li key={`${cl.key}-${i}`} style={S.sumFeatListItem}>
                        <span style={S.sumFeatListArrow}>{arrow}</span>
                        <span style={S.sumFeatListName}>{f.name}</span>
                        {hasValue && <span style={S.sumFeatListVal}>：{valueText}</span>}
                        {f.reference_range && (
                          <span style={S.sumFeatListRef}>（参考 {f.reference_range}）</span>
                        )}
                        {g.key === 'imaging' && cl.key === 'other' && (
                          <span style={S.sumFeatListTag}>{label}</span>
                        )}
                      </li>
                    );
                  });
                })}
              </ul>
            )}

            {srcs.length > 0 && (
              <div style={S.sumSrcRow}>
                {srcs.map((s) => {
                  const sm = (summaries || []).find((x) => x.source_id === s.id) || {
                    source_id: s.id, source_type: s.type, label: s.filename, summary: '',
                  };
                  const isImg = s.view_kind === 'image_series' || _srcTypeToGroup(s.type) === 'imaging';
                  return (
                    <button
                      key={s.id}
                      style={S.sumSrcBtn}
                      onClick={() => onOpenViewer && onOpenViewer(sm)}
                      title={s.filename}
                    >
                      {isImg ? '🔍 查看' : '📄 原文'}：{s.filename.length > 24 ? s.filename.slice(0, 22) + '…' : s.filename}
                    </button>
                  );
                })}
              </div>
            )}
          </div>
        );
      })}
    </div>
  );
}

// ---------------------------------------------------------------------------
// DiagnosisListPanel · 诊断列表 + 四步方案（会议 2026-07-15 新格式）
// 按 priority 升序渲染；parent_id 用缩进呈现因果层级
// ---------------------------------------------------------------------------
const PRI_STYLE = {
  1: { color: 'var(--danger)', bg: 'var(--danger-soft)', label: '核心 P1' },
  2: { color: 'var(--warn)', bg: 'var(--warn-soft)', label: 'P2' },
  3: { color: 'var(--warn)', bg: 'var(--warn-soft)', label: 'P3' },
};
const CAT_LABEL = {
  cardiovascular: '心血管', respiratory: '呼吸', digestive: '消化',
  neurology: '神经', endocrine: '内分泌', hematology: '血液',
  nephrology: '肾脏', infectious: '感染', other: '其他',
  cardiology: '心血管', hepatology: '肝胆',
};

function DiagnosisListPanel({ diagnoses, uncertainties }) {
  // 建 parent -> children 索引
  const byId = {};
  for (const d of diagnoses) byId[d.id] = d;
  const children = {};
  const roots = [];
  for (const d of diagnoses) {
    if (d.parent_id && byId[d.parent_id]) {
      (children[d.parent_id] = children[d.parent_id] || []).push(d);
    } else {
      roots.push(d);
    }
  }

  const renderOne = (d, depth = 0) => {
    const p = PRI_STYLE[d.priority] || { color: 'var(--t01)', bg: 'var(--t11)', label: `P${d.priority}` };
    const cat = CAT_LABEL[d.category] || d.category || '其他';
    const tp = d.treatment_plan || {};
    const kids = children[d.id] || [];
    return (
      <div key={d.id}>
        <div style={{
          ...S.diagCard,
          marginLeft: depth * 22,
          borderLeftColor: p.color,
        }}>
          <div style={S.diagHead}>
            <span style={{ ...S.diagPri, color: p.color, background: p.bg }}>{p.label}</span>
            <span style={S.diagName}>{d.name}</span>
            <span style={S.diagCat}>{cat}</span>
          </div>
          {(d.evidence || []).length > 0 && (
            <div style={S.diagBlock}>
              <div style={S.diagBlockLabel}>依据</div>
              <div style={S.diagBlockBody}>{d.evidence.join('；')}</div>
            </div>
          )}
          {tp.status_eval && (
            <div style={S.diagBlock}>
              <div style={{ ...S.diagBlockLabel, color: 'var(--mas-violet)' }}>① 当前状态评估</div>
              <div style={S.diagBlockBody}>{tp.status_eval}</div>
            </div>
          )}
          {(tp.recommended_checks || []).length > 0 && (
            <div style={S.diagBlock}>
              <div style={{ ...S.diagBlockLabel, color: 'var(--brand-ink)' }}>② 建议补充检查</div>
              <ul style={S.diagUl}>
                {tp.recommended_checks.map((x, i) => <li key={i}>{x}</li>)}
              </ul>
            </div>
          )}
          {(tp.complication_risks || []).length > 0 && (
            <div style={S.diagBlock}>
              <div style={{ ...S.diagBlockLabel, color: 'var(--danger)' }}>③ 需警惕的并发症</div>
              <div style={S.diagBlockBody}>
                {tp.complication_risks.map((x, i) => (
                  <span key={i} style={S.diagRiskChip}>⚠ {x}</span>
                ))}
              </div>
            </div>
          )}
          {(tp.treatment || []).length > 0 && (
            <div style={S.diagBlock}>
              <div style={{ ...S.diagBlockLabel, color: 'var(--ok)' }}>④ 初步治疗建议</div>
              <ul style={S.diagUl}>
                {tp.treatment.map((x, i) => <li key={i}>{x}</li>)}
              </ul>
            </div>
          )}
        </div>
        {kids.map((c) => renderOne(c, depth + 1))}
      </div>
    );
  };

  return (
    <div>
      <div style={S.diagHint}>
        📋 <b>按优先级排序的诊断列表</b>（P1 = 核心诊断，缩进 = 因果关联从属诊断）。
        每条配套 <b>4 步方案</b>：当前评估 → 建议检查 → 需警惕并发症 → 初步治疗。
      </div>
      {roots.map((d) => renderOne(d, 0))}
      {(uncertainties || []).length > 0 && (
        <div style={S.diagUncertain}>
          <div style={S.diagUncertainHead}>⏳ 待确认项</div>
          <ul style={S.diagUl}>
            {uncertainties.map((u, i) => <li key={i}>{u}</li>)}
          </ul>
        </div>
      )}
    </div>
  );
}

function CritiquePanel({ feedback, warnings, scribeIter, critiqueIter, fallback, durationMs, humanReviewNeeded, humanReviewReason }) {
  const hasAny = (feedback?.length || 0) > 0 || (warnings?.length || 0) > 0
    || scribeIter > 0 || critiqueIter > 0;
  if (!hasAny) {
    return <div style={S.midEmpty}>暂无。方案生成后，Critique 迭代记录与 Scribe/Critique 告警将在此展示。</div>;
  }
  return (
    <div>
      {/* 汇总指标 */}
      <div style={S.critStats}>
        <div style={S.critStat}><b>{scribeIter}</b><div>Scribe 迭代</div></div>
        <div style={S.critStat}><b>{critiqueIter}</b><div>Critique 迭代</div></div>
        <div style={S.critStat}><b>{fallback}</b><div>最高 fallback</div></div>
        <div style={S.critStat}><b>{durationMs ? `${(durationMs / 1000).toFixed(1)}s` : '-'}</b><div>耗时</div></div>
      </div>
      {humanReviewNeeded && (
        <div style={S.critHR}>
          🩺 <b>需人工复核</b>：{humanReviewReason || '模型建议由主治医生复核'}
        </div>
      )}
      {(feedback || []).length > 0 && (
        <>
          <div style={S.critSecTitle}>Critique 迭代反馈（{feedback.length}）</div>
          {feedback.map((fb, i) => {
            const sev = SEVERITY_COLOR[fb.severity] || SEVERITY_COLOR.info;
            return (
              <div key={i} style={{ ...S.critCard, borderLeftColor: sev.c }}>
                <div style={S.critCardHead}>
                  <span>第 {fb.iteration ?? i + 1} 轮</span>
                  <span style={{ ...S.sevChip, color: sev.c, background: sev.bg }}>{fb.severity || '-'}</span>
                  <span style={{ ...S.critPass, color: fb.passed ? 'var(--ok)' : 'var(--danger)' }}>
                    {fb.passed ? '✓ 通过' : '✗ 未通过'}
                  </span>
                  {fb.reroute_to && <span style={S.critReroute}>回改 → {fb.reroute_to}</span>}
                  {fb.triggers_human_review && <span style={S.imgBlocked}>触发复核</span>}
                </div>
                {(fb.issues || []).length > 0 && (
                  <ul style={S.critList}>
                    {fb.issues.map((iss, j) => (
                      <li key={j}>{typeof iss === 'string' ? iss : JSON.stringify(iss)}</li>
                    ))}
                  </ul>
                )}
                {(fb.invalid_citations || []).length > 0 && (
                  <div style={S.critInvalid}>非法引用：{fb.invalid_citations.join('，')}</div>
                )}
              </div>
            );
          })}
        </>
      )}
      {(warnings || []).length > 0 && (
        <>
          <div style={S.critSecTitle}>方案警告（{warnings.length}）</div>
          <ul style={S.critWarnList}>
            {warnings.map((w, i) => <li key={i}>{w}</li>)}
          </ul>
        </>
      )}
    </div>
  );
}

function _fmtBytes(n) {
  if (n == null || !isFinite(n)) return '?';
  if (n < 1024) return `${n} B`;
  if (n < 1024 * 1024) return `${(n / 1024).toFixed(1)} KB`;
  if (n < 1024 * 1024 * 1024) return `${(n / 1024 / 1024).toFixed(1)} MB`;
  return `${(n / 1024 / 1024 / 1024).toFixed(2)} GB`;
}

function ParseProgressPanel({ progress }) {
  const uploading = progress.phase === 'uploading';
  const pct = progress.total > 0
    ? Math.min(100, Math.max(0, (progress.loaded / progress.total) * 100))
    : (uploading ? 0 : 100);
  const speed = progress.elapsed_ms > 0
    ? (progress.loaded / (progress.elapsed_ms / 1000))
    : 0;
  const eta = uploading && speed > 0 && progress.total > progress.loaded
    ? Math.max(0, (progress.total - progress.loaded) / speed)
    : null;
  return (
    <div style={S.parseBox}>
      <div style={S.parseHead}>
        <span style={S.parseTitle}>
          {uploading ? '⬆️ 正在上传病例资料' : '⚙️ 后端解析中'}
        </span>
        <span style={S.parseSub}>
          {progress.n_files} 个文件 · {_fmtBytes(progress.total)}
        </span>
      </div>
      <div style={S.parseBar}>
        <div style={{
          ...S.parseBarFill,
          width: `${pct}%`,
          background: uploading
            ? 'var(--brand-grad)'
            : 'var(--teal-grad)',
          transition: 'width 0.2s ease',
        }} />
      </div>
      <div style={S.parseFoot}>
        {uploading ? (
          <>
            <span>{_fmtBytes(progress.loaded)} / {_fmtBytes(progress.total)}（{pct.toFixed(1)}%）</span>
            <span>
              速度 {_fmtBytes(speed)}/s
              {eta !== null && `　·　剩余 ${eta.toFixed(0)} 秒`}
            </span>
          </>
        ) : (
          <>
            <span>已上传完成，正在解析文件夹 / 分类识别 / DICOM 元数据抽取…</span>
            <span>已等待 {((progress.elapsed_ms || 0) / 1000).toFixed(1)} 秒</span>
          </>
        )}
      </div>
      {!uploading && (
        <div style={S.parseHint}>
          说明：解析阶段涉及 XML / DICOM / 心电波形文件读取；文件多时约 1~10 秒完成，请稍候。
        </div>
      )}
    </div>
  );
}

function ReportEditModal({ caseTitle, caseId, initialMd, onClose, onSave }) {
  const [text, setText] = useState(initialMd || '');
  const [saving, setSaving] = useState(false);
  const [err, setErr] = useState('');
  const dirty = text !== (initialMd || '');
  const handleSave = async () => {
    if (!dirty) { onClose(); return; }
    setSaving(true); setErr('');
    try { await onSave(text); }
    catch (e) { setErr(`保存失败：${e.message}`); }
    finally { setSaving(false); }
  };
  return (
    <div style={S.mask} onClick={onClose}>
      <div style={S.reportModal} onClick={(e) => e.stopPropagation()}>
        <div style={S.reportHead}>
          <div>
            <div style={S.reportTitle}>编辑诊疗报告</div>
            <div style={S.reportSub}>{caseTitle}　·　{caseId}</div>
          </div>
          <div style={S.reportActions}>
            <button style={S.reportBtnGhost} onClick={onClose}>取消</button>
            <button
              style={{ ...S.reportBtnPrimary, opacity: dirty && !saving ? 1 : 0.5 }}
              disabled={!dirty || saving}
              onClick={handleSave}
            >
              {saving ? '保存中…' : '保存到服务器'}
            </button>
          </div>
        </div>
        {err && <div style={S.reportErr}>{err}</div>}
        <textarea
          style={S.reportTextarea}
          value={text}
          onChange={(e) => setText(e.target.value)}
          spellCheck={false}
        />
        <div style={S.reportFoot}>
          <span>{text.length} 字符 · 9 段固定小标题（【病例综合摘要】/【主要问题列表】...）</span>
          <span>保存后同步到服务器 SQLite <code>reports.report_md</code>，Excel 导出也会用新内容</span>
        </div>
      </div>
    </div>
  );
}

const S = {
  // Phase 1：结构色接入 wt-root tokens（实心卡片，非玻璃）；壳透明以露出 App 同款背景
  shell: { flex: 1, minWidth: 0, minHeight: 0, height: '100%', display: 'flex', flexDirection: 'column', background: 'transparent', fontFamily: "'PingFang SC','Microsoft YaHei','Inter',system-ui,sans-serif", color: 'var(--t07)', overflow: 'hidden' },
  header: { display: 'flex', justifyContent: 'space-between', alignItems: 'center', padding: '10px 18px', background: 'var(--t-card)', borderBottom: '1px solid var(--t08)', flexShrink: 0, boxShadow: 'var(--shadow)' },
  headLeft: { display: 'flex', alignItems: 'center', gap: 12 },
  sysName: { fontSize: 16, fontWeight: 700, color: 'var(--t10)' },
  headRight: { display: 'flex', alignItems: 'center', gap: 10 },
  statusBadge: { display: 'inline-flex', alignItems: 'center', gap: 6, fontSize: 12, fontWeight: 600, padding: '5px 10px', borderRadius: 20 },
  statusDot: { width: 7, height: 7, borderRadius: '50%' },
  subStatus: { display: 'inline-flex', alignItems: 'center', gap: 6, fontSize: 11.5, color: 'var(--t03)', maxWidth: 240, overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap' },
  topProgBar: { width: 120, height: 5, background: 'var(--brand-soft)', borderRadius: 3, overflow: 'hidden' },
  topProgFill: { height: '100%', background: 'var(--brand-grad)', borderRadius: 3, transition: 'width 0.3s ease' },
  toast: { position: 'fixed', bottom: 24, left: '50%', transform: 'translateX(-50%)', background: 'color-mix(in srgb, var(--t10) 92%, transparent)', color: 'var(--on-accent)', padding: '10px 18px', borderRadius: 8, fontSize: 13, zIndex: 10000, boxShadow: 'var(--shadow)' },

  spinner: { width: 10, height: 10, borderRadius: '50%', border: '2px solid var(--brand-soft)', borderTopColor: 'var(--brand)', animation: 'medmas_spin 0.8s linear infinite', display: 'inline-block' },
  humanReviewBadge: { display: 'inline-flex', alignItems: 'center', gap: 5, fontSize: 12, fontWeight: 600, padding: '5px 10px', borderRadius: 20, background: 'var(--brand-soft)', color: 'var(--brand-ink)', border: '1px solid var(--brand-line)', cursor: 'help' },
  modelSel: { fontSize: 12, padding: '5px 8px', borderRadius: 7, border: '1px solid var(--t08)', background: 'var(--t-card)', color: 'var(--t07)', maxWidth: 200 },
  btnGhost: { fontSize: 12, padding: '6px 12px', borderRadius: 7, border: '1px solid var(--t08)', background: 'var(--t-card)', color: 'var(--t21)', cursor: 'pointer' },
  btnPrimary: { fontSize: 12, fontWeight: 600, padding: '6px 14px', borderRadius: 7, border: 'none', background: 'var(--brand)', color: 'var(--on-accent)', cursor: 'pointer' },
  btnExit: { fontSize: 12, padding: '6px 12px', borderRadius: 7, border: '1px solid var(--danger)', background: 'var(--danger-soft)', color: 'var(--danger)', cursor: 'pointer' },
  errorBar: { padding: '8px 18px', background: 'var(--warn-soft)', borderBottom: '1px solid var(--warn)', color: 'var(--warn)', fontSize: 12.5, flexShrink: 0 },
  body: { flex: 1, display: 'flex', gap: 12, padding: 12, overflow: 'hidden', background: 'transparent' },
  colLeft: { width: 220, flexShrink: 0, background: 'var(--t-card)', borderRadius: 12, border: '1px solid var(--t08)', padding: 10, overflowY: 'auto', boxShadow: 'var(--shadow)' },
  colMid: { flex: 1, minWidth: 0, background: 'var(--t-card)', borderRadius: 12, border: '1px solid var(--t08)', padding: 14, overflowY: 'auto', boxShadow: 'var(--shadow)' },
  colRight: { width: 460, flexShrink: 0, background: 'var(--t-card)', borderRadius: 12, border: '1px solid var(--t08)', padding: 14, overflowY: 'auto', boxShadow: 'var(--shadow)' },
  colTitle: { fontSize: 13, fontWeight: 700, color: 'var(--t16)', marginBottom: 10, display: 'flex', alignItems: 'center', gap: 8 },
  countTag: { fontSize: 11, fontWeight: 600, color: 'var(--teal-ink)', background: 'color-mix(in srgb, var(--accent-teal) 12%, var(--t-card))', padding: '1px 8px', borderRadius: 10 },

  sampleBox: { display: 'flex', flexDirection: 'column', gap: 10 },
  serverCaseBtn: { fontSize: 12.5, fontWeight: 600, padding: '10px', borderRadius: 8, border: 'none', background: 'var(--brand-grad)', color: 'var(--on-accent)', cursor: 'pointer' },
  folderBtn: { fontSize: 12.5, fontWeight: 600, padding: '9px', borderRadius: 8, border: '1px solid var(--brand-line)', background: 'var(--brand-soft)', color: 'var(--brand-ink)', cursor: 'pointer' },

  /* 服务器路径主入口 */
  pathBox: { border: '2px solid var(--brand-line)', background: 'var(--t-card)', borderRadius: 10, padding: '10px 12px', marginBottom: 12 },
  pathLabel: { fontSize: 12, fontWeight: 700, color: 'var(--brand-ink)', marginBottom: 4 },
  pathInput: { width: '100%', boxSizing: 'border-box', fontSize: 12, padding: '6px 8px', borderRadius: 6, border: '1px solid var(--t08)', background: 'var(--t11)', color: 'var(--t07)', fontFamily: 'ui-monospace,monospace', marginBottom: 6 },
  pathHint: { fontSize: 11, color: 'var(--t03)', lineHeight: 1.6, marginTop: 6 },
  pathErr: { fontSize: 11.5, color: 'var(--danger)', background: 'var(--danger-soft)', border: '1px solid var(--danger)', padding: '4px 8px', borderRadius: 6, marginTop: 6 },
  moreEntry: { marginBottom: 12, borderTop: '1px dashed var(--t08)', paddingTop: 8 },
  moreSummary: { fontSize: 12, color: 'var(--t01)', cursor: 'pointer', marginBottom: 8, userSelect: 'none' },

  /* 拖拽多文件夹 */
  dragHint: { fontSize: 11.5, color: 'var(--mas-violet)', background: 'var(--mas-violet-soft)', border: '1px dashed var(--mas-violet)', borderRadius: 8, padding: '8px 10px', lineHeight: 1.6 },
  dropOverlay: { position: 'fixed', inset: 0, background: 'color-mix(in srgb, var(--brand) 10%, transparent)', backdropFilter: 'blur(2px)', display: 'flex', alignItems: 'center', justifyContent: 'center', zIndex: 9999, pointerEvents: 'none' },

  /* 报告编辑 Modal */
  mask: { position: 'fixed', inset: 0, background: 'var(--dialog-overlay)', display: 'flex', alignItems: 'center', justifyContent: 'center', zIndex: 1000, padding: 24 },
  reportModal: { width: 'min(1000px, 96vw)', height: 'min(720px, 92vh)', background: 'var(--t-card)', borderRadius: 14, boxShadow: 'var(--shadow)', display: 'flex', flexDirection: 'column', overflow: 'hidden', padding: 14 },
  reportHead: { display: 'flex', justifyContent: 'space-between', alignItems: 'flex-start', gap: 12, marginBottom: 10 },
  reportTitle: { fontSize: 16, fontWeight: 700, color: 'var(--t10)' },
  reportSub: { fontSize: 12, color: 'var(--t03)', marginTop: 3 },
  reportActions: { display: 'flex', gap: 8 },
  reportBtnGhost: { fontSize: 12.5, padding: '6px 14px', borderRadius: 7, border: '1px solid var(--t08)', background: 'var(--t-card)', color: 'var(--t21)', cursor: 'pointer' },
  reportBtnPrimary: { fontSize: 12.5, padding: '6px 14px', borderRadius: 7, border: 'none', background: 'var(--brand)', color: 'var(--on-accent)', cursor: 'pointer', fontWeight: 600 },
  reportErr: { padding: '6px 10px', fontSize: 12, background: 'var(--danger-soft)', border: '1px solid var(--danger)', color: 'var(--danger)', borderRadius: 6, marginBottom: 6 },
  reportTextarea: { flex: 1, minHeight: 320, width: '100%', boxSizing: 'border-box', padding: 12, fontFamily: 'ui-monospace, SFMono-Regular, Menlo, Consolas, monospace', fontSize: 13, lineHeight: 1.7, border: '1px solid var(--t08)', borderRadius: 8, resize: 'vertical', background: 'var(--t11)', color: 'var(--t07)' },
  reportFoot: { display: 'flex', justifyContent: 'space-between', fontSize: 11, color: 'var(--t01)', marginTop: 6, flexWrap: 'wrap', gap: 8 },
  dropCard: { padding: '28px 40px', background: 'var(--t-card)', border: '3px dashed var(--brand)', borderRadius: 16, boxShadow: 'var(--fx-hover-glow)', textAlign: 'center' },
  dropIcon: { fontSize: 48, marginBottom: 10 },
  dropTitle: { fontSize: 20, fontWeight: 700, color: 'var(--brand-ink)', marginBottom: 8 },
  dropHint: { fontSize: 13, color: 'var(--t21)', lineHeight: 1.7 },
  uploadBar: { display: 'flex', gap: 6, marginBottom: 10, flexWrap: 'wrap' },
  folderBtnSm: { flex: '1 1 auto', minWidth: 60, fontSize: 11, fontWeight: 600, padding: '6px 4px', borderRadius: 7, border: '1px solid var(--brand-line)', background: 'var(--brand-soft)', color: 'var(--brand-ink)', cursor: 'pointer' },

  /* --- 病例队列（C4-C5） --- */
  queueBox: { marginBottom: 14, borderBottom: '1px solid var(--t08)', paddingBottom: 12 },
  queueHead: { display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: 8 },
  queueTitle: { fontSize: 12.5, fontWeight: 700, color: 'var(--t16)' },
  queueCount: { fontSize: 11, fontWeight: 600, color: 'var(--mas-violet)', background: 'var(--mas-violet-soft)', padding: '1px 8px', borderRadius: 10 },
  queueEmpty: { fontSize: 11.5, color: 'var(--t01)', padding: '6px 2px', fontStyle: 'italic' },
  queueItem: { display: 'flex', alignItems: 'center', gap: 6, padding: '6px 8px', borderRadius: 7, cursor: 'pointer', border: '1px solid transparent', marginBottom: 4 },
  queueItemActive: { background: 'var(--brand-soft)', border: '1px solid var(--brand-line)' },
  queueCheck: { flexShrink: 0, cursor: 'pointer', accentColor: 'var(--brand)' },
  queueItemTitle: { fontSize: 12, fontWeight: 600, color: 'var(--t07)', overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap' },
  queueItemMeta: { display: 'flex', alignItems: 'center', gap: 6, marginTop: 2, flexWrap: 'wrap' },
  queueItemStatus: { fontSize: 10.5, fontWeight: 600, padding: '1px 6px', borderRadius: 8 },
  queueItemHR: { fontSize: 10.5, fontWeight: 600, padding: '1px 6px', borderRadius: 8, background: 'var(--brand-soft)', color: 'var(--brand-ink)' },
  queueItemSub: { fontSize: 10, color: 'var(--t01)', overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap', maxWidth: 130 },
  queueDel: { flexShrink: 0, background: 'none', border: 'none', color: 'var(--t01)', fontSize: 14, cursor: 'pointer', padding: '0 4px' },
  queueActions: { display: 'flex', marginTop: 8 },
  batchBtn: { flex: 1, fontSize: 12, fontWeight: 700, padding: '8px 10px', borderRadius: 8, border: 'none', background: 'var(--brand-grad)', color: 'var(--on-accent)' },
  batchBarWrap: { marginTop: 8, padding: '6px 8px', background: 'var(--brand-soft)', border: '1px solid var(--brand-line)', borderRadius: 6 },
  batchBarTrack: { height: 6, background: 'color-mix(in srgb, var(--brand-soft) 60%, var(--t-card))', borderRadius: 3, overflow: 'hidden' },
  batchBarFill: { height: '100%', background: 'var(--brand-grad)', transition: 'width 0.3s ease' },
  batchBarText: { fontSize: 11, color: 'var(--t21)', marginTop: 4 },

  /* 并发数滑块 */
  concurRow: { marginTop: 6, display: 'flex', alignItems: 'center', gap: 6, padding: '4px 8px', background: 'var(--t11)', borderRadius: 6, border: '1px solid var(--t08)' },
  concurLabel: { fontSize: 11, fontWeight: 600, color: 'var(--t03)', flexShrink: 0 },
  concurSlider: { flex: 1, minWidth: 60, accentColor: 'var(--brand)' },
  concurValue: { fontSize: 12, fontWeight: 700, color: 'var(--brand-ink)', minWidth: 12, textAlign: 'center' },
  concurHint: { fontSize: 10.5, color: 'var(--t01)', flexShrink: 0 },
  queueSubActions: { display: 'flex', gap: 6, marginTop: 6 },
  queueSubBtn: { flex: 1, fontSize: 11, padding: '4px 6px', borderRadius: 6, border: '1px solid var(--t08)', background: 'var(--t11)', color: 'var(--t03)', cursor: 'pointer' },
  sampleHint: { fontSize: 12, color: 'var(--t01)', lineHeight: 1.6 },
  sampleBtn: { textAlign: 'left', border: '1px solid var(--t08)', borderRadius: 10, padding: '10px 12px', background: 'var(--t11)', cursor: 'pointer' },
  sampleTitle: { fontSize: 13.5, fontWeight: 600, color: 'var(--t07)' },
  sampleTag: { display: 'inline-block', fontSize: 11, color: 'var(--mas-violet)', background: 'var(--mas-violet-soft)', padding: '1px 8px', borderRadius: 10, margin: '4px 0' },
  sampleCC: { fontSize: 12, color: 'var(--t03)', lineHeight: 1.5 },
  newCaseBtn: { fontSize: 12, padding: '8px', borderRadius: 8, border: '1px dashed var(--brand-line)', background: 'var(--t-card)', color: 'var(--brand-ink)', cursor: 'pointer' },

  srcGroup: { marginBottom: 12 },
  srcGroupHead: { display: 'flex', justifyContent: 'space-between', alignItems: 'center', fontSize: 12.5, marginBottom: 6 },
  srcAdd: { fontSize: 11, color: 'var(--brand-ink)', background: 'none', border: 'none', cursor: 'pointer' },
  srcEmpty: { fontSize: 11, color: 'var(--t04)', padding: '2px 0 6px' },
  srcCard: { display: 'flex', alignItems: 'flex-start', gap: 8, padding: '7px 8px', background: 'var(--t11)', border: '1px solid var(--t08)', borderRadius: 8, marginBottom: 6 },
  srcCheck: { paddingTop: 2 },
  srcName: { fontSize: 12.5, fontWeight: 500, whiteSpace: 'nowrap', overflow: 'hidden', textOverflow: 'ellipsis' },
  srcMeta: { display: 'flex', gap: 8, alignItems: 'center', marginTop: 2 },
  srcStatus: { fontSize: 11, fontWeight: 600 },
  srcSkip: { fontSize: 10, color: 'var(--t04)' },
  srcDegraded: { fontSize: 11, color: 'var(--warn)', marginTop: 4, lineHeight: 1.5 },
  srcDel: { border: 'none', background: 'none', color: 'var(--t04)', cursor: 'pointer', fontSize: 16, lineHeight: 1 },

  midEmpty: { fontSize: 13, color: 'var(--t01)', padding: '30px 10px', lineHeight: 1.7, textAlign: 'center' },
  midHint: { fontSize: 11.5, color: 'var(--t03)', padding: '4px 4px 10px', borderBottom: '1px solid var(--t08)', marginBottom: 10 },

  /* SummaryPanel · 分源精炼摘要 */
  sumGroup: { marginBottom: 14, padding: '10px 12px', background: 'var(--t-card)', border: '1px solid var(--t08)', borderLeft: '3px solid var(--t06)', borderRadius: 8 },
  sumGroupHead: { display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: 8 },
  sumEmpty: { fontSize: 11.5, color: 'var(--t01)', fontStyle: 'italic', padding: '4px 0' },
  sumNarr: { fontSize: 12.5, color: 'var(--t16)', lineHeight: 1.7, padding: '6px 10px', background: 'var(--t11)', borderRadius: 6, marginBottom: 8 },
  // 摘要 bullet 行：类型标签加粗 + 圆点
  sumNarrItem: { display: 'flex', alignItems: 'flex-start', gap: 6, padding: '1px 0' },
  sumNarrDot: { color: 'var(--t04)', flexShrink: 0, lineHeight: 1.7 },
  sumNarrLabel: { fontWeight: 700, color: 'var(--t10)' },
  sumFeatWrap: { display: 'flex', flexWrap: 'wrap', gap: 6, marginBottom: 8 },
  sumFeatChip: { display: 'inline-flex', alignItems: 'center', padding: '4px 10px', borderRadius: 14, fontSize: 11.5, border: '1px solid', lineHeight: 1.4 },
  // 分簇小标题（⚠危急 / ↑偏高 / ↓偏低 / ●异常所见）
  sumClusterLabel: { fontSize: 11, fontWeight: 700, margin: '2px 0 4px', letterSpacing: 0.3 },
  // ─── T3.2/3.3/3.4 (2026-07-17)：无序列表形式（去色块）───────────────
  //   替换旧的 sumFeatGrid + sumFeatCell 色块，统一为纯文本 li 行；
  //   仅在箭头符号做极轻度视觉分层（不带背景色/边框）
  sumFeatList: {
    margin: '4px 0 8px',
    padding: '0 0 0 6px',
    listStyle: 'none',
  },
  sumFeatListItem: {
    padding: '3px 0',
    fontSize: 12.5,
    lineHeight: 1.55,
    color: 'var(--t16)',
    display: 'flex',
    flexWrap: 'wrap',
    alignItems: 'baseline',
    gap: 4,
  },
  sumFeatListArrow: {
    display: 'inline-block',
    width: 14,
    textAlign: 'center',
    color: 'var(--t03)',
    fontWeight: 700,
    flexShrink: 0,
  },
  sumFeatListName: { color: 'var(--t10)', fontWeight: 600 },
  sumFeatListVal: { color: 'var(--t16)' },
  sumFeatListRef: { color: 'var(--t04)', fontSize: 11 },
  sumFeatListTag: {
    marginLeft: 6,
    fontSize: 10.5,
    color: 'var(--brand-ink)',
    background: 'var(--brand-soft)',
    padding: '0 6px',
    borderRadius: 4,
  },
  // 保留旧样式（sumFeatGrid/Cell/TitleRow/Body/Ref/Arrow）供任何未迁移的引用兼容
  sumFeatGrid: { display: 'grid', gridTemplateColumns: 'repeat(auto-fill, minmax(168px, 1fr))', gap: 8 },
  // 指标卡片：纵向排版 — 标题行（名+冒号）/ 正文 / 参考
  sumFeatCell: {
    display: 'flex',
    flexDirection: 'column',
    alignItems: 'stretch',
    gap: 4,
    padding: '8px 10px',
    borderRadius: 8,
    fontSize: 12,
    border: '1px solid',
    lineHeight: 1.45,
    minWidth: 0,
  },
  sumFeatTitleRow: {
    display: 'flex',
    alignItems: 'baseline',
    justifyContent: 'space-between',
    gap: 6,
    minWidth: 0,
  },
  sumFeatTitle: {
    fontWeight: 700,
    fontSize: 12,
    lineHeight: 1.35,
    wordBreak: 'break-word',
  },
  sumFeatArrow: {
    flexShrink: 0,
    fontSize: 12,
    fontWeight: 700,
    lineHeight: 1.35,
  },
  sumFeatBody: {
    fontSize: 12,
    fontWeight: 500,
    lineHeight: 1.5,
    wordBreak: 'break-word',
    opacity: 0.92,
  },
  sumFeatRef: {
    fontSize: 10.5,
    fontWeight: 400,
    lineHeight: 1.35,
    marginTop: 1,
    opacity: 0.85,
  },
  sumFeatLine: {
    display: 'flex',
    flexDirection: 'column',
    gap: 4,
    padding: '8px 10px 8px 12px',
    marginBottom: 6,
    fontSize: 12.5,
    color: 'var(--t16)',
    lineHeight: 1.5,
    borderLeft: '3px solid var(--t06)',
    borderRadius: '0 8px 8px 0',
  },
  sumSrcRow: { display: 'flex', flexWrap: 'wrap', gap: 6, marginTop: 6, paddingTop: 6, borderTop: '1px dashed var(--t08)' },
  sumSrcBtn: { fontSize: 10.5, padding: '3px 8px', borderRadius: 4, border: '1px solid var(--t08)', background: 'var(--t-card)', color: 'var(--t03)', cursor: 'pointer' },

  /* DiagnosisListPanel · 树形诊断 */
  diagHint: { fontSize: 12, color: 'var(--t21)', padding: '8px 10px', background: 'var(--brand-soft)', border: '1px solid var(--brand-line)', borderRadius: 8, marginBottom: 10, lineHeight: 1.6 },
  diagCard: { padding: '10px 12px', marginBottom: 10, background: 'var(--t-card)', border: '1px solid var(--t08)', borderLeft: '4px solid var(--t06)', borderRadius: 8 },
  diagHead: { display: 'flex', alignItems: 'center', gap: 8, marginBottom: 6, flexWrap: 'wrap' },
  diagPri: { fontSize: 11, fontWeight: 700, padding: '2px 8px', borderRadius: 10 },
  diagName: { fontSize: 14, fontWeight: 700, color: 'var(--t10)', flex: 1, minWidth: 0 },
  diagCat: { fontSize: 10.5, color: 'var(--t01)', background: 'var(--t11)', padding: '1px 6px', borderRadius: 4 },
  diagBlock: { marginTop: 6 },
  diagBlockLabel: { fontSize: 11, fontWeight: 700, color: 'var(--t01)', marginBottom: 3 },
  diagBlockBody: { fontSize: 12, color: 'var(--t16)', lineHeight: 1.65, paddingLeft: 4 },
  diagUl: { fontSize: 12, color: 'var(--t16)', lineHeight: 1.7, margin: '2px 0 0 20px', paddingLeft: 0 },
  diagRiskChip: { display: 'inline-block', fontSize: 11, color: 'var(--danger)', background: 'var(--danger-soft)', padding: '1px 8px', borderRadius: 10, marginRight: 4, marginTop: 2 },
  diagUncertain: { marginTop: 14, padding: '10px 12px', background: 'var(--warn-soft)', border: '1px solid var(--warn)', borderRadius: 8 },
  diagUncertainHead: { fontSize: 12.5, fontWeight: 700, color: 'var(--warn)', marginBottom: 4 },

  /* 资料解析进度面板 */
  parseBox: { border: '1px solid var(--brand-line)', background: 'var(--t-card)', borderRadius: 10, padding: '12px 14px', marginBottom: 14 },
  parseHead: { display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: 8 },
  parseTitle: { fontSize: 13.5, fontWeight: 700, color: 'var(--brand-ink)' },
  parseSub: { fontSize: 11.5, color: 'var(--t03)' },
  parseBar: { height: 10, background: 'var(--brand-soft)', borderRadius: 6, overflow: 'hidden', marginBottom: 6 },
  parseBarFill: { height: '100%', borderRadius: 6 },
  parseFoot: { display: 'flex', justifyContent: 'space-between', fontSize: 11, color: 'var(--t03)', flexWrap: 'wrap', gap: 8 },
  parseHint: { marginTop: 6, fontSize: 11, color: 'var(--t01)', fontStyle: 'italic' },

  /* 队列卡片进度条（小） */
  queueItemBar: { marginTop: 3, height: 3, background: 'var(--brand-soft)', borderRadius: 2, overflow: 'hidden' },
  queueItemBarFill: { height: '100%', borderRadius: 2, transition: 'width 0.2s ease' },

  /* 中间栏 tabs */
  midTabsBar: { display: 'flex', gap: 4, borderBottom: '1px solid var(--t08)', marginBottom: 12, overflowX: 'auto', flexShrink: 0 },
  midTab: { flex: '0 0 auto', display: 'inline-flex', alignItems: 'center', gap: 6, fontSize: 12.5, fontWeight: 600, padding: '8px 14px', background: 'none', border: 'none', borderBottom: '2px solid transparent', color: 'var(--t03)', cursor: 'pointer', whiteSpace: 'nowrap' },
  midTabActive: { color: 'var(--brand-ink)', borderBottomColor: 'var(--brand)' },
  midTabCount: { fontSize: 10, fontWeight: 600, background: 'var(--t11)', color: 'var(--t03)', padding: '1px 6px', borderRadius: 8 },

  /* Features tab */
  featSpBlock: { marginBottom: 14 },
  featSpTitle: { fontSize: 12.5, fontWeight: 700, color: 'var(--mas-violet)', marginBottom: 6, padding: '2px 4px' },
  featTable: { width: '100%', borderCollapse: 'collapse', fontSize: 12 },
  featTh: { textAlign: 'left', padding: '6px 8px', background: 'var(--t11)', borderBottom: '1px solid var(--t08)', fontWeight: 600, color: 'var(--t03)', fontSize: 11.5 },
  featTd: { padding: '6px 8px', borderBottom: '1px solid var(--t08)', verticalAlign: 'top' },
  featTdSmall: { padding: '6px 8px', borderBottom: '1px solid var(--t08)', fontSize: 11, color: 'var(--t03)', maxWidth: 120, overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap' },
  sevChip: { fontSize: 10.5, fontWeight: 600, padding: '1px 8px', borderRadius: 10 },

  /* Imaging tab */
  imgCard: { border: '1px solid var(--t08)', borderLeft: '3px solid var(--accent-teal)', borderRadius: 8, padding: 10, marginBottom: 10, background: 'var(--t11)' },
  imgCardHead: { display: 'flex', alignItems: 'center', gap: 8, marginBottom: 6, flexWrap: 'wrap' },
  imgKind: { fontSize: 11, fontWeight: 700, padding: '2px 8px', borderRadius: 8, background: 'color-mix(in srgb, var(--accent-teal) 14%, var(--t-card))', color: 'var(--teal-ink)' },
  imgId: { fontSize: 11, color: 'var(--t03)', fontFamily: 'ui-monospace, monospace' },
  imgModality: { fontSize: 11, fontWeight: 600, color: 'var(--mas-violet)', background: 'var(--mas-violet-soft)', padding: '1px 8px', borderRadius: 8 },
  imgBlocked: { fontSize: 10.5, fontWeight: 600, color: 'var(--warn)', background: 'var(--warn-soft)', padding: '1px 6px', borderRadius: 8 },
  imgHeadline: { fontSize: 12.5, fontWeight: 600, color: 'var(--t10)', marginBottom: 4, lineHeight: 1.6 },
  imgMeta: { fontSize: 11.5, color: 'var(--t21)', marginTop: 4, lineHeight: 1.6 },
  qChip: { display: 'inline-block', fontSize: 11, color: 'var(--brand-ink)', background: 'var(--brand-soft)', padding: '1px 8px', borderRadius: 8, marginRight: 4, marginTop: 2 },
  imgList: { fontSize: 11.5, margin: '4px 0 0 16px', color: 'var(--t16)', lineHeight: 1.6 },

  /* RAG tab */
  evCard: { border: '1px solid var(--t08)', borderRadius: 8, padding: 10, marginBottom: 10, background: 'var(--t-card)' },
  evCardHead: { display: 'flex', alignItems: 'center', gap: 8, marginBottom: 4, flexWrap: 'wrap' },
  evIdx: { fontSize: 11, fontWeight: 700, color: 'var(--mas-violet)', background: 'var(--mas-violet-soft)', padding: '1px 8px', borderRadius: 8 },
  evTitleBig: { fontSize: 12.5, fontWeight: 600, color: 'var(--t10)', flex: 1, minWidth: 0 },
  evGrade: { fontSize: 10.5, fontWeight: 600, color: 'var(--ok)', background: 'var(--ok-soft)', padding: '1px 6px', borderRadius: 8 },
  evUnused: { fontSize: 10.5, fontWeight: 600, color: 'var(--t01)', background: 'var(--t11)', padding: '1px 6px', borderRadius: 8 },
  evScore: { fontSize: 10.5, color: 'var(--t01)' },
  evId: { fontSize: 10.5, color: 'var(--t01)', fontFamily: 'ui-monospace, monospace', marginBottom: 4 },
  evSnippet: { fontSize: 12, color: 'var(--t16)', lineHeight: 1.6, background: 'var(--t11)', padding: 8, borderRadius: 6, whiteSpace: 'pre-wrap' },
  evNote: { fontSize: 12.5, color: 'var(--t10)', lineHeight: 1.7, background: 'var(--brand-soft)', padding: 8, borderRadius: 6, whiteSpace: 'pre-wrap', marginTop: 4 },
  evToggleBtn: { marginTop: 6, fontSize: 12, color: 'var(--brand-ink)', background: 'transparent', border: 'none', cursor: 'pointer', padding: 0 },

  /* Critique tab */
  critStats: { display: 'grid', gridTemplateColumns: 'repeat(4, 1fr)', gap: 8, marginBottom: 12 },
  critStat: { textAlign: 'center', padding: '10px 6px', background: 'var(--t11)', borderRadius: 8, border: '1px solid var(--t08)', fontSize: 10.5, color: 'var(--t01)' },
  critHR: { padding: 10, background: 'var(--brand-soft)', border: '1px solid var(--brand-line)', color: 'var(--brand-ink)', borderRadius: 8, marginBottom: 12, fontSize: 12.5, lineHeight: 1.6 },
  critSecTitle: { fontSize: 12.5, fontWeight: 700, color: 'var(--t16)', marginTop: 8, marginBottom: 6 },
  critCard: { border: '1px solid var(--t08)', borderLeft: '3px solid var(--brand)', borderRadius: 8, padding: 10, marginBottom: 8, background: 'var(--t11)' },
  critCardHead: { display: 'flex', alignItems: 'center', gap: 8, marginBottom: 4, flexWrap: 'wrap', fontSize: 11.5, color: 'var(--t21)' },
  critPass: { fontSize: 11.5, fontWeight: 600 },
  critReroute: { fontSize: 10.5, fontWeight: 600, color: 'var(--danger)', background: 'var(--danger-soft)', padding: '1px 6px', borderRadius: 8 },
  critList: { fontSize: 11.5, margin: '4px 0 0 16px', color: 'var(--t16)', lineHeight: 1.6 },
  critInvalid: { fontSize: 11.5, color: 'var(--danger)', marginTop: 4 },
  critWarnList: { fontSize: 11.5, color: 'var(--warn)', lineHeight: 1.6, background: 'var(--warn-soft)', border: '1px solid var(--warn)', borderRadius: 8, padding: '8px 16px', margin: 0, listStylePosition: 'inside' },
  sumCard: { border: '1px solid var(--t08)', borderLeft: '3px solid var(--t06)', borderRadius: 10, padding: '10px 12px', marginBottom: 10, background: 'var(--t-card)' },
  sumHead: { display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: 6, gap: 8 },
  confTag: { fontSize: 10.5, fontWeight: 600, padding: '1px 7px', borderRadius: 9 },
  timeTag: { fontSize: 10.5, color: 'var(--t01)' },
  sumEdit: { fontSize: 11, color: 'var(--brand-ink)', background: 'none', border: 'none', cursor: 'pointer' },
  sumView: { fontSize: 11, color: 'var(--teal-ink)', background: 'none', border: 'none', cursor: 'pointer', fontWeight: 600 },
  modalMask: { position: 'fixed', inset: 0, background: 'rgba(15,23,42,0.55)', display: 'flex', alignItems: 'center', justifyContent: 'center', zIndex: 1000 },
  modalBox: { width: 'min(900px, 92vw)', maxHeight: '86vh', background: 'var(--t-card)', borderRadius: 12, display: 'flex', flexDirection: 'column', overflow: 'hidden' },
  modalHead: { display: 'flex', justifyContent: 'space-between', alignItems: 'center', padding: '10px 16px', borderBottom: '1px solid var(--t08)' },
  modalClose: { border: 'none', background: 'none', fontSize: 22, lineHeight: 1, color: 'var(--t01)', cursor: 'pointer' },
  modalBody: { padding: 16, overflowY: 'auto' },
  viewerHint: { fontSize: 13, color: 'var(--t01)', padding: '24px', textAlign: 'center' },
  viewerText: { whiteSpace: 'pre-wrap', wordBreak: 'break-word', fontSize: 13, lineHeight: 1.75, color: 'var(--t16)', fontFamily: 'inherit', margin: 0 },
  thumbGrid: { display: 'grid', gridTemplateColumns: 'repeat(auto-fill, minmax(150px, 1fr))', gap: 10 },
  // DICOM / 影像缩略图保持黑底（不随主题变浅）
  thumbItem: { border: '1px solid var(--t08)', borderRadius: 8, overflow: 'hidden', cursor: 'pointer', background: '#000' },
  thumbImg: { width: '100%', height: 130, objectFit: 'contain', display: 'block', background: '#000' },
  thumbCap: { fontSize: 10.5, color: '#cfd8e3', background: '#0b1220', padding: '4px 6px', whiteSpace: 'nowrap', overflow: 'hidden', textOverflow: 'ellipsis' },
  bigMask: { position: 'fixed', inset: 0, background: 'rgba(0,0,0,0.8)', display: 'flex', alignItems: 'center', justifyContent: 'center', zIndex: 1100 },
  bigBox: { width: 'min(880px, 94vw)', maxHeight: '92vh', background: '#0b1220', borderRadius: 12, padding: 12, display: 'flex', flexDirection: 'column' },
  bigImg: { maxWidth: '100%', maxHeight: '74vh', objectFit: 'contain', margin: '0 auto', display: 'block', borderRadius: 6 },
  sumImg: { maxWidth: 180, borderRadius: 8, border: '1px solid var(--t08)', margin: '2px 0 8px', display: 'block' },
  sumBody: { fontSize: 13, color: 'var(--t16)', lineHeight: 1.7, whiteSpace: 'pre-wrap' },
  sumTextarea: { width: '100%', minHeight: 90, fontSize: 13, lineHeight: 1.6, border: '1px solid var(--brand-line)', borderRadius: 6, padding: 8, resize: 'vertical', fontFamily: 'inherit', background: 'var(--t-card)', color: 'var(--t07)' },
  kfWrap: { display: 'flex', flexWrap: 'wrap', gap: 6, marginTop: 8 },
  kfChip: { fontSize: 11.5, color: 'var(--danger)', background: 'var(--danger-soft)', border: '1px solid var(--danger)', padding: '2px 8px', borderRadius: 10 },
  uncWrap: { fontSize: 11.5, color: 'var(--t01)', marginTop: 6, lineHeight: 1.5 },

  precheck: { background: 'var(--t11)', border: '1px solid var(--t08)', borderRadius: 10, padding: '10px 12px', marginBottom: 12 },
  precheckTitle: { fontSize: 12.5, fontWeight: 700, color: 'var(--t16)', marginBottom: 6 },
  precheckRow: { fontSize: 12.5, color: 'var(--t21)', margin: '4px 0' },
  planWrap: { display: 'flex', flexDirection: 'column', gap: 10 },
  planTop: { display: 'flex', justifyContent: 'space-between', alignItems: 'center' },
  planFrom: { fontSize: 11.5, color: 'var(--mas-violet)', fontWeight: 600 },
  miniBtn: { fontSize: 11, padding: '3px 10px', borderRadius: 6, border: '1px solid var(--t08)', background: 'var(--t-card)', color: 'var(--t21)', cursor: 'pointer' },
  planCard: { border: '1px solid var(--t08)', borderRadius: 10, overflow: 'hidden' },
  planCardRisk: { border: '1px solid var(--danger)' },
  planCardHead: { fontSize: 13, fontWeight: 700, color: 'var(--brand-ink)', background: 'var(--brand-soft)', padding: '7px 12px', borderLeft: '4px solid var(--brand)' },
  planCardHeadRisk: { color: 'var(--danger)', background: 'var(--danger-soft)', borderLeft: '4px solid var(--danger)' },
  planCardBody: { fontSize: 13, color: 'var(--t16)', padding: '8px 12px' },
  // T4 内联编辑分区
  miniBtnGhost: { fontSize: 11, padding: '3px 10px', borderRadius: 6, border: '1px solid var(--t08)', background: 'var(--t11)', color: 'var(--t21)', cursor: 'pointer' },
  rxBlock: { border: '1px solid var(--t08)', borderRadius: 10, padding: 10, background: 'var(--t11)' },
  rxBlockHead: { display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: 6, fontSize: 13 },
  rxViewText: {
    margin: 0, padding: '6px 4px',
    fontFamily: 'inherit',
    fontSize: 13, lineHeight: 1.7,
    color: 'var(--t10)',
    whiteSpace: 'pre-wrap',
    wordBreak: 'break-word',
    background: 'transparent',
    border: 'none',
  },
  rxTextarea: {
    width: '100%', boxSizing: 'border-box',
    minHeight: 160,
    padding: 8,
    fontFamily: 'inherit',
    fontSize: 13, lineHeight: 1.7,
    color: 'var(--t10)',
    background: 'var(--t-card)',
    border: '1px solid var(--t08)',
    borderRadius: 6,
    resize: 'vertical',
  },
  rxRegenRow: { display: 'flex', justifyContent: 'center', padding: '2px 0' },
  rxRegenBtn: {
    fontSize: 12.5, fontWeight: 600,
    padding: '8px 16px',
    borderRadius: 8,
    border: '1px dashed var(--mas-violet)',
    background: 'var(--mas-violet-soft)',
    color: 'var(--mas-violet)',
    cursor: 'pointer',
    transition: 'all 0.2s',
  },
  generating: { fontSize: 13, color: 'var(--mas-violet)', padding: '20px 10px', textAlign: 'center' },
  planPlaceholder: { fontSize: 12.5, color: 'var(--t01)', padding: '16px 10px', lineHeight: 1.7, textAlign: 'center' },

  evWrap: { marginTop: 14, borderTop: '1px dashed var(--t08)', paddingTop: 12 },
  evTitle: { fontSize: 12.5, fontWeight: 700, color: 'var(--t16)', marginBottom: 8 },
  // evCard / evIdx / evScore 已在上方 RAG tab 定义，勿重复（避免 Vite Duplicate key warning）
  evHead: { display: 'flex', alignItems: 'center', gap: 6, marginBottom: 4, flexWrap: 'wrap' },
  evName: { fontSize: 12, fontWeight: 600, color: 'var(--t16)', flex: 1, minWidth: 0 },
  evUsed: { fontSize: 10, color: 'var(--ok)', background: 'var(--ok-soft)', padding: '1px 6px', borderRadius: 8 },
  evSnip: { fontSize: 12, color: 'var(--t03)', lineHeight: 1.6 },
};
