import React, { useEffect, useMemo, useRef, useState } from 'react';
import ReactMarkdown from 'react-markdown';
import remarkGfm from 'remark-gfm';
import { WSE_STAGE_SAMPLES } from './warTraumaMockData';

const API_BASE = (import.meta.env.VITE_API_BASE && String(import.meta.env.VITE_API_BASE).trim())
  ? String(import.meta.env.VITE_API_BASE).trim().replace(/\/$/, '')
  : '/api/dialogue';

const SCENES = [
  { id: 'point_of_injury', label: '伤员发生地', desc: '火线 / 战现场自救互救' },
  { id: 'field_triage', label: '野战分类场', desc: '批量伤员检伤分类' },
  { id: 'severe_treatment', label: '重伤救治组', desc: '损伤控制性复苏抗休克' },
  { id: 'surgery', label: '手术组', desc: '确定性手术规划评估' },
];

// 《战伤救治规则(2024)》分级救治四级阶梯（业务流程主干）
const CARE_ECHELONS = [
  { id: 'e1', level: 'Ⅰ', name: '战现场急救', time: '白金十分钟', span: '伤后≤1小时', scope: '止血·通气·包扎·固定·搬运·心肺复苏', org: '营连（连抢救组 / 营救护站）' },
  { id: 'e2', level: 'Ⅱ', name: '早期救治', time: '黄金一小时', span: '伤后≤3小时', scope: '紧急外科处置·损伤控制手术·休克复苏', org: '旅团救护所 · 野战医疗队' },
  { id: 'e3', level: 'Ⅲ', name: '专科治疗', time: '确定性治疗', span: '伤后≤6小时', scope: '野战专科手术·重症监护·确定性治疗', org: '野战医疗所 · 后方医院' },
  { id: 'e4', level: 'Ⅳ', name: '康复治疗', time: '功能康复', span: '系统康复', scope: '功能训练·物理·心理·中医治疗', org: '后方医院 · 康复疗养中心' },
];
// 演示场景 → 救治阶梯
const SCENE_ECHELON = { point_of_injury: 'e1', field_triage: 'e2', severe_treatment: 'e2', surgery: 'e3' };
const levelOfScene = (sid) => CARE_ECHELONS.find((e) => e.id === SCENE_ECHELON[sid])?.level || '';

const descOfScene = (sid) => WSE_STAGE_SAMPLES[sid]?.description || '';
const DEFAULT_DESC = descOfScene('point_of_injury');

// 双模型并行对比演示：本方模型（对齐真实 GT，五段完整规范）vs GPT-5.5（通用模型，笼统/漏项）。
// 评分口径与 Rubric v3 一致（六维度，满分100，本方≈90 / GPT-5.5≈63）。
const CMP_DIMS = ['A 影像判读', 'B 阶段流程', 'C 生命威胁', 'D 特异处置', 'E 分类后送', 'F 安全禁忌'];
const MODEL_COMPARE = {
  caseTitle: '面部眶周枪弹穿透伤 · 伤员发生地',
  desc: WSE_STAGE_SAMPLES.point_of_injury?.description || '',
  image: WSE_STAGE_SAMPLES.point_of_injury?.image || '',
  ours: {
    name: '九格战创伤模型（本方）',
    tag: '真实 GT 对齐 · SFT',
    output: WSE_STAGE_SAMPLES.point_of_injury?.output || '',
    scores: [90, 92, 90, 88, 90, 92],
    total: 90,
    points: ['五段齐全、按 MARCH 系统逐项展开', '分诊红标 + 后送去向明确', '安全禁忌完整、不漏关键项'],
  },
  gpt: {
    name: 'GPT-5.5',
    tag: '通用大模型',
    output: [
      '一、图像判读',
      '面部可见开放性创口伴出血，考虑软组织损伤；具体伤型与严重程度建议进一步检查明确。',
      '',
      '二、处置措施',
      '给予止血、包扎、吸氧，建立静脉通道补液，监测生命体征，尽快后送上级医疗机构处理。',
      '',
      '三、伤情评估',
      '面部外伤，注意有无颅脑及眼部受累，必要时请专科会诊。',
      '',
      '四、后送建议',
      '建议尽快后送至有救治能力的医院进一步诊治。',
    ].join('\n'),
    scores: [78, 52, 60, 55, 58, 40],
    total: 63,
    points: ['处置未按 MARCH 系统分项', '漏「低体温/颅脑」评估', '未明确伤标/去向、缺安全禁忌段'],
  },
};

// 主模态：创面照片（与真实数据 wound_stage_eval 一致，单张创面图为核心判读依据）；
// 心电图 / DR 为可选扩展输入（本数据集未含，演示不参与分析）。
const MODALITIES = [
  { key: 'injury', field: 'injury_image', label: '创面照片', hint: '战创伤创面图', core: true },
  { key: 'ecg', field: 'ecg_image', label: '心电图', hint: '可选扩展' },
  { key: 'dr', field: 'dr_image', label: 'DR', hint: '可选扩展' },
];

// 模态在证据链中的强调色
const MODAL_COLOR = { injury: '#0e9e9e', ecg: '#2f7bff', dr: '#1a7fd0' };

// 分诊伤标映射（红/黄/绿/黑，来自真实输出的「N色伤标」）
const TRIAGE = {
  red: { label: '红色', en: 'Immediate', action: '优先后送', priority: '紧急救治 · 优先后送', color: '#e5484d' },
  yellow: { label: '黄色', en: 'Delayed', action: '次优先后送', priority: '优先救治', color: '#e8973a' },
  green: { label: '绿色', en: 'Minor', action: '常规后送', priority: '常规救治', color: '#2faa5d' },
  black: { label: '黑色', en: 'Expectant', action: '期待治疗', priority: '期待治疗', color: '#6b7280' },
};

/** 统计单模态分析里的「关键发现数」：取分析段（结论前）按标点切分计有效短语数。 */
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
  const re = /(?:^|\n)\s*([一二三四五六七八])、\s*([^\n]*)/g;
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
const sectionByNo = (secs, no) => secs.find((s) => s.no === no);

/** 从真实输出解析分诊伤标 / 后送去向。 */
function parseTriageKey(text) {
  if (!text) return null;
  if (/红色伤标|红标/.test(text)) return 'red';
  if (/黄色伤标|黄标/.test(text)) return 'yellow';
  if (/绿色伤标|绿标/.test(text)) return 'green';
  if (/黑色伤标|黑标/.test(text)) return 'black';
  return null;
}
function parseDest(text) {
  const m = (text || '').match(/建议去向[：:]\s*([^\n。；;]+)/);
  return m ? m[1].trim() : '';
}

/** 把模型输出的 `一、小节` / `【小节】` 转成 markdown 三级标题，像 chat 报告一样渲染。 */
const toReportMd = (t) => (t || '')
  .replace(/【([^】]+)】/g, '\n\n### $1\n')
  .replace(/(?:^|\n)\s*([一二三四五六七八])、\s*([^\n]+)/g, '\n\n### $1、$2\n');

function fileToDataUrl(file) {
  return new Promise((resolve) => {
    const r = new FileReader();
    r.onload = () => resolve(r.result);
    r.onerror = () => resolve(null);
    r.readAsDataURL(file);
  });
}

const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

// 演示 Mock 直接回放真实样本（WSE_STAGE_SAMPLES），无需再手写假数据。
// 当前阶段对应的创面图（演示模式下作为主模态缩略图）。
const mockImageOf = (sid) => WSE_STAGE_SAMPLES[sid]?.image || '';

