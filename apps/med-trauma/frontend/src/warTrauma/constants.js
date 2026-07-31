import { DEMO_CASES, DEMO_CASE_BY_ID, WSE_STAGE_SAMPLES } from '../warTraumaMockData';

const API_BASE = (import.meta.env.VITE_API_BASE && String(import.meta.env.VITE_API_BASE).trim())
  ? String(import.meta.env.VITE_API_BASE).trim().replace(/\/$/, '')
  : '/api/med-trauma';

const DEFAULT_DEMO_CASE_ID = DEMO_CASES[0]?.id || 'wse_0000';

const getDemoCase = (caseId) => DEMO_CASE_BY_ID[caseId] || DEMO_CASES[0] || null;

/** 阶梯节点 id：首次为 sceneType，回转节点为 sceneType#2 / #3 … */
const baseSceneId = (sceneId) => String(sceneId || '').split('#')[0];
const sceneVisitIndex = (sceneId) => {
  const parts = String(sceneId || '').split('#');
  const n = parts.length > 1 ? Number(parts[1]) : 1;
  return Number.isFinite(n) && n > 0 ? n : 1;
};

const stageSample = (scene, caseId = DEFAULT_DEMO_CASE_ID) => {
  const c = getDemoCase(caseId);
  if (!c) return WSE_STAGE_SAMPLES[baseSceneId(scene)] || null;
  return c.stages?.[scene] || c.stages?.[c.stageOrder?.[0]] || null;
};

const SCENES = [
  { id: 'point_of_injury', label: '伤员发生地', desc: '战现场自救互救' },
  { id: 'field_triage', label: '野战分类场', desc: '批量伤员检伤分类' },
  { id: 'decon', label: '洗消组', desc: '防护洗消复测分流' },
  { id: 'reception', label: '收容处置组', desc: '复评检查初步处置' },
  { id: 'severe_treatment', label: '重伤救治组', desc: '损伤控制复苏抗休克' },
  { id: 'surgery', label: '手术组', desc: '确定性手术规划评估' },
];

// 场景说明（对齐 MedDataCon STAGE_VOCAB）
const SCENE_STAGE_HINTS = {
  point_of_injury: '现场急救、初步评估、包扎固定、佩戴伤标',
  field_triage: '快速复评、检伤分类、分流',
  decon: '对核生化沾染或有沾染风险伤员进行洗消、防护与去污，处理污染相关损伤。',
  severe_treatment: '适用于重伤或危重倾向，需要进一步复苏、手术评估以及术后护理的伤员',
  reception: '适用于相对稳定但需进一步检查、处置、观察或术前准备的伤员',
  surgery: '损伤控制手术、清创止血与围手术期支持（早期救治范畴）',
};

const SCENE_TIP_LEFT_IDS = new Set(['severe_treatment', 'surgery', 'reception']);

