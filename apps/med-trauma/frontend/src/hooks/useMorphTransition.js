import { useCallback, useEffect, useRef, useState } from 'react';

const MORPH_MS = 520;
const MORPH_STAGGER_MS = 60;

export function prefersReducedMotion() {
  if (typeof window === 'undefined' || !window.matchMedia) return false;
  return window.matchMedia('(prefers-reduced-motion: reduce)').matches;
}

export default function useMorphTransition() {
  const refs = useRef({});
  const firstRectsRef = useRef(null);
  const [morphStyles, setMorphStyles] = useState({});
  const [isMorphing, setIsMorphing] = useState(false);
  const clearTimerRef = useRef(null);

  const setRef = useCallback((id) => (el) => {
    if (el) refs.current[id] = el;
    else delete refs.current[id];
  }, []);

  const captureRects = useCallback(() => {
    const rects = {};
    Object.entries(refs.current).forEach(([id, el]) => {
      if (el?.isConnected) rects[id] = el.getBoundingClientRect();
    });
    return rects;
  }, []);

  const startMorph = useCallback((onSwitch) => {
    if (clearTimerRef.current) clearTimeout(clearTimerRef.current);
    if (prefersReducedMotion()) {
      onSwitch();
      return;
    }
    const first = captureRects();
    if (!Object.keys(first).length) {
      onSwitch();
      return;
    }
    firstRectsRef.current = first;
    setIsMorphing(true);
    onSwitch();
  }, [captureRects]);

  const applyFlip = useCallback(() => {
    const first = firstRectsRef.current;
    if (!first) return;

    const invert = {};
    const ids = Object.keys(first);
    ids.forEach((id) => {
      const el = refs.current[id];
      if (!el || !first[id]) return;
      const last = el.getBoundingClientRect();
      const f = first[id];
      if (last.width < 1 || last.height < 1) return;
      const dx = f.left - last.left;
      const dy = f.top - last.top;
      const sx = f.width / last.width;
      const sy = f.height / last.height;
      if (Math.abs(dx) < 2 && Math.abs(dy) < 2 && Math.abs(sx - 1) < 0.02 && Math.abs(sy - 1) < 0.02) return;
      invert[id] = {
        transform: `translate(${dx}px, ${dy}px) scale(${sx}, ${sy})`,
        transformOrigin: 'top left',
        transition: 'none',
        willChange: 'transform',
        zIndex: 24,
        position: 'relative',
      };
    });

    if (!Object.keys(invert).length) {
      firstRectsRef.current = null;
      setIsMorphing(false);
      return;
    }

    setMorphStyles(invert);

    requestAnimationFrame(() => {
      requestAnimationFrame(() => {
        const play = {};
        const maxDelay = (ids.length - 1) * MORPH_STAGGER_MS;
        ids.forEach((id, i) => {
          if (!invert[id]) return;
          play[id] = {
            transform: 'none',
            transition: `transform ${MORPH_MS}ms cubic-bezier(.2,.75,.2,1) ${i * MORPH_STAGGER_MS}ms`,
            transformOrigin: 'top left',
            willChange: 'transform',
            zIndex: 24,
            position: 'relative',
          };
        });
        setMorphStyles(play);
        clearTimerRef.current = setTimeout(() => {
          setMorphStyles({});
          firstRectsRef.current = null;
          setIsMorphing(false);
          clearTimerRef.current = null;
        }, MORPH_MS + maxDelay + 48);
      });
    });
  }, []);

  useEffect(() => () => {
    if (clearTimerRef.current) clearTimeout(clearTimerRef.current);
  }, []);

  const styleFor = useCallback((id, base = {}) => ({
    ...base,
    ...(morphStyles[id] || {}),
  }), [morphStyles]);

  const morphClass = isMorphing || Object.keys(morphStyles).length ? ' wt-morph-panel' : '';

  return {
    setRef, startMorph, applyFlip, isMorphing, styleFor, morphClass,
  };
}