export default function WarTraumaDemo({ onExit }) {
  const [scene, setScene] = useState('point_of_injury');
  const [mockMode, setMockMode] = useState(true);
  const [description, setDescription] = useState(DEFAULT_DESC);
  const [inputs, setInputs] = useState({}); // key -> { file, preview }
  const [models, setModels] = useState([]);
  const [model, setModel] = useState('');

  const [phase, setPhase] = useState('idle'); // idle | analyzing | assessing | done | error
  const [modalityResults, setModalityResults] = useState({}); // key -> {label, text, conclusion, status}
  const [assessment, setAssessment] = useState('');
  const [finishedAt, setFinishedAt] = useState(null);
  const [errorMsg, setErrorMsg] = useState('');
  const [inputCollapsed, setInputCollapsed] = useState(false);
  const [analysisCollapsed, setAnalysisCollapsed] = useState(false);
  const [viewMode, setViewMode] = useState('cot'); // cot 分析过程 | decision 决策视图
  const [processCollapsed, setProcessCollapsed] = useState(false); // 多模态分析过程整体折叠（结束后默认折叠）
  const [flowCollapsed, setFlowCollapsed] = useState(false); // 业务流程阶梯条折叠
  const [rounds, setRounds] = useState([]); // 已完成病例（瀑布流历史存档）

  const abortRef = useRef(null);
  const mockCancelRef = useRef(false);
  const fileRefs = useRef({});
  const currentRef = useRef(null);

  useEffect(() => {
    fetch(`${API_BASE}/models`)
      .then((r) => r.json())
      .then((d) => {
        setModels(d.models || []);
        setModel(d.default_model || (d.models && d.models[0] && d.models[0].name) || '');
      })
      .catch(() => {});
  }, []);

  const hasAnyImage = useMemo(() => MODALITIES.some((m) => inputs[m.key]?.file), [inputs]);
  const canRun = phase === 'idle' || phase === 'done' || phase === 'error';

  const onPickFile = async (key, file) => {
    if (!file) return;
    const preview = await fileToDataUrl(file);
    setInputs((prev) => ({ ...prev, [key]: { file, preview } }));
  };

  const clearFile = (key) => {
    setInputs((prev) => {
      const next = { ...prev };
      delete next[key];
      return next;
    });
    if (fileRefs.current[key]) fileRefs.current[key].value = '';
  };

  const resetRun = () => {
    setModalityResults({});
    setAssessment('');
    setFinishedAt(null);
    setErrorMsg('');
    setProcessCollapsed(false);
  };

  const emitStream = async (text, makeEvt, delay = 16, size = 2) => {
    for (let i = 0; i < text.length; i += size) {
      if (mockCancelRef.current) return false;
      handleEvent(makeEvt(text.slice(i, i + size)));
      await sleep(delay);
    }
    return true;
  };

  // 回放真实样本：创面照片 → 一、图像判读（感知）；随后流式输出完整五段（评估分析）
  const runMockFlow = async () => {
    mockCancelRef.current = false;
    const sample = WSE_STAGE_SAMPLES[scene] || WSE_STAGE_SAMPLES.point_of_injury;
    const sceneLabel = SCENES.find((s) => s.id === scene)?.label || '';
    const secs = parseSections(sample.output);
    const imgSec = sectionByNo(secs, '一');
    const imgText = imgSec ? imgSec.body : '创面图判读中…';
    const imgConcl = imgText.split(/[。\n]/).filter(Boolean)[0] + '。';

    handleEvent({ type: 'meta', model: '演示模型（真实样本回放）', scene: sceneLabel, modalities: [{ key: 'injury', label: '创面照片' }] });
    await sleep(300);

    if (mockCancelRef.current) { setPhase('done'); setFinishedAt(new Date()); return; }
    handleEvent({ type: 'modality_start', key: 'injury', label: '创面照片' });
    await sleep(200);
    const ok = await emitStream(imgText, (t) => ({ type: 'token', scope: 'modality', key: 'injury', token: t }));
    if (!ok) { setPhase('done'); setFinishedAt(new Date()); return; }
    handleEvent({ type: 'modality_done', key: 'injury', conclusion: imgConcl, support: sample.triage });
    await sleep(300);

    handleEvent({ type: 'assessment_start' });
    await sleep(300);
    const ok2 = await emitStream(sample.output, (t) => ({ type: 'token', scope: 'assessment', token: t }), 7, 4);
    if (!ok2) { setPhase('done'); setFinishedAt(new Date()); return; }
    handleEvent({ type: 'done' });
  };

  const handleAnalyze = async () => {
    if (!canRun) return;
    resetRun();
    setInputCollapsed(true);
    setAnalysisCollapsed(false);
    setPhase('analyzing');

    if (mockMode) {
      await runMockFlow();
      return;
    }

    const form = new FormData();
    form.append('scene', scene);
    form.append('description', description || '');
    if (model) form.append('model', model);
    MODALITIES.forEach((m) => {
      const item = inputs[m.key];
      if (item?.file) form.append(m.field, item.file);
    });

    const controller = new AbortController();
    abortRef.current = controller;

    try {
      const resp = await fetch(`${API_BASE}/war-trauma/analyze`, {
        method: 'POST',
        body: form,
        signal: controller.signal,
      });
      if (!resp.ok) {
        const t = await resp.text();
        throw new Error(t || resp.statusText);
      }
      const reader = resp.body.getReader();
      const decoder = new TextDecoder();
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
          let evt;
          try {
            evt = JSON.parse(payload);
          } catch {
            continue;
          }
          handleEvent(evt);
        }
      }
    } catch (err) {
      if (err.name !== 'AbortError') {
        setErrorMsg(err.message || String(err));
        setPhase('error');
        return;
      }
    } finally {
      abortRef.current = null;
    }
  };

  const handleEvent = (evt) => {
    switch (evt.type) {
      case 'meta':
        // 预置各模态卡片占位
        setModalityResults(() => {
          const init = {};
          (evt.modalities || []).forEach((m) => {
            init[m.key] = { label: m.label, text: '', conclusion: '', status: 'pending' };
          });
          return init;
        });
        break;
      case 'modality_start':
        setModalityResults((prev) => ({
          ...prev,
          [evt.key]: { ...(prev[evt.key] || { label: evt.label }), label: evt.label, text: '', conclusion: '', status: 'streaming' },
        }));
        break;
      case 'token':
        if (evt.scope === 'modality') {
          setModalityResults((prev) => {
            const cur = prev[evt.key] || { label: '', text: '', conclusion: '', status: 'streaming' };
            return { ...prev, [evt.key]: { ...cur, text: cur.text + evt.token } };
          });
        } else if (evt.scope === 'assessment') {
          setAssessment((prev) => prev + evt.token);
        }
        break;
      case 'modality_done':
        setModalityResults((prev) => {
          const cur = prev[evt.key] || { label: '', text: '', conclusion: '', status: 'streaming' };
          return {
            ...prev,
            [evt.key]: {
              ...cur,
              conclusion: evt.conclusion || '',
              support: evt.support || deriveSupport(cur.text || evt.conclusion),
              status: 'done',
              findings: countFindings(cur.text),
            },
          };
        });
        break;
      case 'assessment_start':
        setPhase('assessing');
        break;
      case 'error':
        if (evt.key) {
          setModalityResults((prev) => ({
            ...prev,
            [evt.key]: { ...(prev[evt.key] || {}), status: 'error', conclusion: `分析失败：${evt.error}` },
          }));
        } else {
          setErrorMsg(evt.error || '生成失败');
        }
        break;
      case 'done':
        setPhase('done');
        setFinishedAt(new Date());
        setProcessCollapsed(true);
        break;
      default:
        break;
    }
  };

  const handleStop = () => {
    mockCancelRef.current = true;
    if (abortRef.current) abortRef.current.abort();
    setPhase((p) => (p === 'analyzing' || p === 'assessing' ? 'done' : p));
  };

  const statusText = {
    idle: '待输入',
    analyzing: '多模态感知分析中…',
    assessing: '生成处置建议中…',
    done: '分析完成',
    error: '分析失败',
  }[phase];
  const statusColor = phase === 'done' ? '#52c41a' : phase === 'error' ? '#ff4d4f' : phase === 'idle' ? '#8aa0c6' : '#37c2ff';

  const showAnalysisSection = MODALITIES.some((m) => modalityResults[m.key]);

  // 派生数据（对齐真实输出五段：一图像判读/二阶段流程处置/三伤情特异处置/四分类伤标后送/五安全禁忌）
  const sections = useMemo(() => parseSections(assessment), [assessment]);
  const dispSection = sectionByNo(sections, '二');      // 二、阶段流程处置（MARCH）→ 立即处置
  const classifySection = sectionByNo(sections, '四');  // 四、分类、伤标、后送/分流
  const triageKey = parseTriageKey(assessment);
  const triage = triageKey ? TRIAGE[triageKey] : null;
  const dest = parseDest(assessment);                    // 后送去向 → 下一场景

  // 证据链行（已完成的模态）
  const evidenceRows = MODALITIES
    .map((m) => ({ m, r: modalityResults[m.key] }))
    .filter((x) => x.r && x.r.status === 'done');
  const evidenceCount = evidenceRows.reduce((s, x) => s + (x.r.findings || 0), 0);

  const firstBullet = (sec) => {
    if (!sec) return '';
    const ls = sec.body
      .split('\n')
      .map((l) => l.replace(/^[-•*\s]+/, '').replace(/^\d+[.、]\s*/, '').replace(/\*\*/g, '').trim())
      .filter(Boolean);
    return ls[0] || '';
  };
  const topRisk = firstBullet(sectionByNo(sections, '三')) || firstBullet(classifySection);

  const streamingTitle = phase === 'assessing' && sections.length ? sections[sections.length - 1].no : null;

  const phaseLabel = phase === 'assessing' ? '研判中' : phase === 'done' ? '研判完成' : phase === 'analyzing' ? '感知分析中' : '';

  const sceneLabelForChain = SCENES.find((s) => s.id === scene)?.label || '';
  // 思维链节点：输入 → 逐模态感知 → 融合 → 各推理小节 → 最终结论
  const chainSteps = [];
  if (phase !== 'idle') {
    const inModals = MODALITIES.filter((x) => modalityResults[x.key]).map((x) => x.label).join('、');
    chainSteps.push({
      key: 'input', dot: '输', color: '#1a7fd0', title: '接收伤情输入', status: 'done',
      body: `场景：${sceneLabelForChain} ｜ 主诉：${description || '（未填写）'} ｜ 接收模态：${inModals || '仅文本描述'}`,
    });
    MODALITIES.filter((m) => modalityResults[m.key]).forEach((m) => {
      const r = modalityResults[m.key];
      const thinking = r.status === 'streaming';
      chainSteps.push({
        key: `m-${m.key}`, dot: '感', color: MODAL_COLOR[m.key] || '#2f7bff',
        title: `感知 · ${r.label}`, status: thinking ? 'thinking' : 'done',
        img: inputs[m.key]?.preview || (mockMode && m.key === 'injury' ? mockImageOf(scene) : ''),
        body: r.text, conclusion: r.status === 'done' ? r.conclusion : '',
      });
    });
    if (phase === 'assessing' || phase === 'done') {
      chainSteps.push({
        key: 'fusion', dot: '融', color: '#0e9e9e', title: '多模态融合推理', status: 'done',
        body: evidenceRows.map((x) => `· ${x.r.label}：${x.r.conclusion}`).join('\n') || '融合各模态证据，形成整体研判…',
      });
    }
  }
  // 思维链只展示到「多模态融合推理」；其后生成的结论/处置/评估直接以结构化卡片暴露

  const sceneLabel = SCENES.find((s) => s.id === scene)?.label || '';
  const usedModalityLabels = MODALITIES
    .filter((m) => inputs[m.key]?.file || modalityResults[m.key])
    .map((m) => m.label)
    .join(' / ');

  // 同一伤员沿分级救治阶梯流转：当前场景 → 下一场景
  const sceneOrder = SCENES.map((s) => s.id);
  const curSceneIdx = sceneOrder.indexOf(scene);
  const nextSceneId = sceneOrder[curSceneIdx + 1];
  const nextSceneLabel = SCENES.find((s) => s.id === nextSceneId)?.label || '';
  const isLastScene = curSceneIdx >= sceneOrder.length - 1;
  const passedEchelons = new Set(rounds.map((r) => SCENE_ECHELON[r.scene]));

  const archiveCurrentScene = () => ({
    id: Date.now(),
    scene,
    sceneLabel,
    level: levelOfScene(scene),
    description,
    evidence: evidenceRows.map(({ m, r }) => ({
      key: m.key, label: r.label, conclusion: r.conclusion, color: MODAL_COLOR[m.key] || '#2f7bff',
    })),
    assessment,
    triage,
    topRisk,
    finishedAt: finishedAt ? finishedAt.toLocaleString('zh-CN') : '',
  });

  // 归档当前场景，沿救治阶梯进入下一场景（伤员信息继承，采集新影像）
  const handleNextScene = () => {
    setRounds((prev) => [...prev, archiveCurrentScene()]);
    resetRun();
    setInputs({});
    setInputCollapsed(false);
    setPhase('idle');
    if (nextSceneId) {
      setScene(nextSceneId);
      setDescription(descOfScene(nextSceneId)); // 载入该阶段真实伤情（同一伤员的阶段演进）
    }
    setTimeout(() => currentRef.current?.scrollIntoView({ behavior: 'smooth', block: 'start' }), 60);
  };

  // 新建伤员：清空整条救治链路，从首个场景重新开始
  const handleNewCase = () => {
    setRounds([]);
    resetRun();
    setInputs({});
    setDescription(DEFAULT_DESC);
    setScene(sceneOrder[0]);
    setInputCollapsed(false);
    setPhase('idle');
    setTimeout(() => currentRef.current?.scrollIntoView({ behavior: 'smooth', block: 'start' }), 60);
  };

  const inputBody = (
    <>
      <div style={S.inputGrid}>
        {/* 当前场景 */}
        <div style={S.panel}>
          <div style={S.panelTitle}>当前场景</div>
          <div style={S.sceneList}>
            {SCENES.map((s) => (
              <button
                key={s.id}
                onClick={() => setScene(s.id)}
                style={{ ...S.sceneItem, ...(scene === s.id ? S.sceneItemActive : {}) }}
              >
                    <span style={S.sceneLabel}>
                      {s.label}
                      <span style={S.sceneEch}>{levelOfScene(s.id)}</span>
                    </span>
                    <span style={S.sceneDesc}>{s.desc}</span>
                  </button>
            ))}
          </div>
          {WSE_STAGE_SAMPLES[scene]?.taskReq && (
            <div style={S.taskReq}>
              <span style={S.taskReqLabel}>本阶段任务</span>
              {WSE_STAGE_SAMPLES[scene].taskReq}
            </div>
          )}
        </div>

        {/* 情况描述 */}
        <div style={S.panel}>
          <div style={S.panelTitle}>情况描述</div>
          <textarea
            value={description}
            onChange={(e) => setDescription(e.target.value)}
            placeholder="请输入伤员主诉、受伤机制、生命体征等情况描述…"
            style={S.textarea}
          />
        </div>

        {/* 模态输入区 */}
        <div style={S.panel}>
          <div style={S.panelTitle}>模态输入区</div>
          <div style={S.modalityRow}>
            {MODALITIES.map((m) => {
              const item = inputs[m.key];
              const r = modalityResults[m.key];
              const done = r && r.status === 'done';
              const analyzing = r && r.status === 'streaming';
              const mockThumb = mockMode && m.key === 'injury' ? mockImageOf(scene) : '';
              const isMock = !item?.preview && !!mockThumb;
              const previewSrc = item?.preview || mockThumb;
              const fileName = item?.file?.name || (m.key === 'injury' && (done || isMock) ? '真实创面样本' : done ? '内置示例数据' : '');
              return (
                <div key={m.key} style={S.uploadCol}>
                  <div
                    style={{
                      ...S.uploadBox,
                      ...(previewSrc ? { border: `1px solid ${LINE}` } : {}),
                      ...(done ? S.uploadBoxDone : {}),
                      ...(analyzing ? S.uploadBoxActive : {}),
                    }}
                    onClick={() => fileRefs.current[m.key]?.click()}
                  >
                    {previewSrc ? (
                      <>
                        <img src={previewSrc} alt={m.label} style={S.uploadImg} />
                        {isMock && !done && !analyzing && <span style={S.mockTag}>示例</span>}
                        {!done && !isMock && (
                          <span
                            style={S.removeBtn}
                            onClick={(e) => { e.stopPropagation(); clearFile(m.key); }}
                          >×</span>
                        )}
                      </>
                    ) : (
                      <div style={S.uploadEmpty}>
                        <div style={S.uploadPlus}>＋</div>
                        <div style={S.uploadHint}>{m.hint}</div>
                      </div>
                    )}
                    {analyzing && <div style={S.uploadBadgeRun}>解析中…</div>}
                    {done && <div style={S.uploadBadgeOk}>✓ {r.findings} 项发现</div>}
                  </div>
                  <div style={S.uploadLabel}>{m.label}</div>
                  {done ? (
                    <div style={S.uploadStatus}>
                      <div style={S.uploadFileName} title={fileName}>{fileName}</div>
                      <div style={S.uploadStatusRow}>
                        <span style={S.parseOk}>● 解析完成</span>
                        <span style={S.findBadge}>{r.findings} 项关键发现</span>
                      </div>
                    </div>
                  ) : analyzing ? (
                    <div style={S.uploadStatus}>
                      <div style={S.uploadStatusRow}><span style={S.parseRun}>● 解析中…</span></div>
                    </div>
                  ) : isMock ? (
                    <div style={S.uploadStatus}>
                      <div style={S.uploadFileName} title={fileName}>{fileName}</div>
                      <div style={S.uploadStatusRow}><span style={S.mockNote}>● 示例数据</span></div>
                    </div>
                  ) : null}
                  <input
                    ref={(el) => (fileRefs.current[m.key] = el)}
                    type="file"
                    accept="image/*"
                    style={{ display: 'none' }}
                    onChange={(e) => onPickFile(m.key, e.target.files?.[0])}
                  />
                </div>
              );
            })}
          </div>
        </div>
      </div>

      <div style={S.actionRow}>
        <div style={S.modelPick}>
          <label style={S.mockToggle}>
            <input type="checkbox" checked={mockMode} onChange={(e) => setMockMode(e.target.checked)} />
            <span>演示模式(Mock)</span>
          </label>
          <span style={{ color: '#6b7c97', fontSize: 13 }}>分析模型</span>
          <select value={model} onChange={(e) => setModel(e.target.value)} style={{ ...S.select, ...(mockMode ? { opacity: 0.5 } : {}) }} disabled={mockMode}>
            {models.map((m) => (
              <option key={m.name} value={m.name}>{m.display_name || m.name}</option>
            ))}
          </select>
        </div>
        {phase === 'analyzing' || phase === 'assessing' ? (
          <button style={{ ...S.analyzeBtn, ...S.stopBtn }} onClick={handleStop}>停止分析</button>
        ) : (
          <button
            style={{ ...S.analyzeBtn, ...((!mockMode && !hasAnyImage && !description.trim()) ? S.analyzeBtnDisabled : {}) }}
            onClick={handleAnalyze}
            disabled={!mockMode && !hasAnyImage && !description.trim()}
          >模型分析</button>
        )}
      </div>
      {errorMsg && <div style={S.errorBar}>错误：{errorMsg}</div>}
    </>
  );

  return (
    <div style={S.page}>
      <style>{CSS}</style>

      {/* 顶部标题栏 */}
      <div style={S.header}>
        <div style={S.headerLeft}>
          <div style={S.logoBadge}>九格</div>
          <div>
            <div style={S.title}>战创伤多模态辅助救治演示系统</div>
            <div style={S.subtitle}>小样本输入 · 多模态感知 · 结构化处置 · 辅助战创伤救治</div>
          </div>
        </div>
        <div style={S.headerRight}>
          <div style={S.viewToggle}>
            <button style={{ ...S.viewBtn, ...(viewMode === 'cot' ? S.viewBtnActive : {}) }} onClick={() => setViewMode('cot')}>分析过程</button>
            <button style={{ ...S.viewBtn, ...(viewMode === 'decision' ? S.viewBtnActive : {}) }} onClick={() => setViewMode('decision')}>决策视图</button>
            <button style={{ ...S.viewBtn, ...(viewMode === 'compare' ? S.viewBtnActive : {}) }} onClick={() => setViewMode('compare')}>模型对比</button>
          </div>
          <span style={{ ...S.statusDot, background: statusColor }} />
          <span style={{ color: statusColor, fontWeight: 600 }}>{statusText}</span>
          {finishedAt && <span style={S.timeText}>分析时间：{finishedAt.toLocaleString('zh-CN')}</span>}
          {onExit && (
            <button style={S.exitBtn} onClick={onExit}>返回助手</button>
          )}
        </div>
      </div>

      <div style={S.body}>
        {viewMode === 'compare' ? (
          <ModelCompare />
        ) : (
        <>
        {/* 业务流程：《战伤救治规则(2024)》分级救治阶梯，按场景高亮当前救治级别 */}
        <div style={S.flow}>
          <div style={S.flowHead}>
            <span style={S.flowBadge}>规</span>
            <div style={{ flex: 1, minWidth: 0 }}>
              <div style={S.flowTitle}>战伤救治规则（2024）· 分级救治流程</div>
              <div style={S.flowSub}>本系统为分级救治体系中的 AI 辅助工具，贯穿「检伤 · 分类 · 处置 · 后送」全过程</div>
            </div>
            <button style={S.sectionToggle} onClick={() => setFlowCollapsed((v) => !v)}>
              {flowCollapsed ? '展开 ▾' : '收起 ▴'}
            </button>
          </div>
          {!flowCollapsed && (
            <>
              <div style={S.flowSteps}>
                {CARE_ECHELONS.map((e, i) => {
                  const active = SCENE_ECHELON[scene] === e.id;
                  const passed = !active && passedEchelons.has(e.id);
                  return (
                    <React.Fragment key={e.id}>
                      <div style={{ ...S.flowStep, ...(passed ? S.flowStepPassed : {}), ...(active ? S.flowStepActive : {}) }}>
                        <div style={S.flowStepTop}>
                          <span style={{ ...S.flowLevel, ...(active ? S.flowLevelActive : passed ? S.flowLevelPassed : {}) }}>{passed ? '✓' : e.level}</span>
                          <span style={S.flowStepName}>{e.name}</span>
                          {active && <span style={S.flowHere}>当前</span>}
                          {passed && <span style={S.flowDone}>已处置</span>}
                        </div>
                        <div style={{ ...S.flowTime, ...(active ? S.flowTimeActive : {}) }}>{e.time} · {e.span}</div>
                        <div style={S.flowScope}>{e.scope}</div>
                        <div style={S.flowOrg}>{e.org}</div>
                      </div>
                      {i < CARE_ECHELONS.length - 1 && <span style={S.flowArrow}>›</span>}
                    </React.Fragment>
                  );
                })}
              </div>
              <div style={S.flowAbility}>
                <span style={S.flowAbilityLabel}>AI 辅助贯穿</span>
                <span style={S.flowAbilityChain}>多模态检伤评估&nbsp;→&nbsp;智能伤情分类（危重/重/中/轻）&nbsp;→&nbsp;处置建议&nbsp;→&nbsp;后送分类（紧急/优先/常规）</span>
              </div>
            </>
          )}
        </div>

        {/* 该伤员已流转场景（瀑布流历史存档） */}
        {rounds.map((r, i) => (
          <RoundArchive key={r.id} round={r} index={i} />
        ))}
        {rounds.length > 0 && (
          <div ref={currentRef} style={S.roundCurrent}>
            <span style={S.roundCurrentNo}>{sceneLabel}</span>
            <span style={S.roundLevel2}>{levelOfScene(scene)} 级救治</span>
            <span style={S.roundCurrentTag}>当前场景 · 处置中</span>
          </div>
        )}

        {/* 首次分析前：输入信息为唯一焦点 */}
        {phase === 'idle' && (
          <Section index="入" title="输入信息">{inputBody}</Section>
        )}

        {/* 多模态分析过程：输入→逐模态感知→融合（结束后整体折叠为结论摘要） */}
        {phase !== 'idle' && viewMode === 'cot' && (
          <div style={S.section}>
            <div style={S.sectionHead}>
              <span style={{ ...S.sectionIndex, background: 'linear-gradient(135deg,#7a5cff,#2f7bff)' }}>↯</span>
              <span style={S.sectionTitle}>多模态分析过程</span>
              <span style={S.sectionHint}>{phaseLabel || '推理中'}</span>
              {phase === 'done' && (
                <button style={S.sectionToggle} onClick={() => setProcessCollapsed((v) => !v)}>
                  {processCollapsed ? '展开过程 ▾' : '收起过程 ▴'}
                </button>
              )}
            </div>
            {processCollapsed ? (
              <div style={S.cotSummary}>
                {evidenceRows.map(({ m, r }) => (
                  <div key={m.key} style={S.cotSummaryRow}>
                    <span style={{ ...S.cotSummaryDot, background: MODAL_COLOR[m.key] || '#2f7bff' }} />
                    <span style={S.cotSummaryLabel}>{r.label}</span>
                    <span style={S.cotSummaryText}>{r.conclusion || '—'}</span>
                  </div>
                ))}
              </div>
            ) : (
              <div style={S.cot}>
                <div style={S.cotRail} />
                {chainSteps.map((st) => (
                  <div key={st.key} style={S.cotNode}>
                    <span
                      className={st.status === 'thinking' ? 'wt-pulse' : ''}
                      style={{ ...S.cotDot, background: st.color }}
                    >{st.dot}</span>
                    <div style={S.cotCard}>
                      <div style={S.cotHead}>
                        <span style={S.cotTitle}>{st.title}</span>
                        <span style={S.cotStatus}>{st.status === 'thinking' ? '思考中…' : '已完成'}</span>
                      </div>
                      {st.img ? (
                        <div style={S.cotPerceive}>
                          <div style={S.cotThumbWrap}>
                            <img src={st.img} alt={st.title} style={S.cotThumb} />
                            {st.status === 'thinking' && <div className="wt-scan" />}
                            <span style={{ ...S.cotThumbTag, background: st.color }}>{st.title.replace('感知 · ', '')}</span>
                          </div>
                          <div style={S.cotPerceiveText}>
                            <div style={S.cotBody}>
                              {st.body || '正在识别影像特征…'}
                              {st.status === 'thinking' && <span className="wt-cursor" />}
                            </div>
                            {st.conclusion && (
                              <div style={S.cotConcl}>
                                <span style={S.conclusionLabel}>结论</span>
                                <span style={S.conclusionText}>{st.conclusion}</span>
                              </div>
                            )}
                          </div>
                        </div>
                      ) : (
                        <>
                          <div style={S.cotBody}>
                            {st.body || '…'}
                            {st.status === 'thinking' && <span className="wt-cursor" />}
                          </div>
                          {st.conclusion && (
                            <div style={S.cotConcl}>
                              <span style={S.conclusionLabel}>结论</span>
                              <span style={S.conclusionText}>{st.conclusion}</span>
                            </div>
                          )}
                        </>
                      )}
                    </div>
                  </div>
                ))}
              </div>
            )}
          </div>
        )}

        {/* 顶部状态条：最终结论 + 后送优先级 + 首要风险 / 研判进度（两视图通用） */}
        {phase !== 'idle' && (
          <div
            style={{
              ...S.statusStrip,
              background: triage
                ? `linear-gradient(90deg, ${triage.color}, ${triage.color}cc)`
                : 'linear-gradient(90deg,#2f6bd6,#244e9e)',
              boxShadow: triage ? `0 6px 20px ${triage.color}44` : '0 6px 20px rgba(36,78,158,0.3)',
            }}
          >
            <div style={S.ssSegs}>
              {triage ? (
                <>
                  <div style={S.ssItem}>
                    <span style={S.ssKey}>分诊结论</span>
                    <span style={S.ssVal}>{triage.label} / {triage.en}</span>
                  </div>
                  <span style={S.ssSep} />
                  <div style={S.ssItem}>
                    <span style={S.ssKey}>后送优先级</span>
                    <span style={S.ssVal}>{triage.priority}</span>
                  </div>
                  <span style={S.ssSep} />
                  <div style={S.ssItem}>
                    <span style={S.ssKey}>后送去向</span>
                    <span style={S.ssVal}>{dest || '研判中…'}</span>
                  </div>
                </>
              ) : (
                <div style={S.ssItem}>
                  <span style={S.ssVal}>多模态综合研判中…</span>
                </div>
              )}
            </div>
            <div style={S.ssRight}>
              {phaseLabel && <span style={S.ssRightItem}><span style={S.ssDot} />{phaseLabel}</span>}
              <span style={S.ssRightItem}>证据 {evidenceCount} 项</span>
              {phase === 'done' && <span style={S.ssRightItem}>置信度：高</span>}
            </div>
          </div>
        )}

        {/* 立即处置（页面最强主体，两视图通用） */}
        {(phase === 'assessing' || phase === 'done') && (
          <div style={S.bigAction}>
            <div style={S.bigInner}>
              <div style={S.bigHead}>
                <span style={S.bigBadge}>急</span>
                <span style={S.bigTitle}>立即处置</span>
                <span style={S.bigTag}>最高优先 · 边复苏边后送</span>
              </div>
              {dispSection ? (
                <div className="wt-act" style={S.bigBody}>
                  <ReactMarkdown remarkPlugins={[remarkGfm]}>{dispSection.body || '…'}</ReactMarkdown>
                  {dispSection.no === streamingTitle && <span className="wt-cursor" />}
                </div>
              ) : (
                <div style={S.assessLoading}>正在生成处置措施…<span className="wt-cursor" /></div>
              )}
            </div>
          </div>
        )}

        {/* 3 证据链：流式时展示分析过程，完成后转为紧凑表格 */}
        {viewMode === 'decision' && showAnalysisSection && (
          <div style={S.section}>
            <div style={S.sectionHead}>
              <span style={S.sectionIndex}>证</span>
              <span style={S.sectionTitle}>证据链</span>
              <span style={S.sectionHint}>多模态感知证据</span>
              {phase !== 'analyzing' && evidenceRows.length > 0 && (
                <button style={S.sectionToggle} onClick={() => setAnalysisCollapsed((v) => !v)}>
                  {analysisCollapsed ? '展开 ▾' : '收起 ▴'}
                </button>
              )}
            </div>
            {phase === 'analyzing' ? (
              <div style={S.analysisGrid}>
                {MODALITIES.filter((m) => modalityResults[m.key]).map((m) => {
                  const r = modalityResults[m.key];
                  const streaming = r.status === 'streaming';
                  return (
                    <div key={m.key} style={{ ...S.analysisCard, ...(streaming ? S.analysisCardActive : {}) }}>
                      <div style={S.analysisHead}>
                        <span style={S.analysisModal}>{r.label}</span>
                        <span style={S.analysisStatus}>{streaming ? '感知分析中' : r.status === 'error' ? '失败' : '已完成'}</span>
                      </div>
                      <div style={S.analysisText}>
                        {r.text || '…'}
                        {streaming && <span className="wt-cursor" />}
                      </div>
                      {r.status === 'done' && (
                        <div style={S.conclusionBox}>
                          <span style={S.conclusionLabel}>结论</span>
                          <span style={S.conclusionText}>{r.conclusion || '—'}</span>
                        </div>
                      )}
                    </div>
                  );
                })}
              </div>
            ) : !analysisCollapsed && (
              <div style={{ overflowX: 'auto' }}>
                <table style={S.evTable}>
                  <thead>
                    <tr>
                      <th style={{ ...S.evTh, width: 120 }}>模态</th>
                      <th style={S.evTh}>关键发现</th>
                      <th style={{ ...S.evTh, width: 210 }}>支持结论</th>
                    </tr>
                  </thead>
                  <tbody>
                    {evidenceRows.map(({ m, r }) => (
                      <tr key={m.key}>
                        <td style={S.evTd}>
                          <span style={S.evModal}>
                            <span style={{ ...S.evDot, background: MODAL_COLOR[m.key] || '#2f7bff' }} />
                            {r.label}
                          </span>
                        </td>
                        <td style={{ ...S.evTd, ...S.evFinding }}>{r.conclusion || '—'}</td>
                        <td style={S.evTd}>
                          <span style={S.evSupport}>
                            {(r.support || deriveSupport(r.conclusion)).split(/[、,，]/).map((t) => t.trim()).filter(Boolean).map((t) => (
                              <span key={t} style={S.evTag}>{t}</span>
                            ))}
                          </span>
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </div>
        )}

        {/* 评估分析：完整 markdown 报告，像 chat 模型流式输出（两视图通用） */}
        {(assessment || phase === 'assessing') && (
          <Section index="评" title="评估分析">
            {assessment ? (
              <div className="wt-report" style={S.report}>
                <ReactMarkdown remarkPlugins={[remarkGfm]}>{toReportMd(assessment)}</ReactMarkdown>
                {phase === 'assessing' && <span className="wt-cursor" />}
              </div>
            ) : (
              <div style={S.assessLoading}>正在生成评估分析…<span className="wt-cursor" /></div>
            )}
          </Section>
        )}

        {/* 5 输入详情（默认折叠在底部） */}
        {phase !== 'idle' && (
          inputCollapsed ? (
            <div style={S.inputCollapsed}>
              <div style={S.icLeft}>
                <span style={S.sectionIndex}>入</span>
                <span style={S.sectionTitle}>输入详情</span>
                <span style={S.icMeta}>场景：{sceneLabel} · 模态：{usedModalityLabels || '仅文本描述'}</span>
              </div>
              <button style={S.icEdit} onClick={() => setInputCollapsed(false)}>修改输入</button>
            </div>
          ) : (
            <Section
              index="入"
              title="输入详情"
              extra={<button style={S.sectionToggle} onClick={() => setInputCollapsed(true)}>收起 ▴</button>}
            >
              {inputBody}
            </Section>
          )
        )}

        {/* 完成本场景 → 沿救治阶梯进入下一场景 */}
        {phase === 'done' && (
          <div style={S.nextBar}>
            <div style={S.nextHint}>
              {isLastScene
                ? '已到达救治链路末端（手术组 · Ⅲ级专科治疗），该伤员各阶梯处置完成'
                : `本场景（${sceneLabel}）研判完成，可沿分级救治阶梯继续下一场景`}
            </div>
            <div style={S.nextBtns}>
              {!isLastScene && (
                <button style={S.nextBtn} onClick={handleNextScene}>进入下一场景：{nextSceneLabel} ↓</button>
              )}
              <button style={isLastScene ? S.nextBtn : S.nextBtnGhost} onClick={handleNewCase}>新建伤员</button>
            </div>
          </div>
        )}

        </>
        )}

        <div style={S.footer}>
          本系统输出内容由 AI 模型生成，仅供辅助参考，不能替代专业临床医生判断，请结合医护经验与实际情况综合决策。
        </div>
      </div>
    </div>
  );
}

function Section({ index, title, children, extra }) {
  return (
    <div style={S.section}>
      <div style={S.sectionHead}>
        <span style={S.sectionIndex}>{index}</span>
        <span style={S.sectionTitle}>{title}</span>
        {extra}
      </div>
      <div>{children}</div>
    </div>
  );
}

// 双模型并行对比：本方模型 vs GPT-5.5，同题同时开始流式作答，完成后并列 Rubric v3 评分
function ModelCompare() {
  const [phase, setPhase] = useState('idle'); // idle | running | done
  const [ours, setOurs] = useState('');
  const [gpt, setGpt] = useState('');
  const [ourDone, setOurDone] = useState(false);
  const [gptDone, setGptDone] = useState(false);
  const cancelRef = useRef(false);
  useEffect(() => () => { cancelRef.current = true; }, []);

  const stream = async (text, setter, done, delay, size) => {
    for (let i = 0; i < text.length; i += size) {
      if (cancelRef.current) return;
      setter((p) => p + text.slice(i, i + size));
      await sleep(delay);
    }
    done(true);
  };
  const run = async () => {
    cancelRef.current = false;
    setPhase('running'); setOurs(''); setGpt(''); setOurDone(false); setGptDone(false);
    await Promise.all([
      stream(MODEL_COMPARE.ours.output, setOurs, setOurDone, 10, 3),
      stream(MODEL_COMPARE.gpt.output, setGpt, setGptDone, 12, 3),
    ]);
    setPhase('done');
  };

  const renderCol = (m, text, isDone, isOurs) => (
    <div style={{ ...S.cmpCol, ...(isOurs ? S.cmpColOurs : {}) }}>
      <div style={{ ...S.cmpColHead, ...(isOurs ? S.cmpHeadOurs : S.cmpHeadGpt) }}>
        <div>
          <div style={S.cmpName}>{m.name}</div>
          <div style={S.cmpTag}>{m.tag}</div>
        </div>
        <span style={S.cmpStat}>{phase === 'idle' ? '待运行' : isDone ? '✓ 完成' : '生成中…'}</span>
      </div>
      <div className="wt-report" style={S.cmpOut}>
        {text
          ? <ReactMarkdown remarkPlugins={[remarkGfm]}>{toReportMd(text)}</ReactMarkdown>
          : <span style={{ color: '#8294af', fontSize: 12 }}>点击「开始并行对比」…</span>}
        {phase === 'running' && !isDone && <span className="wt-cursor" />}
      </div>
      {phase === 'done' && (
        <div style={S.cmpScore}>
          <div style={S.cmpScoreTop}>
            <span style={S.cmpTotalLbl}>Rubric v3 综合得分</span>
            <span style={{ ...S.cmpTotal, color: isOurs ? '#0e9e9e' : '#e8973a' }}>{m.total}</span>
          </div>
          {CMP_DIMS.map((d, i) => (
            <div key={d} style={S.cmpBar}>
              <span style={S.cmpBarName}>{d}</span>
              <div style={S.cmpBarTrack}><div style={{ ...S.cmpBarFill, width: m.scores[i] + '%', background: isOurs ? '#0e9e9e' : '#c9902f' }} /></div>
              <span style={S.cmpBarVal}>{m.scores[i]}</span>
            </div>
          ))}
          <div style={S.cmpPoints}>
            {m.points.map((p) => (
              <div key={p} style={S.cmpPoint}><span style={{ color: isOurs ? '#1f9d57' : '#c0353a', fontWeight: 800 }}>{isOurs ? '✓' : '✗'}</span> {p}</div>
            ))}
          </div>
        </div>
      )}
    </div>
  );

  const lead = MODEL_COMPARE.ours.total - MODEL_COMPARE.gpt.total;
  return (
    <div style={S.cmpWrap}>
      <div style={S.cmpBanner}>
        <div>
          <div style={S.cmpTitle}>模型对比 · 同一战创伤病例并行研判</div>
          <div style={S.cmpSub}>病例：{MODEL_COMPARE.caseTitle} ｜ 两模型同时开始、同题作答，输出对比见优势</div>
        </div>
        <button style={{ ...S.cmpRun, ...(phase === 'running' ? S.cmpRunDisabled : {}) }} onClick={run} disabled={phase === 'running'}>
          {phase === 'idle' ? '开始并行对比 ▶' : phase === 'running' ? '生成中…' : '重新对比 ↻'}
        </button>
      </div>
      <div style={S.cmpInput}>
        {MODEL_COMPARE.image && <img src={MODEL_COMPARE.image} alt="创面照片" style={S.cmpInputImg} />}
        <div style={S.cmpInputText}>
          <div style={S.cmpInputTag}>共同输入 · 伤员发生地（Ⅰ级战现场急救）· 创面照片 ×1</div>
          <div style={S.cmpInputDesc}>{MODEL_COMPARE.desc}</div>
        </div>
      </div>
      <div style={S.cmpGrid}>
        {renderCol(MODEL_COMPARE.ours, ours, ourDone, true)}
        {renderCol(MODEL_COMPARE.gpt, gpt, gptDone, false)}
      </div>
      {phase === 'done' && (
        <div style={S.cmpSummary}>
          <span style={S.cmpSummaryTag}>结论</span>
          本方模型综合 <b style={{ color: '#6fe3c0' }}>{MODEL_COMPARE.ours.total}</b> vs GPT-5.5 <b style={{ color: '#ffcf8a' }}>{MODEL_COMPARE.gpt.total}</b>，领先 <b style={{ color: '#6fe3c0' }}>+{lead}</b>。差距集中在「B 阶段流程规范性」与「F 安全禁忌完整性」——本方五段齐全、按 MARCH 系统逐项展开、不漏安全禁忌与后送去向；GPT-5.5 处置笼统未按框架、漏「低体温/颅脑」评估、未给明确伤标/去向、缺安全禁忌段。
        </div>
      )}
    </div>
  );
}

// 历史病例折叠卡（瀑布流存档）：折叠只显示摘要，展开看各模态结论 + 评估分析全文
function RoundArchive({ round, index }) {
  const [open, setOpen] = useState(false);
  const t = round.triage;
  return (
    <div style={S.round}>
      <div style={S.roundHead} onClick={() => setOpen((o) => !o)}>
        <span style={S.roundNo}>{index + 1}</span>
        <span style={S.roundScene}>{round.sceneLabel}</span>
        {round.level && <span style={S.roundLevelTag}>{round.level} 级</span>}
        {t && <span style={{ ...S.roundTriage, background: t.color }}>{t.label} / {t.en}</span>}
        <span style={S.roundConcl}>{round.topRisk || round.evidence[0]?.conclusion || '已归档'}</span>
        {round.finishedAt && <span style={S.roundTime}>{round.finishedAt}</span>}
        <span style={S.roundToggle}>{open ? '收起 ▴' : '展开 ▾'}</span>
      </div>
      {open && (
        <div style={S.roundBody}>
          {round.evidence.length > 0 && (
            <div style={S.cotSummary}>
              {round.evidence.map((e) => (
                <div key={e.key} style={S.cotSummaryRow}>
                  <span style={{ ...S.cotSummaryDot, background: e.color }} />
                  <span style={S.cotSummaryLabel}>{e.label}</span>
                  <span style={S.cotSummaryText}>{e.conclusion || '—'}</span>
                </div>
              ))}
            </div>
          )}
          {round.assessment && (
            <div className="wt-report" style={{ ...S.report, marginTop: 12 }}>
              <ReactMarkdown remarkPlugins={[remarkGfm]}>{toReportMd(round.assessment)}</ReactMarkdown>
            </div>
          )}
        </div>
      )}
    </div>
  );
}

const CSS = `
.wt-cursor{display:inline-block;width:7px;height:14px;margin-left:2px;background:#37c2ff;vertical-align:-2px;animation:wtblink 1s steps(2) infinite;border-radius:1px}
@keyframes wtblink{0%,50%{opacity:1}50.01%,100%{opacity:0}}
.wt-md p{margin:0 0 6px}
.wt-md ul{margin:0;padding-left:18px}
.wt-md li{margin:2px 0}
.wt-md strong{color:#16335f}
.wt-act p{margin:10px 0 2px}
.wt-act p:first-child{margin-top:0}
.wt-act ul{margin:0 0 6px;padding-left:20px}
.wt-act li{margin:4px 0}
.wt-act strong{display:inline-block;color:#0b6e75;font-size:13.5px;font-weight:800;letter-spacing:.3px}
.wt-report h2,.wt-report h3{margin:18px 0 7px;font-size:15px;color:#16335f;font-weight:800;border-left:3px solid #2f7bff;padding-left:10px;line-height:1.35}
.wt-report h2:first-child,.wt-report h3:first-child{margin-top:0}
.wt-report p{margin:7px 0;line-height:1.78}
.wt-report ul{margin:2px 0 10px;padding-left:21px}
.wt-report li{margin:5px 0;line-height:1.7}
.wt-report strong{color:#0b6e75}
@keyframes wtpulse{0%{box-shadow:0 0 0 4px #fff,0 0 0 6px rgba(47,123,255,.45)}70%{box-shadow:0 0 0 4px #fff,0 0 0 13px rgba(47,123,255,0)}100%{box-shadow:0 0 0 4px #fff,0 0 0 6px rgba(47,123,255,0)}}
.wt-pulse{animation:wtpulse 1.5s infinite}
@keyframes wtscan{0%{top:-22px}100%{top:100%}}
.wt-scan{position:absolute;left:0;right:0;top:-22px;height:22px;background:linear-gradient(180deg,transparent,rgba(91,140,255,.55),transparent);animation:wtscan 1.4s linear infinite;pointer-events:none}
.wt-scroll::-webkit-scrollbar{width:8px;height:8px}
.wt-scroll::-webkit-scrollbar-thumb{background:#c7d4e6;border-radius:4px}
select option{background:#ffffff;color:#2a3a52}
`;

const INK = '#2a3a52';
const INK_SOFT = '#6b7c97';
const LINE = '#e2e8f2';
const CARD_BG = '#ffffff';
const SOFT_SHADOW = '0 4px 16px rgba(40,60,100,0.07)';

const S = {
  page: {
    position: 'fixed', inset: 0, zIndex: 1000, overflowY: 'auto',
    background: 'radial-gradient(1100px 560px at 50% -8%, #ffffff 0%, #eef3fb 45%, #e4ecf7 100%)',
    color: INK, fontFamily: "'PingFang SC','Microsoft YaHei',system-ui,sans-serif",
  },
  header: {
    display: 'flex', justifyContent: 'space-between', alignItems: 'center',
    padding: '16px 28px', borderBottom: `1px solid ${LINE}`,
    background: 'rgba(255,255,255,0.82)',
    position: 'sticky', top: 0, zIndex: 5, backdropFilter: 'blur(8px)',
  },
  headerLeft: { display: 'flex', alignItems: 'center', gap: 14 },
  logoBadge: {
    width: 42, height: 42, borderRadius: 10, display: 'grid', placeItems: 'center',
    background: 'linear-gradient(135deg,#2f7bff,#1442a8)', fontWeight: 700, fontSize: 16, color: '#fff',
    boxShadow: '0 4px 14px rgba(47,123,255,0.35)',
  },
  title: { fontSize: 21, fontWeight: 700, color: '#16243d', letterSpacing: 1 },
  subtitle: { fontSize: 12.5, color: INK_SOFT, marginTop: 3 },
  headerRight: { display: 'flex', alignItems: 'center', gap: 12, fontSize: 13 },
  statusDot: { width: 9, height: 9, borderRadius: '50%', display: 'inline-block', boxShadow: '0 0 8px currentColor' },
  timeText: { color: INK_SOFT, marginLeft: 6 },
  exitBtn: {
    marginLeft: 8, padding: '5px 14px', borderRadius: 8, cursor: 'pointer',
    border: `1px solid ${LINE}`, background: '#f3f6fb', color: '#3a557f',
  },
  body: { maxWidth: 1280, margin: '0 auto', padding: '20px 28px 40px' },

  // 业务流程：分级救治阶梯条
  flow: {
    marginBottom: 18, borderRadius: 14, padding: '14px 18px 16px',
    background: 'linear-gradient(135deg,#f4f7ff,#f7f4ff)', border: '1px solid #dde3f2',
    boxShadow: '0 6px 20px rgba(40,60,110,0.06)',
  },
  flowHead: { display: 'flex', alignItems: 'center', gap: 12, marginBottom: 12 },
  flowBadge: {
    width: 34, height: 34, borderRadius: 9, display: 'grid', placeItems: 'center', flexShrink: 0,
    background: 'linear-gradient(135deg,#7a5cff,#2f7bff)', color: '#fff', fontWeight: 700, fontSize: 15,
  },
  flowTitle: { fontSize: 15.5, fontWeight: 700, color: '#1c2c47', letterSpacing: 0.3 },
  flowSub: { fontSize: 12, color: '#6b7c97', marginTop: 2 },
  flowSteps: { display: 'flex', alignItems: 'stretch', gap: 6, flexWrap: 'wrap' },
  flowStep: {
    flex: '1 1 190px', minWidth: 168, borderRadius: 10, padding: '10px 12px',
    background: '#ffffff', border: '1px solid #e5ebf5',
  },
  flowStepActive: {
    border: '1px solid #2f7bff', background: 'linear-gradient(135deg,#eaf2ff,#f0eaff)',
    boxShadow: '0 0 0 1px rgba(47,123,255,0.3), 0 6px 16px rgba(47,123,255,0.14)',
  },
  flowStepTop: { display: 'flex', alignItems: 'center', gap: 8, marginBottom: 6 },
  flowLevel: {
    width: 22, height: 22, borderRadius: 6, display: 'grid', placeItems: 'center', flexShrink: 0,
    background: '#eef2f9', color: '#41557a', fontWeight: 700, fontSize: 12.5,
  },
  flowLevelActive: { background: 'linear-gradient(135deg,#2f7bff,#1c4fb0)', color: '#fff' },
  flowLevelPassed: { background: 'linear-gradient(135deg,#1f9d57,#127a43)', color: '#fff' },
  flowStepPassed: { border: '1px solid #bfe3cd', background: 'linear-gradient(135deg,#f0faf4,#eefaf3)' },
  flowDone: { marginLeft: 'auto', fontSize: 10.5, fontWeight: 700, color: '#fff', background: '#1f9d57', borderRadius: 999, padding: '1px 8px' },
  flowStepName: { fontSize: 14, fontWeight: 700, color: '#1c2c47' },
  flowHere: { marginLeft: 'auto', fontSize: 10.5, fontWeight: 700, color: '#fff', background: '#2f7bff', borderRadius: 999, padding: '1px 8px' },
  flowTime: { fontSize: 12, fontWeight: 700, color: '#5a6b85', marginBottom: 4 },
  flowTimeActive: { color: '#d9822b' },
  flowScope: { fontSize: 11.5, color: '#42536e', lineHeight: 1.5 },
  flowOrg: { fontSize: 11, color: '#8294af', marginTop: 4 },
  flowArrow: { alignSelf: 'center', color: '#b7c4da', fontSize: 22, fontWeight: 700, flexShrink: 0 },
  flowAbility: {
    display: 'flex', alignItems: 'center', gap: 10, flexWrap: 'wrap', marginTop: 12,
    padding: '9px 13px', borderRadius: 9, background: 'rgba(47,123,255,0.06)', border: '1px solid rgba(47,123,255,0.18)',
  },
  flowAbilityLabel: { fontSize: 11.5, fontWeight: 700, color: '#fff', background: '#2f7bff', borderRadius: 999, padding: '2px 10px', flexShrink: 0 },
  flowAbilityChain: { fontSize: 12.5, color: '#2f4468', fontWeight: 500, lineHeight: 1.6 },
  sceneEch: {
    marginLeft: 6, fontSize: 10.5, fontWeight: 700, color: '#3f63c8',
    background: 'rgba(47,123,255,0.12)', borderRadius: 5, padding: '0 5px',
  },

  globalBar: {
    display: 'flex', justifyContent: 'space-between', alignItems: 'center',
    padding: '14px 22px', borderRadius: 12, marginBottom: 18, color: '#fff',
  },
  gbLeft: { display: 'flex', alignItems: 'center', gap: 10 },
  gbTag: {
    fontSize: 12, fontWeight: 600, background: 'rgba(255,255,255,0.25)', borderRadius: 6,
    padding: '3px 9px', letterSpacing: 1,
  },
  gbLevel: { fontSize: 24, fontWeight: 800, letterSpacing: 2 },
  gbSep: { fontSize: 18, opacity: 0.7 },
  gbEn: { fontSize: 18, fontWeight: 700, fontStyle: 'italic' },
  gbAction: { fontSize: 18, fontWeight: 700 },
  gbRight: { fontSize: 13, color: 'rgba(255,255,255,0.95)' },

  // 决策摘要 Hero
  hero: {
    position: 'relative', overflow: 'hidden', marginBottom: 18, borderRadius: 16, padding: 6,
    background: 'linear-gradient(135deg, #f3f7ff, #f6f3ff)',
    border: '1px solid #d6def0', boxShadow: '0 10px 30px rgba(40,70,140,0.1)',
  },
  heroGlow: {
    position: 'absolute', top: -80, right: -50, width: 260, height: 260, borderRadius: '50%',
    background: 'radial-gradient(circle, rgba(99,140,255,0.16), transparent 70%)', pointerEvents: 'none',
  },
  heroTriage: {
    display: 'flex', alignItems: 'center', gap: 10, padding: '12px 18px', borderRadius: 12, color: '#fff',
    position: 'relative',
  },
  heroPhase: { marginLeft: 'auto', fontSize: 12.5, fontWeight: 500, color: 'rgba(255,255,255,0.95)' },
  heroMain: { display: 'flex', gap: 14, padding: '14px 14px 12px', position: 'relative' },
  heroFusion: { flex: '1 1 auto', minWidth: 0 },
  heroFusionLabel: { display: 'flex', alignItems: 'center', gap: 8, fontSize: 14.5, fontWeight: 700, color: '#1c2c47', marginBottom: 8 },
  heroFusionIcon: {
    display: 'inline-grid', placeItems: 'center', width: 26, height: 26, borderRadius: 8, fontSize: 16, color: '#fff',
    background: 'linear-gradient(135deg,#5b8cff,#7a5cff)',
  },
  heroCore: { fontSize: 11, fontWeight: 600, color: '#3f63c8', background: 'rgba(91,140,255,0.12)', border: '1px solid rgba(91,140,255,0.35)', borderRadius: 999, padding: '2px 9px' },
  heroFusionText: {
    fontSize: 15, lineHeight: 1.7, color: '#23344f', marginBottom: 10, fontWeight: 500,
    background: '#ffffff', border: '1px solid #e6ecf6', borderRadius: 9, padding: '11px 14px',
  },
  heroActions: { flex: '0 0 280px', display: 'flex', flexDirection: 'column', gap: 8 },
  heroAction: {
    background: '#ffffff', border: '1px solid #e6ecf6', borderRadius: 8, padding: '8px 12px',
  },
  heroActionLabel: { fontSize: 12, fontWeight: 700, marginBottom: 2 },
  heroActionText: { fontSize: 12.5, color: '#42536e', lineHeight: 1.5 },

  // 折叠后的输入概要
  inputCollapsed: {
    display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: 18,
    padding: '10px 18px', borderRadius: 12, background: CARD_BG, border: `1px solid ${LINE}`, boxShadow: SOFT_SHADOW,
  },
  icLeft: { display: 'flex', alignItems: 'center', gap: 10 },
  icMeta: { fontSize: 13, color: INK_SOFT },
  icEdit: {
    padding: '5px 14px', borderRadius: 8, cursor: 'pointer', fontSize: 13,
    border: `1px solid ${LINE}`, background: '#f3f6fb', color: '#3a557f',
  },

  sectionHint: { fontSize: 12, color: '#5b7299', background: '#eef3fb', borderRadius: 6, padding: '2px 8px' },
  sectionToggle: {
    marginLeft: 'auto', padding: '4px 12px', borderRadius: 7, cursor: 'pointer', fontSize: 12.5,
    border: `1px solid ${LINE}`, background: '#f3f6fb', color: '#3a557f',
  },

  uploadBoxDone: { border: '1px solid rgba(33,140,72,0.55)', boxShadow: '0 0 0 1px rgba(33,140,72,0.2)' },
  uploadBoxActive: { border: '1px solid rgba(47,123,255,0.6)', boxShadow: '0 0 0 1px rgba(47,123,255,0.25)' },
  uploadBadgeOk: {
    position: 'absolute', left: 6, top: 6, fontSize: 11, fontWeight: 700, color: '#fff',
    background: 'rgba(33,140,72,0.92)', borderRadius: 6, padding: '2px 7px',
  },
  uploadBadgeRun: {
    position: 'absolute', left: 6, top: 6, fontSize: 11, fontWeight: 600, color: '#fff',
    background: 'rgba(20,120,200,0.92)', borderRadius: 6, padding: '2px 7px',
  },
  uploadStatus: { marginTop: 5, width: '100%', textAlign: 'center' },
  uploadFileName: {
    fontSize: 11.5, color: INK_SOFT, maxWidth: '100%', overflow: 'hidden', textOverflow: 'ellipsis',
    whiteSpace: 'nowrap', marginBottom: 3,
  },
  uploadStatusRow: { display: 'flex', justifyContent: 'center', alignItems: 'center', gap: 8, flexWrap: 'wrap' },
  parseOk: { fontSize: 11.5, color: '#1f9d57', fontWeight: 600 },
  parseRun: { fontSize: 11.5, color: '#1a7fd0', fontWeight: 600 },
  findBadge: {
    fontSize: 11, color: '#2f5fbf', background: 'rgba(47,123,255,0.1)',
    border: '1px solid rgba(47,123,255,0.3)', borderRadius: 999, padding: '1px 8px',
  },

  // 顶部状态条（紧凑、低高度）
  statusStrip: {
    display: 'flex', alignItems: 'center', justifyContent: 'space-between', gap: 12,
    padding: '9px 18px', borderRadius: 12, marginBottom: 16, color: '#fff', flexWrap: 'wrap',
  },
  ssSegs: { display: 'flex', alignItems: 'center', gap: 14, flexWrap: 'wrap' },
  ssItem: { display: 'flex', alignItems: 'baseline', gap: 7 },
  ssKey: { fontSize: 12, opacity: 0.85 },
  ssVal: { fontSize: 15.5, fontWeight: 800, letterSpacing: 0.5 },
  ssSep: { width: 1, height: 16, background: 'rgba(255,255,255,0.4)' },
  ssRight: { display: 'flex', alignItems: 'center', gap: 14, fontSize: 13, color: 'rgba(255,255,255,0.96)', flexWrap: 'wrap' },
  ssRightItem: { display: 'flex', alignItems: 'center', gap: 6, fontWeight: 600 },
  ssDot: { width: 8, height: 8, borderRadius: '50%', background: '#fff', boxShadow: '0 0 6px rgba(255,255,255,0.9)' },

  // 立即处置 大卡（页面最强主体）
  bigAction: {
    marginBottom: 18, borderRadius: 16, padding: 4,
    background: 'linear-gradient(135deg,#0e9e9e,#0b7d8a)', boxShadow: '0 12px 30px rgba(14,158,158,0.26)',
  },
  bigInner: { background: '#ffffff', borderRadius: 13, padding: '16px 20px 18px' },
  bigHead: { display: 'flex', alignItems: 'center', gap: 10, marginBottom: 12 },
  bigBadge: {
    width: 30, height: 30, borderRadius: 8, display: 'grid', placeItems: 'center',
    background: 'linear-gradient(135deg,#0e9e9e,#0b7d8a)', color: '#fff', fontWeight: 700, fontSize: 16,
  },
  bigTitle: { fontSize: 19, fontWeight: 800, color: '#0b6e75', letterSpacing: 1 },
  bigTag: { marginLeft: 'auto', fontSize: 12, fontWeight: 700, color: '#fff', background: '#e5484d', borderRadius: 999, padding: '4px 13px' },
  bigBody: { fontSize: 14.5, lineHeight: 1.8, color: '#23344f' },

  // 证据链表格
  evTable: { width: '100%', borderCollapse: 'collapse', fontSize: 13 },
  evTh: { textAlign: 'left', padding: '8px 12px', fontSize: 12, fontWeight: 700, color: '#5b7299', background: '#f3f6fb', borderBottom: `1px solid ${LINE}` },
  evTd: { padding: '11px 12px', borderBottom: `1px solid ${LINE}`, color: '#2a3a52', verticalAlign: 'top' },
  evModal: { display: 'flex', alignItems: 'center', gap: 8, fontWeight: 700, color: '#1c2c47', whiteSpace: 'nowrap' },
  evDot: { width: 9, height: 9, borderRadius: '50%', flexShrink: 0 },
  evFinding: { lineHeight: 1.6 },
  evSupport: { display: 'inline-flex', flexWrap: 'wrap', gap: 6 },
  evTag: { fontSize: 11.5, color: '#2f5fbf', background: 'rgba(47,123,255,0.1)', border: '1px solid rgba(47,123,255,0.28)', borderRadius: 999, padding: '2px 9px' },

  report: { fontSize: 14, lineHeight: 1.78, color: '#2a3a52' },

  // 视图切换
  viewToggle: { display: 'inline-flex', border: `1px solid ${LINE}`, borderRadius: 8, overflow: 'hidden', marginRight: 4 },
  viewBtn: { padding: '5px 12px', fontSize: 12.5, cursor: 'pointer', border: 'none', background: '#fff', color: '#5a6b85' },
  viewBtnActive: { background: '#2f7bff', color: '#fff', fontWeight: 600 },

  // 双模型对比
  cmpWrap: { display: 'flex', flexDirection: 'column', gap: 14 },
  cmpBanner: { display: 'flex', alignItems: 'center', gap: 12, padding: '14px 18px', borderRadius: 12, background: 'linear-gradient(135deg,#eef3ff,#f6f0ff)', border: '1px solid #d9e1f2' },
  cmpTitle: { fontSize: 16, fontWeight: 800, color: '#1c2c47' },
  cmpSub: { fontSize: 12, color: '#6b7c97', marginTop: 3 },
  cmpRun: { marginLeft: 'auto', padding: '9px 20px', borderRadius: 9, border: 'none', cursor: 'pointer', background: 'linear-gradient(135deg,#2f7bff,#1c4fb0)', color: '#fff', fontSize: 14, fontWeight: 700, boxShadow: '0 6px 16px rgba(47,123,255,.3)', flexShrink: 0 },
  cmpRunDisabled: { background: '#cdd7e6', color: '#8493aa', cursor: 'not-allowed', boxShadow: 'none' },
  cmpGrid: { display: 'grid', gridTemplateColumns: '1fr 1fr', gap: 14 },
  cmpCol: { display: 'flex', flexDirection: 'column', background: '#fff', border: `1px solid ${LINE}`, borderRadius: 12, overflow: 'hidden', boxShadow: SOFT_SHADOW },
  cmpColOurs: { border: '1px solid #bfe3dd', boxShadow: '0 6px 20px rgba(14,158,158,.12)' },
  cmpColHead: { display: 'flex', alignItems: 'center', gap: 10, padding: '10px 14px' },
  cmpHeadOurs: { background: 'linear-gradient(135deg,#0e9e9e,#0b7d8a)', color: '#fff' },
  cmpHeadGpt: { background: '#eef1f6', color: '#3a4a64' },
  cmpName: { fontSize: 14.5, fontWeight: 800 },
  cmpTag: { fontSize: 10.5, opacity: 0.9, marginTop: 1 },
  cmpStat: { marginLeft: 'auto', fontSize: 11.5, fontWeight: 700 },
  cmpOut: { padding: '10px 14px', minHeight: 230, maxHeight: 320, overflowY: 'auto', fontSize: 13, color: '#2a3a52' },
  cmpScore: { padding: '10px 14px', borderTop: `1px solid ${LINE}`, background: '#fafbfe' },
  cmpScoreTop: { display: 'flex', alignItems: 'baseline', gap: 8, marginBottom: 6 },
  cmpTotalLbl: { fontSize: 11.5, color: '#6b7c97', fontWeight: 600 },
  cmpTotal: { fontSize: 26, fontWeight: 800, marginLeft: 'auto' },
  cmpBar: { display: 'flex', alignItems: 'center', gap: 8, margin: '3px 0' },
  cmpBarName: { width: 78, fontSize: 10.5, color: '#41557a', flexShrink: 0 },
  cmpBarTrack: { flex: 1, height: 12, background: '#eef3fb', borderRadius: 5, overflow: 'hidden' },
  cmpBarFill: { height: '100%', borderRadius: 5 },
  cmpBarVal: { width: 22, fontSize: 10.5, fontWeight: 700, color: '#3a4a64', textAlign: 'right' },
  cmpPoints: { marginTop: 8, display: 'flex', flexDirection: 'column', gap: 3 },
  cmpPoint: { fontSize: 11.5, color: '#42536e', lineHeight: 1.5 },
  cmpSummary: { padding: '13px 18px', borderRadius: 12, background: '#16243d', color: '#dfe8f5', fontSize: 13, lineHeight: 1.75 },
  cmpSummaryTag: { display: 'inline-block', marginRight: 8, fontSize: 11, fontWeight: 800, color: '#16243d', background: '#6fe3c0', borderRadius: 6, padding: '2px 9px' },
  cmpInput: { display: 'flex', gap: 14, padding: '12px 16px', background: '#fff', border: `1px solid ${LINE}`, borderRadius: 12, boxShadow: SOFT_SHADOW },
  cmpInputImg: { width: 118, height: 80, objectFit: 'cover', borderRadius: 8, border: `1px solid ${LINE}`, flexShrink: 0 },
  cmpInputText: { flex: 1, minWidth: 0 },
  cmpInputTag: { fontSize: 11.5, fontWeight: 800, color: '#2f5fbf', marginBottom: 4 },
  cmpInputDesc: { fontSize: 11.8, color: '#42536e', lineHeight: 1.6, whiteSpace: 'pre-wrap' },

  // 思维链时间线
  cot: { position: 'relative', paddingLeft: 2 },
  cotRail: { position: 'absolute', left: 17, top: 16, bottom: 18, width: 2, background: '#dbe4f1' },
  cotNode: { position: 'relative', paddingLeft: 48, marginBottom: 14 },
  cotDot: {
    position: 'absolute', left: 4, top: 1, width: 28, height: 28, borderRadius: '50%',
    display: 'grid', placeItems: 'center', color: '#fff', fontSize: 13, fontWeight: 700, boxShadow: '0 0 0 4px #fff',
  },
  cotCard: { background: '#fff', border: `1px solid ${LINE}`, borderRadius: 12, padding: '11px 15px', boxShadow: '0 2px 10px rgba(40,60,100,0.05)' },
  cotHead: { display: 'flex', alignItems: 'center', gap: 8, marginBottom: 5 },
  cotTitle: { fontSize: 14.5, fontWeight: 700, color: '#1c2c47' },
  cotStatus: { marginLeft: 'auto', fontSize: 11.5, color: '#8294af' },
  cotBody: { fontSize: 13.5, lineHeight: 1.7, color: '#42536e', whiteSpace: 'pre-wrap' },
  cotPerceive: { display: 'flex', gap: 13, alignItems: 'flex-start' },
  cotThumbWrap: {
    position: 'relative', width: 138, flexShrink: 0, borderRadius: 9, overflow: 'hidden',
    border: `1px solid ${LINE}`, background: '#f3f6fb',
  },
  cotThumb: { width: '100%', height: 90, objectFit: 'cover', display: 'block' },
  cotThumbTag: {
    position: 'absolute', left: 0, bottom: 0, fontSize: 10.5, fontWeight: 600, color: '#fff',
    padding: '2px 8px', borderTopRightRadius: 7,
  },
  cotPerceiveText: { flex: 1, minWidth: 0 },
  cotConcl: {
    display: 'flex', gap: 8, alignItems: 'flex-start', marginTop: 8, padding: '8px 11px', borderRadius: 8,
    background: 'rgba(47,123,255,0.07)', border: '1px solid rgba(47,123,255,0.22)',
  },
  cotSummary: { display: 'flex', flexDirection: 'column', gap: 8 },
  cotSummaryRow: {
    display: 'flex', alignItems: 'flex-start', gap: 10, padding: '9px 13px', borderRadius: 9,
    background: '#fafbfe', border: `1px solid ${LINE}`,
  },
  cotSummaryDot: { width: 9, height: 9, borderRadius: '50%', marginTop: 6, flexShrink: 0 },
  cotSummaryLabel: { fontSize: 13, fontWeight: 700, color: '#1c2c47', flexShrink: 0, minWidth: 66 },
  cotSummaryText: { fontSize: 13, color: '#42536e', lineHeight: 1.6 },

  // 瀑布流：历史病例存档卡
  round: { marginBottom: 12, borderRadius: 12, background: CARD_BG, border: `1px solid ${LINE}`, boxShadow: SOFT_SHADOW, overflow: 'hidden' },
  roundHead: { display: 'flex', alignItems: 'center', gap: 10, padding: '11px 16px', cursor: 'pointer', flexWrap: 'wrap' },
  roundNo: { width: 22, height: 22, borderRadius: '50%', display: 'grid', placeItems: 'center', fontSize: 12.5, fontWeight: 700, color: '#fff', background: 'linear-gradient(135deg,#7a5cff,#2f7bff)', flexShrink: 0 },
  roundScene: { fontSize: 13.5, fontWeight: 700, color: '#1c2c47', flexShrink: 0 },
  roundLevelTag: { fontSize: 11, fontWeight: 700, color: '#3f63c8', background: 'rgba(47,123,255,0.12)', borderRadius: 5, padding: '1px 7px', flexShrink: 0 },
  roundTriage: { fontSize: 11.5, fontWeight: 700, color: '#fff', borderRadius: 999, padding: '2px 9px', flexShrink: 0 },
  roundConcl: { flex: 1, minWidth: 120, fontSize: 12.5, color: '#5a6b85', overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap' },
  roundTime: { fontSize: 11.5, color: '#8294af', flexShrink: 0 },
  roundToggle: { fontSize: 12, color: '#2f7bff', fontWeight: 600, flexShrink: 0 },
  roundBody: { padding: '12px 16px 16px', borderTop: `1px solid ${LINE}` },
  roundCurrent: { display: 'flex', alignItems: 'center', gap: 10, margin: '2px 0 14px', paddingLeft: 2, flexWrap: 'wrap' },
  roundCurrentNo: { fontSize: 14.5, fontWeight: 800, color: '#1c2c47' },
  roundLevel2: { fontSize: 12, fontWeight: 700, color: '#3f63c8', background: 'rgba(47,123,255,0.1)', borderRadius: 6, padding: '2px 9px' },
  roundCurrentTag: { fontSize: 11.5, fontWeight: 700, color: '#2f7bff', background: 'rgba(47,123,255,0.1)', border: '1px solid rgba(47,123,255,0.3)', borderRadius: 999, padding: '2px 10px' },
  nextBar: {
    display: 'flex', alignItems: 'center', justifyContent: 'space-between', gap: 12, flexWrap: 'wrap',
    marginTop: 4, marginBottom: 8, padding: '14px 18px', borderRadius: 12,
    background: 'linear-gradient(135deg,#eefaf3,#eaf2ff)', border: '1px solid #cfe6d8',
  },
  nextHint: { fontSize: 13, color: '#3a5568', flex: 1, minWidth: 200 },
  nextBtns: { display: 'flex', alignItems: 'center', gap: 10, flexWrap: 'wrap' },
  nextBtn: {
    padding: '9px 22px', borderRadius: 9, border: 'none', cursor: 'pointer',
    background: 'linear-gradient(135deg,#0e9e9e,#0b7d8a)', color: '#fff', fontSize: 14, fontWeight: 700,
    boxShadow: '0 6px 16px rgba(14,158,158,0.28)',
  },
  nextBtnGhost: {
    padding: '9px 18px', borderRadius: 9, cursor: 'pointer', background: '#fff', color: '#3a557f',
    border: `1px solid ${LINE}`, fontSize: 13.5, fontWeight: 600,
  },

  section: {
    marginBottom: 18, borderRadius: 14, padding: '16px 20px 20px',
    background: CARD_BG, border: `1px solid ${LINE}`, boxShadow: SOFT_SHADOW,
  },
  sectionHead: { display: 'flex', alignItems: 'center', gap: 10, marginBottom: 14 },
  sectionIndex: {
    width: 24, height: 24, borderRadius: 6, display: 'grid', placeItems: 'center',
    background: 'linear-gradient(135deg,#2f7bff,#1c4fb0)', color: '#fff', fontWeight: 700, fontSize: 14,
  },
  sectionTitle: { fontSize: 16, fontWeight: 600, color: '#1c2c47' },

  inputGrid: { display: 'grid', gridTemplateColumns: '1.1fr 1.2fr 1.7fr', gap: 16 },
  panel: {
    background: '#fafbfe', border: `1px solid ${LINE}`,
    borderRadius: 10, padding: 14, minHeight: 170,
  },
  panelTitle: { fontSize: 13.5, fontWeight: 600, color: '#41557a', marginBottom: 10 },

  sceneList: { display: 'grid', gridTemplateColumns: '1fr 1fr', gap: 8 },
  sceneItem: {
    display: 'flex', flexDirection: 'column', alignItems: 'flex-start', gap: 3,
    padding: '10px 12px', borderRadius: 8, cursor: 'pointer', textAlign: 'left',
    border: `1px solid ${LINE}`, background: '#ffffff', color: '#33425c',
    transition: 'all .15s',
  },
  sceneItemActive: {
    border: '1px solid #2f7bff', background: 'linear-gradient(135deg,#eaf2ff,#f0eaff)',
    boxShadow: '0 0 0 1px rgba(47,123,255,0.35), 0 4px 12px rgba(47,123,255,0.15)', color: '#16335f',
  },
  sceneLabel: { fontSize: 14, fontWeight: 600 },
  sceneDesc: { fontSize: 11, color: INK_SOFT },
  taskReq: {
    marginTop: 10, padding: '8px 10px', borderRadius: 8, fontSize: 11.5, lineHeight: 1.6,
    color: '#3a4a64', background: '#f3f6fb', border: `1px solid ${LINE}`,
  },
  taskReqLabel: {
    display: 'inline-block', marginRight: 6, fontSize: 10.5, fontWeight: 700, color: '#fff',
    background: '#2f7bff', borderRadius: 5, padding: '1px 7px',
  },

  textarea: {
    width: '100%', height: 128, resize: 'none', borderRadius: 8, padding: 10,
    background: '#ffffff', color: INK, fontSize: 13.5, lineHeight: 1.6,
    border: `1px solid ${LINE}`, outline: 'none', boxSizing: 'border-box',
  },

  modalityRow: { display: 'flex', gap: 12 },
  uploadCol: { flex: 1, display: 'flex', flexDirection: 'column', alignItems: 'center' },
  uploadBox: {
    width: '100%', height: 110, borderRadius: 8, cursor: 'pointer', position: 'relative',
    border: '1px dashed #b9c8e0', background: '#f6f9fd',
    display: 'grid', placeItems: 'center', overflow: 'hidden',
  },
  uploadImg: { width: '100%', height: '100%', objectFit: 'cover' },
  uploadEmpty: { textAlign: 'center', color: '#90a2c0' },
  uploadPlus: { fontSize: 26, lineHeight: 1 },
  uploadHint: { fontSize: 11, marginTop: 4 },
  removeBtn: {
    position: 'absolute', top: 4, right: 6, width: 20, height: 20, borderRadius: '50%',
    background: 'rgba(0,0,0,0.5)', color: '#fff', display: 'grid', placeItems: 'center',
    fontSize: 14, cursor: 'pointer',
  },
  uploadLabel: { marginTop: 7, fontSize: 13, color: '#33425c', fontWeight: 500 },
  mockTag: {
    position: 'absolute', right: 6, top: 6, fontSize: 11, fontWeight: 600, color: '#fff',
    background: 'rgba(47,123,255,0.85)', borderRadius: 6, padding: '2px 7px',
  },
  mockNote: { fontSize: 11.5, color: '#5b7299', fontWeight: 600 },

  actionRow: { display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginTop: 16 },
  modelPick: { display: 'flex', alignItems: 'center', gap: 12 },
  mockToggle: { display: 'flex', alignItems: 'center', gap: 6, fontSize: 13, color: '#41557a', cursor: 'pointer', userSelect: 'none' },
  select: {
    background: '#ffffff', color: INK, border: `1px solid ${LINE}`,
    borderRadius: 7, padding: '6px 10px', fontSize: 13, outline: 'none',
  },
  analyzeBtn: {
    padding: '10px 30px', borderRadius: 9, border: 'none', cursor: 'pointer',
    background: 'linear-gradient(135deg,#2f7bff,#1c4fb0)', color: '#fff', fontSize: 15, fontWeight: 600,
    boxShadow: '0 6px 18px rgba(47,123,255,0.3)',
  },
  analyzeBtnDisabled: { background: '#cdd7e6', color: '#8493aa', cursor: 'not-allowed', boxShadow: 'none' },
  stopBtn: { background: 'linear-gradient(135deg,#e5484d,#a8232b)', boxShadow: '0 6px 18px rgba(229,72,77,0.3)' },
  errorBar: { marginTop: 12, padding: '8px 12px', borderRadius: 8, background: 'rgba(229,72,77,0.08)', border: '1px solid rgba(229,72,77,0.35)', color: '#c0353a', fontSize: 13 },

  analysisGrid: { display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(280px, 1fr))', gap: 14 },
  analysisCard: {
    borderRadius: 10, padding: 14, background: '#fafbfe',
    border: `1px solid ${LINE}`,
  },
  analysisCardActive: { border: '1px solid rgba(47,123,255,0.55)', boxShadow: '0 0 0 1px rgba(47,123,255,0.25)' },
  analysisHead: { display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: 8 },
  analysisModal: { fontSize: 14.5, fontWeight: 600, color: '#1c2c47' },
  analysisStatus: { fontSize: 11.5, color: INK_SOFT },
  analysisText: {
    fontSize: 13, lineHeight: 1.7, color: '#42536e', whiteSpace: 'pre-wrap',
    background: '#ffffff', border: '1px solid #eaeff7', borderRadius: 7, padding: 10, marginBottom: 8,
    maxHeight: 220, overflowY: 'auto',
  },
  conclusionBox: {
    display: 'flex', gap: 8, alignItems: 'flex-start', padding: '9px 11px', borderRadius: 7,
    background: 'rgba(47,123,255,0.07)', border: '1px solid rgba(47,123,255,0.25)',
  },
  conclusionLabel: {
    flexShrink: 0, fontSize: 11.5, fontWeight: 700, color: '#fff', background: '#2f7bff',
    borderRadius: 4, padding: '2px 7px', marginTop: 1,
  },
  conclusionText: { fontSize: 13.5, color: '#22375c', lineHeight: 1.55, fontWeight: 500 },
  toggleBtn: {
    marginTop: 8, padding: '3px 0', background: 'none', border: 'none', cursor: 'pointer',
    color: '#2f7bff', fontSize: 12,
  },

  assessLoading: { color: '#41557a', fontSize: 14, padding: '8px 4px' },

  footer: { marginTop: 16, textAlign: 'center', fontSize: 12, color: '#8294af', lineHeight: 1.6 },
};
