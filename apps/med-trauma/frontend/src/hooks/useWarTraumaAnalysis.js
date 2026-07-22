import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import {
  API_BASE,
  DEFAULT_DESC,
  MODALITIES,
  MODAL_COLOR,
  SCENES,
  TRIAGE,
  baseSceneId,
  descOfScene,
  echelonOfScene,
  hasInputImage,
  levelOfScene,
  mockThumbFor,
  sceneNavItem,
  stageOrderOfCase,
  stageSample,
} from '../warTrauma/constants';
import {
  countFindings,
  deriveSupport,
  parseDest,
  parseSections,
  extractBriefingKeyPoints,
  parseBriefingSections,
  resolveBriefingDest,
  resolveBriefingTriage,
  buildLlmImagePayload,
  sectionByNo,
  sleep,
} from '../warTrauma/utils';
import { navigateToView } from '../warTrauma/viewRoute';
import {
  descFromBundle,
  mockThumbFromBundle,
  stageSampleFromBundle,
} from '../warTrauma/compareEvalBriefing';
import {
  extractImageFusionSummary,
  extractSection1Body,
  findSection2Start,
  firstSentence,
  readSSEJson,
} from '../warTrauma/liveAnalysisStream';
import {
  cloneBriefingInputs,
  replaceBriefingRoundById,
} from '../warTrauma/briefingRoundHistory';
import {
  buildLiveBriefingRequest,
  createBriefingRunInput,
  splitImageAnalysisText,
} from '../warTrauma/briefingImageAnalysis';

