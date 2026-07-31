import React, { useCallback, useEffect, useState } from 'react';
import SidebarMark from './SidebarMark';
import CompassIcon from './CompassIcon';
import { SYSTEM_TAGLINE, THEME_OPTIONS } from '../theme/constants';

const LINE = 'var(--t08)';
const INK_SOFT = 'var(--t03)';

const S = {
  sidebarBackdrop: {
    position: 'fixed', inset: 0, zIndex: 12, border: 'none', padding: 0, margin: 0,
    background: 'rgba(20,24,32,0.42)', cursor: 'pointer',
  },
  sidebar: {
    display: 'flex', flexDirection: 'column', flexShrink: 0,
    background: 'var(--glass)', borderRight: `1px solid ${LINE}`,
    backdropFilter: 'blur(10px)', zIndex: 13, overflow: 'hidden',
    transition: 'width .24s cubic-bezier(.4,0,.2,1), transform .24s cubic-bezier(.4,0,.2,1)',
  },
  sidebarDocked: {
    position: 'sticky', top: 0, height: '100vh', alignSelf: 'flex-start',
  },
  sidebarOpen: { width: 248 },
  sidebarCollapsed: { width: 68 },
  sidebarMobile: {
    position: 'fixed', left: 0, top: 0, bottom: 0, transform: 'translateX(-100%)',
    boxShadow: 'var(--shadow)',
  },
  sidebarMobileOpen: { transform: 'translateX(0)' },
  sidebarTop: {
    display: 'flex', alignItems: 'center', justifyContent: 'space-between', gap: 8,
    padding: '14px 12px', borderBottom: `1px solid ${LINE}`,
    height: 64, minHeight: 64, boxSizing: 'border-box', flexShrink: 0,
  },
  sidebarBrand: { display: 'flex', alignItems: 'center', gap: 10, minWidth: 0, flex: 1 },
  sidebarLogo: {
    width: 36, height: 36, borderRadius: 10, display: 'grid', placeItems: 'center', flexShrink: 0,
    overflow: 'hidden',
  },
  sidebarBrandText: { minWidth: 0, overflow: 'hidden' },
  sidebarBrandTitle: {
    fontSize: 14, fontWeight: 800, color: 'var(--t10)', letterSpacing: 0.3, lineHeight: 1.2,
    whiteSpace: 'nowrap', overflow: 'hidden', textOverflow: 'ellipsis',
  },
  sidebarBrandSub: {
    fontSize: 11, color: INK_SOFT, marginTop: 2, lineHeight: 1.3,
    whiteSpace: 'nowrap', overflow: 'hidden', textOverflow: 'ellipsis',
  },
  sidebarToggle: {
    width: 30, height: 30, borderRadius: 8, border: `1px solid ${LINE}`, background: 'var(--t11)',
    color: 'var(--t22)', cursor: 'pointer', fontSize: 16, lineHeight: 1, flexShrink: 0,
    display: 'grid', placeItems: 'center', padding: 0,
  },
  workEntryBtn: {
    margin: '0 16px 10px 16px',
    width: 'calc(100% - 32px)',
    height: 40,
    borderRadius: 12,
    border: '1px solid var(--t08)',
    background: 'var(--surface-action)',
    color: 'var(--t21)',
    textAlign: 'left',
    paddingLeft: 16,
    display: 'flex',
    alignItems: 'center',
    gap: 10,
    cursor: 'pointer',
    fontSize: 13.5,
    flexShrink: 0,
  },
  workEntryBtnCollapsed: {
    margin: '0 10px 8px',
    width: 'calc(100% - 20px)',
    justifyContent: 'center',
    paddingLeft: 0,
  },
  /** 与 trauma statusRail 同款：左侧圆点 + 居左文案；生成中额外显示进度条 */
  statusRail: {
    margin: '10px 16px 10px 16px',
    width: 'calc(100% - 32px)',
    height: 42,
    borderRadius: 12,
    boxShadow: 'var(--shadow)',
    border: '1px solid var(--brand-line)',
    background: 'linear-gradient(135deg, var(--accent-teal), var(--accent))',
    color: 'var(--on-accent)',
    textAlign: 'left',
    paddingLeft: 16,
    paddingRight: 14,
    display: 'flex',
    flexDirection: 'column',
    alignItems: 'stretch',
    justifyContent: 'center',
    gap: 6,
    flexShrink: 0,
    boxSizing: 'border-box',
    cursor: 'default',
    userSelect: 'none',
  },
  statusRailGenerating: {
    height: 'auto',
    minHeight: 42,
    paddingTop: 8,
    paddingBottom: 8,
  },
  statusRailCollapsed: {
    margin: '10px 10px 8px',
    width: 'calc(100% - 20px)',
    height: 40,
    minHeight: 40,
    justifyContent: 'center',
    alignItems: 'center',
    paddingLeft: 0,
    paddingRight: 0,
    borderRadius: 10,
  },
  statusRailRow: {
    display: 'flex',
    alignItems: 'center',
    gap: 10,
    minWidth: 0,
  },
  statusRailLabel: {
    fontWeight: 600,
    fontSize: 13.5,
    lineHeight: 1.2,
    whiteSpace: 'nowrap',
    overflow: 'hidden',
    textOverflow: 'ellipsis',
    minWidth: 0,
    textAlign: 'left',
  },
  statusRailProgTrack: {
    width: '100%',
    height: 5,
    borderRadius: 3,
    background: 'rgba(255,255,255,0.28)',
    overflow: 'hidden',
  },
  statusRailProgFill: {
    height: '100%',
    borderRadius: 3,
    background: 'rgba(255,255,255,0.92)',
    transition: 'width 0.3s ease',
  },
  statusDot: {
    width: 9,
    height: 9,
    borderRadius: '50%',
    display: 'inline-block',
    flexShrink: 0,
    boxShadow: '0 0 8px currentColor',
    background: 'var(--on-accent)',
    color: 'var(--on-accent)',
  },
  sidebarFooter: {
    flexShrink: 0,
    padding: '8px 10px 14px',
    borderTop: `1px solid ${LINE}`,
    background: 'color-mix(in srgb, var(--glass) 88%, transparent)',
  },
  menuBtnFloat: {
    position: 'absolute', top: 10, left: 10, zIndex: 11,
    width: 36, height: 36, borderRadius: 10,
    border: `1px solid ${LINE}`, background: 'var(--glass)', color: 'var(--t21)',
    display: 'grid', placeItems: 'center', cursor: 'pointer', backdropFilter: 'blur(8px)',
  },
};

