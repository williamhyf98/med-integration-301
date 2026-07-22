import React from 'react';

/**
 * 「九格·医学」横版字标：清透保留原紫蓝渐变图；
 * 指挥台 / 暖诊用 mask + 主题色渐变重着色，贴合界面风格。
 */
const THEME_FILL = {
  dark: 'linear-gradient(118deg, #5eead4 0%, #2dd4bf 38%, #4db0ff 100%)',
  warm: 'linear-gradient(118deg, #e8926a 0%, #d9634a 44%, #3a9d9d 100%)',
};

export default function BrandWordmark({
  theme = 'clinical',
  className,
  style,
  alt = '九格·医学',
}) {
  const src = `${import.meta.env.BASE_URL}logo_g9_med.png`;
  const fill = THEME_FILL[theme];

  if (!fill) {
    return (
      <img
        className={className}
        src={src}
        alt={alt}
        style={style}
        onError={(e) => { e.target.style.display = 'none'; }}
      />
    );
  }

  const mask = `url(${src})`;

  return (
    <div
      className={className}
      role="img"
      aria-label={alt}
      style={{
        ...style,
        backgroundImage: fill,
        WebkitMaskImage: mask,
        maskImage: mask,
        WebkitMaskSize: 'contain',
        maskSize: 'contain',
        WebkitMaskRepeat: 'no-repeat',
        maskRepeat: 'no-repeat',
        WebkitMaskPosition: 'center',
        maskPosition: 'center',
      }}
    />
  );
}