// 《战伤救治规则（2024）》第六条—第十条：四级救治分级
const CARE_ECHELONS = [
  {
    id: 'e1',
    level: 'Ⅰ',
    name: '战现场急救',
    time: '战现场急救',
    span: '负伤地点·简易快速',
    scope: '战现场急救基本技术范围：初级急救与高级急救',
    scopeIntro: '战现场急救基本技术范围：',
    scopeSections: [
      {
        title: '（一）初级急救',
        text: '检伤评估；止血（止血带、止血绷带、敷料止血等）；通气（手法开通气道、口鼻咽通气管通气法等）；包扎、固定与搬运（绷带三角巾加压包扎、保护性包扎、肢体固定、徒手/担架搬运）；徒手心肺复苏；核生化武器损伤个人防护；药物应用（镇痛、预防性抗生素）。',
      },
      {
        title: '（二）高级急救',
        text: '检伤、评估与分类；止血控制（药物止血、腔隙填塞止血、钳夹/结扎止血等）；气道开通与呼吸维持（气管吸引、环甲膜穿刺或切开、简易呼吸器、胸腔穿刺减压等）；包扎、固定与搬运（开放性气胸封闭包扎、特殊部位伤口包扎、脊柱骨折简易固定、骨盆骨折包扎固定等）；防护与洗消（核化武器沾染洗消、生物战剂污染洗消与伤员隔离）；生命支持（心肺复苏、静脉穿刺输液、容量复苏）；药物应用（抗破伤风制剂、抗生素、镇静、麻醉、利尿等）；局部麻醉。',
      },
    ],
    org: '负伤地点附近（连抢救组 / 营救护站）',
  },
  {
    id: 'e2',
    level: 'Ⅱ',
    name: '早期救治',
    time: '早期救治',
    span: '控制伤情·维持功能',
    scope: '早期救治基本技术范围：紧急处置与外科复苏',
    scopeIntro: '早期救治基本技术范围：',
    scopeSections: [
      {
        title: '（一）紧急处置',
        text: '检伤分类与伤情评估；辅助检查（X线、B超、心电图、常规化验、血生化、血气、采配血等）；麻醉技术（神经阻滞麻醉、椎管内麻醉等）；紧急外科处置（颈部/结合部位血管伤止血、开放性气胸封闭缝合、清创术、截肢术、肢体残端修整、颅骨钻孔减压、环形焦痂切开减张、膀胱造瘘、心包穿刺等）；紧急内科处置（抗休克、野战输血、主动复温、生命体征监测、酸碱平衡紊乱防治、脊髓伤非手术治疗等）；药物应用（心血管、呼吸系统、抗辐射损伤、化学毒剂损伤、防生物武器伤药物等）。',
      },
      {
        title: '（二）外科复苏',
        text: '在紧急处置技术基础上增加：各部位伤与特殊伤类检伤评估；全身麻醉、复合麻醉等；外科手术（食道改道/引流、剖胸/剖腹探查、胆汁胰腺引流、膀胱修补、骨关节囊修补等）；损伤控制手术（颅内出血清创、去颅骨瓣减压、胸腔大血管止血、心脏压塞解除、气管肺膈肌吻合/修补、腹腔实质脏器止血、空腔脏器结扎/吻合/修补、骨盆填塞止血等）；复苏监护（颅内压监测、休克复苏、器官功能支持等）。',
      },
    ],
    org: '野战分类场 · 收容处置组 · 重伤救治组 · 手术组',
  },
  {
    id: 'e3',
    level: 'Ⅲ',
    name: '专科治疗',
    time: '专科治疗',
    span: '消除危害·恢复功能',
    scope: '专科治疗基本技术范围：野战专科救治与确定性专科治疗',
    scopeIntro: '专科治疗基本技术范围：',
    scopeSections: [
      {
        title: '（一）野战专科救治',
        text: '专科急救手术（脑、胸、腹、四肢、脊柱、颌面口腔、眼等部位，含开颅探查、颅内血肿/异物清除、硬脑膜修补、颌骨固定、鼻骨复位、眼内异物取出、食道支气管修补、心大血管肺修补、腹腔脏器修补、脊柱骨折复位、硬脊膜修补缝合、外周血管桥接修补、神经吻合等）；重症监护与复苏（休克复苏、重要脏器功能监测及支持、战伤并发症防治）；对留治伤员开展部分确定性外科治疗。',
      },
      {
        title: '（二）确定性专科治疗',
        text: '全面检查与确定性诊断；系统性治疗（脑、胸、腹、脊椎、四肢、颌面口腔、眼耳鼻等专科治疗）；确定性专科手术（确定性截肢、断肢断指再植、眼球摘除、血管修复、外周神经修复、颅脑彻底清创、胸腔腹腔脏器修复等）；并发症防治（全面评估与综合治疗，血透、辅助通气及心肺脑复苏等）；继续全面抗休克和全身性抗感染；功能恢复性手术（关节挛缩整形、关节内手术、颅骨缺损修复、颌面部整形等）；对核、化学武器损伤伤员进行确定性治疗。',
      },
    ],
    org: '手术组 · 野战医疗所 · 后方医院',
  },
  {
    id: 'e4',
    level: 'Ⅳ',
    name: '康复治疗',
    time: '康复治疗',
    span: '生理心理恢复',
    scope: '康复治疗基本技术范围：功能测定、物理治疗、功能训练等',
    scopeIntro: '康复治疗基本技术范围：',
    scopeSections: [
      {
        title: '（一）功能测定',
        text: '开展感觉功能、运动功能、认知功能、作业及语言功能、功能独立性及精神、心理与心肺功能等检测与评估。',
      },
      {
        title: '（二）物理治疗',
        text: '开展以功能恢复为主的运动疗法和电疗、光疗、声疗、水疗、冷（冰）疗等。',
      },
      {
        title: '（三）功能训练',
        text: '开展运动和感觉、感知、认知功能训练，手功能训练，日常生活活动能力训练等功能恢复性训练。',
      },
      {
        title: '（四）言语治疗与训练',
        text: '对失语或言语障碍患者开展常用言语交流治疗与训练。',
      },
      {
        title: '（五）心理治疗',
        text: '开展心理疏导、诱导与指导性治疗及药物治疗。',
      },
      {
        title: '（六）中医治疗',
        text: '开展针灸、推拿、按摩及中药、熏药治疗等。',
      },
      {
        title: '（七）康复工程',
        text: '假肢、矫形器、义眼、助听器等义具方案确定及装配，开展义具装配后的功能训练。',
      },
    ],
    org: '康复单元 · 后方医院康复科',
  },
];

