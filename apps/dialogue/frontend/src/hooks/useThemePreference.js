import { useEffect, useState } from 'react';
import { THEME_OPTIONS, THEME_STORAGE_KEY } from '../theme/constants';

const VALID_THEMES = new Set(THEME_OPTIONS.map((t) => t.id));

function readStoredTheme() {
  if (typeof window === 'undefined') return 'warm';
  try {
    const saved = localStorage.getItem(THEME_STORAGE_KEY);
    if (saved && VALID_THEMES.has(saved)) return saved;
  } catch {
    // ignore quota / privacy mode
  }
  return 'warm';
}

export default function useThemePreference() {
  const [theme, setTheme] = useState(readStoredTheme);

  useEffect(() => {
    try {
      localStorage.setItem(THEME_STORAGE_KEY, theme);
    } catch {
      // ignore
    }
  }, [theme]);

  return [theme, setTheme];
}
