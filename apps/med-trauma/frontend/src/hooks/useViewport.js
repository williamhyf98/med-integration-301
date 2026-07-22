import { useEffect, useState } from 'react';

export default function useViewport(onMobile) {
  const [viewport, setViewport] = useState(() => {
    if (typeof window === 'undefined') return { compact: false, mobile: false };
    return { compact: window.innerWidth < 1240, mobile: window.innerWidth < 920 };
  });

  useEffect(() => {
    if (typeof window === 'undefined') return undefined;
    const onResize = () => {
      const mobile = window.innerWidth < 920;
      setViewport({ compact: window.innerWidth < 1240, mobile });
      if (mobile) onMobile?.();
    };
    onResize();
    window.addEventListener('resize', onResize);
    return () => window.removeEventListener('resize', onResize);
  }, [onMobile]);

  return viewport;
}
