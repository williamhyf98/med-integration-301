import { useEffect, useState } from 'react';
import {
  DEFAULT_THEME,
  THEME_OPTIONS,
  THEME_STORAGE_KEY,
} from '../warTrauma/constants';

const VALID_THEMES = new Set(THEME_OPTIONS.map((t) => t.id));

function readStoredTheme() {
  if (typeof window === 'undefined') return DEFAULT_THEME;
  try {
    const saved = localStorage.getItem(THEME_STORAGE_KEY);
    if (saved && VALID_THEMES.has(saved)) return saved;
    localStorage.setItem(THEME_STORAGE_KEY, DEFAULT_THEME);
  } catch {
    // ignore quota / privacy mode
  }
  return DEFAULT_THEME;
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