// 案例场景仅映射至Ⅰ战现场急救 / Ⅱ早期救治（不含专科治疗、康复治疗）
const SCENE_ECHELON = {
  point_of_injury: 'e1',
  field_triage: 'e2',
  decon: 'e2',
  reception: 'e2',
  severe_treatment: 'e2',
  surgery: 'e2',
};

const stageOrderOfCase = (caseId = DEFAULT_DEMO_CASE_ID, opts = {}) => {
  if (opts.stageOrder?.length) return [...opts.stageOrder];
  const c = getDemoCase(caseId);
  return c?.stageOrder?.length ? [...c.stageOrder] : SCENES.map((s) => s.id);
};

/** 当前场景所属救治分级（案例场景仅归入Ⅰ / Ⅱ）。 */
const echelonOfScene = (sceneId) => SCENE_ECHELON[baseSceneId(sceneId)] || 'e2';

const isPostOpScene = (sceneId, caseId, opts = {}) => {
  const base = baseSceneId(sceneId);
  if (base === 'surgery') return false;
  const order = opts.stageOrder || stageOrderOfCase(caseId);
  const idx = order.indexOf(sceneId);
  if (idx > 0 && order.slice(0, idx).some((id) => baseSceneId(id) === 'surgery')) return true;
  const historyScenes = opts.historyScenes || [];
  if (!historyScenes.length) return false;
  const hist = new Set(historyScenes.map((id) => baseSceneId(id)));
  return hist.has('surgery') && (base === 'severe_treatment' || sceneVisitIndex(sceneId) > 1);
};

const levelOfScene = (sid, caseId, opts) => (
  CARE_ECHELONS.find((e) => e.id === echelonOfScene(sid, caseId, opts))?.level || ''
);

