import { useCallback, useEffect, useState } from 'react';
import { DEFAULT_EVAL_CASE_ID } from '../warTrauma/compareEvalBriefing';
import { useEvalCompareData } from './useEvalCompareData';

/** 评测研判：加载 compare_eval 案例 bundle */
export default function useBriefingEvalBundle(enabled, caseId) {
  const { index, loading: indexLoading, error: indexError, loadCaseBundle, getCachedBundle } = useEvalCompareData();
  const [bundle, setBundle] = useState(null);
  const [bundleLoading, setBundleLoading] = useState(false);
  const [bundleError, setBundleError] = useState(null);

  const loadBundle = useCallback(async (id) => {
    if (!id) return null;
    const cached = getCachedBundle(id);
    if (cached) {
      setBundle(cached);
      return cached;
    }
    setBundleLoading(true);
    setBundleError(null);
    try {
      const b = await loadCaseBundle(id);
      setBundle(b);
      return b;
    } catch (err) {
      setBundleError(err?.message || '加载案例失败');
      setBundle(null);
      return null;
    } finally {
      setBundleLoading(false);
    }
  }, [getCachedBundle, loadCaseBundle]);

  useEffect(() => {
    if (!enabled || !caseId) {
      setBundle(null);
      return undefined;
    }
    let cancelled = false;
    (async () => {
      const cached = getCachedBundle(caseId);
      if (cached) {
        if (!cancelled) setBundle(cached);
        return;
      }
      if (!cancelled) setBundleLoading(true);
      try {
        const b = await loadCaseBundle(caseId);
        if (!cancelled) {
          setBundle(b);
          setBundleError(null);
        }
      } catch (err) {
        if (!cancelled) {
          setBundleError(err?.message || '加载案例失败');
          setBundle(null);
        }
      } finally {
        if (!cancelled) setBundleLoading(false);
      }
    })();
    return () => { cancelled = true; };
  }, [enabled, caseId, getCachedBundle, loadCaseBundle]);

  const defaultCaseId = index?.defaultCaseId || DEFAULT_EVAL_CASE_ID;
  const cases = index?.cases || [];

  return {
    index,
    cases,
    defaultCaseId,
    bundle,
    bundleLoading,
    loading: indexLoading || bundleLoading,
    error: indexError || bundleError,
    reloadBundle: loadBundle,
  };
}
