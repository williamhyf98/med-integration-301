import React from 'react';

/**
 * 侧栏小标：与 dialogue `logo.png` 同形，
 * 着成 var(--accent)（与工作入口 Compass 同色；暖诊下即为橙红）。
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
        /* 与工作入口 Compass 同色：var(--accent)；暖诊下为橙红 */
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
