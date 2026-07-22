/** 工作视图 ↔ URL 路径映射（兼容 Vite base，如 /med-trauma/） */

function appBase() {
  const raw = (typeof import.meta !== 'undefined' && import.meta.env && import.meta.env.BASE_URL) || '/';
  return raw.endsWith('/') ? raw.slice(0, -1) : raw;
}

function stripBase(pathname) {
  const base = appBase();
  let path = pathname || '/';
  if (base && path.startsWith(base)) {
    path = path.slice(base.length) || '/';
  }
  return path.replace(/\/$/, '') || '/';
}

function withBase(path) {
  const base = appBase();
  // App root under base → /med-trauma/（不要拼成 /med-trauma）
  if (!path || path === '/') {
    return base ? `${base}/` : '/';
  }
  const p = path.startsWith('/') ? path : `/${path}`;
  if (!base) return p;
  return `${base}${p}`;
}

/** 默认视图挂在应用根路径，避免 /med-trauma/briefing-demo */
export const VIEW_PATHS = {
  briefing_demo: '/',
};

const REMOVED_VIEW_ALIASES = {
  briefing: 'briefing_demo',
  briefing_demo2: 'briefing_demo',
  // 原模型对比页已下线，旧深链统一回落到救治研判
  compare_eval: 'briefing_demo',
  compare_work: 'briefing_demo',
};

export const BRIEFING_DEMO_VIEW_IDS = ['briefing_demo'];

export function isBriefingDemoView(view) {
  return BRIEFING_DEMO_VIEW_IDS.includes(view);
}

function activeViewId(view) {
  const resolved = REMOVED_VIEW_ALIASES[view] || view;
  return VIEW_PATHS[resolved] ? resolved : 'briefing_demo';
}

export function viewFromPath(pathname) {
  // 当前仅有一个工作视图；旧深链（briefing-demo / compare 等）一律视为该视图
  void pathname;
  return 'briefing_demo';
}

export function pathForView(view) {
  return withBase(VIEW_PATHS[activeViewId(view)]);
}

export function normalizeAppPath() {
  if (typeof window === 'undefined') return;
  const path = window.location.pathname.replace(/\/$/, '') || '/';
  const canonicalPath = pathForView(viewFromPath(path));
  const current = path;
  const target = canonicalPath.replace(/\/$/, '') || '/';
  // /med-trauma 与 /med-trauma/ 视为同一根；其它旧子路径（如 /briefing-demo）规范回根
  if (current !== target) {
    window.history.replaceState(null, '', canonicalPath);
  }
}

const routeListeners = new Set();

export function subscribeViewRoute(listener) {
  routeListeners.add(listener);
  window.addEventListener('popstate', listener);
  return () => {
    routeListeners.delete(listener);
    window.removeEventListener('popstate', listener);
  };
}

function notifyViewRoute() {
  routeListeners.forEach((listener) => listener());
}

export function navigateToView(view) {
  const targetView = activeViewId(view);
  const targetPath = pathForView(targetView);
  const currentView = viewFromPath(window.location.pathname);
  if (currentView !== targetView) {
    window.history.pushState(null, '', targetPath);
  } else {
    // 同视图时仍规范 URL（去掉 /briefing-demo 等）
    const current = window.location.pathname.replace(/\/$/, '') || '/';
    const target = targetPath.replace(/\/$/, '') || '/';
    if (current !== target) {
      window.history.replaceState(null, '', targetPath);
    }
  }
  notifyViewRoute();
  return targetView;
}
