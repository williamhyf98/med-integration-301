import { useCallback, useEffect, useRef, useState } from 'react';

/** 轻量 toast：演示用，自动 3.5s 消失 */
export default function useToast() {
  const [toast, setToast] = useState(null);
  const timerRef = useRef(null);

  const clearToast = useCallback(() => {
    if (timerRef.current) clearTimeout(timerRef.current);
    setToast(null);
  }, []);

  const showToast = useCallback((message, type = 'error') => {
    if (!message) return;
    if (timerRef.current) clearTimeout(timerRef.current);
    const id = Date.now();
    setToast({ message, type, id });
    timerRef.current = setTimeout(() => {
      setToast((cur) => (cur?.id === id ? null : cur));
    }, 3500);
  }, []);

  useEffect(() => () => {
    if (timerRef.current) clearTimeout(timerRef.current);
  }, []);

  return { toast, showToast, clearToast };
}