/**
 * 与 dialogue / med-trauma 同款应用级侧栏（仅主题化壳层）。
 * 工作入口：对话助手 + 创伤助手（不展示当前页）。
 */
export default function AppChromeSidebar({
  theme,
  setTheme,
  onOpenDialogue,
  onOpenTrauma,
  railStatus = null,
}) {
  const [isMobile, setIsMobile] = useState(() => (
    typeof window !== 'undefined' ? window.innerWidth < 900 : false
  ));
  const [sidebarOpen, setSidebarOpen] = useState(() => (
    typeof window !== 'undefined' ? window.innerWidth >= 1240 : true
  ));

  useEffect(() => {
    const onResize = () => {
      const mobile = window.innerWidth < 900;
      setIsMobile(mobile);
      if (mobile) setSidebarOpen(false);
    };
    window.addEventListener('resize', onResize);
    return () => window.removeEventListener('resize', onResize);
  }, []);

  const toggleSidebar = useCallback(() => {
    setSidebarOpen((v) => !v);
  }, []);

  const phase = railStatus?.phase || 'idle'; // idle | generating | done | error
  const subStatus = (railStatus?.subStatus || '').trim();
  const progressPct = typeof railStatus?.progressPct === 'number' ? railStatus.progressPct : 0;
  const isGenerating = phase === 'generating';
  const isDone = phase === 'done';
  const isError = phase === 'error';

  let railTitle = '待生成';
  if (isGenerating) railTitle = subStatus || '方案生成中…';
  else if (isDone) railTitle = '已完成';
  else if (isError) railTitle = subStatus || '生成失败';
  else if (subStatus) railTitle = subStatus;

  return (
    <>
      {isMobile && sidebarOpen && (
        <button
          type="button"
          aria-label="关闭菜单"
          style={S.sidebarBackdrop}
          onClick={() => setSidebarOpen(false)}
        />
      )}

      <aside
        className="wt-app-sidebar"
        style={{
          ...S.sidebar,
          ...(sidebarOpen ? S.sidebarOpen : S.sidebarCollapsed),
          ...(isMobile ? S.sidebarMobile : S.sidebarDocked),
          ...(isMobile && sidebarOpen ? S.sidebarMobileOpen : {}),
        }}
      >
        <div style={S.sidebarTop}>
          {sidebarOpen ? (
            <div style={S.sidebarBrand}>
              <div style={S.sidebarLogo}>
                <SidebarMark />
              </div>
              <div style={S.sidebarBrandText}>
                <div style={S.sidebarBrandTitle}>九格重症诊疗助手</div>
                <div style={S.sidebarBrandSub}>{SYSTEM_TAGLINE}</div>
              </div>
            </div>
          ) : (
            <div style={S.sidebarLogo}>
              <SidebarMark />
            </div>
          )}
          <button
            type="button"
            className="wt-hit wt-hit--icon"
            style={S.sidebarToggle}
            title={sidebarOpen ? '收起菜单' : '展开菜单'}
            aria-label={sidebarOpen ? '收起菜单' : '展开菜单'}
            onClick={toggleSidebar}
          >
            {sidebarOpen ? '‹' : '›'}
          </button>
        </div>

        <div
          role="status"
          aria-live="polite"
          title={isGenerating ? `${railTitle} · ${Math.round(progressPct)}%` : railTitle}
          style={{
            ...S.statusRail,
            ...(!sidebarOpen ? S.statusRailCollapsed : {}),
            ...(sidebarOpen && isGenerating ? S.statusRailGenerating : {}),
          }}
        >
          {!sidebarOpen ? (
            <span
              className={isGenerating ? 'wt-pulse' : undefined}
              style={S.statusDot}
            />
          ) : (
            <>
              <div style={S.statusRailRow}>
                <span
                  className={isGenerating ? 'wt-pulse' : undefined}
                  style={S.statusDot}
                />
                <span style={S.statusRailLabel}>{railTitle}</span>
              </div>
              {isGenerating && (
                <div style={S.statusRailProgTrack} title={`当前病例进度 ${Math.round(progressPct)}%`}>
                  <div style={{ ...S.statusRailProgFill, width: `${Math.max(2, Math.min(100, progressPct))}%` }} />
                </div>
              )}
            </>
          )}
        </div>

        {sidebarOpen && (
          <div style={{ padding: '8px 16px 6px' }} className="dlg-section-label">工作入口</div>
        )}

        <button
          type="button"
          className="dlg-nav-btn dlg-nav-btn--primary wt-hit wt-hit--nav"
          title="打开医学辅助对话助手（/dialogue/）"
          style={{
            ...S.workEntryBtn,
            ...(!sidebarOpen ? S.workEntryBtnCollapsed : {}),
          }}
          onClick={onOpenDialogue}
        >
          <CompassIcon color="var(--accent)" />
          {sidebarOpen && <span style={{ fontWeight: 500 }}>医学辅助对话助手</span>}
        </button>

        <button
          type="button"
          className="dlg-nav-btn wt-hit wt-hit--nav"
          title="打开创伤辅助救治助手（/med-trauma/）"
          style={{
            ...S.workEntryBtn,
            ...(!sidebarOpen ? S.workEntryBtnCollapsed : {}),
          }}
          onClick={onOpenTrauma}
        >
          <CompassIcon color="var(--accent-teal)" />
          {sidebarOpen && <span style={{ fontWeight: 500 }}>创伤辅助救治助手</span>}
        </button>

        <div style={{ flex: 1, minHeight: 0 }} />

        <div style={S.sidebarFooter}>
          {sidebarOpen && <div className="dlg-section-label">界面风格</div>}
          <div
            className="dlg-theme-row"
            style={{
              marginTop: sidebarOpen ? 8 : 0,
              ...(!sidebarOpen ? { flexDirection: 'column', alignItems: 'stretch' } : {}),
            }}
          >
            {THEME_OPTIONS.map((t) => (
              <button
                key={t.id}
                type="button"
                className={`dlg-theme-btn wt-hit${theme === t.id ? ' dlg-theme-btn--active' : ''}`}
                title={t.label}
                style={!sidebarOpen ? { flex: 'none', padding: '8px 6px' } : undefined}
                onClick={() => setTheme(t.id)}
              >
                {sidebarOpen ? t.label : t.short}
              </button>
            ))}
          </div>
        </div>
      </aside>

      {isMobile && !sidebarOpen && (
        <button
          type="button"
          className="wt-hit wt-hit--icon"
          style={S.menuBtnFloat}
          aria-label="打开菜单"
          onClick={() => setSidebarOpen(true)}
        >
          ☰
        </button>
      )}
    </>
  );
}
