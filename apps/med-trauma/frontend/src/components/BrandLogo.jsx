import React from 'react';

/** 标识风格：指挥台 / 清透 / 暖诊 */
const LOGO_VARIANTS = ['command', 'clinical', 'warm'];
const LOGO_VARIANT_LABELS = { command: '指挥台', clinical: '清透', warm: '暖诊' };
const THEME_TO_LOGO = { dark: 'command', clinical: 'clinical', warm: 'warm' };

const LOGO_FRAME_SHADOW = {
  command: '0 10px 28px rgba(14,80,70,0.28), 0 0 0 1px rgba(255,255,255,0.12)',
  clinical: '0 8px 24px rgba(14,158,158,0.16), 0 0 0 1px rgba(14,158,158,0.14)',
  warm: '0 10px 26px rgba(217,99,74,0.20), 0 0 0 1px rgba(217,99,74,0.10)',
};
const LOGO_FRAME_SHADOW_SM = {
  command: '0 4px 14px rgba(14,80,70,0.22)',
  clinical: '0 4px 12px rgba(14,158,158,0.14)',
  warm: '0 4px 14px rgba(217,99,74,0.18)',
};

function NineGridMedLogo({ size = 48, variant = 'command', style }) {
  const uid = `ng-${variant}-${size}`;
  if (variant === 'clinical') {
    return (
      <svg
        width={size}
        height={size}
        viewBox="0 0 48 48"
        fill="none"
        xmlns="http://www.w3.org/2000/svg"
        style={{ display: 'block', flexShrink: 0, ...style }}
        role="img"
        aria-hidden="true"
      >
        <defs>
          <linearGradient id={`${uid}-plate`} x1="6" y1="4" x2="42" y2="44" gradientUnits="userSpaceOnUse">
            <stop offset="0%" stopColor="#ffffff" />
            <stop offset="55%" stopColor="#f4fbfd" />
            <stop offset="100%" stopColor="#e3f3f8" />
          </linearGradient>
          <linearGradient id={`${uid}-cross`} x1="21" y1="21" x2="27" y2="27" gradientUnits="userSpaceOnUse">
            <stop offset="0%" stopColor="#18b5ad" />
            <stop offset="100%" stopColor="#0a8f96" />
          </linearGradient>
        </defs>
        <rect x="2" y="2" width="44" height="44" rx="11" fill={`url(#${uid}-plate)`} />
        <rect x="2.5" y="2.5" width="43" height="43" rx="10.5" stroke="#b8e6ec" strokeWidth="1" fill="none" />
        {[0, 1, 2].flatMap((row) => [0, 1, 2].map((col) => {
          const isCenter = row === 1 && col === 1;
          const x = 8 + col * 11;
          const y = 8 + row * 11;
          const tint = (row + col) % 2 === 0 ? 'rgba(14,158,158,0.07)' : 'rgba(14,158,158,0.03)';
          if (isCenter) {
            return (
              <g key={`${row}-${col}`}>
                <rect x={x} y={y} width="11" height="11" rx="2.2" fill="#ffffff" stroke="#c5e8ee" strokeWidth="0.7" />
                <circle cx={x + 5.5} cy={y + 5.5} r="4.2" fill="#f8feff" stroke="#9fd9e0" strokeWidth="0.6" />
                <rect x={x + 4.85} y={y + 2.6} width="1.3" height="5.8" rx="0.45" fill={`url(#${uid}-cross)`} />
                <rect x={x + 2.6} y={y + 4.85} width="5.8" height="1.3" rx="0.45" fill={`url(#${uid}-cross)`} />
              </g>
            );
          }
          return (
            <rect key={`${row}-${col}`} x={x} y={y} width="11" height="11" rx="2" fill={tint} stroke="#d4ecef" strokeWidth="0.5" />
          );
        }))}
        <line x1="19" y1="8" x2="19" y2="40" stroke="#c8e8ec" strokeWidth="0.55" />
        <line x1="30" y1="8" x2="30" y2="40" stroke="#c8e8ec" strokeWidth="0.55" />
        <line x1="8" y1="19" x2="40" y2="19" stroke="#c8e8ec" strokeWidth="0.55" />
        <line x1="8" y1="30" x2="40" y2="30" stroke="#c8e8ec" strokeWidth="0.55" />
        <path d="M38 10.5 L40 10.5 L40 12.5" stroke="#7ec8cf" strokeWidth="0.9" strokeLinecap="round" />
        <path d="M10 37.5 L8 37.5 L8 35.5" stroke="#7ec8cf" strokeWidth="0.9" strokeLinecap="round" />
      </svg>
    );
  }

  if (variant === 'warm') {
    return (
      <svg
        width={size}
        height={size}
        viewBox="0 0 48 48"
        fill="none"
        xmlns="http://www.w3.org/2000/svg"
        style={{ display: 'block', flexShrink: 0, ...style }}
        role="img"
        aria-hidden="true"
      >
        <defs>
          <linearGradient id={`${uid}-plate`} x1="4" y1="6" x2="44" y2="42" gradientUnits="userSpaceOnUse">
            <stop offset="0%" stopColor="#fffaf3" />
            <stop offset="50%" stopColor="#f8efe2" />
            <stop offset="100%" stopColor="#eddcc8" />
          </linearGradient>
          <linearGradient id={`${uid}-cross`} x1="20" y1="20" x2="28" y2="28" gradientUnits="userSpaceOnUse">
            <stop offset="0%" stopColor="#e8785c" />
            <stop offset="100%" stopColor="#c94e38" />
          </linearGradient>
          <radialGradient id={`${uid}-glow`} cx="0.5" cy="0.5" r="0.5">
            <stop offset="0%" stopColor="rgba(255,200,140,0.45)" />
            <stop offset="100%" stopColor="rgba(255,200,140,0)" />
          </radialGradient>
        </defs>
        <rect x="2" y="2" width="44" height="44" rx="11" fill={`url(#${uid}-plate)`} />
        <rect x="2.5" y="2.5" width="43" height="43" rx="10.5" stroke="rgba(180,130,90,0.22)" strokeWidth="1" fill="none" />
        {[0, 1, 2].flatMap((row) => [0, 1, 2].map((col) => {
          const isCenter = row === 1 && col === 1;
          const x = 8 + col * 11;
          const y = 8 + row * 11;
          const warmCell = (row + col) % 2 === 0 ? '#f5ebe0' : '#efe2d4';
          if (isCenter) {
            return (
              <g key={`${row}-${col}`}>
                <circle cx="24" cy="24" r="7.5" fill={`url(#${uid}-glow)`} />
                <rect x={x} y={y} width="11" height="11" rx="2.4" fill={`url(#${uid}-cross)`} />
                <rect x={x + 4.6} y={y + 2.5} width="1.8" height="6.0" rx="0.55" fill="#fff8f2" />
                <rect x={x + 2.5} y={y + 4.6} width="6.0" height="1.8" rx="0.55" fill="#fff8f2" />
              </g>
            );
          }
          return (
            <rect
              key={`${row}-${col}`}
              x={x}
              y={y}
              width="11"
              height="11"
              rx="2"
              fill={warmCell}
              stroke="rgba(160,120,80,0.14)"
              strokeWidth="0.55"
            />
          );
        }))}
        <path
          d="M11 36.5 Q14 34.5 17 36.5 T23 36.5"
          stroke="#d9634a"
          strokeWidth="0.85"
          strokeLinecap="round"
          fill="none"
          opacity="0.55"
        />
        <circle cx="36" cy="12" r="1.6" fill="#e8a060" opacity="0.7" />
      </svg>
    );
  }

  return (
    <svg
      width={size}
      height={size}
      viewBox="0 0 48 48"
      fill="none"
      xmlns="http://www.w3.org/2000/svg"
      style={{ display: 'block', flexShrink: 0, ...style }}
      role="img"
      aria-hidden="true"
    >
      <defs>
        <linearGradient id={`${uid}-plate`} x1="4" y1="4" x2="44" y2="44" gradientUnits="userSpaceOnUse">
          <stop offset="0%" stopColor="#1a3d38" />
          <stop offset="45%" stopColor="#0e5c52" />
          <stop offset="100%" stopColor="#2d4a2e" />
        </linearGradient>
        <linearGradient id={`${uid}-cell`} x1="0" y1="0" x2="1" y2="1">
          <stop offset="0%" stopColor="rgba(255,255,255,0.22)" />
          <stop offset="100%" stopColor="rgba(255,255,255,0.06)" />
        </linearGradient>
        <linearGradient id={`${uid}-cross`} x1="20" y1="20" x2="28" y2="28" gradientUnits="userSpaceOnUse">
          <stop offset="0%" stopColor="#ff6b5e" />
          <stop offset="100%" stopColor="#c41e2a" />
        </linearGradient>
      </defs>
      <rect x="2" y="2" width="44" height="44" rx="11" fill={`url(#${uid}-plate)`} />
      <rect x="2.5" y="2.5" width="43" height="43" rx="10.5" stroke="rgba(255,255,255,0.14)" strokeWidth="1" fill="none" />
      {[0, 1, 2].flatMap((row) => [0, 1, 2].map((col) => {
        const isCenter = row === 1 && col === 1;
        const x = 8 + col * 11;
        const y = 8 + row * 11;
        if (isCenter) {
          return (
            <g key={`${row}-${col}`}>
              <rect x={x} y={y} width="11" height="11" rx="2.2" fill={`url(#${uid}-cross)`} />
              <rect x={x + 4.6} y={y + 2.4} width="1.8" height="6.2" rx="0.5" fill="#fff" />
              <rect x={x + 2.4} y={y + 4.6} width="6.2" height="1.8" rx="0.5" fill="#fff" />
            </g>
          );
        }
        return (
          <rect
            key={`${row}-${col}`}
            x={x}
            y={y}
            width="11"
            height="11"
            rx="2"
            fill={`url(#${uid}-cell)`}
            stroke="rgba(255,255,255,0.1)"
            strokeWidth="0.6"
          />
        );
      }))}
      <path
        d="M24 5.5 L25.2 7.8 L27.8 8.2 L26 10 L26.5 12.6 L24 11.4 L21.5 12.6 L22 10 L20.2 8.2 L22.8 7.8 Z"
        fill="rgba(255,215,120,0.55)"
        stroke="rgba(255,230,160,0.35)"
        strokeWidth="0.4"
      />
    </svg>
  );
}

function BrandLogoButton({ size, variant, onCycle, frameStyle, title }) {
  const variantLabel = LOGO_VARIANT_LABELS[variant] || '指挥台';
  return (
    <button
      type="button"
      className="wt-hit wt-hit--logo"
      style={frameStyle}
      onClick={(e) => { e.stopPropagation(); onCycle(); }}
      title={title || `切换标识风格（当前：${variantLabel}）`}
      aria-label={`九格标识，${variantLabel}风格，点击切换`}
    >
      <NineGridMedLogo size={size} variant={variant} />
    </button>
  );
}

export {
  LOGO_VARIANTS,
  THEME_TO_LOGO,
  LOGO_FRAME_SHADOW,
  LOGO_FRAME_SHADOW_SM,
  BrandLogoButton,
};
