import { useCallback, useEffect, useRef, useState } from 'react';

const INDEX_URL = `${import.meta.env.BASE_URL}data/compare_eval_demo10/index.json`;
const PREFETCH_CONCURRENCY = 4;

export function useEvalCompareData() {
  const [index, setIndex] = useState(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState(null);
  const bundleCache = useRef(new Map());
  const inflight = useRef(new Map());

  useEffect(() => {
    let cancelled = false;
    (async () => {
      try {
        const res = await fetch(INDEX_URL);
        if (!res.ok) throw new Error(`加载评测索引失败 (${res.status})`);
        const data = await res.json();
        if (!cancelled) {
          setIndex(data);
          setError(null);
        }
      } catch (err) {
        if (!cancelled) {
          setError(err?.message || '加载评测数据失败');
        }
      } finally {
        if (!cancelled) setLoading(false);
      }
    })();
    return () => { cancelled = true; };
  }, []);

  const fetchBundle = useCallback(async (caseId) => {
    const meta = index?.cases?.find((c) => c.id === caseId);
    if (!meta?.bundle) return null;
    const res = await fetch(meta.bundle);
    if (!res.ok) throw new Error(`加载案例 ${caseId} 失败 (${res.status})`);
    const bundle = await res.json();
    bundleCache.current.set(caseId, bundle);
    return bundle;
  }, [index]);

  const loadCaseBundle = useCallback(async (caseId) => {
    if (!caseId) return null;
    if (bundleCache.current.has(caseId)) {
      return bundleCache.current.get(caseId);
    }
    if (inflight.current.has(caseId)) {
      return inflight.current.get(caseId);
    }
    const promise = fetchBundle(caseId).finally(() => {
      inflight.current.delete(caseId);
    });
    inflight.current.set(caseId, promise);
    return promise;
  }, [fetchBundle]);

  const getCachedBundle = useCallback((caseId) => (
    bundleCache.current.get(caseId) || null
  ), []);

  useEffect(() => {
    if (!index?.cases?.length) return undefined;
    let cancelled = false;
    const queue = index.cases.map((c) => c.id).filter(Boolean);

    const worker = async () => {
      while (queue.length && !cancelled) {
        const caseId = queue.shift();
        if (!caseId || bundleCache.current.has(caseId)) continue;
        try {
          await loadCaseBundle(caseId);
        } catch {
          // ignore background prefetch errors
        }
      }
    };

    Promise.all(
      Array.from({ length: PREFETCH_CONCURRENCY }, () => worker()),
    ).catch(() => {});

    return () => { cancelled = true; };
  }, [index, loadCaseBundle]);

  return {
    index, loading, error, loadCaseBundle, getCachedBundle,
  };
}

export function sceneMetaFromBundle(bundle, stageKey) {
  if (!bundle || !stageKey) return null;
  return bundle.stages?.[stageKey] || null;
}

export function modelMetaFromScene(scene, modelId) {
  const m = scene?.models?.[modelId];
  if (!m) return null;
  return {
    name: m.name,
    tag: m.tag,
    output: m.output || '',
    total: m.total ?? 0,
    scores: m.scores || [],
    points: m.points || [],
    scoreFeedback: m.scoreFeedback || null,
  };
}

export function inputsFromScene(scene) {
  const inputs = {};
  const uploadOrder = [];
  const items = scene?.images?.items || {};
  Object.entries(items).forEach(([key, src]) => {
    if (!src) return;
    const previews = Array.isArray(src) ? src.filter(Boolean) : [src];
    if (!previews.length) return;
    inputs[key] = { preview: previews[0], previews, isMock: true };
    uploadOrder.push(key);
  });
  return { inputs, uploadOrder };
}
