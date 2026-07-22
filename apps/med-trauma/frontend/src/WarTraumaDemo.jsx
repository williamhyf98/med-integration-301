import React, {
  useCallback, useEffect, useLayoutEffect, useMemo, useRef, useState,
} from 'react';
import ReactMarkdown from 'react-markdown';
import {
  BrandLogoButton,
  LOGO_FRAME_SHADOW,
  LOGO_FRAME_SHADOW_SM,
  LOGO_VARIANTS,
  THEME_TO_LOGO,
} from './components/BrandLogo';
import GalleryImageSlot from './components/GalleryImageSlot';
import { ZoomableImage } from './components/ImageLightbox';
import CompareReportView from './components/CompareReportView';
import RoundArchive from './components/RoundArchive';
import Section from './components/Section';
import useMockInputs from './hooks/useMockInputs';
import useMorphTransition, { prefersReducedMotion } from './hooks/useMorphTransition';
import useBriefingEvalBundle from './hooks/useBriefingEvalBundle';
import useToast from './hooks/useToast';
import useThemePreference from './hooks/useThemePreference';
import useViewport from './hooks/useViewport';
import useViewRoute from './hooks/useViewRoute';
import useWarTraumaAnalysis from './hooks/useWarTraumaAnalysis';
import {
  API_BASE,
  CARE_ECHELONS,
  MODALITIES,
  MODAL_COLOR,
  PAGE_VIEW_META,
  SCENES,
  SCENE_ICONS,
  SCENE_STAGE_HINTS,
  SCENE_TIP_LEFT_IDS,
  SYSTEM_NAME,
  SYSTEM_TAGLINE,
  THEME_OPTIONS,
  TRIAGE,
  VIEW_NAV,
  baseSceneId,
  hasInputImage,
  levelOfScene,
  mockThumbFor,
  scenesForCase,
  sceneNavItem,
} from './warTrauma/constants';
import {
  DEFAULT_EVAL_CASE_ID,
  descFromBundle,
  evalCaseOptionLabel,
  evalCaseOpts as evalBriefingOpts,
  mockThumbFromBundle,
} from './warTrauma/compareEvalBriefing';
import { isBriefingDemoView } from './warTrauma/viewRoute';
import {
  CASE_DEMO_HISTORY_VIEW,
  cloneBriefingInputs,
  historyReturnLabel,
  historySourceViewForPhase,
} from './warTrauma/briefingRoundHistory';
import {
  briefingImageResultId,
  briefingImageSources,
  makeBriefingInputsLive,
  putBriefingInputImage,
  removeBriefingInputImage,
} from './warTrauma/briefingImageAnalysis';
import { LINE, S } from './warTrauma/themeStyles';
import {
  REMARK_PLUGINS,
  extractBriefingKeyPoints,
  fileToDataUrl,
  sectionByNo,
} from './warTrauma/utils';

const BRIEFING_TRANSITION_MS = 420;
const DEFAULT_ANALYSIS_MODEL = 'G9-V-Med';

function pickDefaultAnalysisModel(models, serverDefault) {
  const names = (models || []).map((m) => m.name);
  if (names.includes(DEFAULT_ANALYSIS_MODEL)) return DEFAULT_ANALYSIS_MODEL;
  if (serverDefault && names.includes(serverDefault)) return serverDefault;
  return names[0] || '';
}

function renderFlowScope(echelon) {
  if (echelon.scopeSections?.length) {
    return (
      <div style={S.flowScope}>
        {echelon.scopeIntro ? <div style={S.flowScopeIntro}>{echelon.scopeIntro}</div> : null}
        {echelon.scopeSections.map((section) => (
          <div key={section.title} style={S.flowScopeSection}>
            <div style={S.flowScopeSectionTitle}>{section.title}</div>
            <div>{section.text}</div>
          </div>
        ))}
      </div>
    );
  }
  return <div style={S.flowScope}>{echelon.scope}</div>;
}