export default function useWarTraumaAnalysis({
  scene,
  setScene,
  mockMode,
  demoCaseId,
  description,
  inputs,
  uploadOrder = [],
  model,
  setInputCollapsed,
  setFlowCollapsed,
  setDescEditing,
  evalBundle = null,
  viewMode = 'briefing',
  replayReadOnly = false,
  onRoundOverwrite = null,
}) {
  const [phase, setPhase] = useState('idle');
  const [modalityResults, setModalityResults] = useState({});
  /** 多模态过程「综合判读」正文（有则展示在融合卡） */
  const [fusionText, setFusionText] = useState('');
  const [assessment, setAssessment] = useState('');
  const [finishedAt, setFinishedAt] = useState(null);
  const [errorMsg, setErrorMsg] = useState('');
  const [processCollapsed, setProcessCollapsed] = useState(false);
  const [reportExpanded, setReportExpanded] = useState(false);
  const [decisionRevealed, setDecisionRevealed] = useState(false);
  /** 分诊结论卡内「立即处置」等总结的流式回放（完整研判结束后） */
  const [decisionSummaryStreaming, setDecisionSummaryStreaming] = useState(false);
  const [decisionSummaryText, setDecisionSummaryText] = useState('');
  const [rounds, setRounds] = useState([]);
  /** 最近一次分析对应的场景（右侧结果冻结用；切场景不改结果） */
  const [resultScene, setResultScene] = useState(null);
  const [resultSceneLabel, setResultSceneLabel] = useState('');
  const [resultDescription, setResultDescription] = useState('');
  const [completedRunVersion, setCompletedRunVersion] = useState(0);

  const abortRef = useRef(null);
  const mockCancelRef = useRef(false);
  const currentRef = useRef(null);
  const revealTimerRef = useRef(null);
  const collapseTimerRef = useRef(null);
  const summaryStreamTimerRef = useRef(null);
  const onRoundOverwriteRef = useRef(onRoundOverwrite);
  const runInputSnapshotRef = useRef(null);
  const pendingRoundOverwriteRef = useRef(null);
  const restoredWorkbenchRef = useRef(false);
  const assessmentRef = useRef('');
  const sceneHasImageRef = useRef(false);

  const clearRevealTimers = () => {
    if (revealTimerRef.current) clearTimeout(revealTimerRef.current);
    if (collapseTimerRef.current) clearTimeout(collapseTimerRef.current);
    if (summaryStreamTimerRef.current) clearTimeout(summaryStreamTimerRef.current);
    revealTimerRef.current = null;
    collapseTimerRef.current = null;
    summaryStreamTimerRef.current = null;
  };

  useEffect(() => {
    onRoundOverwriteRef.current = onRoundOverwrite;
  }, [onRoundOverwrite]);

  const caseNavId = demoCaseId || 'eval';
  const evalCaseOpts = useMemo(() => (
    evalBundle ? {
      stageOrder: evalBundle.stageOrder,
      getSample: (sid) => stageSampleFromBundle(evalBundle, sid),
    } : {}
  ), [evalBundle]);

  const resolveStageSample = (sid) => (
    evalBundle
      ? stageSampleFromBundle(evalBundle, sid)
      : stageSample(sid, demoCaseId)
  );

  const resolveMockThumb = (key, sid) => (
    evalBundle
      ? mockThumbFromBundle(evalBundle, sid, key)
      : mockThumbFor(key, sid, demoCaseId)
  );

  const resolveDesc = (sid) => (
    evalBundle
      ? descFromBundle(evalBundle, sid)
      : descOfScene(sid, demoCaseId)
  );

  const navOpts = useMemo(() => ({
    historyScenes: rounds.map((r) => r.scene),
    ...evalCaseOpts,
  }), [rounds, evalCaseOpts]);

  const canRun = !replayReadOnly && (phase === 'idle' || phase === 'done' || phase === 'error');
  const sceneHasAttachedImage = useMemo(
    () => MODALITIES.some((m) => hasInputImage(inputs[m.key]) || !!resolveMockThumb(m.key, scene))
      || Object.keys(modalityResults).length > 0,
    [inputs, modalityResults, scene, demoCaseId, evalBundle],
  );

  useEffect(() => {
    sceneHasImageRef.current = sceneHasAttachedImage;
  }, [sceneHasAttachedImage]);

  useEffect(() => {
    assessmentRef.current = assessment;
  }, [assessment]);

  const finishDecisionSummary = useCallback((fullText = '') => {
    setDecisionSummaryText(fullText);
    setDecisionSummaryStreaming(false);
    setDecisionRevealed(true);
    if (sceneHasImageRef.current) {
      collapseTimerRef.current = setTimeout(() => {
        setProcessCollapsed(true);
        setReportExpanded(false);
      }, 400);
    }
  }, []);

  const startDecisionSummaryStream = useCallback((fullText) => {
    clearRevealTimers();
    const target = String(fullText || '');
    setDecisionRevealed(false);
    setDecisionSummaryStreaming(true);
    setDecisionSummaryText('');
    if (!target) {
      finishDecisionSummary('');
      return;
    }
    let cursor = 0;
    const step = Math.max(3, Math.ceil(target.length / 180));
    const tick = () => {
      cursor = Math.min(cursor + step, target.length);
      setDecisionSummaryText(target.slice(0, cursor));
      if (cursor >= target.length) {
        finishDecisionSummary(target);
        return;
      }
      summaryStreamTimerRef.current = setTimeout(tick, 18);
    };
    // 完整研判结束后稍停再出分诊卡，保证出场节奏
    summaryStreamTimerRef.current = setTimeout(tick, 120);
  }, [finishDecisionSummary]);

  useEffect(() => {
    clearRevealTimers();

    if (restoredWorkbenchRef.current && phase === 'done') return undefined;
    if (phase !== 'done') restoredWorkbenchRef.current = false;

    if (phase === 'done' && pendingRoundOverwriteRef.current) {
      const secs = parseBriefingSections(assessmentRef.current);
      const body = sectionByNo(secs, '二')?.body || assessmentRef.current || '';
      setDecisionSummaryText(body);
      setDecisionSummaryStreaming(false);
      setDecisionRevealed(true);
      setProcessCollapsed(true);
      setReportExpanded(true);
      return undefined;
    }

    if (phase === 'analyzing') {
      setDecisionRevealed(false);
      setDecisionSummaryStreaming(false);
      setDecisionSummaryText('');
      setProcessCollapsed(false);
      setReportExpanded(false);
      return undefined;
    }

    if (phase === 'assessing') {
      setDecisionRevealed(false);
      setDecisionSummaryStreaming(false);
      setDecisionSummaryText('');
      setProcessCollapsed(true);
      setReportExpanded(true);
      return undefined;
    }

    if (phase === 'done') {
      // 完整研判流式结束后：再出场分诊结论，总结流式回放，结束后揭示伤标
      const secs = parseBriefingSections(assessmentRef.current);
      const body = sectionByNo(secs, '二')?.body || assessmentRef.current || '';
      setProcessCollapsed(true);
      setReportExpanded(true);
      startDecisionSummaryStream(body);
    }

    return () => {
      clearRevealTimers();
    };
  }, [phase, startDecisionSummaryStream]);

  useEffect(() => {
    if (phase !== 'idle') setDescEditing(false);
  }, [phase, setDescEditing]);

  const resetRun = () => {
    clearRevealTimers();
    setModalityResults({});
    setFusionText('');
    setAssessment('');
    setFinishedAt(null);
    setErrorMsg('');
    setProcessCollapsed(false);
    setReportExpanded(false);
    setDecisionRevealed(false);
    setDecisionSummaryStreaming(false);
    setDecisionSummaryText('');
    setResultScene(null);
    setResultSceneLabel('');
    setResultDescription('');
    runInputSnapshotRef.current = null;
    pendingRoundOverwriteRef.current = null;
    restoredWorkbenchRef.current = false;
  };

  const bindResultScene = useCallback((sceneId, label, desc = '') => {
    setResultScene(sceneId);
    setResultSceneLabel(label || '');
    setResultDescription(desc || '');
  }, []);

  const prepareNewBriefing = useCallback(() => {
    setRounds([]);
    resetRun();
    setPhase('idle');
  }, []);

  const exportWorkbenchSnapshot = useCallback(() => ({
    phase,
    modalityResults,
    fusionText,
    assessment,
    finishedAt: finishedAt ? finishedAt.toISOString() : null,
    errorMsg,
    processCollapsed,
    reportExpanded,
    decisionRevealed,
    decisionSummaryStreaming,
    decisionSummaryText,
    resultScene,
    resultSceneLabel,
    resultDescription,
    runInputSnapshot: runInputSnapshotRef.current,
  }), [
    phase,
    modalityResults,
    fusionText,
    assessment,
    finishedAt,
    errorMsg,
    processCollapsed,
    reportExpanded,
    decisionRevealed,
    decisionSummaryStreaming,
    decisionSummaryText,
    resultScene,
    resultSceneLabel,
    resultDescription,
  ]);

  const exportAnalysisSnapshot = useCallback(() => ({
    ...exportWorkbenchSnapshot(),
    rounds,
  }), [exportWorkbenchSnapshot, rounds]);

  const importWorkbenchSnapshot = useCallback((snap) => {
    clearRevealTimers();
    if (!snap) return false;
    restoredWorkbenchRef.current = true;
    setPhase(snap.phase || 'idle');
    setModalityResults(snap.modalityResults || {});
    setFusionText(snap.fusionText || '');
    setAssessment(snap.assessment || '');
    setFinishedAt(snap.finishedAt ? new Date(snap.finishedAt) : null);
    setErrorMsg(snap.errorMsg || '');
    setProcessCollapsed(!!snap.processCollapsed);
    setReportExpanded(!!snap.reportExpanded);
    setDecisionRevealed(!!snap.decisionRevealed);
    setDecisionSummaryStreaming(false);
    setDecisionSummaryText(
      snap.decisionSummaryText
      || sectionByNo(parseBriefingSections(snap.assessment || ''), '二')?.body
      || snap.assessment
      || '',
    );
    setResultScene(snap.resultScene || null);
    setResultSceneLabel(snap.resultSceneLabel || '');
    setResultDescription(snap.resultDescription || '');
    runInputSnapshotRef.current = snap.runInputSnapshot || null;
    pendingRoundOverwriteRef.current = null;
    return true;
  }, []);

  const importAnalysisSnapshot = useCallback((snap) => {
    if (!snap) {
      prepareNewBriefing();
      return;
    }
    importWorkbenchSnapshot(snap);
    setRounds(Array.isArray(snap.rounds) ? snap.rounds : []);
  }, [prepareNewBriefing, importWorkbenchSnapshot]);

  /** 切换场景时清空当前场景研判态，保留已归档轮次 */
  const resetSceneWorkbench = useCallback(() => {
    resetRun();
    setPhase('idle');
  }, []);

  const handleEvent = (evt) => {
    switch (evt.type) {
      case 'meta':
        setModalityResults(() => {
          const init = {};
          (evt.modalities || []).forEach((m) => {
            init[m.key] = {
              ...m,
              id: m.id || m.key,
              modalityKey: m.modalityKey || m.key,
              label: m.label,
              text: '',
              conclusion: '',
              status: 'pending',
            };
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
        setProcessCollapsed(true);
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
        setCompletedRunVersion((version) => version + 1);
        break;
      default:
        break;
    }
  };

  const emitStream = async (text, makeEvt, delay = 16, size = 2) => {
    for (let i = 0; i < text.length; i += size) {
      if (mockCancelRef.current) return false;
      handleEvent(makeEvt(text.slice(i, i + size)));
      await sleep(delay);
    }
    return true;
  };

  const applyImageSectionResults = (imageItems, sectionText, final = false) => {
    const { parts, synthesis } = splitImageAnalysisText(sectionText, imageItems, { final });
    setFusionText(synthesis || '');
    setModalityResults((prev) => Object.fromEntries(imageItems.map((item, index) => {
      const text = parts[index] || '';
      const conclusion = final
        ? (extractImageFusionSummary(text) || firstSentence(text))
        : '';
      return [item.id, {
        ...(prev[item.id] || {}),
        ...item,
        text,
        conclusion,
        status: final ? 'done' : 'streaming',
        ...(final ? {
          findings: countFindings(text),
          support: deriveSupport(text || conclusion),
        } : {}),
      }];
    })));
  };

  const runLiveFlow = async (runInput) => {
    mockCancelRef.current = false;
    const controller = new AbortController();
    abortRef.current = controller;

    const imageItems = runInput.imageItems || [];
    let assessmentStarted = imageItems.length === 0;
    let fullText = '';

    if (imageItems.length) {
      setFusionText('');
      setModalityResults(Object.fromEntries(imageItems.map((item) => [item.id, {
        ...item,
        text: '',
        conclusion: '',
        status: 'streaming',
      }])));
    } else {
      setFusionText('');
      handleEvent({ type: 'assessment_start' });
    }

    const syncImageSection = (full, final = false) => {
      const splitAt = findSection2Start(full);
      const sec1Raw = splitAt >= 0 ? full.slice(0, splitAt) : full;
      const sec1Body = extractSection1Body(sec1Raw);
      applyImageSectionResults(imageItems, sec1Body, final);
    };

    try {
      const images = await buildLlmImagePayload(
        runInput.inputs,
        imageItems,
      );
      const resp = await fetch(`${API_BASE}/analyze/stream`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(buildLiveBriefingRequest(runInput, images)),
        signal: controller.signal,
      });

      if (!resp.ok) {
        const detail = await resp.text();
        let message = detail || `请求失败 (${resp.status})`;
        try {
          const parsed = JSON.parse(detail);
          message = parsed.detail || parsed.error || message;
        } catch {
          // keep raw text
        }
        handleEvent({ type: 'error', error: message });
        setPhase('error');
        return;
      }

      for await (const evt of readSSEJson(resp.body)) {
        if (mockCancelRef.current) break;

        if (evt.type === 'token' && evt.token) {
          fullText += evt.token;

          if (imageItems.length && !assessmentStarted) {
            syncImageSection(fullText);
            const splitAt = findSection2Start(fullText);
            if (splitAt >= 0) {
              assessmentStarted = true;
              syncImageSection(fullText, true);
              handleEvent({ type: 'assessment_start' });
              if (fullText) {
                handleEvent({ type: 'token', scope: 'assessment', token: fullText });
              }
            }
          } else {
            handleEvent({ type: 'token', scope: 'assessment', token: evt.token });
          }
        } else if (evt.type === 'error') {
          handleEvent({ type: 'error', error: evt.error || '生成失败' });
          setPhase('error');
          return;
        } else if (evt.type === 'done') {
          if (imageItems.length && !assessmentStarted && fullText.trim()) {
            syncImageSection(fullText, true);
            handleEvent({ type: 'assessment_start' });
            handleEvent({ type: 'token', scope: 'assessment', token: fullText });
          }
          handleEvent({ type: 'done' });
        }
      }
    } catch (err) {
      if (mockCancelRef.current || err.name === 'AbortError') {
        setPhase((p) => (p === 'analyzing' || p === 'assessing' ? 'done' : p));
        return;
      }
      handleEvent({ type: 'error', error: err.message || '模型调用失败' });
      setPhase('error');
    }
  };

  const runMockFlow = async (runInput) => {
    mockCancelRef.current = false;
    const sample = resolveStageSample(runInput.scene) || resolveStageSample('point_of_injury');
    const imageItems = runInput.imageItems || [];
    const secs = parseBriefingSections(sample?.output || '');
    const imgSec = sectionByNo(secs, '一');
    const imgText = imgSec ? imgSec.body : '创面图判读中…';

    if (imageItems.length) {
      setFusionText('');
      setModalityResults(Object.fromEntries(imageItems.map((item) => [item.id, {
        ...item,
        text: '',
        conclusion: '',
        status: 'streaming',
      }])));
      await sleep(300);

      let streamedImageText = '';
      for (let i = 0; i < imgText.length; i += 4) {
        if (mockCancelRef.current) { setPhase('done'); setFinishedAt(new Date()); return; }
        streamedImageText += imgText.slice(i, i + 4);
        applyImageSectionResults(imageItems, streamedImageText, false);
        await sleep(7);
      }
      applyImageSectionResults(imageItems, imgText, true);
      await sleep(300);
    }

    handleEvent({ type: 'assessment_start' });
    await sleep(300);
    const ok2 = await emitStream(sample?.output || '', (t) => ({ type: 'token', scope: 'assessment', token: t }), 7, 4);
    if (!ok2) { setPhase('done'); setFinishedAt(new Date()); return; }
    handleEvent({ type: 'done' });
  };

  const handleAnalyze = async ({ overwriteRoundId = null } = {}) => {
    if (!canRun || replayReadOnly) return;
    const runScene = scene;
    const runLabel = sceneNavItem(runScene, caseNavId, navOpts)?.label
      || SCENES.find((s) => s.id === baseSceneId(runScene))?.label || '';
    const runInput = createBriefingRunInput({
      caseId: demoCaseId,
      scene: runScene,
      sceneLabel: runLabel,
      description,
      inputs,
      uploadOrder,
      model,
      mockMode,
    }, MODALITIES);
    resetRun();
    pendingRoundOverwriteRef.current = overwriteRoundId;
    restoredWorkbenchRef.current = false;
    runInputSnapshotRef.current = runInput;
    bindResultScene(runScene, runLabel, description);
    setInputCollapsed(false);
    setFlowCollapsed(true);
    navigateToView(viewMode);
    setPhase('analyzing');

    if (mockMode) {
      await runMockFlow(runInput);
      return;
    }

    await runLiveFlow(runInput);
  };

  const handleStop = () => {
    mockCancelRef.current = true;
    pendingRoundOverwriteRef.current = null;
    if (abortRef.current) abortRef.current.abort();
    setPhase((p) => (p === 'analyzing' || p === 'assessing' ? 'done' : p));
  };

  useEffect(() => {
    if (phase === 'error') pendingRoundOverwriteRef.current = null;
  }, [phase]);

  const sections = useMemo(() => parseBriefingSections(assessment), [assessment]);

  // 感知卡已抽出的影像判读，回填到完整研判第一段（兼容旧流：assessment 曾从「二、」起记）
  const reportText = useMemo(() => {
    const sec1 = sectionByNo(sections, '一');
    if (sec1?.body?.trim()) return assessment;
    const modBody = Object.values(modalityResults)
      .filter((result) => String(result?.text || '').trim())
      .map((result) => `### [${result.imageId || result.id}] ${result.label}\n${String(result.text).trim()}`)
      .join('\n\n');
    if (!modBody) return assessment;
    const prefix = `一、图像/影像判读\n${modBody}\n\n`;
    return `${prefix}${assessment || ''}`.trim();
  }, [assessment, sections, modalityResults]);

  const reportSections = useMemo(
    () => parseBriefingSections(reportText),
    [reportText],
  );

  const stageSampleNow = useMemo(
    () => resolveStageSample(resultScene || scene) || resolveStageSample('point_of_injury'),
    [resultScene, scene, demoCaseId, evalBundle],
  );

  const triageKey = useMemo(() => resolveBriefingTriage({
    assessment: reportText || assessment,
    sections: reportSections.length ? reportSections : sections,
    sample: mockMode ? stageSampleNow : null,
  }), [assessment, reportText, reportSections, sections, mockMode, stageSampleNow]);

  const dest = useMemo(() => resolveBriefingDest({
    assessment: reportText || assessment,
    sections: reportSections.length ? reportSections : sections,
    sample: mockMode ? stageSampleNow : null,
  }), [assessment, reportText, reportSections, sections, mockMode, stageSampleNow]);

  const analysisRows = Object.entries(modalityResults).flatMap(([key, result]) => {
    if (!result) return [];
    const modalityKey = result.modalityKey || key;
    const modality = MODALITIES.find((item) => item.key === modalityKey);
    if (!modality) return [];
    return [{ key, m: modality, r: { ...result, id: result.id || key, modalityKey } }];
  }).sort((a, b) => (a.r.ordinal || 0) - (b.r.ordinal || 0));
  const evidenceRows = analysisRows.filter(({ r }) => r.status === 'done');

  const historyScenes = useMemo(() => rounds.map((r) => r.scene), [rounds]);
  const echelonOpts = useMemo(() => ({
    historyScenes,
    ...evalCaseOpts,
  }), [historyScenes, evalCaseOpts]);

  const sceneLabel = sceneNavItem(scene, caseNavId, echelonOpts)?.label || SCENES.find((s) => s.id === baseSceneId(scene))?.label || '';
  // 右侧结果区展示的场景名：冻结为最近一次分析时的场景，切输入场景不影响
  const displaySceneLabel = (phase !== 'idle' && resultScene)
    ? (resultSceneLabel
      || sceneNavItem(resultScene, caseNavId, echelonOpts)?.label
      || SCENES.find((s) => s.id === baseSceneId(resultScene))?.label
      || sceneLabel)
    : sceneLabel;
  const sceneOrder = mockMode
    ? (evalBundle?.stageOrder || stageOrderOfCase(demoCaseId))
    : SCENES.map((s) => s.id);
  const curBase = baseSceneId(scene);
  const curSceneIdx = sceneOrder.indexOf(curBase);
  const isLastInOrder = curSceneIdx < 0 || curSceneIdx >= sceneOrder.length - 1;
  // 仅演示模式有固定链路末端；非演示可无限追加场景
  const isChainEnd = mockMode && isLastInOrder;
  const isLastScene = isChainEnd;

  let nextSceneId = null;
  if (mockMode) {
    nextSceneId = (!isLastInOrder && curSceneIdx >= 0) ? sceneOrder[curSceneIdx + 1] : null;
  } else if (sceneOrder.length) {
    if (curSceneIdx >= 0 && curSceneIdx < sceneOrder.length - 1) {
      nextSceneId = sceneOrder[curSceneIdx + 1];
    } else {
      const nextBase = sceneOrder[(Math.max(curSceneIdx, 0) + 1) % sceneOrder.length];
      const used = [...rounds.map((r) => r.scene), scene];
      const visit = used.filter((id) => baseSceneId(id) === nextBase).length + 1;
      nextSceneId = visit <= 1 ? nextBase : `${nextBase}#${visit}`;
    }
  }
  const nextSceneLabel = nextSceneId
    ? (sceneNavItem(nextSceneId, caseNavId, echelonOpts)?.label || SCENES.find((s) => s.id === baseSceneId(nextSceneId))?.label || '')
    : '';

  const archiveCurrentScene = (triage) => ({
    id: Date.now(),
    scene: resultScene || scene,
    sceneLabel: displaySceneLabel || sceneLabel,
    level: levelOfScene(resultScene || scene, caseNavId, echelonOpts),
    description: resultDescription || description,
    evidence: evidenceRows.map(({ key, m, r }) => ({
      key, modalityKey: m.key, label: r.label, conclusion: r.conclusion, color: MODAL_COLOR[m.key] || 'var(--brand)',
    })),
    assessment: reportText || assessment,
    triage,
    dest,
    topRisk: (() => {
      const pts = extractBriefingKeyPoints(sectionByNo(reportSections.length ? reportSections : sections, '三')?.body);
      return pts.length ? pts.slice(0, 3).join('；') : '';
    })(),
    finishedAt: finishedAt ? finishedAt.toLocaleString('zh-CN') : '',
    inputSnapshot: runInputSnapshotRef.current || {
      caseId: demoCaseId,
      scene: resultScene || scene,
      description: resultDescription || description,
      inputs: cloneBriefingInputs(inputs),
      uploadOrder: [...uploadOrder],
      model,
      mockMode,
    },
    resultSnapshot: {
      phase: 'done',
      modalityResults,
      fusionText,
      assessment: reportText || assessment,
      finishedAt: finishedAt ? finishedAt.toISOString() : null,
      errorMsg: '',
      processCollapsed: true,
      reportExpanded: true,
      decisionRevealed: true,
      resultScene: resultScene || scene,
      resultSceneLabel: displaySceneLabel || sceneLabel,
      resultDescription: resultDescription || description,
      runInputSnapshot: runInputSnapshotRef.current,
    },
  });

  useEffect(() => {
    if (!completedRunVersion) return;
    const roundId = pendingRoundOverwriteRef.current;
    if (!roundId) return;
    pendingRoundOverwriteRef.current = null;
    const replacement = archiveCurrentScene(TRIAGE[triageKey] || null);
    setRounds((prev) => replaceBriefingRoundById(prev, roundId, (current) => ({
      ...replacement,
      id: current.id,
    })));
    onRoundOverwriteRef.current?.(roundId);
  // The completion counter is the commit boundary; snapshot values are from that completed render.
  // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [completedRunVersion]);

  const handleNextScene = (triage, setDescription, setInputs) => {
    setRounds((prev) => [...prev, archiveCurrentScene(triage)]);
    resetRun();
    setInputs({});
    setInputCollapsed(false);
    setFlowCollapsed(true);
    setPhase('idle');
    if (nextSceneId) {
      setScene(nextSceneId);
      // 非演示自由追加时不强制灌入演示文案，便于用户填写本阶段伤情
      if (mockMode) {
        setDescription(resolveDesc(nextSceneId) || description);
      } else {
        setDescription('');
      }
    }
    setTimeout(() => currentRef.current?.scrollIntoView({ behavior: 'smooth', block: 'start' }), 60);
  };

  const handleNewCase = (setDescription, setInputs, { blank = false } = {}) => {
    setRounds([]);
    resetRun();
    setInputs({});
    setDescription(blank ? '' : DEFAULT_DESC);
    setScene(sceneOrder[0]);
    setInputCollapsed(false);
    setFlowCollapsed(true);
    setPhase('idle');
    setTimeout(() => currentRef.current?.scrollIntoView({ behavior: 'smooth', block: 'start' }), 60);
  };

  const statusText = {
    idle: '待输入',
    analyzing: '多模态感知分析中…',
    assessing: '生成处置建议中…',
    done: '分析完成',
    error: '分析失败',
  }[phase];

  const statusColor = phase === 'done' ? '#52c41a' : phase === 'error' ? '#ff4d4f' : phase === 'idle' ? 'var(--t02)' : 'var(--cursor)';

  return {
    phase,
    modalityResults,
    fusionText,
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
    sceneLabel,
    displaySceneLabel,
    resultScene,
    resultDescription,
    nextSceneLabel,
    isLastScene,
    isChainEnd,
    historyScenes,
    // 历史归档时按当时案例顺序判定阶梯（不含“当前之后”的历史联动，避免把早期重伤组标成术后）
    passedEchelons: new Set(rounds.map((r) => echelonOfScene(r.scene, demoCaseId))),
    // 当前选中 tab 所属分级（术后回转仍归入Ⅱ 早期救治）
    activeEchelonId: echelonOfScene(scene, demoCaseId, echelonOpts),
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
  };
}
