import React, { useMemo, useRef, useState } from 'react';
import ReactMarkdown from 'react-markdown';
import remarkGfm from 'remark-gfm';
import {
  SAMPLE_CASES,
  SOURCE_TYPES,
  SOURCE_TYPE_ALIAS,
  PLAN_SECTIONS,
  PLAN_RISK_SECTIONS,
} from './diagnosisSampleData';

const API_BASE = (import.meta.env.VITE_API_BASE && String(import.meta.env.VITE_API_BASE).trim())
  ? String(import.meta.env.VITE_API_BASE).trim().replace(/\/$/, '')
  : '/api/dialogue';

// 全局状态机
const STATUS = {
  EMPTY: { id: 'EMPTY', label: '待选择病例', color: '#8c8c8c', bg: '#f5f5f5' },
  INPUT_READY: { id: 'INPUT_READY', label: '资料就绪', color: '#1677ff', bg: '#e6f0ff' },
  PARSING: { id: 'PARSING', label: '资料解析中', color: '#fa8c16', bg: '#fff3e6' },
  SUMMARY_READY: { id: 'SUMMARY_READY', label: '分源摘要完成', color: '#13a8a8', bg: '#e6fffb' },
  GENERATING: { id: 'GENERATING', label: '方案生成中', color: '#722ed1', bg: '#f4ecff' },
  DONE: { id: 'DONE', label: '已完成', color: '#389e0d', bg: '#eaffe6' },
  ERROR: { id: 'ERROR', label: '生成失败', color: '#cf1322', bg: '#fff1f0' },
};

const SOURCE_TYPE_MAP = Object.fromEntries(SOURCE_TYPES.map((t) => [t.id, t]));
const normType = (t) => SOURCE_TYPE_ALIAS[t] || t || 'other';
const typeInfo = (t) => SOURCE_TYPE_MAP[normType(t)] || { label: '资料', color: '#8c8c8c', icon: '📄' };
const labelOf = (t) => typeInfo(t).label;

const SRC_STATUS = {
  uploaded: { label: '待解析', color: '#8c8c8c' },
  parsing: { label: '解析中', color: '#fa8c16' },
  parsed: { label: '已解析', color: '#389e0d' },
  failed: { label: '解析失败', color: '#cf1322' },
  excluded: { label: '已跳过', color: '#bbb' },
};

let _uid = 0;
const genId = () => `u${Date.now().toString(36)}_${_uid++}`;