/** 构造场景 Tab / 下拉所需的展示对象（支持回转节点 id；术后节点 tab 名仍为原场景名） */
const sceneNavItem = (sceneId, caseId, opts = {}) => {
  const base = baseSceneId(sceneId);
  const meta = SCENES.find((s) => s.id === base);
  if (!meta) return null;
  const sample = (caseId || opts.getSample)
    ? (opts.getSample ? opts.getSample(sceneId) : stageSample(sceneId, caseId))
    : null;
  const visit = sample?.visit || sceneVisitIndex(sceneId);
  const echelonId = echelonOfScene(sceneId, caseId, opts);
  const isPostOp = isPostOpScene(sceneId, caseId, opts);
  const isReturn = visit > 1;
  // tab 始终用场景本名（重伤救治组），不改成「·术后监护」；阶梯归属由 echelonId 表达
  const label = (sample?.stageLabel || meta.label || '')
    .replace(/（术后回转）/g, '')
    .replace(/·术后监护/g, '')
    .trim() || meta.label;
  return {
    id: sceneId,
    baseId: base,
    label,
    desc: isPostOp
      ? `手术后转入${meta.label}，属Ⅱ级早期救治（休克复苏监护）`
      : (isReturn ? `再次进入${meta.label}` : meta.desc),
    visit,
    isReturn,
    isPostOp,
    echelonId,
    icon: SCENE_ICONS[base],
    hint: isPostOp
      ? `本阶段场景为${meta.label}；术后回转仍属「Ⅱ 早期救治」之休克复苏监护`
      : (isReturn
        ? `再次进入${meta.label}继续处置`
        : SCENE_STAGE_HINTS[base]),
  };
};

const scenesForCase = (caseId, {
  mockMode = true, historyScenes = [], stageOrder, getSample,
} = {}) => {
  const opts = { historyScenes, stageOrder, getSample };
  if (!mockMode) {
    const ids = SCENES.map((s) => s.id);
    // 把已走过的回转节点（如 severe_treatment#2）也放进可选列表
    historyScenes.forEach((id) => {
      if (id && !ids.includes(id)) ids.push(id);
    });
    return ids.map((id) => sceneNavItem(id, undefined, opts)).filter(Boolean);
  }
  const order = stageOrder || stageOrderOfCase(caseId);
  return order
    .map((id) => sceneNavItem(id, caseId || 'eval', opts))
    .filter(Boolean);
};

const descOfScene = (sid, caseId = DEFAULT_DEMO_CASE_ID) => stageSample(sid, caseId)?.description || '';
const DEFAULT_DESC = descOfScene('point_of_injury', DEFAULT_DEMO_CASE_ID);

// 情况描述以 【标签】 分节存储于同一字符串（对话框内直接编辑全文）
// Rubric 评分维度标签（与 v3 六维一致）
// 主模态：创面照片（与真实数据 wound_stage_eval 一致，单张创面图为核心判读依据）；
// 心电图 / DR 为可选扩展输入（本数据集未含，演示不参与分析）。
const MODALITIES = [
  { key: 'injury', field: 'injury_image', label: '创面照片', uploadLabel: '创面图片', hint: '战创伤创面图', core: true },
  { key: 'ecg', field: 'ecg_image', label: '心电图', uploadLabel: '心电图 ECG', hint: '可选扩展' },
  { key: 'xray', field: 'xray_image', label: 'X光', uploadLabel: 'X光', hint: '可选扩展' },
  { key: 'ct', field: 'ct_image', label: 'CT', uploadLabel: 'CT', hint: '可选扩展' },
  { key: 'other', field: 'other_image', label: '其他', uploadLabel: '其他', hint: '其他影像' },
];

// 模态在证据链中的强调色
const MODAL_COLOR = { injury: '#0e9e9e', ecg: 'var(--brand)', xray: '#1a7fd0', ct: '#7a5cff', other: '#8a7d6c' };

