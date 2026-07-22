import React, {
  createContext, memo, useCallback, useContext, useEffect, useMemo, useState,
} from 'react';
import { createPortal } from 'react-dom';

const ImageLightboxContext = createContext(null);

export function useImageLightbox() {
  const ctx = useContext(ImageLightboxContext);
  if (!ctx) throw new Error('useImageLightbox must be used within ImageLightboxProvider');
  return ctx;
}

function LightboxOverlay({ src, alt, onClose }) {
  useEffect(() => {
    const onKey = (e) => {
      if (e.key === 'Escape') onClose();
    };
    const prevOverflow = document.body.style.overflow;
    document.body.style.overflow = 'hidden';
    window.addEventListener('keydown', onKey);
    return () => {
      document.body.style.overflow = prevOverflow;
      window.removeEventListener('keydown', onKey);
    };
  }, [onClose]);

  if (typeof document === 'undefined') return null;

  return createPortal(
    <div
      className="wt-lightbox"
      role="dialog"
      aria-modal="true"
      aria-label={alt ? `放大查看：${alt}` : '放大查看影像'}
      onClick={onClose}
    >
      <img src={src} alt={alt || ''} className="wt-lightbox-img" draggable={false} />
    </div>,
    document.body,
  );
}

export function ImageLightboxProvider({ children }) {
  const [active, setActive] = useState(null);

  const openLightbox = useCallback((src, alt = '') => {
    const url = String(src || '').trim();
    if (!url) return;
    setActive({ src: url, alt: alt || '' });
  }, []);

  const closeLightbox = useCallback(() => setActive(null), []);

  const value = useMemo(
    () => ({ openLightbox, closeLightbox }),
    [openLightbox, closeLightbox],
  );

  return (
    <ImageLightboxContext.Provider value={value}>
      {children}
      {active ? (
        <LightboxOverlay src={active.src} alt={active.alt} onClose={closeLightbox} />
      ) : null}
    </ImageLightboxContext.Provider>
  );
}

/** Drop-in `<img>` that opens the global lightbox on click. */
export const ZoomableImage = memo(function ZoomableImage({
  src,
  alt = '',
  style,
  className,
  title,
  onClick,
  ...rest
}) {
  const { openLightbox } = useImageLightbox();

  if (!src) return null;

  return (
    <img
      src={src}
      alt={alt}
      className={className}
      style={{ cursor: 'zoom-in', ...style }}
      title={title || '点击放大查看'}
      onClick={(e) => {
        e.stopPropagation();
        onClick?.(e);
        if (!e.defaultPrevented) openLightbox(src, alt);
      }}
      {...rest}
    />
  );
});