// 把方案 markdown 按 "### 【小标题】" 拆成分节卡片
function parsePlanSections(markdown) {
  if (!markdown || typeof markdown !== 'string') return [];
  const re = /^#{1,4}\s*【\s*(.+?)\s*】\s*$/gm;
  const marks = [];
  let m;
  while ((m = re.exec(markdown)) !== null) {
    marks.push({ title: m[1].trim(), start: m.index, bodyStart: m.index + m[0].length });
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
  p: ({ node, ...props }) => <p style={{ margin: '4px 0', lineHeight: 1.7 }} {...props} />,
  ul: ({ node, ...props }) => <ul style={{ margin: '4px 0', paddingLeft: '1.4em' }} {...props} />,
  ol: ({ node, ...props }) => <ol style={{ margin: '4px 0', paddingLeft: '1.4em' }} {...props} />,
  li: ({ node, ...props }) => <li style={{ margin: '2px 0', lineHeight: 1.65 }} {...props} />,
  strong: ({ node, ...props }) => <strong style={{ fontWeight: 600, color: '#c41d7f' }} {...props} />,
  h3: ({ node, ...props }) => <h3 style={{ margin: '8px 0 4px', fontSize: 14 }} {...props} />,
};

export default function DiagnosisWorkspace({ onExit, models = [], defaultModel = '' }) {
  const [caseData, setCaseData] = useState(null);
  const [sources, setSources] = useState([]);
  const [summaries, setSummaries] = useState([]);
  const [plan, setPlan] = useState('');
  const [ragEvidence, setRagEvidence] = useState([]);
  const [status, setStatus] = useState(STATUS.EMPTY);
  const [model, setModel] = useState(defaultModel || (models[0]?.name ?? ''));
  const [enableRag, setEnableRag] = useState(false);
  const [ragCorpus, setRagCorpus] = useState('war_trauma');
  const [error, setError] = useState('');
  const [planFromModel, setPlanFromModel] = useState(false);
  const [editingId, setEditingId] = useState(null);
  const [editText, setEditText] = useState('');
  const [loadingServer, setLoadingServer] = useState(false);
  const [viewer, setViewer] = useState(null); // {kind, title, text?, files?, cid}
  const [viewerLoading, setViewerLoading] = useState(false);
  const [bigImg, setBigImg] = useState(null); // {cid, rel, name, frames, frame}
  const fileInputRef = useRef(null);
  const folderInputRef = useRef(null);
  const pendingTypeRef = useRef('other');

  const modelLabel = (name) => models.find((m) => m.name === name)?.display_name || name || '未选择';

  const includedSummaries = useMemo(() => {
    const includedSrcIds = new Set(sources.filter((s) => s.included && s.status === 'parsed').map((s) => s.id));
    return summaries.filter((sm) => includedSrcIds.has(sm.source_id));
  }, [sources, summaries]);

  const planSections = useMemo(() => parsePlanSections(plan), [plan]);

  const missingTypes = useMemo(() => {
    const present = new Set(sources.filter((s) => s.included).map((s) => normType(s.type)));
    return SOURCE_TYPES.filter((t) => !present.has(t.id) && t.id !== 'other').map((t) => t.label);
  }, [sources]);

  // ---- 病例操作 ----
  const loadSample = (sample) => {
    setCaseData({ case_id: sample.case_id, title: sample.title, chief_complaint: sample.chief_complaint, planPreset: sample.planPreset, rag_evidence: sample.rag_evidence || [] });
    setSources(sample.sources.map((s) => ({ ...s })));
    setSummaries(sample.summaries.map((s) => ({ ...s })));
    setEnableRag(!!sample.enable_rag);
    setRagCorpus(sample.rag_corpus || 'war_trauma');
    setPlan('');
    setRagEvidence([]);
    setPlanFromModel(false);
    setError('');
    setEditingId(null);
    setStatus(STATUS.SUMMARY_READY);
  };

  const newCase = () => {
    setCaseData({ case_id: `case_${Date.now().toString(36)}`, title: '未命名病例', chief_complaint: '', planPreset: '', rag_evidence: [] });
    setSources([]);
    setSummaries([]);
    setPlan('');
    setRagEvidence([]);
    setPlanFromModel(false);
    setError('');
    setEditingId(null);
    setStatus(STATUS.EMPTY);
  };

  // ---- 加载服务器端真实病例 ----
  const loadServerCase = async () => {
    setLoadingServer(true);
    setError('');
    try {
      const listRes = await fetch(`${API_BASE}/diagnosis/cases`);
      if (!listRes.ok) throw new Error(`列举病例失败 HTTP ${listRes.status}`);
      const listData = await listRes.json();
      const cases = listData.cases || [];
      if (cases.length === 0) throw new Error('服务器上未找到病例目录');
      const cid = cases[0].case_id;
      const res = await fetch(`${API_BASE}/diagnosis/sample-case?case_id=${encodeURIComponent(cid)}`);
      if (!res.ok) throw new Error(`加载病例失败 HTTP ${res.status}`);
      const data = await res.json();
      setCaseData({ case_id: data.case_id, title: data.title || `真实病例 ${data.case_id}`, chief_complaint: data.chief_complaint || '', planPreset: '', rag_evidence: [], server_case_id: data.case_id });
      setSources(data.sources || []);
      setSummaries(data.summaries || []);
      setPlan('');
      setRagEvidence([]);
      setPlanFromModel(false);
      setEditingId(null);
      setEnableRag(false);
      setStatus((data.summaries || []).length ? STATUS.SUMMARY_READY : STATUS.INPUT_READY);
    } catch (e) {
      setError(`加载服务器病例失败：${e.message}`);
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

  // entries: [{ file, rel }]，DICOM 前端本地降级计数（不上传像素），其余上传后端解析
  const ingestFiles = async (entries) => {
    if (!caseData) newCase();
    if (!entries.length) return;
    setStatus(STATUS.PARSING);
    const uploadForm = new FormData();
    const rels = [];
    const dicomGroups = {};
    for (const { file, rel } of entries) {
      if (/\.(dcm|dicom)$/i.test(file.name)) {
        const parts = rel.split('/').filter(Boolean);
        const grp = parts.length >= 2 ? parts[parts.length - 2] : '医学影像';
        dicomGroups[grp] = (dicomGroups[grp] || 0) + 1;
      } else {
        uploadForm.append('files', file);
        rels.push(rel);
      }
    }
    uploadForm.append('rel_paths', JSON.stringify(rels));

    let backend = { sources: [], summaries: [] };
    try {
      if (rels.length > 0) {
        const res = await fetch(`${API_BASE}/diagnosis/parse-sources`, { method: 'POST', body: uploadForm });
        if (!res.ok) throw new Error(`HTTP ${res.status}`);
        backend = await res.json();
      }
    } catch (e) {
      setError(`资料解析失败：${e.message}`);
    }

    const dicomSources = [];
    const dicomSummaries = [];
    Object.entries(dicomGroups).forEach(([grp, n]) => {
      const id = genId();
      const summary = `${grp}：DICOM 影像 ${n} 帧/序列（未上传像素，前端本地降级计数）。建议用专用查看器或转 PNG 关键帧后纳入视觉判读。`;
      dicomSources.push({ id, type: 'medical_image', filename: `${grp}（${n} 个 DICOM）`, status: 'parsed', included: true, degraded: summary });
      dicomSummaries.push({ source_id: id, source_type: 'medical_image', label: `医学影像：${grp}`, summary, key_findings: [], uncertainties: ['DICOM 像素未解析'], confidence: 'low' });
    });

    setSources((prev) => [...prev, ...(backend.sources || []), ...dicomSources]);
    setSummaries((prev) => [...prev, ...(backend.summaries || []), ...dicomSummaries]);
    setTimeout(() => setStatus((st) => (st.id === 'GENERATING' || st.id === 'DONE' ? st : STATUS.SUMMARY_READY)), 30);
  };

  // 单类上传：用类别中文名作为相对路径前缀，便于后端归类
  const handleFiles = async (fileList) => {
    const typeId = pendingTypeRef.current;
    const cat = labelOf(typeId);
    const entries = Array.from(fileList || []).map((file) => ({ file, rel: `${cat}/${file.name}` }));
    await ingestFiles(entries);
  };
  // 文件夹上传：用 webkitRelativePath 作为相对路径（保留 4 类顶层目录）
  const handleFolder = async (fileList) => {
    const entries = Array.from(fileList || []).map((file) => ({ file, rel: file.webkitRelativePath || file.name }));
    await ingestFiles(entries);
  };

  const removeSource = (id) => {
    setSources((prev) => prev.filter((s) => s.id !== id));
    setSummaries((prev) => prev.filter((s) => s.source_id !== id));
  };

  const toggleInclude = (id) => {
    setSources((prev) => prev.map((s) => (s.id === id && s.status !== 'failed' ? { ...s, included: !s.included } : s)));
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
    setSummaries((prev) => prev.map((s) => (s.source_id === editingId ? { ...s, summary: editText } : s)));
    setEditingId(null);
  };

  // ---- 生成方案 ----
  const generatePlan = async () => {
    if (!caseData) return;
    if (includedSummaries.length === 0) {
      setError('没有已纳入且解析完成的资料，无法生成方案。');
      return;
    }
    setStatus(STATUS.GENERATING);
    setError('');
    setPlan('');
    try {
      const fd = new FormData();
      fd.append('model', model);
      fd.append('case_title', caseData.title || '');
      fd.append('chief_complaint', caseData.chief_complaint || '');
      fd.append('summaries_json', JSON.stringify(includedSummaries.map((s) => ({
        source_type: normType(s.source_type),
        label: s.label,
        summary: s.summary,
        key_findings: s.key_findings || [],
        uncertainties: s.uncertainties || [],
      }))));
      fd.append('enable_rag', enableRag ? 'true' : 'false');
      fd.append('rag_corpus', ragCorpus);
      fd.append('rag_top_k', '3');
      const res = await fetch(`${API_BASE}/diagnosis/generate-plan`, { method: 'POST', body: fd });
      if (!res.ok) {
        const detail = await res.text().catch(() => '');
        throw new Error(`HTTP ${res.status} ${detail.slice(0, 160)}`);
      }
      const data = await res.json();
      const md = (data.plan_markdown || '').trim();
      if (!md) throw new Error('模型未返回方案内容');
      setPlan(md);
      const ev = Array.isArray(data.rag_evidence) && data.rag_evidence.length
        ? data.rag_evidence
        : (caseData.rag_evidence || []);
      setRagEvidence(ev);
      setPlanFromModel(true);
      setStatus(STATUS.DONE);
    } catch (e) {
      // 回退到样例预设，保证现场可演示
      if (caseData.planPreset) {
        setPlan(caseData.planPreset);
        setRagEvidence(caseData.rag_evidence || []);
        setPlanFromModel(false);
        setStatus(STATUS.DONE);
        setError(`模型生成失败，已回退到样例预设方案：${e.message}`);
      } else {
        setStatus(STATUS.ERROR);
        setError(`生成失败：${e.message}`);
      }
    }
  };

  // ---- 导出 / 复制 ----
  const buildExportMd = () => {
    const lines = [`# ${caseData?.title || '病例'}`, ''];
    if (caseData?.chief_complaint) lines.push(`**主诉/关注问题**：${caseData.chief_complaint}`, '');
    lines.push('## 多源资料摘要', '');
    includedSummaries.forEach((s, i) => {
      lines.push(`### ${i + 1}. ${s.label}`, s.summary || '');
      if (s.key_findings?.length) lines.push(`- 关键发现：${s.key_findings.join('；')}`);
      if (s.uncertainties?.length) lines.push(`- 待确认：${s.uncertainties.join('；')}`);
      lines.push('');
    });
    lines.push('## 诊疗方案', '', plan || '（未生成）', '');
    if (ragEvidence.length) {
      lines.push('## RAG 证据来源', '');
      ragEvidence.forEach((e, i) => lines.push(`[${e.index || i + 1}] ${e.title}`, e.snippet || '', ''));
    }
    lines.push(`\n> 模型：${modelLabel(model)}｜生成方式：${planFromModel ? '模型实时生成' : '样例预设'}｜仅供辅助参考，不替代医生诊断。`);
    return lines.join('\n');
  };

  const copyResult = async () => {
    try { await navigator.clipboard.writeText(buildExportMd()); } catch (_) {}
  };
  const exportResult = () => {
    const blob = new Blob([buildExportMd()], { type: 'text/markdown;charset=utf-8' });
    const url = URL.createObjectURL(blob);
    const a = document.createElement('a');
    a.href = url;
    a.download = `${caseData?.case_id || 'case'}_诊疗方案.md`;
    a.click();
    URL.revokeObjectURL(url);
  };

  const grouped = SOURCE_TYPES.map((t) => ({ type: t, items: sources.filter((s) => normType(s.type) === t.id) }));

  return (
    <div style={S.shell}>
      <input ref={fileInputRef} type="file" multiple style={{ display: 'none' }} onChange={(e) => handleFiles(e.target.files)} />
      <input
        ref={(el) => { folderInputRef.current = el; if (el) { el.webkitdirectory = true; el.directory = true; } }}
        type="file" multiple style={{ display: 'none' }} onChange={(e) => handleFolder(e.target.files)}
      />

      {/* 顶部栏 */}
      <header style={S.header}>
        <div style={S.headLeft}>
          <div style={S.logo}>⊞</div>
          <div>
            <div style={S.sysName}>多源输入辅助诊疗智能体系统</div>
            <div style={S.caseName}>{caseData ? `${caseData.title}　·　${caseData.case_id}` : '未选择病例'}</div>
          </div>
        </div>
        <div style={S.headRight}>
          <div style={{ ...S.statusBadge, color: status.color, background: status.bg }}>
            <span style={{ ...S.statusDot, background: status.color }} />
            {status.label}
          </div>
          <select style={S.modelSel} value={model} onChange={(e) => setModel(e.target.value)} title="模型版本">
            {models.length === 0 && <option value="">默认模型</option>}
            {models.map((m) => <option key={m.name} value={m.name}>{m.display_name || m.name}</option>)}
          </select>
          <button style={S.btnGhost} onClick={newCase}>新建病例</button>
          <button style={S.btnPrimary} disabled={status.id === 'GENERATING' || !caseData} onClick={generatePlan}>
            {status.id === 'GENERATING' ? '生成中…' : '生成诊疗方案'}
          </button>
          {onExit && <button style={S.btnExit} onClick={onExit}>返回助手</button>}
        </div>
      </header>

      {error && <div style={S.errorBar}>{error}</div>}

      {/* 三栏工作台 */}
      <div style={S.body}>
        {/* 左：多源输入 */}
        <aside style={S.colLeft}>
          <div style={S.colTitle}>多源病例资料</div>

          {!caseData && (
            <div style={S.sampleBox}>
              <button style={S.serverCaseBtn} disabled={loadingServer} onClick={loadServerCase}>
                {loadingServer ? '加载中…' : '🗂 加载服务器真实病例（4 类目录）'}
              </button>
              <button style={S.folderBtn} onClick={() => { newCase(); setTimeout(triggerFolderUpload, 0); }}>
                📁 上传病例文件夹
              </button>
              <div style={S.sampleHint}>或选择内置样例（可离线演示）：</div>
              {SAMPLE_CASES.map((c) => (
                <button key={c.case_id} style={S.sampleBtn} onClick={() => loadSample(c)}>
                  <div style={S.sampleTitle}>{c.title}</div>
                  <div style={S.sampleTag}>{c.tag}</div>
                  <div style={S.sampleCC}>{c.chief_complaint}</div>
                </button>
              ))}
              <button style={S.newCaseBtn} onClick={newCase}>+ 新建空白病例</button>
            </div>
          )}

          {caseData && (
            <div style={S.uploadBar}>
              <button style={S.folderBtnSm} onClick={triggerFolderUpload}>📁 上传病例文件夹</button>
              <button style={S.folderBtnSm} onClick={loadServerCase} disabled={loadingServer}>🗂 服务器病例</button>
            </div>
          )}

          {caseData && grouped.map(({ type, items }) => (
            <div key={type.id} style={S.srcGroup}>
              <div style={S.srcGroupHead}>
                <span><span style={{ marginRight: 6 }}>{type.icon}</span><span style={{ color: type.color, fontWeight: 600 }}>{type.label}</span></span>
                <button style={S.srcAdd} onClick={() => triggerUpload(type.id)}>+ 上传</button>
              </div>
              {items.length === 0 && <div style={S.srcEmpty}>暂无</div>}
              {items.map((s) => (
                <div key={s.id} style={S.srcCard}>
                  <label style={S.srcCheck}>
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
                  <button style={S.srcDel} onClick={() => removeSource(s.id)} title="删除">×</button>
                </div>
              ))}
            </div>
          ))}
        </aside>

        {/* 中：分源摘要 */}
        <main style={S.colMid}>
          <div style={S.colTitle}>分源解析摘要{summaries.length > 0 && <span style={S.countTag}>{summaries.length} 项</span>}</div>
          {summaries.length === 0 && <div style={S.midEmpty}>加载样例病例或上传资料后，这里展示每类资料被系统理解成的临床摘要。</div>}
          {summaries.map((sm) => {
            const t = typeInfo(sm.source_type);
            const src = sources.find((s) => s.id === sm.source_id);
            const included = src?.included && src?.status === 'parsed';
            return (
              <div key={sm.source_id} style={{ ...S.sumCard, opacity: included ? 1 : 0.55, borderLeftColor: t.color || '#ddd' }}>
                <div style={S.sumHead}>
                  <span style={{ color: t.color, fontWeight: 600, fontSize: 13 }}>{t.icon} {sm.label}</span>
                  <div style={{ display: 'flex', gap: 8, alignItems: 'center' }}>
                    {sm.confidence && <span style={{ ...S.confTag, ...confStyle(sm.confidence) }}>{confLabel(sm.confidence)}</span>}
                    {sm.time_info && <span style={S.timeTag}>{sm.time_info}</span>}
                    <button style={S.sumView} onClick={() => openViewer(sm)}>
                      {(src?.view_kind === 'image_series' || normType(sm.source_type) === 'medical_image') ? '查看影像' : '查看原文'}
                    </button>
                    <button style={S.sumEdit} onClick={() => (editingId === sm.source_id ? saveEdit() : startEdit(sm))}>
                      {editingId === sm.source_id ? '保存' : '编辑'}
                    </button>
                  </div>
                </div>
                {sm.image && <img src={sm.image} alt="" style={S.sumImg} />}
                {editingId === sm.source_id ? (
                  <textarea style={S.sumTextarea} value={editText} onChange={(e) => setEditText(e.target.value)} />
                ) : (
                  <div style={S.sumBody}>{sm.summary}</div>
                )}
                {sm.key_findings?.length > 0 && (
                  <div style={S.kfWrap}>
                    {sm.key_findings.map((k, i) => <span key={i} style={S.kfChip}>⚠ {k}</span>)}
                  </div>
                )}
                {sm.uncertainties?.length > 0 && (
                  <div style={S.uncWrap}>待确认：{sm.uncertainties.join('；')}</div>
                )}
              </div>
            );
          })}
        </main>

        {/* 右：方案 + 证据 */}
        <aside style={S.colRight}>
          <div style={S.colTitle}>诊疗方案与证据</div>

          {/* 生成前检查 */}
          {caseData && status.id !== 'DONE' && (
            <div style={S.precheck}>
              <div style={S.precheckTitle}>生成前检查</div>
              <div style={S.precheckRow}>已纳入资料：<b>{includedSummaries.length}</b> 项</div>
              <div style={S.precheckRow}>缺失资料类型：{missingTypes.length ? <span style={{ color: '#fa8c16' }}>{missingTypes.join('、')}</span> : <span style={{ color: '#389e0d' }}>较完整</span>}</div>
              <div style={S.precheckRow}>
                <label style={{ cursor: 'pointer', display: 'inline-flex', alignItems: 'center', gap: 6 }}>
                  <input type="checkbox" checked={enableRag} onChange={(e) => setEnableRag(e.target.checked)} />
                  RAG 检索临床依据{enableRag ? `（${ragCorpus}）` : ''}
                </label>
              </div>
              <div style={S.precheckRow}>模型版本：<b>{modelLabel(model)}</b></div>
            </div>
          )}

          {/* 方案卡片 */}
          {plan && (
            <div style={S.planWrap}>
              <div style={S.planTop}>
                <span style={S.planFrom}>{planFromModel ? '● 模型实时生成' : '○ 样例预设方案'}</span>
                <div style={{ display: 'flex', gap: 6 }}>
                  <button style={S.miniBtn} onClick={copyResult}>复制</button>
                  <button style={S.miniBtn} onClick={exportResult}>导出</button>
                </div>
              </div>
              {planSections.map((sec, i) => {
                const risk = isRiskSection(sec.title);
                return (
                  <div key={i} style={{ ...S.planCard, ...(risk ? S.planCardRisk : {}) }}>
                    <div style={{ ...S.planCardHead, ...(risk ? S.planCardHeadRisk : {}) }}>
                      {risk ? '⚠ ' : ''}{sec.title}
                    </div>
                    <div style={S.planCardBody}>
                      <ReactMarkdown remarkPlugins={[remarkGfm]} components={MD_COMPONENTS}>{sec.body}</ReactMarkdown>
                    </div>
                  </div>
                );
              })}
            </div>
          )}

          {status.id === 'GENERATING' && <div style={S.generating}>模型生成中，请稍候…</div>}
          {!plan && status.id !== 'GENERATING' && caseData && (
            <div style={S.planPlaceholder}>点击右上「生成诊疗方案」，系统将整合多源摘要{enableRag ? ' + RAG 证据' : ''}生成方案。</div>
          )}

          {/* RAG 证据 */}
          {ragEvidence.length > 0 && (
            <div style={S.evWrap}>
              <div style={S.evTitle}>RAG 证据来源（{ragEvidence.length}）</div>
              {ragEvidence.map((e, i) => (
                <div key={i} style={S.evCard}>
                  <div style={S.evHead}>
                    <span style={S.evIdx}>[{e.index || i + 1}]</span>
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
                        <div key={f.rel} style={S.thumbItem} onClick={() => setBigImg({ cid: viewer.cid, rel: f.rel, name: f.name, frames: f.frames || 1, frame: 0 })}>
                          <img src={dicomFrameUrl(viewer.cid, f.rel, 0, 256)} style={S.thumbImg} alt={f.name} loading="lazy" />
                          <div style={S.thumbCap}>
                            {f.modality || 'IMG'}{f.frames > 1 ? ` · ${f.frames}帧` : ''}
                            {f.series_desc ? ` · ${f.series_desc}` : ''}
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
            <img src={dicomFrameUrl(bigImg.cid, bigImg.rel, bigImg.frame, 1024)} style={S.bigImg} alt={bigImg.name} />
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
  if (c === 'high') return { color: '#389e0d', background: '#eaffe6' };
  if (c === 'low') return { color: '#d48806', background: '#fffbe6' };
  return { color: '#1677ff', background: '#e6f0ff' };
}

const S = {
  shell: { position: 'fixed', inset: 0, display: 'flex', flexDirection: 'column', background: '#eef1f5', fontFamily: 'system-ui, -apple-system, "Segoe UI", sans-serif', color: '#1f2937' },
  header: { display: 'flex', justifyContent: 'space-between', alignItems: 'center', padding: '10px 18px', background: '#fff', borderBottom: '1px solid #e3e8ef', flexShrink: 0 },
  headLeft: { display: 'flex', alignItems: 'center', gap: 12 },
  logo: { width: 34, height: 34, borderRadius: 9, background: 'linear-gradient(135deg,#1677ff,#13a8a8)', color: '#fff', display: 'flex', alignItems: 'center', justifyContent: 'center', fontSize: 20, fontWeight: 700 },
  sysName: { fontSize: 16, fontWeight: 700 },
  caseName: { fontSize: 12, color: '#8c8c8c', marginTop: 1 },
  headRight: { display: 'flex', alignItems: 'center', gap: 10 },
  statusBadge: { display: 'inline-flex', alignItems: 'center', gap: 6, fontSize: 12, fontWeight: 600, padding: '5px 10px', borderRadius: 20 },
  statusDot: { width: 7, height: 7, borderRadius: '50%' },
  modelSel: { fontSize: 12, padding: '5px 8px', borderRadius: 7, border: '1px solid #d9d9d9', background: '#fff', maxWidth: 200 },
  btnGhost: { fontSize: 12, padding: '6px 12px', borderRadius: 7, border: '1px solid #d9d9d9', background: '#fff', cursor: 'pointer' },
  btnPrimary: { fontSize: 12, fontWeight: 600, padding: '6px 14px', borderRadius: 7, border: 'none', background: '#1677ff', color: '#fff', cursor: 'pointer' },
  btnExit: { fontSize: 12, padding: '6px 12px', borderRadius: 7, border: '1px solid #ffccc7', background: '#fff1f0', color: '#cf1322', cursor: 'pointer' },
  errorBar: { padding: '8px 18px', background: '#fff7e6', borderBottom: '1px solid #ffe7ba', color: '#ad6800', fontSize: 12.5, flexShrink: 0 },
  body: { flex: 1, display: 'flex', gap: 12, padding: 12, overflow: 'hidden' },
  colLeft: { width: 300, flexShrink: 0, background: '#fff', borderRadius: 12, border: '1px solid #e3e8ef', padding: 12, overflowY: 'auto' },
  colMid: { flex: 1, minWidth: 0, background: '#fff', borderRadius: 12, border: '1px solid #e3e8ef', padding: 14, overflowY: 'auto' },
  colRight: { width: 400, flexShrink: 0, background: '#fff', borderRadius: 12, border: '1px solid #e3e8ef', padding: 14, overflowY: 'auto' },
  colTitle: { fontSize: 13, fontWeight: 700, color: '#374151', marginBottom: 10, display: 'flex', alignItems: 'center', gap: 8 },
  countTag: { fontSize: 11, fontWeight: 600, color: '#13a8a8', background: '#e6fffb', padding: '1px 8px', borderRadius: 10 },

  sampleBox: { display: 'flex', flexDirection: 'column', gap: 10 },
  serverCaseBtn: { fontSize: 12.5, fontWeight: 600, padding: '10px', borderRadius: 8, border: 'none', background: 'linear-gradient(135deg,#1677ff,#13a8a8)', color: '#fff', cursor: 'pointer' },
  folderBtn: { fontSize: 12.5, fontWeight: 600, padding: '9px', borderRadius: 8, border: '1px solid #91caff', background: '#e6f0ff', color: '#1677ff', cursor: 'pointer' },
  uploadBar: { display: 'flex', gap: 8, marginBottom: 10 },
  folderBtnSm: { flex: 1, fontSize: 11.5, fontWeight: 600, padding: '7px', borderRadius: 7, border: '1px solid #91caff', background: '#e6f0ff', color: '#1677ff', cursor: 'pointer' },
  sampleHint: { fontSize: 12, color: '#8c8c8c', lineHeight: 1.6 },
  sampleBtn: { textAlign: 'left', border: '1px solid #e3e8ef', borderRadius: 10, padding: '10px 12px', background: '#fafcff', cursor: 'pointer' },
  sampleTitle: { fontSize: 13.5, fontWeight: 600, color: '#1f2937' },
  sampleTag: { display: 'inline-block', fontSize: 11, color: '#722ed1', background: '#f4ecff', padding: '1px 8px', borderRadius: 10, margin: '4px 0' },
  sampleCC: { fontSize: 12, color: '#6b7280', lineHeight: 1.5 },
  newCaseBtn: { fontSize: 12, padding: '8px', borderRadius: 8, border: '1px dashed #b7c4d6', background: '#fff', color: '#1677ff', cursor: 'pointer' },

  srcGroup: { marginBottom: 12 },
  srcGroupHead: { display: 'flex', justifyContent: 'space-between', alignItems: 'center', fontSize: 12.5, marginBottom: 6 },
  srcAdd: { fontSize: 11, color: '#1677ff', background: 'none', border: 'none', cursor: 'pointer' },
  srcEmpty: { fontSize: 11, color: '#c0c6ce', padding: '2px 0 6px' },
  srcCard: { display: 'flex', alignItems: 'flex-start', gap: 8, padding: '7px 8px', background: '#f8fafc', border: '1px solid #eef1f5', borderRadius: 8, marginBottom: 6 },
  srcCheck: { paddingTop: 2 },
  srcName: { fontSize: 12.5, fontWeight: 500, whiteSpace: 'nowrap', overflow: 'hidden', textOverflow: 'ellipsis' },
  srcMeta: { display: 'flex', gap: 8, alignItems: 'center', marginTop: 2 },
  srcStatus: { fontSize: 11, fontWeight: 600 },
  srcSkip: { fontSize: 10, color: '#bbb' },
  srcDegraded: { fontSize: 11, color: '#d48806', marginTop: 4, lineHeight: 1.5 },
  srcDel: { border: 'none', background: 'none', color: '#c0c6ce', cursor: 'pointer', fontSize: 16, lineHeight: 1 },

  midEmpty: { fontSize: 13, color: '#9aa4b2', padding: '30px 10px', lineHeight: 1.7, textAlign: 'center' },
  sumCard: { border: '1px solid #eef1f5', borderLeft: '3px solid #ddd', borderRadius: 10, padding: '10px 12px', marginBottom: 10, background: '#fff' },
  sumHead: { display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: 6, gap: 8 },
  confTag: { fontSize: 10.5, fontWeight: 600, padding: '1px 7px', borderRadius: 9 },
  timeTag: { fontSize: 10.5, color: '#9aa4b2' },
  sumEdit: { fontSize: 11, color: '#1677ff', background: 'none', border: 'none', cursor: 'pointer' },
  sumView: { fontSize: 11, color: '#13a8a8', background: 'none', border: 'none', cursor: 'pointer', fontWeight: 600 },
  modalMask: { position: 'fixed', inset: 0, background: 'rgba(15,23,42,0.55)', display: 'flex', alignItems: 'center', justifyContent: 'center', zIndex: 1000 },
  modalBox: { width: 'min(900px, 92vw)', maxHeight: '86vh', background: '#fff', borderRadius: 12, display: 'flex', flexDirection: 'column', overflow: 'hidden' },
  modalHead: { display: 'flex', justifyContent: 'space-between', alignItems: 'center', padding: '10px 16px', borderBottom: '1px solid #eef1f5' },
  modalClose: { border: 'none', background: 'none', fontSize: 22, lineHeight: 1, color: '#8c8c8c', cursor: 'pointer' },
  modalBody: { padding: 16, overflowY: 'auto' },
  viewerHint: { fontSize: 13, color: '#8c8c8c', padding: '24px', textAlign: 'center' },
  viewerText: { whiteSpace: 'pre-wrap', wordBreak: 'break-word', fontSize: 13, lineHeight: 1.75, color: '#374151', fontFamily: 'inherit', margin: 0 },
  thumbGrid: { display: 'grid', gridTemplateColumns: 'repeat(auto-fill, minmax(150px, 1fr))', gap: 10 },
  thumbItem: { border: '1px solid #eef1f5', borderRadius: 8, overflow: 'hidden', cursor: 'pointer', background: '#000' },
  thumbImg: { width: '100%', height: 130, objectFit: 'contain', display: 'block', background: '#000' },
  thumbCap: { fontSize: 10.5, color: '#cfd8e3', background: '#0b1220', padding: '4px 6px', whiteSpace: 'nowrap', overflow: 'hidden', textOverflow: 'ellipsis' },
  bigMask: { position: 'fixed', inset: 0, background: 'rgba(0,0,0,0.8)', display: 'flex', alignItems: 'center', justifyContent: 'center', zIndex: 1100 },
  bigBox: { width: 'min(880px, 94vw)', maxHeight: '92vh', background: '#0b1220', borderRadius: 12, padding: 12, display: 'flex', flexDirection: 'column' },
  bigImg: { maxWidth: '100%', maxHeight: '74vh', objectFit: 'contain', margin: '0 auto', display: 'block', borderRadius: 6 },
  sumImg: { maxWidth: 180, borderRadius: 8, border: '1px solid #eef1f5', margin: '2px 0 8px', display: 'block' },
  sumBody: { fontSize: 13, color: '#374151', lineHeight: 1.7, whiteSpace: 'pre-wrap' },
  sumTextarea: { width: '100%', minHeight: 90, fontSize: 13, lineHeight: 1.6, border: '1px solid #91caff', borderRadius: 6, padding: 8, resize: 'vertical', fontFamily: 'inherit' },
  kfWrap: { display: 'flex', flexWrap: 'wrap', gap: 6, marginTop: 8 },
  kfChip: { fontSize: 11.5, color: '#cf1322', background: '#fff1f0', border: '1px solid #ffccc7', padding: '2px 8px', borderRadius: 10 },
  uncWrap: { fontSize: 11.5, color: '#8c8c8c', marginTop: 6, lineHeight: 1.5 },

  precheck: { background: '#f8fafc', border: '1px solid #eef1f5', borderRadius: 10, padding: '10px 12px', marginBottom: 12 },
  precheckTitle: { fontSize: 12.5, fontWeight: 700, color: '#374151', marginBottom: 6 },
  precheckRow: { fontSize: 12.5, color: '#4b5563', margin: '4px 0' },
  planWrap: { display: 'flex', flexDirection: 'column', gap: 10 },
  planTop: { display: 'flex', justifyContent: 'space-between', alignItems: 'center' },
  planFrom: { fontSize: 11.5, color: '#722ed1', fontWeight: 600 },
  miniBtn: { fontSize: 11, padding: '3px 10px', borderRadius: 6, border: '1px solid #d9d9d9', background: '#fff', cursor: 'pointer' },
  planCard: { border: '1px solid #eef1f5', borderRadius: 10, overflow: 'hidden' },
  planCardRisk: { border: '1px solid #ffccc7' },
  planCardHead: { fontSize: 13, fontWeight: 700, color: '#1d39c4', background: '#f0f5ff', padding: '7px 12px', borderLeft: '4px solid #1677ff' },
  planCardHeadRisk: { color: '#cf1322', background: '#fff1f0', borderLeft: '4px solid #cf1322' },
  planCardBody: { fontSize: 13, color: '#374151', padding: '8px 12px' },
  generating: { fontSize: 13, color: '#722ed1', padding: '20px 10px', textAlign: 'center' },
  planPlaceholder: { fontSize: 12.5, color: '#9aa4b2', padding: '16px 10px', lineHeight: 1.7, textAlign: 'center' },

  evWrap: { marginTop: 14, borderTop: '1px dashed #e3e8ef', paddingTop: 12 },
  evTitle: { fontSize: 12.5, fontWeight: 700, color: '#374151', marginBottom: 8 },
  evCard: { background: '#fbfdff', border: '1px solid #eef1f5', borderRadius: 8, padding: '8px 10px', marginBottom: 8 },
  evHead: { display: 'flex', alignItems: 'center', gap: 6, marginBottom: 4, flexWrap: 'wrap' },
  evIdx: { fontSize: 11.5, fontWeight: 700, color: '#1677ff' },
  evName: { fontSize: 12, fontWeight: 600, color: '#374151', flex: 1, minWidth: 0 },
  evUsed: { fontSize: 10, color: '#389e0d', background: '#eaffe6', padding: '1px 6px', borderRadius: 8 },
  evScore: { fontSize: 10.5, color: '#9aa4b2' },
  evSnip: { fontSize: 12, color: '#6b7280', lineHeight: 1.6 },
};