// 演示影像：按当前案例 + 场景读取 stages[scene].image(s) / imageKey
/** 当前场景某模态的全部演示图（CT 等多张时完整返回） */
const mockImagesFor = (key, sid, caseId = DEFAULT_DEMO_CASE_ID) => {
  const sample = stageSample(sid, caseId);
  if (!sample) return [];
  const imageKey = sample.imageKey || 'injury';
  if (imageKey !== key) return [];
  const list = Array.isArray(sample.images) ? sample.images.filter(Boolean) : [];
  if (list.length) return list;
  return sample.image ? [sample.image] : [];
};
const mockThumbFor = (key, sid, caseId = DEFAULT_DEMO_CASE_ID) => {
  const imgs = mockImagesFor(key, sid, caseId);
  return imgs[0] || '';
};
const mockModalKeyForScene = (sid, caseId = DEFAULT_DEMO_CASE_ID) => {
  const sample = stageSample(sid, caseId);
  if (!sample) return null;
  if (Array.isArray(sample.images) && sample.images.length) return sample.imageKey || 'injury';
  if (!sample.image) return null;
  return sample.imageKey || 'injury';
};
const hasInputImage = (item) => !!(
  item?.file
  || item?.isMock
  || item?.preview
  || (item?.previews?.length && item.previews.some(Boolean))
);

// 分诊伤标映射（红/黄/绿/黑，来自真实输出的「N色伤标」）
const TRIAGE = {
  red: { label: '红色', en: 'Immediate', zh: '紧急救治', action: '优先后送', priority: '紧急救治 · 优先后送', color: '#e5484d' },
  yellow: { label: '黄色', en: 'Delayed', zh: '延期救治', action: '次优先后送', priority: '优先救治', color: '#e8973a' },
  green: { label: '绿色', en: 'Minor', zh: '轻伤救治', action: '常规后送', priority: '常规救治', color: '#2faa5d' },
  black: { label: '黑色', en: 'Expectant', zh: '期待治疗', action: '期待治疗', priority: '期待治疗', color: '#6b7280' },
};
const VIEW_NAV = [
  { id: 'briefing_demo', label: '救治研判', hint: '案例选择 · 场景研判 · 历史处置记录', icon: '◆' },
];

/** 系统品牌名（侧栏） */
const SYSTEM_NAME = '九格创伤辅助救治助手';
const SYSTEM_TAGLINE = '创伤辅助救治';

/** 顶栏标题随当前视图切换 */
const PAGE_VIEW_META = {
  briefing_demo: {
    title: '创伤救治研判',
    subtitle: '案例选择 · 分级场景切换 · 多模态分析 · 历史处置记录',
  },
};
const SCENE_ICONS = {
  point_of_injury: '救',
  field_triage: '检',
  decon: '消',
  reception: '收',
  severe_treatment: '重',
  surgery: '术',
};

// 演示 Mock：按 DEMO_CASES 动态回放（见 warTraumaMockData.js）

export const THEME_OPTIONS = [
  { id: 'military', label: '军绿', short: '◐' },
  { id: 'field', label: '战地', short: '◒' },
  { id: 'dark', label: '指挥台', short: '◑' },
];

export const DEFAULT_THEME = 'military';
export const THEME_STORAGE_KEY = 'wt-theme:v1';

export {
  API_BASE,
  DEMO_CASES,
  DEMO_CASE_BY_ID,
  DEFAULT_DEMO_CASE_ID,
  getDemoCase,
  stageSample,
  stageOrderOfCase,
  baseSceneId,
  sceneVisitIndex,
  sceneNavItem,
  scenesForCase,
  SCENES,
  SCENE_STAGE_HINTS,
  SCENE_TIP_LEFT_IDS,
  CARE_ECHELONS,
  SCENE_ECHELON,
  echelonOfScene,
  levelOfScene,
  descOfScene,
  DEFAULT_DESC,
  MODALITIES,
  MODAL_COLOR,
    mockImagesFor,
  mockThumbFor,
  mockModalKeyForScene,
  hasInputImage,
  TRIAGE,
  VIEW_NAV,
  SYSTEM_NAME,
  SYSTEM_TAGLINE,
  PAGE_VIEW_META,
  SCENE_ICONS,
};
