import React from 'react';

/**
 * 「九格·医学」横版字标：按当前界面主题重着色。
 */
const THEME_FILL = {
  dark: 'linear-gradient(118deg, #5eead4 0%, #2dd4bf 38%, #4db0ff 100%)',
  field: 'linear-gradient(118deg, #dce8d3 0%, #9eb67a 48%, #6f8950 100%)',
  military: 'linear-gradient(118deg, #45512e 0%, #59663b 48%, #87965a 100%)',
};

export default function BrandWordmark({
  theme = 'military',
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
