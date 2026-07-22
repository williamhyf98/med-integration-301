import { inputsFromScene } from '../hooks/useEvalCompareData';
import {
  baseSceneId,
  sceneVisitIndex,
} from './constants';
import { parseDest, parseTriageKey } from './utils';

export const DEFAULT_EVAL_CASE_ID = 'wse_0820';

const CASE_MODALITY_LABEL = { 创面图: '创面图片' };

function formatCaseModalities(mods) {
  return (mods || []).map((m) => CASE_MODALITY_LABEL[m] || m).join('、');
}

export function evalCaseOptionLabel(c) {
  if (!c) return '';
  const title = c.shortTitle || c.title || c.id || '';
  const mods = c.imageModalities || [];
  if (mods.length) return `${title}（${formatCaseModalities(mods)}）`;
  if (c.displayTitle) {
    return c.displayTitle.replace(/创面图/g, '创面图片');
  }
  return title;
}

/** 保存/展示历史记录时使用的案例标题（与案例下拉一致） */
export function briefingCaseTitle(c) {
  return evalCaseOptionLabel(c) || c?.shortTitle || c?.title || c?.id || '';
}

/** 历史列表展示：优先用索引中的标准案例名 */
export function resolveHistoryCaseTitle(rec, evalCases = [], evalBundle = null) {
  const c = evalCases.find((x) => x.id === rec.case_id)
    || (evalBundle?.id === rec.case_id ? evalBundle : null);
  if (c) return briefingCaseTitle(c);
  const raw = rec.case_title || '';
  if (raw.endsWith('案例')) return raw.slice(0, -2);
  return raw || rec.case_id || '';
}

/** 将 compare_eval bundle 场景转为救治研判 stageSample 形状 */
export function stageSampleFromBundle(bundle, stageKey) {
  const st = bundle?.stages?.[stageKey];
  if (!st) return null;

  const items = st.images?.items || {};
  const primaryKey = st.images?.primaryKey || Object.keys(items)[0] || 'injury';
  const primaryVal = items[primaryKey];
  const primaryList = Array.isArray(primaryVal)
    ? primaryVal.filter(Boolean)
    : (primaryVal ? [primaryVal] : []);

  const referenceGt = st.referenceGt || '';
  const modelOutput = st.models?.jiuge?.output || '';
  const output = modelOutput || referenceGt;
  const triageSource = referenceGt || output;

  return {
    description: st.description || '',
    output,
    stageLabel: st.stageLabel || '',
    visit: sceneVisitIndex(stageKey),
    sceneType: st.stageType || baseSceneId(stageKey),
    imageKey: primaryKey,
    image: primaryList[0] || '',
    images: primaryList,
    imageItems: items,
    v2Id: st.v2Id || '',
    labels: st.labels || bundle?.labels || null,
    rescueStageClassification: st.rescue_stage_classification || null,
    triage: parseTriageKey(triageSource) || null,
    dest: parseDest(triageSource) || parseDest(output) || '',
  };
}

export function stageOrderFromBundle(bundle) {
  return bundle?.stageOrder?.length ? [...bundle.stageOrder] : [];
}

export function mockImagesFromBundle(bundle, stageKey, modalKey) {
  const items = bundle?.stages?.[stageKey]?.images?.items || {};
  const val = items[modalKey];
  if (!val) return [];
  return Array.isArray(val) ? val.filter(Boolean) : [val];
}

export function mockThumbFromBundle(bundle, stageKey, modalKey) {
  const imgs = mockImagesFromBundle(bundle, stageKey, modalKey);
  return imgs[0] || '';
}

export function mockModalKeysFromBundle(bundle, stageKey) {
  const items = bundle?.stages?.[stageKey]?.images?.items || {};
  return Object.keys(items).filter((k) => {
    const v = items[k];
    return Array.isArray(v) ? v.some(Boolean) : !!v;
  });
}

export function descFromBundle(bundle, stageKey) {
  return stageSampleFromBundle(bundle, stageKey)?.description || '';
}

/** 退出演示模式时保留场景影像：不含 isMock，避免 useMockInputs 清空 */
export function liveInputsFromBundleStage(bundle, stageKey) {
  const st = bundle?.stages?.[stageKey];
  if (!st) return { inputs: {}, uploadOrder: [] };
  const { inputs, uploadOrder } = inputsFromScene(st);
  const nextInputs = {};
  Object.entries(inputs).forEach(([k, v]) => {
    const previews = v.previews?.length ? v.previews : (v.preview ? [v.preview] : []);
    if (!previews.length) return;
    nextInputs[k] = previews.length > 1
      ? { preview: previews[0], previews }
      : { preview: previews[0] };
  });
  return { inputs: nextInputs, uploadOrder: uploadOrder.filter((k) => nextInputs[k]) };
}

export function evalCaseOpts(bundle) {
  if (!bundle) return {};
  return {
    stageOrder: stageOrderFromBundle(bundle),
    getSample: (sceneId) => stageSampleFromBundle(bundle, sceneId),
  };
}