export default function WarTraumaDemo({ onExit }) {
  const [scene, setScene] = useState('point_of_injury');
  const [mockMode, setMockMode] = useState(false);
  const [demoCaseId, setDemoCaseId] = useState(DEFAULT_EVAL_CASE_ID);
  const [description, setDescription] = useState('');
  const [patientName, setPatientName] = useState('');
  const [inputs, setInputs] = useState({}); // key -> { file, preview }
  const [models, setModels] = useState([]);
  const [model, setModel] = useState(DEFAULT_ANALYSIS_MODEL);

  const [inputCollapsed, setInputCollapsed] = useState(false);
  const [flowCollapsed, setFlowCollapsed] = useState(true);
  const [descEditing, setDescEditing] = useState(false);
  const [uploadTargetKey, setUploadTargetKey] = useState('injury');
  const [uploadReplaceIndex, setUploadReplaceIndex] = useState(null);
  const [uploadOrder, setUploadOrder] = useState([]);
  const [hoveredSceneTab, setHoveredSceneTab] = useState(null);
  const [sceneTipAnchor, setSceneTipAnchor] = useState(null);
  const descEditRef = useRef(null);
  const uploadFileRef = useRef(null);
  const sceneTipTimerRef = useRef(null);
  const sceneTipHoverRef = useRef(null);
  const sceneTabsRailRef = useRef(null);
  const demoEditGuardRef = useRef(false);
  const userTextEditedRef = useRef(false);
  const sidebarAutoCollapsedRef = useRef(
    typeof window !== 'undefined' && window.innerWidth < 1240,
  );
  const prevViewportRef = useRef({
    compact: typeof window !== 'undefined' && window.innerWidth < 1240,
    mobile: typeof window !== 'undefined' && window.innerWidth < 920,
  });
  const [sceneUseSelectRail, setSceneUseSelectRail] = useState(false);
  const [logoPick, setLogoPick] = useState(null);
  const [sidebarOpen, setSidebarOpen] = useState(() => {
    if (typeof window === 'undefined') return true;
    return window.innerWidth >= 1240;
  });
  const [mockInputEpoch, setMockInputEpoch] = useState(0);
  const [activeDemoHistoryRoundId, setActiveDemoHistoryRoundId] = useState(null);
  const [demoHistoryDraftDirty, setDemoHistoryDraftDirty] = useState(false);
  const [historyDiscardIntent, setHistoryDiscardIntent] = useState(null);
  const demoViewSnapshotsRef = useRef({});
  const demoHistoryOriginRef = useRef(null);
  const pendingHistoryActionRef = useRef(null);

  const [theme, setTheme] = useThemePreference();
  const viewport = useViewport();
  const morph = useMorphTransition();
  const [viewMode, selectView] = useViewRoute();
  const isBriefingDemo = isBriefingDemoView(viewMode);
  const isBriefingShell = isBriefingDemo;
  const isCaseDemoHistoryView = viewMode === CASE_DEMO_HISTORY_VIEW;
  const isDemoHistoryRoundOpen = isCaseDemoHistoryView && activeDemoHistoryRoundId != null;
  const briefingNavMeta = VIEW_NAV.find((v) => v.id === viewMode)
    || VIEW_NAV.find((v) => v.id === 'briefing_demo');
  const {
    cases: evalCases,
    defaultCaseId: evalDefaultCaseId,
    bundle: evalBundle,
    loading: evalDataLoading,
  } = useBriefingEvalBundle(isBriefingShell, isBriefingShell ? demoCaseId : null);
  const lastEvalCaseRef = useRef(null);

  const markDemoHistoryDraftDirty = useCallback(() => {
    if (isDemoHistoryRoundOpen) setDemoHistoryDraftDirty(true);
  }, [isDemoHistoryRoundOpen]);

  useMockInputs(mockMode, scene, setInputs, setUploadOrder, demoCaseId, isBriefingShell ? evalBundle : null, mockInputEpoch);

  useEffect(() => {
    if (!mockMode || !isBriefingShell) return;
    if (evalBundle?.id === demoCaseId) {
      setDescription(descFromBundle(evalBundle, scene));
    }
  }, [scene, mockMode, demoCaseId, isBriefingShell, evalBundle]);

  useEffect(() => {
    if (!mockMode || !isBriefingShell || !evalBundle || evalBundle.id !== demoCaseId) return;
    if (lastEvalCaseRef.current === demoCaseId) return;
    lastEvalCaseRef.current = demoCaseId;
    const firstScene = evalBundle.stageOrder?.[0] || 'point_of_injury';
    setScene(firstScene);
    setDescription(descFromBundle(evalBundle, firstScene));
    setUploadOrder([]);
    setDescEditing(false);
  }, [isBriefingShell, evalBundle, demoCaseId]);

  useEffect(() => {
    if (!isBriefingShell || !evalDefaultCaseId || !evalCases.length) return;
    const inList = evalCases.some((c) => c.id === demoCaseId);
    if (!inList) {
      lastEvalCaseRef.current = null;
      setDemoCaseId(evalDefaultCaseId);
    }
  }, [isBriefingShell, evalDefaultCaseId, evalCases, demoCaseId]);

  const activeDemoCase = useMemo(
    () => evalCases.find((c) => c.id === demoCaseId) || evalBundle,
    [demoCaseId, evalCases, evalBundle],
  );

  const leaveDemoMode = useCallback((opts = {}) => {
    if (demoEditGuardRef.current) return;
    demoEditGuardRef.current = true;
    const nextInputs = makeBriefingInputsLive(inputs);
    const nextOrder = uploadOrder.filter((key) => nextInputs[key]);
    setMockMode(false);
    setScene(opts.scene ?? scene);
    setDescription(opts.description ?? description);
    setInputs(nextInputs);
    setUploadOrder(nextOrder);
    window.setTimeout(() => { demoEditGuardRef.current = false; }, 0);
  }, [
    scene,
    description,
    inputs,
    uploadOrder,
    setScene,
  ]);

  const exitDemoOnUserEdit = useCallback(() => {
    if (!mockMode || demoEditGuardRef.current) return;
    leaveDemoMode();
  }, [mockMode, leaveDemoMode]);

  const setDescriptionSafe = useCallback((next) => {
    setDescription(next);
    markDemoHistoryDraftDirty();
    if (mockMode && evalBundle?.id === demoCaseId) {
      const base = descFromBundle(evalBundle, scene);
      if (next !== base) {
        userTextEditedRef.current = true;
        leaveDemoMode({ description: next });
      }
    } else if (!mockMode) {
      userTextEditedRef.current = true;
    }
  }, [mockMode, evalBundle, demoCaseId, scene, leaveDemoMode, markDemoHistoryDraftDirty]);

  const { toast, showToast } = useToast();

  const handleDemoHistoryRoundOverwrite = useCallback((roundId) => {
    setActiveDemoHistoryRoundId(roundId);
    setDemoHistoryDraftDirty(false);
    showToast('历史场景分析已更新', 'success');
  }, [showToast]);

  const applyDemoCase = useCallback((caseId) => {
    const c = evalCases.find((x) => x.id === caseId);
    if (!c) return;
    demoEditGuardRef.current = true;
    lastEvalCaseRef.current = null;
    setDemoCaseId(c.id);
    setDescEditing(false);
    setMockInputEpoch((n) => n + 1);
    window.setTimeout(() => { demoEditGuardRef.current = false; }, 0);
  }, [evalCases]);

  const toggleMockMode = useCallback((enabled) => {
    if (enabled) {
      demoEditGuardRef.current = true;
      userTextEditedRef.current = false;
      setMockMode(true);
      const caseId = demoCaseId || evalDefaultCaseId || DEFAULT_EVAL_CASE_ID;
      lastEvalCaseRef.current = null;
      setDemoCaseId(caseId);
      setMockInputEpoch((n) => n + 1);
      if (evalBundle?.id === caseId) {
        const first = evalBundle.stageOrder?.[0] || 'point_of_injury';
        setScene(first);
        setDescription(descFromBundle(evalBundle, first));
      }
      window.setTimeout(() => { demoEditGuardRef.current = false; }, 0);
      return;
    }
    leaveDemoMode();
  }, [
    demoCaseId,
    evalDefaultCaseId,
    evalBundle,
    setScene,
    leaveDemoMode,
  ]);

  const {
    phase,
    modalityResults,
    assessment,
    reportText,
    finishedAt,
    errorMsg,
    processCollapsed,
    setProcessCollapsed,
    reportExpanded,
    setReportExpanded,
    decisionRevealed,
    decisionSummaryStreaming,
    decisionSummaryText,
    rounds,
    canRun,
    sceneHasAttachedImage,
    sections,
    triageKey,
    dest,
    evidenceRows,
    analysisRows,
    fusionText,
    sceneLabel,
    displaySceneLabel,
    resultDescription,
    nextSceneLabel,
    isLastScene,
    isChainEnd,
    passedEchelons,
    activeEchelonId,
    historyScenes,
    currentRef,
    handleAnalyze,
    handleStop,
    handleNextScene,
    handleNewCase,
    prepareNewBriefing,
    resetSceneWorkbench,
    exportAnalysisSnapshot,
    importAnalysisSnapshot,
    exportWorkbenchSnapshot,
    importWorkbenchSnapshot,
    statusText,
    statusColor,
  } = useWarTraumaAnalysis({
    scene,
    setScene,
    mockMode,
    demoCaseId,
    description,
    inputs,
    uploadOrder,
    model,
    setInputCollapsed,
    setFlowCollapsed,
    setDescEditing,
    evalBundle: isBriefingShell ? evalBundle : null,
    viewMode,
    onRoundOverwrite: handleDemoHistoryRoundOverwrite,
  });

  const handleSceneSelect = useCallback((nextScene) => {
    if (nextScene === scene) return;
    setScene(nextScene);
    // 案例演示等：切场景只换输入素材，保留已生成结果直至「重新分析」
    if (mockMode && evalBundle?.id === demoCaseId) {
      setDescription(descFromBundle(evalBundle, nextScene));
      setMockInputEpoch((n) => n + 1);
    }
  }, [
    scene,
    setScene,
    mockMode,
    evalBundle,
    demoCaseId,
  ]);

  const initDemoView = useCallback(() => {
    setMockMode(true);
    prepareNewBriefing();
    lastEvalCaseRef.current = null;
    demoEditGuardRef.current = true;
    const first = evalBundle?.stageOrder?.[0] || 'point_of_injury';
    setScene(first);
    setDescription(evalBundle ? descFromBundle(evalBundle, first) : '');
    setPatientName('');
    setInputs({});
    setUploadOrder([]);
    setDescEditing(false);
    setInputCollapsed(false);
    setFlowCollapsed(true);
    setMockInputEpoch((n) => n + 1);
    window.setTimeout(() => { demoEditGuardRef.current = false; }, 0);
  }, [prepareNewBriefing, evalBundle, setScene]);

  const captureDemoViewSnapshot = useCallback(() => ({
    scene,
    mockMode,
    demoCaseId,
    description,
    patientName,
    inputs,
    uploadOrder,
    inputCollapsed,
    flowCollapsed,
    descEditing,
    mockInputEpoch,
    analysis: exportAnalysisSnapshot(),
  }), [
    scene,
    mockMode,
    demoCaseId,
    description,
    patientName,
    inputs,
    uploadOrder,
    inputCollapsed,
    flowCollapsed,
    descEditing,
    mockInputEpoch,
    exportAnalysisSnapshot,
  ]);

  const restoreDemoViewSnapshot = useCallback((snap) => {
    if (!snap) return false;
    demoEditGuardRef.current = true;
    setScene(snap.scene);
    setMockMode(!!snap.mockMode);
    setDemoCaseId(snap.demoCaseId);
    setDescription(snap.description || '');
    setPatientName(snap.patientName || '');
    setInputs(snap.inputs || {});
    setUploadOrder(Array.isArray(snap.uploadOrder) ? snap.uploadOrder : []);
    setInputCollapsed(!!snap.inputCollapsed);
    setFlowCollapsed(!!snap.flowCollapsed);
    setDescEditing(!!snap.descEditing);
    setMockInputEpoch(typeof snap.mockInputEpoch === 'number' ? snap.mockInputEpoch : 0);
    importAnalysisSnapshot(snap.analysis);
    window.setTimeout(() => { demoEditGuardRef.current = false; }, 0);
    return true;
  }, [setScene, importAnalysisSnapshot]);

  const captureDemoHistoryOrigin = useCallback(() => ({
    sourceView: historySourceViewForPhase(phase),
    scene,
    mockMode,
    demoCaseId,
    description,
    patientName,
    inputs: cloneBriefingInputs(inputs),
    uploadOrder: [...uploadOrder],
    model,
    inputCollapsed,
    flowCollapsed,
    descEditing,
    mockInputEpoch,
    userTextEdited: userTextEditedRef.current,
    analysis: exportWorkbenchSnapshot(),
  }), [
    phase,
    scene,
    mockMode,
    demoCaseId,
    description,
    patientName,
    inputs,
    uploadOrder,
    model,
    inputCollapsed,
    flowCollapsed,
    descEditing,
    mockInputEpoch,
    exportWorkbenchSnapshot,
  ]);

  const restoreDemoHistoryOrigin = useCallback((origin) => {
    if (!origin) return;
    demoEditGuardRef.current = true;
    setScene(origin.scene);
    setMockMode(!!origin.mockMode);
    setDemoCaseId(origin.demoCaseId);
    setDescription(origin.description || '');
    setPatientName(origin.patientName || '');
    setInputs(cloneBriefingInputs(origin.inputs));
    setUploadOrder(Array.isArray(origin.uploadOrder) ? [...origin.uploadOrder] : []);
    setModel(origin.model || DEFAULT_ANALYSIS_MODEL);
    setInputCollapsed(!!origin.inputCollapsed);
    setFlowCollapsed(!!origin.flowCollapsed);
    setDescEditing(!!origin.descEditing);
    setMockInputEpoch(typeof origin.mockInputEpoch === 'number' ? origin.mockInputEpoch : 0);
    userTextEditedRef.current = !!origin.userTextEdited;
    importWorkbenchSnapshot(origin.analysis);
    window.setTimeout(() => { demoEditGuardRef.current = false; }, 0);
  }, [setScene, importWorkbenchSnapshot]);

  const prevViewModeRef = useRef(null);
  useEffect(() => {
    const prev = prevViewModeRef.current;
    prevViewModeRef.current = viewMode;

    if (prev && isBriefingDemoView(prev) && prev !== viewMode) {
      demoViewSnapshotsRef.current[prev] = captureDemoViewSnapshot();
    }

    if (isBriefingDemoView(viewMode) && prev !== viewMode) {
      const snap = demoViewSnapshotsRef.current[viewMode];
      if (!restoreDemoViewSnapshot(snap)) {
        initDemoView();
      }
      return;
    }

  }, [
    viewMode,
    captureDemoViewSnapshot,
    restoreDemoViewSnapshot,
    initDemoView,
  ]);

  const briefingEchelonOpts = useMemo(() => ({
    historyScenes,
    ...(isBriefingShell && evalBundle?.id === demoCaseId ? evalBriefingOpts(evalBundle) : {}),
  }), [historyScenes, isBriefingShell, evalBundle, demoCaseId]);

  const resolveMockThumb = (key, sid) => (
    isBriefingShell && evalBundle?.id === demoCaseId
      ? mockThumbFromBundle(evalBundle, sid, key)
      : mockThumbFor(key, sid, demoCaseId)
  );

  const demoSceneList = useMemo(() => scenesForCase(demoCaseId, {
    mockMode,
    historyScenes,
    ...(isBriefingShell && evalBundle?.id === demoCaseId ? evalBriefingOpts(evalBundle) : {}),
  }), [mockMode, demoCaseId, historyScenes, isBriefingShell, evalBundle]);

  const logoVariant = (logoPick?.theme === theme ? logoPick.variant : null)
    ?? THEME_TO_LOGO[theme]
    ?? 'clinical';
  const cycleLogoVariant = useCallback(() => {
    setLogoPick((prev) => {
      const current = (prev?.theme === theme ? prev.variant : null)
        ?? THEME_TO_LOGO[theme]
        ?? 'clinical';
      const i = LOGO_VARIANTS.indexOf(current);
      return { theme, variant: LOGO_VARIANTS[(i + 1) % LOGO_VARIANTS.length] };
    });
  }, [theme]);

  useEffect(() => {
    if (mockMode) return undefined;
    const controller = new AbortController();
    fetch(`${API_BASE}/models`, { signal: controller.signal })
      .then((r) => r.json())
      .then((d) => {
        setModels(d.models || []);
        setModel(pickDefaultAnalysisModel(d.models, d.default_model));
      })
      .catch(() => {});
    fetch(`${API_BASE}/llm/ping`, { signal: controller.signal })
      .then((r) => r.json())
      .then((d) => {
        if (!d.ok) {
          const msg = d.error || 'G9-V-Med 暂不可用，请检查 backend/.env 中的 VLLM_G9V_BASE_URL / VLLM_G9V_MODEL';
          const isConfigHint = /VLLM_G9V|vLLM|连接|ECONNREFUSED/i.test(msg);
          showToast(msg, isConfigHint ? 'info' : 'error');
        }
      })
      .catch(() => {
        showToast('无法连接模型服务，请确认 backend 已启动', 'error');
      });
    return () => controller.abort();
  }, [mockMode, showToast]);

  const pageMeta = PAGE_VIEW_META[viewMode] || PAGE_VIEW_META.briefing_demo;
  const [isBriefingExiting, setIsBriefingExiting] = useState(false);
  const [isBriefingEntering, setIsBriefingEntering] = useState(false);
  const briefingTransitionTimerRef = useRef(null);

  const hasAnyImage = useMemo(() => MODALITIES.some((m) => hasInputImage(inputs[m.key])), [inputs]);

  useEffect(() => {
    if (descEditing && descEditRef.current) descEditRef.current.focus();
  }, [descEditing]);

  useEffect(() => () => {
    if (sceneTipTimerRef.current) clearTimeout(sceneTipTimerRef.current);
  }, []);

  const onPickFile = async (key, file, imageIndex = null) => {
    if (!file) return;
    markDemoHistoryDraftDirty();
    exitDemoOnUserEdit();
    const preview = await fileToDataUrl(file);
    setInputs((prev) => ({
      ...prev,
      [key]: putBriefingInputImage(prev[key], { file, preview, imageIndex }),
    }));
    setUploadOrder((prev) => (prev.includes(key) ? prev : [...prev, key]));
  };

  const clearFile = (key, imageIndex) => {
    markDemoHistoryDraftDirty();
    exitDemoOnUserEdit();
    setInputs((prev) => {
      const next = { ...prev };
      const updated = removeBriefingInputImage(prev[key], imageIndex);
      if (updated) next[key] = updated;
      else delete next[key];
      return next;
    });
    setUploadOrder((prev) => (
      removeBriefingInputImage(inputs[key], imageIndex)
        ? prev
        : prev.filter((k) => k !== key)
    ));
  };

  const changeAnalysisModel = useCallback((nextModel) => {
    setModel(nextModel);
    markDemoHistoryDraftDirty();
  }, [markDemoHistoryDraftDirty]);

  /** 直接选本地图片上传；新增一律归入 injury，替换时保留原槽位。 */
  const openUpload = (presetKey = 'injury', imageIndex = null) => {
    const replacing = Number.isInteger(imageIndex);
    setUploadTargetKey(replacing ? (presetKey || 'injury') : 'injury');
    setUploadReplaceIndex(replacing ? imageIndex : null);
    if (uploadFileRef.current) uploadFileRef.current.value = '';
    uploadFileRef.current?.click();
  };

  const onUploadFileChange = async (file) => {
    if (!file) return;
    const key = Number.isInteger(uploadReplaceIndex) ? uploadTargetKey : 'injury';
    await onPickFile(key, file, uploadReplaceIndex);
    setUploadReplaceIndex(null);
    setUploadTargetKey('injury');
    if (uploadFileRef.current) uploadFileRef.current.value = '';
  };

  const modalityByKey = (key) => MODALITIES.find((m) => m.key === key);

  const showSceneTabTip = (sceneId, target) => {
    sceneTipHoverRef.current = sceneId;
    if (sceneTipTimerRef.current) clearTimeout(sceneTipTimerRef.current);

    const rect = target.getBoundingClientRect();
    const placeLeft = SCENE_TIP_LEFT_IDS.has(baseSceneId(sceneId));
    const anchor = {
      x: placeLeft ? rect.left : rect.right,
      y: rect.top + rect.height / 2,
      placeLeft,
    };

    sceneTipTimerRef.current = setTimeout(() => {
      if (sceneTipHoverRef.current !== sceneId) return;
      setHoveredSceneTab(sceneId);
      setSceneTipAnchor(anchor);
      sceneTipTimerRef.current = null;
    }, 1200);
  };

  const hideSceneTabTip = () => {
    sceneTipHoverRef.current = null;
    if (sceneTipTimerRef.current) {
      clearTimeout(sceneTipTimerRef.current);
      sceneTipTimerRef.current = null;
    }
    setHoveredSceneTab(null);
    setSceneTipAnchor(null);
  };

  const showAnalysisSection = analysisRows.length > 0;
  const isMobile = viewport.mobile;

  const toggleSidebar = useCallback(() => {
    sidebarAutoCollapsedRef.current = false;
    setSidebarOpen((v) => !v);
  }, []);

  useEffect(() => {
    const prev = prevViewportRef.current;
    const enteredCompactDocked = viewport.compact && !viewport.mobile
      && (!prev.compact || prev.mobile);
    const enteredMobile = viewport.mobile && !prev.mobile;
    const leftCompact = !viewport.compact && prev.compact;

    if (enteredCompactDocked || enteredMobile) {
      setSidebarOpen((open) => {
        if (open) {
          sidebarAutoCollapsedRef.current = true;
          return false;
        }
        return open;
      });
    } else if (leftCompact && !viewport.mobile && sidebarAutoCollapsedRef.current) {
      setSidebarOpen(true);
      sidebarAutoCollapsedRef.current = false;
    }

    prevViewportRef.current = { compact: viewport.compact, mobile: viewport.mobile };
  }, [viewport.compact, viewport.mobile]);

  const dispSection = sectionByNo(sections, '二');
  const riskSection = sectionByNo(sections, '三');
  const safetySection = sectionByNo(sections, '五');
  const triage = triageKey ? TRIAGE[triageKey] : null;
  // 研判进行中始终用品牌色 +「结论判断中」；结束后再切伤标色
  const triageSettled = phase === 'done' && decisionRevealed;
  const showTriageResult = triageSettled && !!triage;
  const decisionColorHex = showTriageResult && triage?.color && !String(triage.color).startsWith('var(')
    ? triage.color
    : null;
  const decisionHeroBg = decisionColorHex
    ? `linear-gradient(135deg, ${decisionColorHex}, ${decisionColorHex}dd)`
    : 'linear-gradient(135deg, var(--brand), color-mix(in srgb, var(--brand) 72%, #0b1a33))';
  const decisionCardBorder = decisionColorHex
    ? `${decisionColorHex}33`
    : 'color-mix(in srgb, var(--brand) 22%, transparent)';
  const decisionCardShadow = decisionColorHex
    ? `0 18px 40px ${decisionColorHex}18`
    : '0 18px 40px color-mix(in srgb, var(--brand) 14%, transparent)';

  const evidenceCount = evidenceRows.reduce((s, x) => s + (x.r.findings || 0), 0);

  const riskPoints = useMemo(() => {
    // 总结流式回放期间先不展示侧栏要点，避免抢在处置正文之前
    if (decisionSummaryStreaming || (phase === 'done' && !decisionRevealed)) return [];
    return extractBriefingKeyPoints(riskSection?.body);
  }, [decisionSummaryStreaming, phase, decisionRevealed, riskSection]);
  const safetyPoints = useMemo(() => {
    if (decisionSummaryStreaming || (phase === 'done' && !decisionRevealed)) return [];
    return extractBriefingKeyPoints(safetySection?.body);
  }, [decisionSummaryStreaming, phase, decisionRevealed, safetySection]);

  const renderAsidePoints = (points, emptyHint) => {
    if (!points.length) {
      return <div style={S.decisionAsideText}>{emptyHint}</div>;
    }
    return (
      <div style={S.decisionAsideText}>
        {points.map((point, i) => (
          <div
            key={`${point}-${i}`}
            style={{ ...S.decisionAsidePoint, ...(i === 0 ? S.decisionAsidePointFirst : {}) }}
          >
            ·
            {' '}
            {point}
          </div>
        ))}
      </div>
    );
  };

  const streamingTitle = phase === 'assessing' && sections.length ? sections[sections.length - 1].no : null;

  const phaseLabel = phase === 'assessing' ? '研判中' : phase === 'done' ? (decisionRevealed ? '研判完成' : '结论判断中') : phase === 'analyzing' ? '感知分析中' : '';
  const stagedModules = sceneHasAttachedImage;
  const showProcessModule = phase !== 'idle' && stagedModules;
  // 完整研判：仅在感知结束后出场并流式生成
  const showReportModule = (phase === 'assessing' || phase === 'done') && (stagedModules || !!assessment);
  // 分诊结论：完整研判结束后再出场（含总结流式回放）
  const showDecisionModule = phase === 'done' || decisionSummaryStreaming;
  const decisionDispBody = decisionSummaryStreaming || (phase === 'done' && !decisionRevealed)
    ? decisionSummaryText
    : (dispSection?.body || '');
  const decisionDispStreaming = decisionSummaryStreaming || (phase === 'done' && !decisionRevealed);

  const sceneLabelForChain = displaySceneLabel || sceneLabel;
  const chainSteps = [];
  if (phase !== 'idle') {
    const inModals = analysisRows.length > 0 ? `影像 ×${analysisRows.length}` : '';
    chainSteps.push({
      key: 'input', dot: '输', color: '#1a7fd0', title: '接收伤情输入', status: 'done',
      body: `场景：${sceneLabelForChain} ｜ 主诉：${(resultDescription || description) || '（未填写）'} ｜ ${inModals || '仅文本描述'}`,
    });
    analysisRows.forEach(({ key, m, r }, idx) => {
      const thinking = r.status === 'streaming';
      chainSteps.push({
        key: `m-${key}`, dot: '感', color: MODAL_COLOR[m.key] || 'var(--brand)',
        title: `感知 · 影像 ${idx + 1}`, status: thinking ? 'thinking' : 'done',
        img: r.preview || '',
        body: r.text, conclusion: r.status === 'done' ? r.conclusion : '',
      });
    });
    if (phase === 'assessing' || phase === 'done') {
      const fusionBody = String(fusionText || '').trim()
        || evidenceRows.map((x, i) => `· 影像 ${i + 1}：${x.r.conclusion}`).join('\n')
        || '融合各影像证据，形成整体研判…';
      chainSteps.push({
        key: 'fusion', dot: '融', color: '#0e9e9e', title: '多模态融合推理', status: 'done',
        body: fusionBody,
      });
    }
  }

  const uploadedImageCount = useMemo(
    () => MODALITIES.reduce((n, m) => n + briefingImageSources(inputs[m.key]).length, 0),
    [inputs],
  );
  const usedModalityLabels = uploadedImageCount > 0 ? `影像 ×${uploadedImageCount}` : '';

  useEffect(() => () => {
    if (briefingTransitionTimerRef.current) clearTimeout(briefingTransitionTimerRef.current);
  }, []);

  const runBriefingTransition = useCallback((action) => {
    if (isBriefingExiting) return;
    if (prefersReducedMotion()) {
      action();
      return;
    }
    setIsBriefingExiting(true);
    if (briefingTransitionTimerRef.current) clearTimeout(briefingTransitionTimerRef.current);
    briefingTransitionTimerRef.current = setTimeout(() => {
      briefingTransitionTimerRef.current = null;
      action();
      setIsBriefingExiting(false);
      setIsBriefingEntering(true);
      setTimeout(() => setIsBriefingEntering(false), 520);
    }, BRIEFING_TRANSITION_MS);
  }, [isBriefingExiting]);

  const closeHistoryDiscardDialog = useCallback(() => {
    pendingHistoryActionRef.current = null;
    setHistoryDiscardIntent(null);
  }, []);

  const confirmHistoryDiscard = useCallback(() => {
    const action = pendingHistoryActionRef.current;
    pendingHistoryActionRef.current = null;
    setHistoryDiscardIntent(null);
    action?.();
  }, []);

  useEffect(() => {
    if (!historyDiscardIntent || typeof window === 'undefined') return undefined;
    const onKey = (event) => {
      if (event.key === 'Escape') closeHistoryDiscardDialog();
    };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, [historyDiscardIntent, closeHistoryDiscardDialog]);

  const guardDemoHistoryDraft = useCallback((intent, action) => {
    if (!demoHistoryDraftDirty) {
      action();
      return;
    }
    pendingHistoryActionRef.current = action;
    setHistoryDiscardIntent(intent);
  }, [demoHistoryDraftDirty]);

  const applyDemoHistoryRound = useCallback((round) => {
    if (!round) return;
    if (!demoHistoryOriginRef.current) {
      demoHistoryOriginRef.current = captureDemoHistoryOrigin();
    }

    const inputSnapshot = round.inputSnapshot || {
      caseId: demoCaseId,
      scene: round.scene,
      description: round.description || '',
      inputs: {},
      uploadOrder: [],
      model,
      mockMode: true,
    };
    const legacyModalityResults = Object.fromEntries((round.evidence || []).map((item) => [
      item.key,
      {
        id: item.key,
        modalityKey: item.modalityKey || item.key,
        label: item.label,
        text: '',
        conclusion: item.conclusion || '',
        status: 'done',
      },
    ]));
    const resultSnapshot = round.resultSnapshot || {
      phase: 'done',
      modalityResults: legacyModalityResults,
      assessment: round.assessment || '',
      finishedAt: null,
      errorMsg: '',
      processCollapsed: true,
      reportExpanded: true,
      decisionRevealed: true,
      resultScene: round.scene,
      resultSceneLabel: round.sceneLabel || '',
      resultDescription: round.description || '',
    };

    demoEditGuardRef.current = true;
    setDemoCaseId(inputSnapshot.caseId || demoCaseId);
    setScene(inputSnapshot.scene || round.scene);
    setDescription(inputSnapshot.description || '');
    setInputs(cloneBriefingInputs(inputSnapshot.inputs));
    setUploadOrder(Array.isArray(inputSnapshot.uploadOrder) ? [...inputSnapshot.uploadOrder] : []);
    setModel(inputSnapshot.model || model || DEFAULT_ANALYSIS_MODEL);
    setMockMode(inputSnapshot.mockMode !== false);
    setInputCollapsed(false);
    setFlowCollapsed(true);
    setDescEditing(false);
    setMockInputEpoch((epoch) => epoch + 1);
    userTextEditedRef.current = false;
    importWorkbenchSnapshot({
      ...resultSnapshot,
      phase: 'done',
      processCollapsed: true,
      reportExpanded: true,
      decisionRevealed: true,
      runInputSnapshot: inputSnapshot,
    });
    setActiveDemoHistoryRoundId(round.id);
    setDemoHistoryDraftDirty(false);
    window.setTimeout(() => {
      demoEditGuardRef.current = false;
      window.scrollTo({ top: 0, behavior: prefersReducedMotion() ? 'auto' : 'smooth' });
    }, 0);
  }, [captureDemoHistoryOrigin, demoCaseId, model, setScene, importWorkbenchSnapshot]);

  const openDemoHistoryRound = useCallback((round) => {
    if (!isCaseDemoHistoryView || !round || activeDemoHistoryRoundId === round.id) return;
    if (phase === 'analyzing' || phase === 'assessing' || isBriefingExiting) return;
    if (!demoHistoryOriginRef.current) {
      demoHistoryOriginRef.current = captureDemoHistoryOrigin();
    }
    guardDemoHistoryDraft('switch', () => {
      runBriefingTransition(() => applyDemoHistoryRound(round));
    });
  }, [
    isCaseDemoHistoryView,
    activeDemoHistoryRoundId,
    phase,
    isBriefingExiting,
    captureDemoHistoryOrigin,
    guardDemoHistoryDraft,
    runBriefingTransition,
    applyDemoHistoryRound,
  ]);

  const returnFromDemoHistory = useCallback(() => {
    if (!isDemoHistoryRoundOpen || phase === 'analyzing' || phase === 'assessing' || isBriefingExiting) return;
    guardDemoHistoryDraft('return', () => {
      const origin = demoHistoryOriginRef.current;
      runBriefingTransition(() => {
        restoreDemoHistoryOrigin(origin);
        demoHistoryOriginRef.current = null;
        setActiveDemoHistoryRoundId(null);
        setDemoHistoryDraftDirty(false);
        window.setTimeout(() => {
          window.scrollTo({ top: 0, behavior: prefersReducedMotion() ? 'auto' : 'smooth' });
        }, 0);
      });
    });
  }, [
    isDemoHistoryRoundOpen,
    phase,
    isBriefingExiting,
    guardDemoHistoryDraft,
    runBriefingTransition,
    restoreDemoHistoryOrigin,
  ]);

  const onNextScene = () => runBriefingTransition(() => handleNextScene(triage, setDescription, setInputs));
  const onNewCase = () => {
    const action = () => {
      if (isBriefingDemoView(viewMode) && mockMode) {
        prepareNewBriefing();
        const first = evalBundle?.stageOrder?.[0] || 'point_of_injury';
        setScene(first);
        setDescription(evalBundle ? descFromBundle(evalBundle, first) : '');
        setDescEditing(false);
        setInputCollapsed(false);
        setFlowCollapsed(true);
        setMockInputEpoch((n) => n + 1);
        return;
      }
      setMockMode(false);
      setDescEditing(false);
      setUploadOrder([]);
      handleNewCase(setDescription, setInputs, { blank: true });
    };
    if (phase !== 'idle' || isBriefingExiting) {
      runBriefingTransition(action);
    } else {
      action();
    }
  };

  const splitView = phase !== 'idle' || isBriefingExiting;
  const canSwitchScene = canRun && !isDemoHistoryRoundOpen;
  const useBriefingGrid = splitView && isBriefingShell && !isMobile;
  const briefingTransitionClass = isBriefingExiting ? 'wt-briefing-exit' : '';

  useLayoutEffect(() => {
    morph.applyFlip();
  }, [splitView, morph.applyFlip]);

  const onAnalyzeClick = useCallback(() => {
    const analyze = () => handleAnalyze({
      overwriteRoundId: isDemoHistoryRoundOpen ? activeDemoHistoryRoundId : null,
    });
    if (!splitView) {
      morph.startMorph(analyze);
    } else {
      analyze();
    }
  }, [
    splitView,
    morph.startMorph,
    handleAnalyze,
    isDemoHistoryRoundOpen,
    activeDemoHistoryRoundId,
  ]);

  useLayoutEffect(() => {
    if (!useBriefingGrid) {
      setSceneUseSelectRail(false);
      return undefined;
    }
    const wrap = sceneTabsRailRef.current;
    if (!wrap) return undefined;

    const update = () => {
      const width = wrap.getBoundingClientRect().width;
      if (width < 186) {
        setSceneUseSelectRail(true);
        return;
      }
      const grid = wrap.querySelector('.wt-composer-tabs-rail');
      if (!grid) {
        setSceneUseSelectRail(false);
        return;
      }
      const rowOverflow = grid.scrollHeight > 62;
      setSceneUseSelectRail(rowOverflow);
    };

    update();
    const ro = new ResizeObserver(update);
    ro.observe(wrap);
    return () => ro.disconnect();
  }, [useBriefingGrid, scene]);

  // 情况描述：伤情背景（仅伤员发生地）/ 具体表现 / 生命体征
  const showStory = scene === 'point_of_injury';

  const flowMiniColsEqual = useBriefingGrid || isMobile
    ? 'repeat(2, minmax(0, 1fr))'
    : 'repeat(4, minmax(0, 1fr))';
  // 折叠态与展开态列宽一致；仅靠高度区分Ⅰ/Ⅱ 与 Ⅲ/Ⅳ
  const flowMiniColsCollapsed = flowMiniColsEqual;
  const galleryCompact = splitView;

  const imageGallery = hasAnyImage ? (
    <div
      ref={morph.setRef('gallery')}
      className={morph.morphClass.trim() || undefined}
      style={morph.styleFor('gallery', galleryCompact ? { ...S.leftModuleCard, ...S.imageGalleryCompact } : { ...S.imageGallery, ...S.imageGalleryLanding })}
    >
      <div style={{ ...S.leftModuleHead, ...(galleryCompact ? S.imageGalleryHeadCompact : { marginBottom: 8 }) }}>
        <span style={S.leftModuleTitle}>影像输入</span>
        {!galleryCompact && (
          <span style={S.imageGalleryHint}>已上传影像将参与多模态研判，右侧可继续补充</span>
        )}
      </div>
      <div style={{
        ...S.imageGalleryRow,
        ...(galleryCompact ? S.imageGalleryRowCompact : S.imageGalleryRowLanding),
      }}>
        {(() => {
          let imageOrdinal = 0;
          return uploadOrder.flatMap((key) => {
            const m = modalityByKey(key);
            const item = m ? inputs[m.key] : null;
            if (!m || !hasInputImage(item)) return [];
            const previews = briefingImageSources(item);
            return previews.map((src, i) => {
              imageOrdinal += 1;
              const resultId = briefingImageResultId(m.key, i);
              const candidate = modalityResults[resultId] || (i === 0 ? modalityResults[m.key] : null);
              const result = candidate && (!candidate.preview || candidate.preview === src)
                ? candidate
                : null;
              return (
                <GalleryImageSlot
                  key={resultId}
                  modality={m}
                  item={item}
                  result={result}
                  compact={galleryCompact}
                  onOpenUpload={openUpload}
                  onClear={clearFile}
                  previewSrc={src}
                  imageIndex={i}
                  sliceLabel={String(imageOrdinal)}
                />
              );
            });
          });
        })()}
        <div style={{ ...S.galleryItem, ...(galleryCompact ? S.galleryItemCompact : S.galleryItemFixed) }}>
          <div
            className="wt-hit wt-hit--card wt-hit--dashed"
            style={{
              ...S.galleryBox,
              ...(galleryCompact ? S.galleryBoxCompact : S.galleryBoxFixed),
              ...S.galleryAddBox,
            }}
            onClick={() => openUpload()}
            title="补充上传影像"
          >
            <div style={{ ...S.uploadEmpty, ...(galleryCompact ? S.uploadEmptyCompact : {}) }}>
              <div style={{ ...S.uploadPlus, ...(galleryCompact ? S.uploadPlusCompact : {}) }}>＋</div>
              <div style={{ ...S.uploadHint, ...(galleryCompact ? S.uploadHintCompact : {}) }}>补充影像</div>
            </div>
          </div>
          <div style={{ ...S.galleryLabel, ...(galleryCompact ? S.galleryLabelCompact : {}), ...S.galleryAddLabel }}>继续上传</div>
        </div>
      </div>
    </div>
  ) : null;

  const flowPanel = (
    <div
      ref={morph.setRef('flow')}
      className={morph.morphClass.trim() || undefined}
      style={morph.styleFor('flow', galleryCompact ? S.leftModuleCard : { ...S.flow, ...S.frameFlow, ...S.flowInInput, ...S.flowLandingFlush })}
    >
      {galleryCompact ? (
        <>
          <div style={S.leftModuleHead}>
            <span style={S.leftModuleTitle}>救治流程</span>
            <button type="button" className="wt-hit wt-hit--ghost" style={S.flowMoreBtn} onClick={() => setFlowCollapsed((v) => !v)}>
              {flowCollapsed ? '查看完整流程' : '收起详细说明'}
            </button>
          </div>
          <div style={{ ...S.flowMiniGrid, ...S.flowMiniGridCollapsed, gridTemplateColumns: flowMiniColsCollapsed, ...(flowCollapsed ? {} : S.flowMiniHidden) }}>
            {CARE_ECHELONS.map((e) => {
              const active = activeEchelonId === e.id;
              const passed = !active && passedEchelons.has(e.id);
              const lead = e.id === 'e1' || e.id === 'e2';
              return (
                <div key={e.id} style={{ ...S.flowMiniStep, ...S.flowMiniStepGrid, ...(lead ? S.flowMiniStepLead : S.flowMiniStepTrail), ...(passed ? S.flowMiniStepPassed : {}), ...(active ? S.flowMiniStepActive : {}) }}>
                  <div style={S.flowMiniStepTop}>
                    <span style={{ ...S.flowMiniLevel, ...(lead ? S.flowMiniLevelLead : S.flowMiniLevelTrail), ...(active ? S.flowLevelActive : passed ? S.flowLevelPassed : {}) }}>{passed ? '✓' : e.level}</span>
                    <span style={{ ...S.flowMiniName, ...(lead ? S.flowMiniNameLead : S.flowMiniNameTrail) }}>{e.name}</span>
                  </div>
                  <span style={{ ...S.flowMiniState, ...(lead ? {} : S.flowMiniStateTrail) }}>{active ? '当前' : passed ? '已完成' : e.span}</span>
                </div>
              );
            })}
          </div>
          {!flowCollapsed && (
            <div style={S.flowExpanded}>
              <div style={{ ...S.flowSteps, ...S.flowStepsWide, gridTemplateColumns: flowMiniColsEqual }}>
                {CARE_ECHELONS.map((e) => {
                  const active = activeEchelonId === e.id;
                  const passed = !active && passedEchelons.has(e.id);
                  return (
                    <div key={e.id} style={{ ...S.flowStep, ...(passed ? S.flowStepPassed : {}), ...(active ? S.flowStepActive : {}) }}>
                      <div style={S.flowStepTop}>
                        <span style={{ ...S.flowLevel, ...(active ? S.flowLevelActive : passed ? S.flowLevelPassed : {}) }}>{passed ? '✓' : e.level}</span>
                        <span style={S.flowStepName}>{e.name}</span>
                      </div>
                      <div style={{ ...S.flowTime, ...(active ? S.flowTimeActive : {}) }}>{e.time} · {e.span}</div>
                      {renderFlowScope(e)}
                      <div style={S.flowOrg}>{e.org}</div>
                    </div>
                  );
                })}
              </div>
            </div>
          )}
        </>
      ) : (
      <div style={S.flowInlineStack}>
        <div style={S.flowInlineHead}>
          <div style={S.flowMeta}>
            <span style={S.contextLabel}>救治流程</span>
            <span style={S.flowTitle}>战伤救治规则（2024）救治分级</span>
          </div>
          <button type="button" className="wt-hit wt-hit--ghost" style={S.flowMoreBtn} onClick={() => setFlowCollapsed((v) => !v)}>
            {flowCollapsed ? '查看完整流程' : '收起详细说明'}
          </button>
        </div>
        <div style={{ ...S.flowMiniGrid, ...S.flowMiniGridCollapsed, gridTemplateColumns: flowMiniColsCollapsed, ...(flowCollapsed ? {} : S.flowMiniHidden) }}>
          {CARE_ECHELONS.map((e) => {
            const active = activeEchelonId === e.id;
            const passed = !active && passedEchelons.has(e.id);
            const lead = e.id === 'e1' || e.id === 'e2';
            return (
              <div key={e.id} style={{ ...S.flowMiniStep, ...S.flowMiniStepGrid, ...(lead ? S.flowMiniStepLead : S.flowMiniStepTrail), ...(passed ? S.flowMiniStepPassed : {}), ...(active ? S.flowMiniStepActive : {}) }}>
                <div style={S.flowMiniStepTop}>
                  <span style={{ ...S.flowMiniLevel, ...(lead ? S.flowMiniLevelLead : S.flowMiniLevelTrail), ...(active ? S.flowLevelActive : passed ? S.flowLevelPassed : {}) }}>{passed ? '✓' : e.level}</span>
                  <span style={{ ...S.flowMiniName, ...(lead ? S.flowMiniNameLead : S.flowMiniNameTrail) }}>{e.name}</span>
                </div>
                <span style={{ ...S.flowMiniState, ...(lead ? {} : S.flowMiniStateTrail) }}>{active ? '当前' : passed ? '已完成' : e.span}</span>
              </div>
            );
          })}
        </div>
      </div>
      )}
      {!galleryCompact && !flowCollapsed && (
        <div style={S.flowExpanded}>
          <div style={{ ...S.flowSteps, ...S.flowStepsWide, gridTemplateColumns: flowMiniColsEqual }}>
            {CARE_ECHELONS.map((e) => {
              const active = activeEchelonId === e.id;
              const passed = !active && passedEchelons.has(e.id);
              return (
                <div key={e.id} style={{ ...S.flowStep, ...(passed ? S.flowStepPassed : {}), ...(active ? S.flowStepActive : {}) }}>
                  <div style={S.flowStepTop}>
                    <span style={{ ...S.flowLevel, ...(active ? S.flowLevelActive : passed ? S.flowLevelPassed : {}) }}>{passed ? '✓' : e.level}</span>
                    <span style={S.flowStepName}>{e.name}</span>
                  </div>
                  <div style={{ ...S.flowTime, ...(active ? S.flowTimeActive : {}) }}>{e.time} · {e.span}</div>
                  {renderFlowScope(e)}
                  <div style={S.flowOrg}>{e.org}</div>
                </div>
              );
            })}
          </div>
        </div>
      )}
    </div>
  );

  const demoHistorySwitchDisabled = phase === 'analyzing'
    || phase === 'assessing'
    || isBriefingExiting;
  const demoHistoryReturnText = historyReturnLabel(
    demoHistoryOriginRef.current?.sourceView,
  );

  const briefingHeadBlock = (
    <div
      className={useBriefingGrid ? 'wt-briefing-grid-head wt-right-col-main' : undefined}
      style={{
        ...S.briefingHead,
        ...(useBriefingGrid ? S.briefingInGridHead : {}),
      }}
    >
      <div>
        <div style={S.briefingTitle}>{briefingNavMeta.label}</div>
        <div style={S.briefingSub}>{briefingNavMeta.hint}</div>
      </div>
      <div style={S.briefingHeadActions}>
        {phaseLabel && <span style={S.briefingPhase}>{phaseLabel}</span>}
        {isDemoHistoryRoundOpen ? (
          <button
            type="button"
            className="wt-hit wt-hit--outline"
            style={S.historyReturnBtn}
            onClick={returnFromDemoHistory}
            disabled={demoHistorySwitchDisabled}
          >
            ← {demoHistoryReturnText}
          </button>
        ) : null}
      </div>
    </div>
  );

  const inputComposer = (
    <div
      ref={morph.setRef('composer')}
      className={`${useBriefingGrid ? 'wt-composer-rail' : ''}${morph.morphClass}`}
      style={morph.styleFor('composer', {
      ...(useBriefingGrid ? S.leftModuleCard : S.composer),
      ...(useBriefingGrid ? S.composerBriefingRail : {}),
      ...(splitView && !useBriefingGrid ? S.composerCompact : {}),
    })}
    >
      {!useBriefingGrid && <div style={S.composerRail} aria-hidden />}
      {splitView && (
        <div style={S.leftModuleHead}>
          <span style={S.leftModuleTitle}>伤情表现</span>
          <div style={S.leftModuleHeadActions}>
            {!descEditing ? (
              <button
                type="button"
                className="wt-hit wt-hit--icon"
                style={S.descEditBtn}
                title="编辑伤情表现"
                aria-label="编辑伤情表现"
                onClick={() => setDescEditing(true)}
              >
                ✎
              </button>
            ) : (
              <button
                type="button"
                className="wt-hit wt-hit--outline"
                style={S.descDoneBtn}
                onClick={() => setDescEditing(false)}
              >
                完成
              </button>
            )}
            {useBriefingGrid && (
              <button
                type="button"
                className="wt-hit wt-hit--ghost"
                style={S.sectionToggle}
                onClick={() => setInputCollapsed(true)}
                title="向左收起输入信息"
                aria-label="向左收起输入信息"
              >
                收起 ‹
              </button>
            )}
          </div>
        </div>
      )}
      <div
        className={useBriefingGrid ? 'wt-composer-main' : undefined}
        style={{
        ...S.composerMain,
        ...(!splitView && !useBriefingGrid ? S.composerMainLanding : {}),
        ...(splitView ? S.composerMainCompact : {}),
        ...(splitView ? S.composerMainFlush : {}),
        ...(useBriefingGrid ? S.composerMainBriefing : {}),
      }}>
        {splitView && !useBriefingGrid ? (
          <div style={S.composerCompactMeta}>
            <span style={S.contextValue}>{sceneLabel}</span>
            <span style={S.contextLevel}>{levelOfScene(scene, demoCaseId || 'eval', briefingEchelonOpts)} 级救治</span>
          </div>
        ) : null}
        {splitView && !descEditing ? (
          <div style={{
            ...S.descReadonlyBody,
            ...(useBriefingGrid ? S.descReadonlyBriefing : {}),
          }}>
            {description.trim() || '（未填写伤情表现）'}
          </div>
        ) : splitView && descEditing ? (
          <div style={S.descContentBox}>
            <textarea
              ref={descEditRef}
              value={description}
              onChange={(e) => setDescriptionSafe(e.target.value)}
              placeholder={showStory
                ? '描述受伤经过、伤情表现与生命体征…\n可包含【伤情背景】【具体表现】【生命体征】等段落\n可上传相关的战创伤影像做进一步分析'
                : '描述伤情表现与生命体征…\n可包含【具体表现】【生命体征】等段落\n可上传相关的战创伤影像做进一步分析'}
              style={{
                ...S.composerInput,
                ...S.composerInputCompact,
                ...S.composerInputEdit,
              }}
            />
          </div>
        ) : (
          <textarea
            ref={descEditRef}
            value={description}
            onChange={(e) => setDescriptionSafe(e.target.value)}
            placeholder={showStory
              ? '描述受伤经过、伤情表现与生命体征…\n可包含【伤情背景】【具体表现】【生命体征】等段落\n可上传相关的战创伤影像做进一步分析'
              : '描述伤情表现与生命体征…\n可包含【具体表现】【生命体征】等段落\n可上传相关的战创伤影像做进一步分析'}
            style={S.composerInput}
          />
        )}
        <div
          className={useBriefingGrid ? 'wt-composer-toolbar' : undefined}
          style={{
          ...S.composerToolbar,
          ...(isMobile ? S.composerToolbarWrap : {}),
          ...(useBriefingGrid ? S.composerToolbarBriefing : {}),
        }}
        >
          {useBriefingGrid ? (
            <div ref={sceneTabsRailRef} className="wt-composer-scene-pick" style={S.composerScenePickRail}>
              {sceneUseSelectRail ? (
                <select
                  className="wt-hit wt-composer-scene-select"
                  value={scene}
                  onChange={(e) => handleSceneSelect(e.target.value)}
                  disabled={!canSwitchScene}
                  title="救治场景"
                  style={S.composerSceneSelectRail}
                >
                  {demoSceneList.map((s) => (
                    <option key={s.id} value={s.id}>{s.label}</option>
                  ))}
                </select>
              ) : (
                <div className="wt-composer-tabs-rail">
                  {demoSceneList.map((s) => (
                    <button
                      key={s.id}
                      type="button"
                      className={`wt-hit wt-hit--tab wt-composer-scene-tab-rail${scene === s.id ? ' wt-hit--active' : ''}`}
                      onClick={() => handleSceneSelect(s.id)}
                      disabled={!canSwitchScene}
                      title={s.hint ? `${s.label} · ${s.hint}` : s.label}
                      style={{
                        ...S.composerSceneTabRail,
                        ...(scene === s.id ? S.composerSceneTabActive : {}),
                      }}
                    >
                      <span className="wt-composer-scene-label" style={S.composerSceneLabelRail}>{s.label}</span>
                    </button>
                  ))}
                </div>
              )}
            </div>
          ) : (
          <div style={S.composerTabsStrip} className="wt-scroll wt-composer-tabs">
            {demoSceneList.map((s) => (
              <div
                key={s.id}
                style={S.composerSceneTabWrap}
                onMouseEnter={(e) => showSceneTabTip(s.id, e.currentTarget)}
                onMouseLeave={hideSceneTabTip}
              >
                <button
                  type="button"
                  className={`wt-hit wt-hit--tab${scene === s.id ? ' wt-hit--active' : ''}`}
                  onClick={() => handleSceneSelect(s.id)}
                  disabled={!canSwitchScene}
                  aria-describedby={hoveredSceneTab === s.id ? `scene-tip-${s.id}` : undefined}
                  style={{
                    ...S.composerSceneTab,
                    ...(scene === s.id ? S.composerSceneTabActive : {}),
                  }}
                >
                  <span style={{ ...S.composerSceneIcon, ...(scene === s.id ? S.composerSceneIconActive : {}) }}>{s.icon || SCENE_ICONS[s.baseId]}</span>
                  <span className="wt-composer-scene-label" style={S.composerSceneLabel}>{s.label}</span>
                </button>
              </div>
            ))}
          </div>
          )}
          <div
            className={useBriefingGrid ? 'wt-composer-actions' : undefined}
            style={{
            ...S.composerToolbarActions,
            ...(splitView && isMobile ? S.composerToolbarActionsStack : {}),
            ...(useBriefingGrid ? S.composerToolbarActionsBriefing : {}),
          }}
          >
            {useBriefingGrid ? (
              <div className="wt-composer-config-row" style={S.composerConfigRowBriefing}>
                <label className="wt-hit wt-hit--check" style={S.composerMockBriefing}>
                  <input
                    type="checkbox"
                    checked={mockMode}
                    onChange={(e) => toggleMockMode(e.target.checked)}
                    disabled={!canRun || isDemoHistoryRoundOpen}
                  />
                  <span>演示</span>
                </label>
                {mockMode && (
                  <div className="wt-composer-case" style={S.composerCasePickBriefing}>
                    <select
                      className="wt-hit"
                      value={demoCaseId}
                      onChange={(e) => applyDemoCase(e.target.value)}
                      title={canRun ? (activeDemoCase?.title || '演示案例') : '分析进行中，完成后可切换案例'}
                      style={{
                        ...S.composerCaseSelectBriefing,
                        ...(!canRun ? { opacity: 0.55, cursor: 'not-allowed' } : {}),
                      }}
                      disabled={!canRun || evalDataLoading || isDemoHistoryRoundOpen}
                    >
                      {evalCases.map((c) => (
                        <option key={c.id} value={c.id}>
                          {evalCaseOptionLabel(c)}
                        </option>
                      ))}
                    </select>
                  </div>
                )}
                <div className="wt-composer-model" style={S.composerModelPickBriefing}>
                  <select
                    className="wt-hit"
                    value={model}
                    onChange={(e) => changeAnalysisModel(e.target.value)}
                    style={{
                      ...S.composerSelectRailBriefing,
                      ...(mockMode ? { opacity: 0.55 } : {}),
                    }}
                    disabled={mockMode}
                    title={models.find((m) => m.name === model)?.display_name || model || '分析模型'}
                  >
                    {models.length > 0 ? models.map((m) => (
                      <option key={m.name} value={m.name}>{m.display_name || m.name}</option>
                    )) : (
                      <option value="">默认模型</option>
                    )}
                  </select>
                </div>
              </div>
            ) : (
              <>
                <label className="wt-hit wt-hit--check" style={S.composerMock}>
                  <input
                    type="checkbox"
                    checked={mockMode}
                    onChange={(e) => toggleMockMode(e.target.checked)}
                    disabled={!canRun || isDemoHistoryRoundOpen}
                  />
                  <span>演示</span>
                </label>
                {mockMode && (
                  <div style={S.composerCasePick}>
                    <select
                      className="wt-hit"
                      value={demoCaseId}
                      onChange={(e) => applyDemoCase(e.target.value)}
                      title={canRun ? (activeDemoCase?.title || '演示案例') : '分析进行中，完成后可切换案例'}
                      style={{
                        ...S.composerCaseSelect,
                        ...(!canRun ? { opacity: 0.55, cursor: 'not-allowed' } : {}),
                      }}
                      disabled={!canRun || evalDataLoading || isDemoHistoryRoundOpen}
                    >
                      {evalCases.map((c) => (
                        <option key={c.id} value={c.id}>
                          {evalCaseOptionLabel(c)}
                        </option>
                      ))}
                    </select>
                  </div>
                )}
                <div style={S.composerModelPick}>
                  <select
                    className="wt-hit"
                    value={model}
                    onChange={(e) => changeAnalysisModel(e.target.value)}
                    style={{
                      ...S.composerSelect,
                      ...S.composerSelectCompact,
                      ...(splitView ? S.composerSelectStack : {}),
                      ...(mockMode ? { opacity: 0.55 } : {}),
                    }}
                    disabled={mockMode}
                    title="分析模型"
                  >
                    {models.length > 0 ? models.map((m) => (
                      <option key={m.name} value={m.name}>{m.display_name || m.name}</option>
                    )) : (
                      <option value="">默认模型</option>
                    )}
                  </select>
                </div>
              </>
            )}
            {phase === 'analyzing' || phase === 'assessing' ? (
              <button
                type="button"
                className="wt-hit wt-hit--primary wt-hit--stop"
                style={{ ...S.composerSend, ...S.composerSendCompact, ...S.stopBtn }}
                onClick={handleStop}
              >
                停止
              </button>
            ) : (
              <>
                <button
                  type="button"
                  className="wt-hit wt-hit--outline"
                  style={{ ...S.uploadImgBtn, ...S.uploadImgBtnCompact }}
                  onClick={() => openUpload()}
                >
                  上传影像
                </button>
                <input
                  ref={uploadFileRef}
                  type="file"
                  accept="image/*"
                  hidden
                  onChange={(e) => onUploadFileChange(e.target.files?.[0])}
                />
                {!isDemoHistoryRoundOpen ? (
                  <button
                    type="button"
                    className="wt-hit wt-hit--outline"
                    style={{ ...S.newCaseBtn, ...S.newCaseBtnCompact }}
                    onClick={onNewCase}
                    title="清空文本与影像，新建空白案例"
                  >
                    新建伤员
                  </button>
                ) : null}
                <button
                  type="button"
                  className="wt-hit wt-hit--primary"
                  style={{
                    ...S.composerSend,
                    ...S.composerSendCompact,
                    ...((!mockMode && !hasAnyImage && !description.trim()) ? S.analyzeBtnDisabled : {}),
                  }}
                  onClick={onAnalyzeClick}
                  disabled={!mockMode && !hasAnyImage && !description.trim()}
                >
                  {splitView ? '重新分析' : '开始分析'}
                </button>
              </>
            )}
          </div>
        </div>
      </div>
    </div>
  );

  const flowHistoryBlock = rounds.length > 0 ? (
    <div
      ref={morph.setRef('history')}
      className={morph.morphClass.trim() || undefined}
      style={morph.styleFor('history', S.flowHistory)}
    >
      <div style={S.flowHistoryHead}>
        <div style={{ ...S.flowHistoryLabel, marginBottom: 0 }}>历史处置记录</div>
        {isDemoHistoryRoundOpen ? (
          <span style={S.roundCurrentTag}>历史场景编辑中</span>
        ) : null}
      </div>
      {rounds.map((r, i) => (
        <RoundArchive
          key={r.id}
          round={r}
          index={i}
          active={isDemoHistoryRoundOpen && activeDemoHistoryRoundId === r.id}
          disabled={demoHistorySwitchDisabled}
          onRestore={isCaseDemoHistoryView ? openDemoHistoryRound : undefined}
        />
      ))}
      {!isDemoHistoryRoundOpen ? (
        <div ref={currentRef} style={S.roundCurrent}>
          <span style={S.roundCurrentNo}>{sceneLabel}</span>
          <span style={S.roundLevel2}>{levelOfScene(scene, demoCaseId || 'eval', briefingEchelonOpts)} 级救治</span>
          <span style={S.roundCurrentTag}>当前阶段</span>
        </div>
      ) : null}
    </div>
  ) : null;

  const inputExtras = (
    <>
      {(!splitView || !inputCollapsed) && imageGallery}
      {(!splitView || !inputCollapsed) && flowPanel}
      {errorMsg && <div style={S.errorBar}>错误：{errorMsg}</div>}
    </>
  );

  const inputSectionInner = !inputCollapsed ? inputComposer : (
    <div style={S.icMeta}>场景：{sceneLabel} · {usedModalityLabels || '仅文本描述'}</div>
  );

  const inputBody = (
    <div style={{ ...S.inputLanding, ...(splitView ? S.inputLandingCompact : {}) }}>
      {!splitView && (
        <div className={morph.isMorphing ? 'wt-landing-hero--out' : undefined} style={S.inputHero}>
          <div style={S.inputHeroIcon}>
            <BrandLogoButton
              size={50}
              variant={logoVariant}
              onCycle={cycleLogoVariant}
              frameStyle={{
                ...S.logoFrameBtn,
                boxShadow: LOGO_FRAME_SHADOW[logoVariant],
              }}
            />
          </div>
          <h2 style={S.inputHeroTitle}>
            您好，我是<span style={S.inputHeroAccent}>九格战创伤辅助救治助手</span>
          </h2>
          <p style={S.inputHeroSub}>
            可读取伤情表现与多元模态影像，按《战伤救治规则》四级救治分级，为您生成分诊研判、立即处置与后送建议。
          </p>
        </div>
      )}

      {inputComposer}
      {inputExtras}
      {!splitView && flowHistoryBlock}
    </div>
  );

  const decisionCardEl = () => (showDecisionModule ? (
    <div
      key="briefing-decision"
      className="wt-result-enter"
      style={{
        ...S.decisionCard,
        borderColor: decisionCardBorder,
        boxShadow: decisionCardShadow,
      }}
    >
      <div style={{ ...S.decisionHero, background: decisionHeroBg }}>
        <div style={S.decisionHeroMain}>
          <div style={S.decisionEyebrow}>分诊结论</div>
          {showTriageResult ? (
            <>
              <div style={S.decisionHeadline}>{`${triage.label}伤标 · ${triage.priority}`}</div>
              <div style={S.decisionHeroMeta}>
                <span>后送去向：{dest || '未明确 · 请查阅完整研判后决定'}</span>
                <span>当前场景：{displaySceneLabel || sceneLabel}</span>
                <span>证据：{evidenceCount} 项</span>
              </div>
            </>
          ) : (
            <div style={S.decisionPendingWrap}>
              <div style={S.decisionPendingTitle}>
                {triageSettled ? '结论待确认' : '结论判断中'}
              </div>
              <div style={S.decisionPendingSub}>
                {triageSettled
                  ? '模型答覆中未解析出明确伤标；请查看下方完整研判，或根据处置与风险自行确认分诊等级。'
                  : decisionDispStreaming
                    ? '正在生成立即处置与分诊要点，伤标结论稍后揭示。'
                    : '正在融合多模态证据，生成分诊等级、去向与处置优先级。'}
              </div>
              {!triageSettled ? (
                <div style={S.decisionPendingBar}>
                  <span className="wt-loaderbar" />
                </div>
              ) : null}
              <div style={S.decisionHeroMeta}>
                <span>当前场景：{displaySceneLabel || sceneLabel}</span>
                <span>已接入证据：{evidenceCount || '0'} 项</span>
                <span>输出状态：{triageSettled ? '已完成' : '持续推理中'}</span>
              </div>
            </div>
          )}
        </div>
        <div style={S.decisionHeroSide}>
          <div style={S.decisionHeroSideLabel}>{phaseLabel || '待开始'}</div>
          {showTriageResult ? (
            <div style={S.decisionHeroSideValue}>{triage.zh}</div>
          ) : (
            <div style={S.decisionHeroSideLoading}>
              {triageSettled ? (
                <span style={{ fontSize: 13, fontWeight: 700, opacity: 0.92 }}>待解析</span>
              ) : (
                <>
                  <span className="wt-loaderdot" />
                  <span className="wt-loaderdot" />
                  <span className="wt-loaderdot" />
                </>
              )}
            </div>
          )}
        </div>
      </div>
      <div style={{ ...S.decisionGrid, ...(isMobile ? S.decisionGridStack : {}) }}>
        <div style={S.decisionMain}>
          <div style={S.decisionSectionHead}>
            <span style={S.decisionSectionLabel}>立即处置</span>
            <span style={S.decisionSectionHint}>先处置，再补充完整报告</span>
          </div>
          {decisionDispBody ? (
            <div className="wt-act" style={S.bigBody}>
              <ReactMarkdown remarkPlugins={REMARK_PLUGINS}>{decisionDispBody}</ReactMarkdown>
              {decisionDispStreaming && <span className="wt-cursor" />}
            </div>
          ) : (
            <div style={S.assessLoading}>正在生成处置措施…<span className="wt-cursor" /></div>
          )}
        </div>
        <div style={S.decisionAside}>
          <div style={S.decisionAsideBlock}>
            <div style={S.decisionAsideLabel}>首要风险</div>
            {renderAsidePoints(riskPoints, decisionDispStreaming ? '正在汇总关键风险…' : '暂无关键风险摘要。')}
          </div>
          <div style={S.decisionAsideBlock}>
            <div style={S.decisionAsideLabel}>安全禁忌</div>
            {renderAsidePoints(safetyPoints, decisionDispStreaming ? '正在整理安全禁忌…' : '完整禁忌项将在完整研判中展开。')}
          </div>
          <div style={S.decisionAsideBlock}>
            <div style={S.decisionAsideLabel}>状态</div>
            <div style={S.decisionAsideText}>
              {decisionRevealed
                ? '研判已完成，可展开完整报告或进入下一场景。'
                : decisionDispStreaming
                  ? '分诊总结生成中，伤标结论稍后揭示。'
                  : '处置建议生成中，证据链见下方。'}
            </div>
          </div>
        </div>
      </div>
    </div>
  ) : null);

  const briefingRestEl = (
    <>
      {/* 后出场插到最上方：分诊结论 → 完整研判 → 多模态过程 */}
      {decisionCardEl()}

      {showReportModule && (
        <div key="briefing-report" className="wt-result-enter" style={{ ...S.section, ...S.subtleSection }}>
          <div style={S.sectionHead}>
            <span style={S.quietTitle}>完整研判</span>
            <span style={S.sectionHint}>{phase === 'assessing' ? '正在生成完整报告' : '按需展开查看全文'}</span>
            <button type="button" className="wt-hit wt-hit--ghost" style={S.sectionToggle} onClick={() => setReportExpanded((v) => !v)}>
              {reportExpanded ? '收起研判 ▴' : '查看完整研判 ▾'}
            </button>
          </div>
          {reportExpanded ? (
            <>
              {assessment || reportText ? (
                <div className="wt-report wt-report-cmp" style={S.report}>
                  <CompareReportView
                    text={reportText || assessment}
                    streaming={phase === 'assessing'}
                    animate={phase !== 'assessing'}
                  />
                  {phase === 'assessing' && <span className="wt-cursor" />}
                </div>
              ) : (
                <div style={S.assessLoading}>正在生成评估分析…<span className="wt-cursor" /></div>
              )}
            </>
          ) : (
            <div style={S.reportPreview}>
              完整五段报告已生成。分诊结论见上方；可按需展开查阅全文。
            </div>
          )}
        </div>
      )}

      {showProcessModule && (
        <div key="briefing-process" className="wt-result-enter" style={{ ...S.section, ...S.subtleSection }}>
          <div style={S.sectionHead}>
            <span style={S.quietTitle}>多模态分析过程</span>
            <span style={S.sectionHint}>{phase === 'analyzing' ? '证据链动态生成中' : processCollapsed ? '已自动收起为摘要' : '展开查看完整过程'}</span>
            {(phase === 'assessing' || phase === 'done') && (
              <button type="button" className="wt-hit wt-hit--ghost" style={S.sectionToggle} onClick={() => setProcessCollapsed((v) => !v)}>
                {processCollapsed ? '展开过程 ▾' : '收起过程 ▴'}
              </button>
            )}
          </div>
          {processCollapsed ? (
            <div style={S.cotSummary}>
              {evidenceRows.map(({ key, m, r }) => (
                <div key={key} style={S.cotSummaryRow}>
                  <span style={{ ...S.cotSummaryDot, background: MODAL_COLOR[m.key] || 'var(--brand)' }} />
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
                      <span style={S.cotStatus}>{st.status === 'thinking' ? '处理中' : '已完成'}</span>
                    </div>
                    {st.img ? (
                      <div style={S.cotPerceive}>
                        <div style={S.cotThumbWrap}>
                          <ZoomableImage src={st.img} alt={st.title} style={S.cotThumb} />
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

            {phase === 'done' && decisionRevealed && (
        <div style={S.nextBar}>
          {isDemoHistoryRoundOpen ? (
            <>
              <div style={S.nextHint}>
                {demoHistoryDraftDirty
                  ? '历史场景输入已修改，重新分析成功后将覆盖原记录。'
                  : `正在查看历史场景“${displaySceneLabel || sceneLabel}”。`}
              </div>
              <div style={S.nextBtns}>
                <button
                  type="button"
                  className="wt-hit wt-hit--primary"
                  style={S.nextBtn}
                  onClick={returnFromDemoHistory}
                  disabled={demoHistorySwitchDisabled}
                >
                  ← {demoHistoryReturnText}
                </button>
              </div>
            </>
          ) : (
            <>
              <div style={S.nextHint}>
                {isChainEnd
                  ? '已到达救治链路末端，该伤员各阶梯处置完成'
                  : mockMode
                    ? `本场景（${displaySceneLabel || sceneLabel}）研判完成，可沿分级救治阶梯继续下一场景`
                    : `本场景（${displaySceneLabel || sceneLabel}）研判完成，可继续追加下一场景处置`}
              </div>
              <div style={S.nextBtns}>
                {!isChainEnd && (
                  <button type="button" className="wt-hit wt-hit--primary" style={S.nextBtn} onClick={onNextScene} disabled={isBriefingExiting}>
                    {isBriefingExiting ? '切换中…' : '进入下一场景'}
                  </button>
                )}
                <button type="button" className={`wt-hit ${isChainEnd ? 'wt-hit--primary' : 'wt-hit--outline'}`} style={isChainEnd ? S.nextBtn : S.nextBtnGhost} onClick={onNewCase} disabled={isBriefingExiting}>
                  {isBriefingExiting ? '切换中…' : '新建伤员'}
                </button>
              </div>
            </>
          )}
        </div>
      )}
    </>
  );

  return (
    <div className="wt-root" data-theme={theme} style={S.page}>

      <div style={S.appShell}>
        {isMobile && sidebarOpen && (
          <button
            type="button"
            aria-label="关闭菜单"
            style={S.sidebarBackdrop}
            onClick={() => setSidebarOpen(false)}
          />
        )}

        <aside
          style={{
            ...S.sidebar,
            ...(sidebarOpen ? S.sidebarOpen : S.sidebarCollapsed),
            ...(isMobile ? S.sidebarMobile : S.sidebarDocked),
            ...(isMobile && sidebarOpen ? S.sidebarMobileOpen : {}),
          }}
        >
          <div style={S.sidebarTop}>
            {sidebarOpen ? (
              <div style={S.sidebarBrand}>
                <div style={S.sidebarLogo}>
                  <BrandLogoButton
                    size={34}
                    variant={logoVariant}
                    onCycle={cycleLogoVariant}
                    frameStyle={{
                      ...S.logoFrameBtnSm,
                      boxShadow: LOGO_FRAME_SHADOW_SM[logoVariant],
                    }}
                  />
                </div>
                <div style={S.sidebarBrandText}>
                  <div style={S.sidebarBrandTitle}>{SYSTEM_NAME}</div>
                  <div style={S.sidebarBrandSub}>{SYSTEM_TAGLINE}</div>
                </div>
              </div>
            ) : (
              <div style={S.sidebarLogo}>
                <BrandLogoButton
                  size={32}
                  variant={logoVariant}
                  onCycle={cycleLogoVariant}
                  frameStyle={{
                    ...S.logoFrameBtnSm,
                    boxShadow: LOGO_FRAME_SHADOW_SM[logoVariant],
                  }}
                />
              </div>
            )}
            <button
              type="button"
              className="wt-hit wt-hit--icon"
              style={S.sidebarToggle}
              title={sidebarOpen ? '收起菜单' : '展开菜单'}
              aria-label={sidebarOpen ? '收起菜单' : '展开菜单'}
              onClick={toggleSidebar}
            >
              {sidebarOpen ? '‹' : '›'}
            </button>
          </div>

          {sidebarOpen && <div style={S.sidebarSectionLabel}>工作视图</div>}
          <nav style={S.sidebarNav}>
            {VIEW_NAV.map((item) => {
              const active = viewMode === item.id;
              return (
                <button
                  key={item.id}
                  type="button"
                  className={`wt-hit wt-hit--nav${active ? ' wt-hit--active' : ''}`}
                  title={item.label}
                  style={{
                    ...S.sidebarItem,
                    ...(active ? S.sidebarItemActive : {}),
                    ...(!sidebarOpen ? S.sidebarItemCollapsed : {}),
                  }}
                  onClick={() => selectView(item.id)}
                >
                  <span style={{ ...S.sidebarIcon, ...(active ? S.sidebarIconActive : {}) }}>{item.icon}</span>
                  {sidebarOpen && (
                    <span style={S.sidebarItemText}>
                      <span style={S.sidebarItemLabel}>{item.label}</span>
                      <span style={S.sidebarItemHint}>{item.hint}</span>
                    </span>
                  )}
                </button>
              );
            })}
          </nav>

          <div style={S.sidebarFooter}>
            {sidebarOpen && <div style={S.sidebarSectionLabel}>界面风格</div>}
            <div style={{ ...S.sidebarThemeRow, ...(!sidebarOpen ? S.sidebarThemeRowCollapsed : {}) }}>
              {THEME_OPTIONS.map((t) => (
                <button
                  key={t.id}
                  type="button"
                  className={`wt-hit wt-hit--nav${theme === t.id ? ' wt-hit--active' : ''}`}
                  title={t.label}
                  style={{
                    ...S.sidebarThemeBtn,
                    ...(theme === t.id ? S.sidebarThemeBtnActive : {}),
                    ...(!sidebarOpen ? S.sidebarThemeBtnCollapsed : {}),
                  }}
                  onClick={() => setTheme(t.id)}
                >
                  {sidebarOpen ? t.label : t.short}
                </button>
              ))}
            </div>
          </div>
        </aside>

        <div style={S.mainColumn}>
      {/* 顶部标题栏 */}
      <div style={S.header}>
        <div style={S.headerLeft}>
          {isMobile && (
            <button
              type="button"
              className="wt-hit wt-hit--icon"
              style={S.menuBtn}
              aria-label="打开菜单"
              onClick={() => setSidebarOpen(true)}
            >
              ☰
            </button>
          )}
          <div>
            <div style={S.title}>{pageMeta.title}</div>
            <div style={S.subtitle}>{pageMeta.subtitle}</div>
          </div>
        </div>
        <div style={S.headerRight}>
          <span style={{ ...S.statusDot, background: statusColor }} />
          <span style={{ color: statusColor, fontWeight: 600 }}>{statusText}</span>
          {finishedAt && <span style={S.timeText}>分析时间：{finishedAt.toLocaleString('zh-CN')}</span>}
          {onExit && (
            <button type="button" className="wt-hit wt-hit--ghost" style={S.exitBtn} onClick={onExit}>返回助手</button>
          )}
        </div>
      </div>

      <div
        style={{
        ...S.body,
        ...(!splitView ? S.bodyLanding : {}),
        ...(splitView ? S.bodySplit : {}),
      }}>
        <>
        {useBriefingGrid ? (
        <div
          className={`wt-workspace-split${briefingTransitionClass ? ` ${briefingTransitionClass}` : ''}${morph.isMorphing ? ' wt-workspace-split--morph' : ''}`}
          data-left-collapsed={inputCollapsed ? '1' : '0'}
        >
          {briefingHeadBlock}
          <div
            className="wt-left-rail-panel"
            data-collapsed={inputCollapsed ? '1' : '0'}
            style={{ ...S.leftColInGrid, ...(inputCollapsed ? S.leftColRail : {}) }}
          >
            <button
              type="button"
              className="wt-hit wt-hit--ghost wt-left-rail-toggle"
              style={S.leftColExpandBtn}
              onClick={() => setInputCollapsed(false)}
              title="展开输入信息"
              aria-label="展开输入信息"
            >
              展开 ›
            </button>
            <div className="wt-left-rail-body" style={S.leftColBody}>
              {inputComposer}
              {inputExtras}
            </div>
          </div>
          <div className="wt-right-col-inner wt-right-col-main">
            {briefingRestEl}
          </div>
        </div>
        ) : splitView ? (
        <div
          className={briefingTransitionClass || undefined}
          style={{ ...S.workspace, ...(isMobile ? S.workspaceStack : {}) }}
        >
          <div style={{ ...S.leftCol, ...(splitView && !isMobile ? S.leftColSplit : S.leftColFull) }}>
            <Section
              index="入"
              title="输入信息"
              tone="input"
              extra={(
                <button type="button" className="wt-hit wt-hit--ghost" style={S.sectionToggle} onClick={() => setInputCollapsed((v) => !v)}>
                  {inputCollapsed ? '展开 ▾' : '收起 ▴'}
                </button>
              )}
            >
              {!inputCollapsed ? (
                <>
                  {inputComposer}
                </>
              ) : (
                <div style={S.icMeta}>场景：{sceneLabel} · {usedModalityLabels || '仅文本描述'}</div>
              )}
              {!inputCollapsed && inputExtras}
            </Section>
          </div>
          <div style={S.rightCol} className="wt-slidein">
            {briefingHeadBlock}
            {briefingRestEl}
          </div>
        </div>
        ) : (
          <div
            style={S.landingShell}
            className={isBriefingEntering ? 'wt-briefing-enter' : undefined}
          >
            <div className={isBriefingEntering ? 'wt-landing-enter-target' : undefined}>
              {inputBody}
            </div>
          </div>
        )}

        {splitView && flowHistoryBlock && (
          <div style={S.flowHistorySection} className={briefingTransitionClass || undefined}>
            {flowHistoryBlock}
          </div>
        )}

        </>

        <div style={S.footer}>
          本系统输出内容由 AI 模型生成，仅供辅助参考，不能替代专业临床医生判断，请结合医护经验与实际情况综合决策。
        </div>
      </div>
        </div>{/* /mainColumn */}
      </div>{/* /appShell */}

      {hoveredSceneTab && sceneTipAnchor && (() => {
        const tip = sceneNavItem(hoveredSceneTab, mockMode ? (demoCaseId || 'eval') : undefined, briefingEchelonOpts);
        if (!tip?.hint) return null;
        return (
          <div
            id={`scene-tip-${hoveredSceneTab}`}
            role="tooltip"
            className={`wt-scene-tip ${sceneTipAnchor.placeLeft ? 'wt-scene-tip--left' : 'wt-scene-tip--right'}`}
            style={{
              left: sceneTipAnchor.x,
              top: sceneTipAnchor.y,
              transform: sceneTipAnchor.placeLeft ? 'translate(calc(-100% - 10px), -50%)' : 'translate(10px, -50%)',
            }}
          >
            <span className="wt-scene-tip-label">{tip.label}</span>
            <p className="wt-scene-tip-body">{tip.hint}</p>
          </div>
        );
      })()}

      {historyDiscardIntent && (
        <div
          style={S.uploadDialogOverlay}
          role="presentation"
          onClick={closeHistoryDiscardDialog}
        >
          <div
            style={{ ...S.uploadDialog, maxWidth: 430 }}
            role="dialog"
            aria-modal="true"
            aria-labelledby="history-discard-dialog-title"
            aria-describedby="history-discard-dialog-description"
            onClick={(event) => event.stopPropagation()}
          >
            <div style={S.uploadDialogHead}>
              <div id="history-discard-dialog-title" style={S.uploadDialogTitle}>放弃未分析的修改？</div>
              <div id="history-discard-dialog-description" style={S.uploadDialogSub}>
                当前历史场景的输入已经修改，但尚未重新分析。离开后这些修改不会保存。
              </div>
            </div>
            <div style={S.uploadDialogActions}>
              <button
                type="button"
                className="wt-hit wt-hit--ghost"
                style={S.uploadDialogCancel}
                onClick={closeHistoryDiscardDialog}
                autoFocus
              >
                继续编辑
              </button>
              <button
                type="button"
                className="wt-hit wt-hit--primary"
                style={S.uploadDialogConfirm}
                onClick={confirmHistoryDiscard}
              >
                {historyDiscardIntent === 'switch' ? '放弃修改并切换' : '放弃修改并返回'}
              </button>
            </div>
          </div>
        </div>
      )}
      {toast && (
        <div
          style={{
            ...S.toast,
            ...(toast.type === 'success' ? S.toastSuccess : toast.type === 'info' ? S.toastInfo : S.toastError),
          }}
          role="status"
        >
          {toast.message}
        </div>
      )}
    </div>
  );
}
