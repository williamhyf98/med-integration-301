import React from 'react';

/**
 * 侧栏小标：`logo.png` 同形，着成 var(--accent)，随主题变化。
 * dialogue / med-trauma / med-mas 共用同一实现。
 */
export default function SidebarMark({ style, alt = '九格' }) {
  const src = `${import.meta.env.BASE_URL}logo.png`;
  const mask = `url(${src})`;

  return (
    <div
      role="img"
      aria-label={alt}
      style={{
        width: '100%',
        height: '100%',
        borderRadius: 10,
        background: 'var(--accent)',
        WebkitMaskImage: mask,
        maskImage: mask,
        WebkitMaskSize: 'contain',
        maskSize: 'contain',
        WebkitMaskRepeat: 'no-repeat',
        maskRepeat: 'no-repeat',
        WebkitMaskPosition: 'center',
        maskPosition: 'center',
        ...style,
      }}
    />
  );
}
