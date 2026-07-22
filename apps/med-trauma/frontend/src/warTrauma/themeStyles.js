const INK = 'var(--t07)';
const INK_SOFT = 'var(--t03)';
const LINE = 'var(--t08)';
const CARD_BG = 'var(--t-card)';
const SOFT_SHADOW = 'var(--shadow)';

const S = {
  page: {
    position: 'fixed', inset: 0, zIndex: 1000, overflowX: 'hidden', overflowY: 'auto',
    backgroundColor: 'var(--t09)',
    backgroundImage: 'var(--page-fx), linear-gradient(var(--page-ov1), var(--page-ov2)), url(/war_trauma/background.png)',
    backgroundRepeat: 'no-repeat',
    backgroundSize: 'cover',
    backgroundPosition: 'center center',
    backgroundAttachment: 'scroll',
    color: INK, fontFamily: "'PingFang SC','Microsoft YaHei','Inter',system-ui,sans-serif",
  },
  appShell: { display: 'flex', alignItems: 'stretch', minHeight: '100%' },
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
    padding: '14px 12px', borderBottom: `1px solid ${LINE}`, minHeight: 64,
  },
  sidebarBrand: { display: 'flex', alignItems: 'center', gap: 10, minWidth: 0, flex: 1 },
  sidebarLogo: {
    width: 36, height: 36, borderRadius: 10, display: 'grid', placeItems: 'center', flexShrink: 0,
    overflow: 'hidden',
  },
  logoFrameBtn: {
    width: 50, height: 50, borderRadius: 13, margin: 0,
  },
  logoFrameBtnSm: {
    width: '100%', height: '100%', borderRadius: 10, margin: 0,
  },
  sidebarBrandText: { minWidth: 0 },
  sidebarBrandTitle: { fontSize: 14, fontWeight: 800, color: 'var(--t10)', letterSpacing: 0.3, lineHeight: 1.2 },
  sidebarBrandSub: { fontSize: 11, color: INK_SOFT, marginTop: 2, lineHeight: 1.3 },
  sidebarToggle: {
    width: 30, height: 30, borderRadius: 8, border: `1px solid ${LINE}`, background: 'var(--t11)',
    color: 'var(--t22)', cursor: 'pointer', fontSize: 16, lineHeight: 1, flexShrink: 0,
    display: 'grid', placeItems: 'center',
  },
  sidebarSectionLabel: {
    padding: '14px 16px 6px', fontSize: 11, fontWeight: 700, letterSpacing: 0.6,
    textTransform: 'uppercase', color: 'var(--t04)',
  },
  sidebarNav: { display: 'flex', flexDirection: 'column', gap: 4, padding: '6px 10px', flex: 1, minHeight: 0 },
  sidebarItem: {
    display: 'flex', alignItems: 'center', gap: 10, width: '100%', textAlign: 'left',
    padding: '10px 12px', borderRadius: 10, border: '1px solid transparent', background: 'transparent',
    cursor: 'pointer', color: 'var(--t23)', transition: 'background .18s ease, border-color .18s ease',
  },
  sidebarItemCollapsed: { justifyContent: 'center', padding: '10px 8px' },
  sidebarItemActive: {
    background: 'var(--brand-soft)', border: '1px solid var(--brand-line)',
    boxShadow: 'inset 0 0 0 1px rgba(47,123,255,0.06)',
  },
  sidebarIcon: {
    width: 28, height: 28, borderRadius: 8, display: 'grid', placeItems: 'center', flexShrink: 0,
    background: 'var(--t11)', color: 'var(--t22)', fontSize: 14, fontWeight: 700,
  },
  sidebarIconActive: { background: 'var(--brand-grad)', color: 'var(--on-accent)' },
  sidebarItemText: { display: 'flex', flexDirection: 'column', gap: 2, minWidth: 0 },
  sidebarItemLabel: { fontSize: 13.5, fontWeight: 700, color: 'var(--t16)', lineHeight: 1.25 },
  sidebarItemHint: { fontSize: 11, color: 'var(--t04)', lineHeight: 1.35 },
  sidebarFooter: { padding: '8px 10px 14px', borderTop: `1px solid ${LINE}` },
  sidebarThemeRow: { display: 'flex', gap: 4, padding: '0 6px' },
  sidebarThemeRowCollapsed: { flexDirection: 'column', alignItems: 'stretch' },
  sidebarThemeBtn: {
    flex: 1, padding: '7px 8px', borderRadius: 8, border: `1px solid ${LINE}`, background: 'var(--t11)',
    color: 'var(--t22)', fontSize: 12, fontWeight: 600, cursor: 'pointer',
  },
  sidebarThemeBtnCollapsed: { flex: 'none', padding: '8px 6px' },
  sidebarThemeBtnActive: {
    background: 'linear-gradient(135deg,var(--accent-teal),var(--accent))', color: 'var(--on-accent)',
    border: '1px solid transparent', boxShadow: '0 2px 10px rgba(14,158,158,0.25)',
  },
  mainColumn: { flex: 1, minWidth: 0, display: 'flex', flexDirection: 'column', minHeight: '100vh' },
  menuBtn: {
    width: 36, height: 36, borderRadius: 9, border: `1px solid ${LINE}`, background: 'var(--t-card)',
    color: 'var(--t16)', cursor: 'pointer', fontSize: 16, lineHeight: 1, flexShrink: 0,
    display: 'grid', placeItems: 'center',
  },
  header: {
    display: 'flex', justifyContent: 'space-between', alignItems: 'center', flexWrap: 'wrap',
    padding: '14px 24px', borderBottom: `1px solid ${LINE}`,
    background: 'var(--glass)',
    position: 'sticky', top: 0, zIndex: 5, backdropFilter: 'blur(8px)', flexShrink: 0,
  },
  headerLeft: { display: 'flex', alignItems: 'center', gap: 12, minWidth: 0 },
  logoBadge: {
    width: 42, height: 42, borderRadius: 11, display: 'grid', placeItems: 'center',
    background: 'linear-gradient(135deg,var(--accent),var(--accent-teal))', fontWeight: 700, fontSize: 16, color: 'var(--on-accent)',
    boxShadow: '0 4px 16px rgba(14,158,158,0.35)', border: '1px solid rgba(255,255,255,0.22)',
  },
  title: { fontSize: 20, fontWeight: 700, color: 'var(--t10)', letterSpacing: 1.2, lineHeight: 1.25 },
  subtitle: { fontSize: 12.5, color: INK_SOFT, marginTop: 3, lineHeight: 1.4 },
  headerRight: { display: 'flex', alignItems: 'center', gap: 12, fontSize: 13, flexWrap: 'wrap', justifyContent: 'flex-end' },
  statusDot: { width: 9, height: 9, borderRadius: '50%', display: 'inline-block', boxShadow: '0 0 8px currentColor' },
  timeText: { color: INK_SOFT, marginLeft: 6 },
  exitBtn: {
    marginLeft: 8, padding: '5px 14px', borderRadius: 8, cursor: 'pointer',
    border: `1px solid ${LINE}`, background: 'var(--t11)', color: 'var(--t12)',
  },
  body: {
    width: 'min(98%, 1680px)', maxWidth: '100%', margin: '0 auto', padding: '20px 20px 40px',
    flex: 1, display: 'flex', flexDirection: 'column',
  },
  bodyLanding: {
    width: 'min(96%, 1140px)', padding: '12px 24px 24px',
    flex: 1, minHeight: 0,
  },
  landingShell: {
    flex: 1, display: 'flex', flexDirection: 'column', justifyContent: 'center',
    width: '100%', minHeight: 0,
  },
  bodySplit: {
    width: 'min(98%, 1840px)', padding: '20px 22px 40px',
  },

  // 分析后：左栏(流程+输入)/右栏(结果) 两栏工作区
  workspace: { display: 'flex', alignItems: 'flex-start', gap: 18 },
  workspaceStack: { flexDirection: 'column' },
  workspaceSplit: {
    display: 'grid',
    gridTemplateColumns: 'minmax(0, 20%) minmax(0, 1fr)',
    gridTemplateRows: 'auto auto auto',
    columnGap: 18,
    rowGap: 14,
    alignItems: 'start',
  },
  briefingInGridHead: { marginBottom: 0, width: '100%', minWidth: 0, flexWrap: 'nowrap' },
  leftColInGrid: {
    gridColumn: 1,
    gridRow: '2 / 4',
    minWidth: 0,
    maxWidth: '100%',
    overflow: 'hidden',
    display: 'flex',
    flexDirection: 'column',
    gap: 14,
    alignSelf: 'start',
  },
  leftColRail: {
    gridRow: '2 / 4',
    alignSelf: 'start',
    gap: 0,
    padding: 0,
    width: 'max-content',
    minWidth: 'max-content',
  },
  leftColBody: {
    flexDirection: 'column',
    gap: 14,
    minWidth: 0,
    width: '100%',
    overflow: 'hidden',
  },
  leftColExpandBtn: {
    marginLeft: 0,
    padding: '4px 12px',
    borderRadius: 7,
    cursor: 'pointer',
    fontSize: 12.5,
    fontWeight: 600,
    border: `1px solid ${LINE}`,
    background: 'var(--t11)',
    color: 'var(--t12)',
    whiteSpace: 'nowrap',
    flexShrink: 0,
    width: 'auto',
    minWidth: 'max-content',
    alignItems: 'center',
    justifyContent: 'center',
    lineHeight: 1.35,
    boxSizing: 'border-box',
  },
  decisionInGrid: {
    gridColumn: 2, gridRow: 2, minWidth: 0, alignSelf: 'start',
  },
  rightBelowInGrid: { gridColumn: 2, gridRow: 3, minWidth: 0, alignSelf: 'start' },
  rightColInner: {
    gridColumn: 2, gridRow: '2 / 4', minWidth: 0,
    display: 'flex', flexDirection: 'column', gap: 14,
  },
  leftCol: {
    minWidth: 0,
    transition: 'flex-basis .55s cubic-bezier(.4,0,.2,1), max-width .55s cubic-bezier(.4,0,.2,1)',
  },
  leftColFull: { flex: '1 1 100%', maxWidth: '100%' },
  leftColSplit: { flex: '0 0 20%', maxWidth: '20%' },
  rightCol: { flex: '1 1 80%', minWidth: 0 },

  briefingHead: {
    display: 'flex', alignItems: 'flex-start', justifyContent: 'space-between', gap: 12,
    marginBottom: 14, padding: '2px 2px 0',
  },
  briefingTitle: { fontSize: 20, fontWeight: 850, color: 'var(--t16)', letterSpacing: 0.35, lineHeight: 1.2 },
  briefingSub: { fontSize: 12.5, color: 'var(--t04)', marginTop: 4, lineHeight: 1.45 },
  briefingPhase: {
    flexShrink: 0, fontSize: 11.5, fontWeight: 700, color: 'var(--brand-ink)',
    background: 'var(--brand-soft)', border: '1px solid var(--brand-line)', borderRadius: 999, padding: '5px 11px',
  },
  briefingHeadActions: { display: 'flex', alignItems: 'center', justifyContent: 'flex-end', gap: 8, flexWrap: 'wrap' },
  historyReturnBtn: {
    minHeight: 32, padding: '6px 11px', borderRadius: 7,
    border: `1px solid ${LINE}`, background: 'var(--t-card)', color: 'var(--t12)',
    fontSize: 12, fontWeight: 700, whiteSpace: 'nowrap',
  },

  // 业务流程：分级救治阶梯条
  flow: {
    marginBottom: 16, borderRadius: 14, padding: '12px 16px',
    background: 'var(--surface-frost)', border: '1px solid var(--t15)',
    boxShadow: '0 10px 24px rgba(40,60,110,0.05), inset 0 1px 0 var(--sheen)',
  },
  flowInline: { display: 'flex', alignItems: 'center', gap: 16, flexWrap: 'wrap' },
  flowInlineStack: { display: 'flex', flexDirection: 'column', gap: 12, width: '100%' },
  flowInlineHead: { display: 'flex', alignItems: 'center', justifyContent: 'space-between', gap: 12, flexWrap: 'wrap', width: '100%' },
  flowMeta: { display: 'flex', alignItems: 'center', gap: 8, flexWrap: 'wrap', minWidth: 0, flex: '1 1 160px' },
  flowTitle: { fontSize: 13, fontWeight: 700, color: 'var(--t16)', letterSpacing: 0.1, lineHeight: 1.45, minWidth: 0 },
  flowExpanded: { marginTop: 12, paddingTop: 12, borderTop: '1px solid var(--t17)' },
  flowSteps: { display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(190px, 1fr))', gap: 10 },
  flowStepsWide: { gridTemplateColumns: 'repeat(4, minmax(0, 1fr))' },
  flowStep: {
    borderRadius: 10, padding: '12px 13px',
    background: 'var(--t-card)', border: '1px solid var(--t17)',
  },
  flowStepActive: {
    border: '1px solid var(--brand)', background: 'linear-gradient(135deg,var(--t18),var(--t19))',
    boxShadow: '0 0 0 1px var(--brand-line), 0 6px 14px rgba(47,123,255,0.10)',
  },
  flowStepTop: { display: 'flex', alignItems: 'center', gap: 8, marginBottom: 6 },
  flowLevel: {
    width: 22, height: 22, borderRadius: 6, display: 'grid', placeItems: 'center', flexShrink: 0,
    background: 'var(--t20)', color: 'var(--t21)', fontWeight: 700, fontSize: 12.5,
  },
  flowLevelActive: { background: 'var(--brand-grad)', color: 'var(--on-accent)' },
  flowLevelPassed: { background: 'linear-gradient(135deg,#1f9d57,#127a43)', color: 'var(--on-accent)' },
  flowStepPassed: { border: '1px solid var(--flow-passed-border)', background: 'var(--flow-passed-bg)' },
  flowDone: { marginLeft: 'auto', fontSize: 10.5, fontWeight: 700, color: 'var(--on-accent)', background: '#1f9d57', borderRadius: 999, padding: '1px 8px' },
  flowStepName: { fontSize: 14, fontWeight: 700, color: 'var(--t16)', lineHeight: 1.35, wordBreak: 'break-word' },
  flowHere: { marginLeft: 'auto', fontSize: 10.5, fontWeight: 700, color: 'var(--on-accent)', background: 'var(--brand)', borderRadius: 999, padding: '1px 8px' },
  flowTime: { fontSize: 12, fontWeight: 700, color: 'var(--t22)', marginBottom: 4 },
  flowTimeActive: { color: '#d9822b' },
  flowScope: { fontSize: 11.5, color: 'var(--t23)', lineHeight: 1.5 },
  flowScopeIntro: { fontWeight: 700, color: 'var(--t21)', marginBottom: 6 },
  flowScopeSection: { marginTop: 6 },
  flowScopeSectionTitle: { fontWeight: 700, color: 'var(--t25)', marginBottom: 2 },
  flowOrg: { fontSize: 11, color: 'var(--t04)', marginTop: 4 },

  // 折叠态：简版流程进度条（输入页四列网格，避免阶梯折行）
  flowMini: { display: 'flex', alignItems: 'center', gap: 8, flex: '1 1 600px', flexWrap: 'wrap' },
  flowMiniGrid: { display: 'grid', gap: 8, width: '100%' },
  /** 折叠态不拉伸拉齐行高，才能让Ⅰ/Ⅱ 与 Ⅲ/Ⅳ 高度差可见 */
  flowMiniGridCollapsed: { alignItems: 'end' },
  flowMiniHidden: { display: 'none' },
  flowMiniStep: {
    display: 'flex', alignItems: 'center', gap: 8, padding: '6px 11px', borderRadius: 999,
    background: 'var(--t-card)', border: '1px solid var(--t17)',
  },
  flowMiniStepGrid: {
    flexDirection: 'column', alignItems: 'flex-start', gap: 4, borderRadius: 10, padding: '10px 12px',
    minWidth: 0, boxSizing: 'border-box',
  },
  /** 折叠态：Ⅰ/Ⅱ 略加高加宽，凸显前两级；总行宽不变 */
  flowMiniStepLead: {
    padding: '14px 14px',
    gap: 6,
    minHeight: 72,
    justifyContent: 'center',
  },
  /** 折叠态：Ⅲ/Ⅳ 略矮，与前两级拉开层级 */
  flowMiniStepTrail: {
    padding: '8px 10px',
    gap: 3,
    minHeight: 56,
    justifyContent: 'center',
  },
  flowMiniStepTop: { display: 'flex', alignItems: 'flex-start', gap: 8, minWidth: 0, width: '100%' },
  flowMiniStepActive: {
    border: '1px solid var(--brand)', background: 'linear-gradient(135deg,var(--t18),var(--t19))',
    boxShadow: '0 0 0 1px var(--brand-line)',
  },
  flowMiniStepPassed: {
    border: '1px solid var(--flow-passed-border)', background: 'var(--flow-passed-bg)',
  },
  flowMiniLevel: {
    width: 19, height: 19, borderRadius: 5, display: 'grid', placeItems: 'center', flexShrink: 0,
    background: 'var(--t20)', color: 'var(--t21)', fontWeight: 700, fontSize: 11,
  },
  flowMiniLevelLead: { width: 22, height: 22, fontSize: 12 },
  flowMiniLevelTrail: { width: 17, height: 17, fontSize: 10.5 },
  flowMiniName: { fontSize: 12.5, fontWeight: 700, color: 'var(--t16)', lineHeight: 1.35, minWidth: 0, wordBreak: 'break-word' },
  flowMiniNameLead: { fontSize: 13.5, fontWeight: 800 },
  flowMiniNameTrail: { fontSize: 12, fontWeight: 600 },
  flowMiniState: { fontSize: 11, color: 'var(--t04)', lineHeight: 1.35, wordBreak: 'break-word' },
  flowMiniStateTrail: { fontSize: 10.5 },
  flowMoreBtn: {
    padding: '4px 0', border: 'none', background: 'transparent', cursor: 'pointer', flexShrink: 0,
    color: 'var(--brand)', fontSize: 12.5, fontWeight: 600,
  },

  // 历史存档：置于流程模块内下方
  flowInInput: { marginTop: 0, marginBottom: 0, padding: '12px 16px' },
  flowLandingFlush: { marginBottom: 0 },

  // 左栏分析页：伤情表现 / 影像输入 / 救治流程 统一模块样式
  leftModuleCard: {
    borderRadius: 12, background: 'var(--surface-glass)', border: `1px solid ${LINE}`,
    padding: '10px 12px 12px', boxShadow: 'inset 0 1px 0 var(--sheen)', width: '100%',
    minWidth: 0, boxSizing: 'border-box',
  },
  leftModuleHead: {
    display: 'flex', alignItems: 'center', justifyContent: 'space-between', gap: 8,
    marginBottom: 10, minWidth: 0,
  },
  leftModuleTitle: { fontSize: 12.5, fontWeight: 700, color: 'var(--t16)', flexShrink: 0 },
  leftModuleHeadActions: { display: 'flex', alignItems: 'center', gap: 6, flexShrink: 0 },
  descContentBox: {
    /* 仅编辑态：浅色输入框 */
    padding: '10px 12px', borderRadius: 10, background: 'var(--t40)', border: `1px solid ${LINE}`,
  },

  flowHistory: {
    marginTop: 0, marginBottom: 0, padding: '12px 14px 2px', borderRadius: 14,
    background: 'var(--surface-panel)', border: '1px solid var(--t17)', boxShadow: SOFT_SHADOW,
  },
  flowHistorySection: { marginTop: 14 },
  flowHistoryLabel: { fontSize: 12, fontWeight: 700, color: 'var(--t03)', marginBottom: 10 },
  flowHistoryHead: { display: 'flex', alignItems: 'center', justifyContent: 'space-between', gap: 10, marginBottom: 10 },
  contextLabel: {
    fontSize: 11, fontWeight: 700, letterSpacing: 0.6, color: 'var(--brand-ink)',
    background: 'var(--brand-soft)', borderRadius: 999, padding: '3px 9px',
  },
  contextValue: { fontSize: 13.5, fontWeight: 700, color: 'var(--t16)' },
  contextLevel: { fontSize: 11.5, color: 'var(--t04)' },

  globalBar: {
    display: 'flex', justifyContent: 'space-between', alignItems: 'center',
    padding: '14px 22px', borderRadius: 12, marginBottom: 18, color: 'var(--on-accent)',
  },
  gbLeft: { display: 'flex', alignItems: 'center', gap: 10 },
  gbTag: {
    fontSize: 12, fontWeight: 600, background: 'rgba(255,255,255,0.25)', borderRadius: 6,
    padding: '3px 9px', letterSpacing: 1,
  },
  gbLevel: { fontSize: 24, fontWeight: 800, letterSpacing: 2 },
  gbSep: { fontSize: 18, opacity: 0.7 },
  gbEn: { fontSize: 18, fontWeight: 700, fontStyle: 'italic' },
  gbAction: { fontSize: 18, fontWeight: 700 },
  gbRight: { fontSize: 13, color: 'rgba(255,255,255,0.95)' },

  // 决策摘要 Hero
  hero: {
    position: 'relative', overflow: 'hidden', marginBottom: 18, borderRadius: 16, padding: 6,
    background: 'linear-gradient(135deg, var(--t26), var(--t27))',
    border: '1px solid var(--t28)', boxShadow: '0 10px 30px rgba(40,70,140,0.1)',
  },
  heroGlow: {
    position: 'absolute', top: -80, right: -50, width: 260, height: 260, borderRadius: '50%',
    background: 'radial-gradient(circle, rgba(99,140,255,0.16), transparent 70%)', pointerEvents: 'none',
  },
  heroTriage: {
    display: 'flex', alignItems: 'center', gap: 10, padding: '12px 18px', borderRadius: 12, color: 'var(--on-accent)',
    position: 'relative',
  },
  heroPhase: { marginLeft: 'auto', fontSize: 12.5, fontWeight: 500, color: 'rgba(255,255,255,0.95)' },
  heroMain: { display: 'flex', gap: 14, padding: '14px 14px 12px', position: 'relative' },
  heroFusion: { flex: '1 1 auto', minWidth: 0 },
  heroFusionLabel: { display: 'flex', alignItems: 'center', gap: 8, fontSize: 14.5, fontWeight: 700, color: 'var(--t16)', marginBottom: 8 },
  heroFusionIcon: {
    display: 'inline-grid', placeItems: 'center', width: 26, height: 26, borderRadius: 8, fontSize: 16, color: 'var(--on-accent)',
    background: 'linear-gradient(135deg,#5b8cff,#7a5cff)',
  },
  heroCore: { fontSize: 11, fontWeight: 600, color: 'var(--brand-ink)', background: 'rgba(91,140,255,0.12)', border: '1px solid rgba(91,140,255,0.35)', borderRadius: 999, padding: '2px 9px' },
  heroFusionText: {
    fontSize: 15, lineHeight: 1.7, color: 'var(--t29)', marginBottom: 10, fontWeight: 500,
    background: 'var(--t-card)', border: '1px solid var(--t30)', borderRadius: 9, padding: '11px 14px',
  },
  heroActions: { flex: '0 0 280px', display: 'flex', flexDirection: 'column', gap: 8 },
  heroAction: {
    background: 'var(--t-card)', border: '1px solid var(--t30)', borderRadius: 8, padding: '8px 12px',
  },
  heroActionLabel: { fontSize: 12, fontWeight: 700, marginBottom: 2 },
  heroActionText: { fontSize: 12.5, color: 'var(--t23)', lineHeight: 1.5 },

  // 折叠后的输入概要
  inputCollapsed: {
    display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: 18,
    padding: '10px 18px', borderRadius: 12, background: CARD_BG, border: `1px solid ${LINE}`, boxShadow: SOFT_SHADOW,
  },
  icLeft: { display: 'flex', alignItems: 'center', gap: 10 },
  icMeta: { fontSize: 13, color: INK_SOFT },
  icEdit: {
    padding: '5px 14px', borderRadius: 8, cursor: 'pointer', fontSize: 13,
    border: `1px solid ${LINE}`, background: 'var(--t11)', color: 'var(--t12)',
  },

  sectionHint: { fontSize: 12, color: 'var(--t31)', background: 'var(--t32)', borderRadius: 6, padding: '2px 8px' },
  sectionToggle: {
    marginLeft: 'auto', padding: '4px 12px', borderRadius: 7, cursor: 'pointer', fontSize: 12.5,
    border: `1px solid ${LINE}`, background: 'var(--t11)', color: 'var(--t12)',
  },

  uploadBoxDone: { border: '1px solid rgba(33,140,72,0.55)', boxShadow: '0 0 0 1px rgba(33,140,72,0.2)' },
  uploadBoxActive: { border: '1px solid rgba(47,123,255,0.6)', boxShadow: '0 0 0 1px var(--brand-line)' },
  uploadBadgeOk: {
    position: 'absolute', left: 6, top: 6, fontSize: 11, fontWeight: 700, color: 'var(--on-accent)',
    background: 'rgba(33,140,72,0.92)', borderRadius: 6, padding: '2px 7px',
  },
  uploadBadgeRun: {
    position: 'absolute', left: 6, top: 6, fontSize: 11, fontWeight: 600, color: 'var(--on-accent)',
    background: 'var(--brand)', borderRadius: 6, padding: '2px 7px',
  },
  uploadStatus: { marginTop: 5, width: '100%', textAlign: 'center' },
  uploadFileName: {
    fontSize: 11.5, color: INK_SOFT, maxWidth: '100%', overflow: 'hidden', textOverflow: 'ellipsis',
    whiteSpace: 'nowrap', marginBottom: 3,
  },
  uploadStatusRow: { display: 'flex', justifyContent: 'center', alignItems: 'center', gap: 8, flexWrap: 'wrap' },
  parseOk: { fontSize: 11.5, color: '#1f9d57', fontWeight: 600 },
  parseRun: { fontSize: 11.5, color: 'var(--brand)', fontWeight: 600 },
  findBadge: {
    fontSize: 11, color: 'var(--brand-ink)', background: 'var(--brand-soft)',
    border: '1px solid var(--brand-line)', borderRadius: 999, padding: '1px 8px',
  },

  // 决策卡（结果页唯一主角）
  decisionCard: {
    marginBottom: 18, borderRadius: 16, overflow: 'hidden',
    background: 'var(--surface-card)',
    border: '1px solid transparent',
  },
  decisionHero: {
    display: 'flex', alignItems: 'stretch', justifyContent: 'space-between', gap: 18,
    padding: '18px 20px', color: 'var(--on-accent)', flexWrap: 'wrap',
  },
  decisionHeroMain: { display: 'flex', flexDirection: 'column', gap: 8, minWidth: 0, flex: '1 1 420px' },
  decisionEyebrow: { fontSize: 13, fontWeight: 800, letterSpacing: 1, textTransform: 'uppercase', opacity: 0.96 },
  decisionHeadline: { fontSize: 32, lineHeight: 1.1, fontWeight: 900, letterSpacing: 0.55 },
  decisionHeroMeta: { display: 'flex', gap: 14, flexWrap: 'wrap', fontSize: 12.5, opacity: 0.96 },
  decisionPendingWrap: { display: 'flex', flexDirection: 'column', gap: 8 },
  decisionPendingTitle: { fontSize: 28, lineHeight: 1.15, fontWeight: 900, letterSpacing: 0.4 },
  decisionPendingSub: { fontSize: 13.5, lineHeight: 1.6, color: 'rgba(255,255,255,0.92)', maxWidth: 560 },
  decisionPendingBar: {
    width: 'min(340px, 100%)', height: 8, borderRadius: 999,
    background: 'rgba(255,255,255,0.22)', overflow: 'hidden', border: '1px solid rgba(255,255,255,0.16)',
  },
  decisionHeroSide: {
    minWidth: 128, borderRadius: 14, padding: '12px 14px', textAlign: 'right',
    background: 'rgba(255,255,255,0.12)', border: '1px solid rgba(255,255,255,0.16)', backdropFilter: 'blur(8px)',
  },
  decisionHeroSideLabel: { fontSize: 12, fontWeight: 700, opacity: 0.86 },
  decisionHeroSideValue: { marginTop: 6, fontSize: 22, fontWeight: 800, letterSpacing: 0.4 },
  decisionHeroSideLoading: { marginTop: 10, display: 'inline-flex', alignItems: 'center', gap: 6, justifyContent: 'flex-end' },
  decisionGrid: { display: 'grid', gridTemplateColumns: 'minmax(0, 1.35fr) minmax(240px, .72fr)', gap: 18, padding: '18px 20px 20px' },
  decisionGridStack: { gridTemplateColumns: '1fr' },
  decisionMain: {
    background: 'var(--t-card)', borderRadius: 14, padding: '16px 18px',
    border: '1px solid var(--t17)', boxShadow: 'inset 0 1px 0 var(--sheen)',
    minWidth: 0,
  },
  decisionSectionHead: { display: 'flex', alignItems: 'baseline', justifyContent: 'space-between', gap: 10, marginBottom: 12, flexWrap: 'wrap' },
  decisionSectionLabel: { fontSize: 18, fontWeight: 900, color: 'var(--t16)', letterSpacing: 0.35 },
  decisionSectionHint: { fontSize: 12.5, color: 'var(--t04)' },
  decisionAside: { display: 'flex', flexDirection: 'column', gap: 12 },
  decisionAsideBlock: {
    padding: '14px 15px', borderRadius: 14, background: 'var(--surface-aside)',
    border: '1px solid var(--t17)',
  },
  decisionAsideLabel: { fontSize: 11.5, fontWeight: 700, color: 'var(--t04)', marginBottom: 6, letterSpacing: 0.4 },
  decisionAsideText: { fontSize: 13.5, color: 'var(--t23)', lineHeight: 1.65 },
  decisionAsidePoint: { marginTop: 5 },
  decisionAsidePointFirst: { marginTop: 0 },
  bigBody: { fontSize: 14.5, lineHeight: 1.8, color: 'var(--t29)', wordBreak: 'break-word', overflowWrap: 'anywhere' },

  // 证据链表格
  evTable: { width: '100%', borderCollapse: 'collapse', fontSize: 13 },
  evTh: { textAlign: 'left', padding: '8px 12px', fontSize: 12, fontWeight: 700, color: 'var(--t31)', background: 'var(--t11)', borderBottom: `1px solid ${LINE}` },
  evTd: { padding: '11px 12px', borderBottom: `1px solid ${LINE}`, color: 'var(--t07)', verticalAlign: 'top' },
  evModal: { display: 'flex', alignItems: 'center', gap: 8, fontWeight: 700, color: 'var(--t16)', whiteSpace: 'nowrap' },
  evDot: { width: 9, height: 9, borderRadius: '50%', flexShrink: 0 },
  evFinding: { lineHeight: 1.6 },
  evSupport: { display: 'inline-flex', flexWrap: 'wrap', gap: 6 },
  evTag: { fontSize: 11.5, color: 'var(--brand-ink)', background: 'var(--brand-soft)', border: '1px solid var(--brand-line)', borderRadius: 999, padding: '2px 9px' },

  report: { fontSize: 14, lineHeight: 1.78, color: 'var(--t07)' },
  subtleSection: {
    background: 'var(--surface-subtle)', border: '1px solid var(--t17)',
    boxShadow: '0 8px 24px rgba(40,60,100,0.05)',
  },
  quietTitle: { fontSize: 17.5, fontWeight: 900, color: 'var(--t16)', letterSpacing: 0.35 },
  reportPreview: {
    padding: '12px 14px', borderRadius: 12, background: 'var(--t40)',
    border: '1px solid var(--t17)', color: 'var(--t23)', fontSize: 13.5, lineHeight: 1.65,
  },
  safetyPreview: {
    marginTop: 14, marginBottom: 0, padding: '14px 15px', borderRadius: 12,
    background: 'rgba(229,72,77,0.05)', border: '1px solid rgba(229,72,77,0.18)',
  },
  safetyTitle: { fontSize: 12.5, fontWeight: 800, color: '#b03a3f', marginBottom: 6 },
  safetyText: { fontSize: 13.2, lineHeight: 1.75, color: 'var(--t23)', whiteSpace: 'pre-wrap' },

  // 视图切换
  viewToggle: { display: 'inline-flex', gap: 2, padding: 3, border: `1px solid ${LINE}`, borderRadius: 11, marginRight: 4, background: 'var(--t-card)' },
  viewBtn: { padding: '6px 13px', fontSize: 12.5, cursor: 'pointer', border: 'none', borderRadius: 8, background: 'transparent', color: 'var(--t22)', fontWeight: 500, transition: 'all .2s ease' },
  viewBtnActive: { background: 'linear-gradient(135deg,var(--accent),var(--brand-2))', color: 'var(--on-accent)', fontWeight: 600, boxShadow: '0 3px 12px rgba(47,123,255,0.32)' },
  themeToggle: { display: 'inline-flex', gap: 2, padding: 3, border: `1px solid ${LINE}`, borderRadius: 11, marginRight: 4, background: 'var(--t-card)' },
  themeBtn: { padding: '6px 12px', fontSize: 12.5, cursor: 'pointer', border: 'none', borderRadius: 8, background: 'transparent', color: 'var(--t22)', fontWeight: 500, transition: 'all .2s ease' },
  themeBtnActive: { background: 'linear-gradient(135deg,var(--accent-teal),var(--accent))', color: 'var(--on-accent)', fontWeight: 600, boxShadow: '0 3px 12px rgba(14,158,158,0.32)' },

  // 双模型对比
  cmpWrap: { flex: '1 1 auto', minHeight: 0, overflow: 'visible' },
  cmpTop: { display: 'flex', flexDirection: 'column', gap: 14, flexShrink: 0 },
  cmpBanner: {
    display: 'flex', alignItems: 'center', gap: 14, padding: '12px 16px', borderRadius: 12,
    background: 'linear-gradient(135deg,var(--t33),var(--t34))', border: '1px solid var(--t35)',
    flexWrap: 'wrap', minHeight: 52,
  },
  cmpTitle: { fontSize: 18.5, fontWeight: 900, color: 'var(--t16)', letterSpacing: 0.35, lineHeight: 1.2, flex: '0 1 auto', minWidth: 0 },
  cmpSub: { fontSize: 12, color: 'var(--t03)', marginTop: 3 },
  cmpBannerLeft: {
    minWidth: 0, flex: '0 1 auto', display: 'flex', alignItems: 'center',
  },
  cmpBannerDuel: {
    display: 'flex', alignItems: 'center', gap: 8, flex: '1 1 300px', minWidth: 0, justifyContent: 'center',
  },
  cmpModelPick: {
    position: 'relative', flex: '1 1 0', minWidth: 0,
  },
  cmpModelPickLabel: {
    position: 'absolute', left: 10, top: -7, zIndex: 1,
    fontSize: 10, fontWeight: 800, letterSpacing: 0.4, color: 'var(--brand-ink)',
    padding: '0 5px', background: 'var(--t33)', borderRadius: 4, lineHeight: 1.2,
  },
  cmpModelPickSelect: {
    width: '100%', boxSizing: 'border-box', appearance: 'none', WebkitAppearance: 'none',
    padding: '9px 28px 9px 12px', borderRadius: 10,
    border: `1px solid ${LINE}`, background: 'var(--t-card)',
    fontSize: 12.5, fontWeight: 700, color: 'var(--t16)', outline: 'none',
    boxShadow: '0 4px 12px rgba(40,60,100,0.06)',
    backgroundImage: 'linear-gradient(45deg,transparent 50%,var(--t22) 50%),linear-gradient(135deg,var(--t22) 50%,transparent 50%)',
    backgroundPosition: 'calc(100% - 14px) 55%, calc(100% - 10px) 55%',
    backgroundSize: '5px 5px, 5px 5px', backgroundRepeat: 'no-repeat',
    cursor: 'pointer',
  },
  cmpModelPickSelectLeft: {
    borderColor: 'rgba(14,158,158,0.35)',
    boxShadow: '0 4px 14px rgba(14,158,158,0.10)',
  },
  cmpModelPickSelectRight: {
    borderColor: 'rgba(201,144,47,0.40)',
    boxShadow: '0 4px 14px rgba(201,144,47,0.10)',
  },
  cmpModelPickSelectDisabled: { opacity: 0.65, cursor: 'not-allowed' },
  cmpBannerVs: {
    flexShrink: 0, width: 28, height: 28, borderRadius: 999, display: 'grid', placeItems: 'center',
    fontSize: 10, fontWeight: 900, letterSpacing: 0.3, color: 'var(--on-accent)',
    background: 'var(--brand-grad)', boxShadow: '0 4px 12px rgba(47,123,255,0.28)',
  },
  cmpLabBannerActions: { display: 'flex', alignItems: 'center', gap: 8, marginLeft: 'auto', flexShrink: 0 },
  cmpLabResetBanner: {
    padding: '9px 14px', borderRadius: 9, border: `1px solid ${LINE}`,
    background: 'var(--t-card)', color: 'var(--t21)', fontSize: 13, fontWeight: 600, cursor: 'pointer',
  },
  cmpRun: { marginLeft: 'auto', padding: '9px 20px', borderRadius: 9, border: 'none', cursor: 'pointer', background: 'var(--brand-grad)', color: 'var(--on-accent)', fontSize: 14, fontWeight: 700, boxShadow: '0 6px 16px rgba(47,123,255,.3)', flexShrink: 0 },
  cmpRunDisabled: { background: 'var(--t36)', color: 'var(--t37)', cursor: 'not-allowed', boxShadow: 'none' },
  cmpGrid: { minHeight: 0, maxHeight: '100%', overflow: 'hidden' },
  cmpCol: {
    display: 'flex', flexDirection: 'column', background: 'var(--t-card)', border: `1px solid ${LINE}`,
    borderRadius: 12, overflow: 'hidden', boxShadow: SOFT_SHADOW, minHeight: 0, maxHeight: '100%', height: '100%',
  },
  cmpColBody: { display: 'flex', flexDirection: 'column', flex: 1, minHeight: 0, maxHeight: '100%', overflow: 'hidden' },
  cmpColOurs: { border: '1px solid var(--cmp-ours-border)', boxShadow: 'var(--cmp-ours-shadow)' },
  cmpColHead: { display: 'flex', alignItems: 'center', gap: 10, padding: '10px 14px', flexShrink: 0 },
  cmpHeadOurs: { background: 'var(--teal-grad)', color: 'var(--on-accent)' },
  cmpHeadGpt: { background: 'var(--t38)', color: 'var(--t39)' },
  cmpName: { fontSize: 16.5, fontWeight: 900, letterSpacing: 0.25 },
  cmpTag: { fontSize: 11, opacity: 0.95, marginTop: 2, fontWeight: 700, letterSpacing: 0.2 },
  cmpStat: { marginLeft: 'auto', fontSize: 11.5, fontWeight: 800, letterSpacing: 0.2 },
  cmpOut: { padding: '10px 14px', minHeight: 0, flex: '1 1 auto', overflowY: 'auto', overflowX: 'hidden', fontSize: 13, color: 'var(--t07)' },
  cmpScore: {
    padding: '14px 16px 16px', borderTop: `1px solid ${LINE}`, background: 'var(--t40)', flexShrink: 0,
    display: 'flex', flexDirection: 'column', alignItems: 'center', gap: 4,
  },
  cmpScoreTop: {
    display: 'flex', flexDirection: 'column', alignItems: 'center', gap: 2, width: '100%',
  },
  cmpTotalLbl: { fontSize: 12.5, color: 'var(--t21)', fontWeight: 800, letterSpacing: 0.25 },
  cmpTotalRow: {
    display: 'inline-flex',
    alignItems: 'baseline',
    justifyContent: 'center',
    flexWrap: 'wrap',
    gap: '2px 8px',
    maxWidth: '100%',
  },
  cmpTotal: { fontSize: 40, fontWeight: 900, letterSpacing: 0.4, lineHeight: 1.1 },
  cmpTotalRaw: {
    fontSize: 12.5,
    fontWeight: 700,
    letterSpacing: 0.15,
    lineHeight: 1.3,
    color: 'var(--t23)',
    opacity: 0.92,
    whiteSpace: 'nowrap',
  },
  cmpBar: { display: 'flex', alignItems: 'center', gap: 8, margin: '3px 0' },
  cmpBarName: { width: 86, fontSize: 11.5, color: 'var(--t16)', fontWeight: 800, flexShrink: 0, letterSpacing: 0.15 },
  cmpBarTrack: { flex: 1, height: 12, background: 'var(--t32)', borderRadius: 5, overflow: 'hidden' },
  cmpBarFill: { height: '100%', borderRadius: 5 },
  cmpBarVal: { width: 26, fontSize: 11.5, fontWeight: 800, color: 'var(--t16)', textAlign: 'right' },
  cmpPoints: { marginTop: 8, display: 'flex', flexDirection: 'column', gap: 3 },
  cmpPoint: { fontSize: 11.5, color: 'var(--t23)', lineHeight: 1.5 },
  cmpSummary: { padding: '11px 16px', borderRadius: 12, background: 'var(--summary-bg)', color: 'var(--summary-ink)', fontSize: 12.5, lineHeight: 1.65, flexShrink: 0 },
  cmpSummaryTag: { display: 'inline-block', marginRight: 8, fontSize: 11.5, fontWeight: 900, letterSpacing: 0.35, color: 'var(--summary-tag-ink)', background: '#6fe3c0', borderRadius: 6, padding: '2px 9px' },
  cmpHistorySection: {
    width: '100%', marginTop: 6, paddingTop: 16, borderTop: `1px solid ${LINE}`,
    boxSizing: 'border-box', flexShrink: 0,
  },
  cmpHistoryHead: {
    display: 'flex', alignItems: 'center', justifyContent: 'space-between', gap: 12,
    marginBottom: 10,
  },
  cmpHistoryTitle: { fontSize: 14, fontWeight: 850, color: 'var(--t16)' },
  cmpHistorySub: { marginTop: 2, fontSize: 11.5, color: 'var(--t04)' },
  cmpHistoryCount: {
    flexShrink: 0, padding: '3px 8px', borderRadius: 999, fontSize: 11, fontWeight: 800,
    color: 'var(--brand-ink)', background: 'var(--brand-soft)', border: '1px solid var(--brand-line)',
  },
  cmpHistoryList: { display: 'flex', flexDirection: 'column', gap: 7 },
  cmpHistoryRow: {
    width: '100%', minHeight: 54, display: 'flex', alignItems: 'center', gap: 10,
    flexWrap: 'wrap',
    padding: '9px 11px', borderRadius: 8, border: `1px solid ${LINE}`,
    background: 'var(--t-card)', color: 'var(--t16)', textAlign: 'left', cursor: 'pointer',
    boxShadow: '0 3px 10px rgba(40,60,100,0.04)', boxSizing: 'border-box',
  },
  cmpHistoryRowActive: {
    borderColor: 'var(--brand)', background: 'var(--brand-soft)',
    boxShadow: '0 0 0 1px var(--brand-line)',
  },
  cmpHistoryIndex: {
    width: 24, height: 24, flexShrink: 0, display: 'grid', placeItems: 'center',
    borderRadius: 6, background: 'var(--brand-grad)', color: 'var(--on-accent)',
    fontSize: 11.5, fontWeight: 850,
  },
  cmpHistoryMain: { minWidth: 0, flex: '1 1 240px', display: 'flex', flexDirection: 'column', gap: 3 },
  cmpHistoryRowTop: { minWidth: 0, display: 'flex', alignItems: 'baseline', gap: 8, flexWrap: 'wrap' },
  cmpHistoryScene: { fontSize: 13, color: 'var(--t16)' },
  cmpHistoryCase: {
    minWidth: 0, maxWidth: 320, overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap',
    fontSize: 11.5, color: 'var(--t04)',
  },
  cmpHistoryModels: {
    minWidth: 0, overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap',
    fontSize: 11.5, color: 'var(--t23)',
  },
  cmpHistoryScore: {
    minWidth: 86, flexShrink: 0, fontSize: 12, fontWeight: 850, color: 'var(--teal-ink)', textAlign: 'center',
  },
  cmpHistoryTime: { flexShrink: 0, fontSize: 11, color: 'var(--t04)', whiteSpace: 'nowrap' },
  cmpHistoryAction: {
    flexShrink: 0, padding: '5px 8px', borderRadius: 6, border: '1px solid var(--brand-line)',
    background: 'var(--t-card)', color: 'var(--brand-ink)', fontSize: 11.5, fontWeight: 750,
  },
  cmpHistoryActionActive: { background: 'var(--brand-soft)', color: 'var(--brand)' },

  /* 伤票案卷：录入展开 / 结果密封共用骨架 */
  dossier: {
    position: 'relative', width: '100%', borderRadius: 14, overflow: 'hidden',
    background: 'linear-gradient(165deg, var(--t-card) 0%, var(--t13) 100%)',
    border: `1px solid ${LINE}`,
    boxShadow: '0 12px 28px rgba(40,60,100,0.08), inset 0 1px 0 var(--sheen)',
  },
  dossierRail: {
    position: 'absolute', left: 0, top: 0, bottom: 0, width: 4,
    background: 'linear-gradient(180deg, var(--brand), var(--accent-teal, #3a9d9d))',
  },
  dossierBody: {
    padding: '14px 16px 12px 18px', display: 'flex', flexDirection: 'column', minWidth: 0,
  },
  dossierGallery: {
    margin: '0 12px 12px 18px', padding: '10px 12px', borderRadius: 14,
    background: 'var(--surface-glass, var(--t11))', border: `1px solid ${LINE}`,
  },
  cmpLabImagePanel: {
    marginTop: 0, marginBottom: 0, borderRadius: 14, padding: '12px 16px',
    background: 'var(--surface-frost)', border: '1px solid var(--t17)',
    boxShadow: '0 10px 24px rgba(40,60,100,0.05)',
  },
  dossierSealed: {
    display: 'flex', gap: 12, alignItems: 'stretch', padding: '10px 12px 10px 16px',
    minHeight: 0, flexShrink: 0,
  },
  dossierMedia: {
    width: 96, height: 72, flexShrink: 0, borderRadius: 9, overflow: 'hidden',
    border: `1px solid ${LINE}`, background: 'var(--t11)', boxShadow: '0 6px 14px rgba(40,60,100,0.10)',
  },
  dossierMediaImg: { width: '100%', height: '100%', objectFit: 'cover', display: 'block' },
  dossierMediaEmpty: {
    width: '100%', height: '100%', display: 'grid', placeItems: 'center',
    fontSize: 11, fontWeight: 700, color: 'var(--t04)', letterSpacing: 0.3,
  },
  dossierSealedMain: {
    flex: 1, minWidth: 0, display: 'flex', flexDirection: 'column', gap: 6, justifyContent: 'center',
  },
  dossierMetaRow: {
    display: 'flex', flexWrap: 'wrap', alignItems: 'center', gap: 5, minWidth: 0,
  },
  dossierChip: {
    display: 'inline-flex', alignItems: 'center', gap: 4, padding: '2px 8px', borderRadius: 7,
    fontSize: 11, fontWeight: 700, maxWidth: '100%',
    overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap',
  },
  dossierChipIcon: {
    width: 15, height: 15, borderRadius: 4, display: 'grid', placeItems: 'center', flexShrink: 0,
    fontSize: 9, fontWeight: 900, color: 'var(--on-accent)',
  },
  /* 伤类：主品牌色 */
  dossierChipInjury: {
    color: 'var(--brand-ink)', background: 'var(--brand-soft)', border: '1px solid var(--brand-line)',
    fontWeight: 800,
  },
  /* 场景：紫罗兰软色（对齐页面 t19 / violet 轴） */
  dossierChipScene: {
    color: 'var(--t25)', background: 'var(--t19)', border: '1px solid var(--t28)',
  },
  dossierChipSceneIcon: { background: 'var(--violet-grad)' },
  /* 级别：琥珀阶梯色（与对比栏模型 B 同源） */
  dossierChipLevel: {
    color: '#9a6b1f', background: 'rgba(201,144,47,0.12)', border: '1px solid rgba(201,144,47,0.36)',
  },
  /* 影像：青绿多模态 */
  dossierChipMod: {
    color: 'var(--teal-ink)', background: 'rgba(14,158,158,0.12)', border: '1px solid rgba(14,158,158,0.32)',
    fontWeight: 700, maxWidth: 120,
  },
  dossierDescHead: {
    display: 'flex', alignItems: 'flex-start', gap: 6, width: '100%', minWidth: 0,
  },
  dossierDesc: {
    flex: 1, minWidth: 0, fontSize: 12.2, color: 'var(--t23)', lineHeight: 1.55, whiteSpace: 'pre-wrap',
    maxHeight: 56, overflowY: 'auto', overflowX: 'hidden', scrollbarWidth: 'thin',
    paddingRight: 4,
  },
  dossierDescEdit: {
    flex: 1, minWidth: 0, width: '100%', boxSizing: 'border-box',
    fontSize: 12.2, color: 'var(--t23)', lineHeight: 1.55, whiteSpace: 'pre-wrap',
    minHeight: 56, maxHeight: 88, resize: 'vertical',
    padding: '6px 8px', borderRadius: 8, border: `1px solid var(--brand-line)`,
    background: 'var(--surface-input, var(--t11))', outline: 'none', fontFamily: 'inherit',
  },
  dossierDescEditBtn: {
    width: 26, height: 26, borderRadius: 7, border: `1px solid ${LINE}`, background: 'var(--t11)',
    color: 'var(--brand)', cursor: 'pointer', fontSize: 13, lineHeight: 1, flexShrink: 0,
    display: 'grid', placeItems: 'center', marginTop: 1,
  },
  dossierEditing: { boxShadow: '0 14px 34px rgba(40,60,100,0.12), inset 0 1px 0 var(--sheen)' },
  dossierResultEditor: {
    padding: '12px 14px 13px 16px', display: 'flex', flexDirection: 'column', gap: 8, minWidth: 0,
    borderLeft: '4px solid var(--brand)',
  },
  dossierResultEditorHead: {
    display: 'flex', alignItems: 'center', justifyContent: 'space-between', gap: 10,
  },
  dossierResultEditorTitle: { fontSize: 12.5, fontWeight: 800, color: 'var(--t16)' },
  dossierResultDoneBtn: {
    minHeight: 28, padding: '4px 12px', borderRadius: 7, border: 'none',
    background: 'var(--brand-grad)', color: 'var(--on-accent)', fontSize: 11.5, fontWeight: 750,
  },
  dossierResultTextarea: {
    minHeight: 84, maxHeight: 148, padding: '8px 10px', fontSize: 12.5, lineHeight: 1.6,
  },
  dossierResultSceneRow: { marginTop: 0, paddingTop: 7, zIndex: 3 },
  dossierResultConfigRow: {
    display: 'flex', alignItems: 'center', gap: 8, minWidth: 0, flexWrap: 'wrap',
  },
  dossierResultCasePick: { flex: '1 1 240px', maxWidth: 420 },
  dossierResultCaseSelect: { width: '100%', maxWidth: '100%', borderRadius: 8, boxSizing: 'border-box' },
  dossierResultImages: { paddingTop: 8, borderTop: `1px solid ${LINE}` },
  dossierResultImagesHead: {
    display: 'flex', alignItems: 'baseline', justifyContent: 'space-between', gap: 10, marginBottom: 7,
  },
  dossierResultImagesTitle: { fontSize: 11.5, fontWeight: 800, color: 'var(--t16)' },
  dossierResultImagesMeta: { fontSize: 10.5, color: 'var(--t04)' },
  dossierResultImageItem: { width: 96, flex: '0 0 96px' },
  dossierResultImageBox: { height: 62 },
  dossierDirtyTag: {
    display: 'inline-flex', alignItems: 'center', minHeight: 20, padding: '2px 8px', borderRadius: 7,
    color: 'var(--danger, #e85d5d)', background: 'rgba(229,72,77,0.09)',
    border: '1px solid rgba(229,72,77,0.24)', fontSize: 10.5, fontWeight: 800,
  },

  cmpLabCaseTitleInline: {
    width: '100%', boxSizing: 'border-box', marginBottom: 10, padding: '0 0 8px',
    border: 'none', borderBottom: `1px solid ${LINE}`, background: 'transparent',
    fontSize: 14, fontWeight: 700, color: 'var(--t16)', outline: 'none',
    fontFamily: 'inherit',
  },
  cmpLabModelStrip: {
    display: 'flex', alignItems: 'center', gap: 8, flex: '1 1 auto', minWidth: 0,
  },
  cmpLabModelSelectInline: {
    flex: '1 1 0', minWidth: 0, boxSizing: 'border-box', padding: '6px 10px', borderRadius: 8,
    border: `1px solid ${LINE}`, background: 'var(--surface-input)',
    fontSize: 12.5, fontWeight: 600, color: 'var(--t16)', outline: 'none',
  },
  cmpLabVsInline: {
    flexShrink: 0, fontSize: 11, fontWeight: 900, color: 'var(--brand-ink)', letterSpacing: 0.4,
  },

  // 思维链时间线
  cot: { position: 'relative', paddingLeft: 2 },
  cotRail: { position: 'absolute', left: 17, top: 16, bottom: 18, width: 2, background: 'var(--t42)' },
  cotNode: { position: 'relative', paddingLeft: 48, marginBottom: 14 },
  cotDot: {
    position: 'absolute', left: 4, top: 1, width: 28, height: 28, borderRadius: '50%',
    display: 'grid', placeItems: 'center', color: 'var(--on-accent)', fontSize: 13, fontWeight: 700, boxShadow: '0 0 0 4px var(--t-card)',
  },
  cotCard: { background: 'var(--t-card)', border: `1px solid ${LINE}`, borderRadius: 12, padding: '11px 15px', boxShadow: '0 2px 10px rgba(40,60,100,0.05)' },
  cotHead: { display: 'flex', alignItems: 'center', gap: 8, marginBottom: 5 },
  cotTitle: { fontSize: 14.5, fontWeight: 700, color: 'var(--t16)' },
  cotStatus: { marginLeft: 'auto', fontSize: 11.5, color: 'var(--t04)' },
  cotBody: { fontSize: 13.5, lineHeight: 1.7, color: 'var(--t23)', whiteSpace: 'pre-wrap' },
  cotPerceive: { display: 'flex', gap: 13, alignItems: 'flex-start' },
  cotThumbWrap: {
    position: 'relative', width: 138, flexShrink: 0, borderRadius: 9, overflow: 'hidden',
    border: `1px solid ${LINE}`, background: 'var(--t11)',
  },
  cotThumb: { width: '100%', height: 90, objectFit: 'cover', display: 'block' },
  cotThumbTag: {
    position: 'absolute', left: 0, bottom: 0, fontSize: 10.5, fontWeight: 600, color: 'var(--on-accent)',
    padding: '2px 8px', borderTopRightRadius: 7,
  },
  cotPerceiveText: { flex: 1, minWidth: 0 },
  cotConcl: {
    display: 'flex', gap: 8, alignItems: 'flex-start', marginTop: 8, padding: '8px 11px', borderRadius: 8,
    background: 'var(--brand-soft)', border: '1px solid var(--brand-line)',
  },
  cotSummary: { display: 'flex', flexDirection: 'column', gap: 8 },
  cotSummaryRow: {
    display: 'flex', alignItems: 'flex-start', gap: 10, padding: '9px 13px', borderRadius: 9,
    background: 'var(--t40)', border: `1px solid ${LINE}`,
  },
  cotSummaryDot: { width: 9, height: 9, borderRadius: '50%', marginTop: 6, flexShrink: 0 },
  cotSummaryLabel: { fontSize: 13, fontWeight: 700, color: 'var(--t16)', flexShrink: 0, minWidth: 66 },
  cotSummaryText: { fontSize: 13, color: 'var(--t23)', lineHeight: 1.6 },

  // 瀑布流：历史病例存档卡
  round: { marginBottom: 12, borderRadius: 12, background: CARD_BG, border: `1px solid ${LINE}`, boxShadow: SOFT_SHADOW, overflow: 'hidden' },
  roundActive: { borderColor: 'var(--brand)', boxShadow: `0 0 0 1px var(--brand-line), ${SOFT_SHADOW}` },
  roundHead: { display: 'flex', alignItems: 'center', gap: 10, padding: '11px 16px', cursor: 'pointer', flexWrap: 'wrap' },
  roundNo: { width: 22, height: 22, borderRadius: '50%', display: 'grid', placeItems: 'center', fontSize: 12.5, fontWeight: 700, color: 'var(--on-accent)', background: 'var(--violet-grad)', flexShrink: 0 },
  roundScene: { fontSize: 13.5, fontWeight: 700, color: 'var(--t16)', flexShrink: 0 },
  roundLevelTag: { fontSize: 11, fontWeight: 700, color: 'var(--brand-ink)', background: 'var(--brand-soft)', borderRadius: 5, padding: '1px 7px', flexShrink: 0 },
  roundTriage: { fontSize: 11.5, fontWeight: 700, color: 'var(--on-accent)', borderRadius: 999, padding: '2px 9px', flexShrink: 0 },
  roundConcl: { flex: 1, minWidth: 120, fontSize: 12.5, color: 'var(--t22)', overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap' },
  roundTime: { fontSize: 11.5, color: 'var(--t04)', flexShrink: 0 },
  roundToggle: { fontSize: 12, color: 'var(--brand)', fontWeight: 600, flexShrink: 0 },
  roundRestoreBtn: {
    flexShrink: 0, minHeight: 30, padding: '5px 10px', borderRadius: 7,
    border: '1px solid var(--brand-line)', background: 'var(--t-card)', color: 'var(--brand-ink)',
    fontSize: 12, fontWeight: 700,
  },
  roundRestoreBtnActive: { background: 'var(--brand-soft)', color: 'var(--brand)', opacity: 1 },
  roundBody: { padding: '12px 16px 16px', borderTop: `1px solid ${LINE}` },
  roundCurrent: { display: 'flex', alignItems: 'center', gap: 10, margin: '2px 0 14px', paddingLeft: 2, flexWrap: 'wrap' },
  roundCurrentNo: { fontSize: 14.5, fontWeight: 800, color: 'var(--t16)' },
  roundLevel2: { fontSize: 12, fontWeight: 700, color: 'var(--brand-ink)', background: 'var(--brand-soft)', borderRadius: 6, padding: '2px 9px' },
  roundCurrentTag: { fontSize: 11.5, fontWeight: 700, color: 'var(--brand)', background: 'var(--brand-soft)', border: '1px solid var(--brand-line)', borderRadius: 999, padding: '2px 10px' },
  nextBar: {
    display: 'flex', alignItems: 'center', justifyContent: 'space-between', gap: 12, flexWrap: 'wrap',
    marginTop: 4, marginBottom: 8, padding: '14px 18px', borderRadius: 12,
    background: 'var(--next-bar-bg)', border: '1px solid var(--next-bar-border)',
  },
  nextHint: { fontSize: 13, color: 'var(--t43)', flex: 1, minWidth: 200 },
  nextBtns: { display: 'flex', alignItems: 'center', gap: 10, flexWrap: 'wrap' },
  nextBtn: {
    padding: '9px 22px', borderRadius: 9, border: 'none', cursor: 'pointer',
    background: 'var(--teal-grad)', color: 'var(--on-accent)', fontSize: 14, fontWeight: 700,
    boxShadow: '0 6px 16px rgba(14,158,158,0.28)',
  },
  nextBtnGhost: {
    padding: '9px 18px', borderRadius: 9, cursor: 'pointer', background: 'var(--t-card)', color: 'var(--t12)',
    border: `1px solid ${LINE}`, fontSize: 13.5, fontWeight: 600,
  },

  section: {
    marginBottom: 18, borderRadius: 16, padding: '16px 20px 20px',
    background: CARD_BG, border: `1px solid ${LINE}`, boxShadow: 'var(--shadow), inset 0 1px 0 var(--sheen)',
  },
  sectionStacked: { marginBottom: 0 },
  sectionHead: { display: 'flex', alignItems: 'center', gap: 10, marginBottom: 14 },
  sectionIndex: {
    width: 25, height: 25, borderRadius: 7, display: 'grid', placeItems: 'center',
    background: 'var(--brand-grad)', color: 'var(--on-accent)', fontWeight: 700, fontSize: 14,
    boxShadow: '0 3px 10px var(--brand-line)',
  },
  sectionTitle: { fontSize: 22, fontWeight: 850, color: 'var(--t16)', letterSpacing: 0.4, lineHeight: 1.15 },

  // 三大模块分组配色（参考「立即处置」的描边+加重标题）：流程=紫 / 输入=蓝 / 输出=青绿
  frameFlow:   { border: '1px solid var(--t17)', boxShadow: '0 10px 24px rgba(40,60,100,0.05)' },
  frameInput:  { border: '1px solid rgba(47,123,255,0.22)', boxShadow: '0 10px 24px rgba(47,123,255,0.08)' },
  frameOutput: { border: '1px solid rgba(14,158,158,0.20)', boxShadow: '0 10px 24px rgba(14,158,158,0.07)' },
  idxInput:  { background: 'var(--brand-grad)', boxShadow: '0 3px 10px var(--brand-line)' },
  idxOutput: { background: 'var(--teal-grad)', boxShadow: '0 3px 10px rgba(14,158,158,0.35)' },
  titleInput:  { color: 'var(--brand-2)', fontSize: 22, fontWeight: 850, letterSpacing: 0.4, lineHeight: 1.15 },
  titleOutput: { color: 'var(--teal-ink)', fontSize: 17, fontWeight: 800, letterSpacing: 0.6 },

  inputLanding: {
    width: '100%', maxWidth: 1140, margin: '0 auto', display: 'flex', flexDirection: 'column', gap: 18,
    padding: '4px 0 8px',
  },
  inputLandingCompact: { maxWidth: '100%', gap: 12, padding: 0 },
  inputHero: { textAlign: 'center', padding: '10px 12px 4px' },
  inputHeroIcon: {
    width: 50, height: 50, borderRadius: 13, margin: '0 auto 16px',
    display: 'grid', placeItems: 'center', overflow: 'hidden',
  },
  inputHeroTitle: {
    margin: 0, fontSize: 30, fontWeight: 850, color: 'var(--t10)', lineHeight: 1.32, letterSpacing: 0.4,
  },
  inputHeroAccent: {
    background: 'linear-gradient(135deg,var(--brand),var(--accent-teal))',
    WebkitBackgroundClip: 'text', WebkitTextFillColor: 'transparent', backgroundClip: 'text',
  },
  inputHeroSub: {
    margin: '12px auto 0', maxWidth: 720, fontSize: 15, lineHeight: 1.72, color: 'var(--t23)', fontWeight: 500,
  },

  composer: {
    position: 'relative', width: '100%', borderRadius: 18, overflow: 'hidden',
    background: 'linear-gradient(165deg, var(--t-card) 0%, var(--t13) 100%)',
    border: `1px solid ${LINE}`,
    boxShadow: '0 16px 40px rgba(40,60,100,0.08), inset 0 1px 0 var(--sheen)',
  },
  composerRail: {
    position: 'absolute', left: 0, top: 0, bottom: 0, width: 4,
    background: 'linear-gradient(180deg, var(--brand), var(--accent-teal, #3a9d9d))',
  },
  composerCompact: { borderRadius: 14, boxShadow: 'var(--shadow)' },
  composerSplit: { flex: 1, display: 'flex', flexDirection: 'column', minHeight: 0 },
  composerMain: { padding: '14px 16px 12px', display: 'flex', flexDirection: 'column', minWidth: 0 },
  composerMainLanding: { padding: '14px 16px 12px 18px' },
  composerMainCompact: { padding: '12px 14px 10px' },
  composerMainFlush: { padding: '0 0 10px' },
  composerMainSplit: { flex: 1, display: 'flex', flexDirection: 'column', minHeight: 0 },
  composerCompactMeta: { display: 'flex', alignItems: 'center', gap: 8, marginBottom: 8, flexWrap: 'wrap' },
  composerInput: {
    width: '100%', minHeight: 108, resize: 'vertical', border: 'none', outline: 'none', padding: 0,
    background: 'transparent', color: INK, fontSize: 15, lineHeight: 1.68, boxSizing: 'border-box',
    fontFamily: 'inherit',
  },
  composerInputCompact: { minHeight: 72, fontSize: 13.5 },
  composerInputEdit: { minHeight: 156, maxHeight: 228, resize: 'vertical' },
  composerInputSplit: { flex: 1, minHeight: 88 },
  descReadonly: { minWidth: 0 },
  descReadonlyBody: {
    fontSize: 13, lineHeight: 1.65, color: INK, whiteSpace: 'pre-wrap', wordBreak: 'break-word',
  },
  descEditBtn: {
    width: 28, height: 28, borderRadius: 7, border: `1px solid ${LINE}`, background: 'var(--t11)',
    color: 'var(--brand)', cursor: 'pointer', fontSize: 14, lineHeight: 1, flexShrink: 0,
    display: 'grid', placeItems: 'center',
  },
  descDoneBtn: {
    padding: '3px 10px', borderRadius: 999, border: `1px solid ${LINE}`, background: 'var(--t-card)',
    color: 'var(--brand-ink)', cursor: 'pointer', fontSize: 11.5, fontWeight: 600, flexShrink: 0,
  },
  composerTaskHint: {
    marginTop: 10, padding: '8px 10px', borderRadius: 8, fontSize: 12, lineHeight: 1.6,
    color: 'var(--t23)', background: 'var(--t11)', border: `1px solid ${LINE}`,
  },
  composerToolbar: {
    display: 'flex', alignItems: 'center', gap: 8, marginTop: 8, paddingTop: 8,
    borderTop: `1px solid ${LINE}`, minWidth: 0, overflow: 'visible', flexWrap: 'nowrap',
    position: 'relative', zIndex: 12,
  },
  composerToolbarWrap: { flexWrap: 'wrap', rowGap: 8 },
  composerBriefingRail: { minWidth: 0, maxWidth: '100%', overflow: 'hidden' },
  composerMainBriefing: { padding: '0 0 8px', minHeight: 0, flex: '1 1 auto' },
  descReadonlyBriefing: {
    maxHeight: 168, overflowY: 'auto', overflowX: 'hidden', flexShrink: 1, minHeight: 0,
    marginBottom: 4, scrollbarWidth: 'thin',
  },
  composerToolbarBriefing: {
    flexDirection: 'column', alignItems: 'stretch', flexWrap: 'nowrap', gap: 8,
    position: 'static', zIndex: 'auto', marginTop: 'auto', flexShrink: 0, overflow: 'hidden',
  },
  composerTabsStripBriefing: { width: '100%', flex: '0 0 auto', maxWidth: '100%' },
  composerToolbarActionsBriefing: {
    width: '100%', flexWrap: 'wrap', justifyContent: 'flex-start', flex: '0 0 auto',
    alignItems: 'center', overflow: 'hidden',
  },
  composerConfigRowBriefing: {
    display: 'flex', alignItems: 'center', gap: 6, width: '100%', minWidth: 0, flex: '1 1 100%',
  },
  composerPatientRow: {
    display: 'flex', alignItems: 'center', gap: 8, width: '100%', marginBottom: 8,
  },
  composerPatientRowLanding: { marginBottom: 10 },
  composerPatientLabel: {
    fontSize: 12, fontWeight: 700, color: 'var(--t12)', whiteSpace: 'nowrap', flexShrink: 0,
  },
  composerPatientInput: {
    flex: '1 1 auto', minWidth: 0, boxSizing: 'border-box',
    border: `1px solid ${LINE}`, borderRadius: 8, padding: '7px 10px',
    fontSize: 13, fontWeight: 600, color: INK, background: 'var(--t-card)', outline: 'none',
  },
  composerPatientHint: {
    fontSize: 10.5, color: 'var(--t04)', marginTop: 4, lineHeight: 1.35,
  },
  composerMockBriefing: {
    display: 'inline-flex', alignItems: 'center', gap: 4, fontSize: 11, color: 'var(--t22)',
    cursor: 'pointer', userSelect: 'none', whiteSpace: 'nowrap', flexShrink: 0,
  },
  composerClearBriefing: {
    display: 'inline-flex', alignItems: 'center', padding: '2px 8px', borderRadius: 6,
    fontSize: 11, fontWeight: 600, color: 'var(--t22)', flexShrink: 0,
  },
  composerModelPickBriefing: { flex: '1 1 0', minWidth: 0, maxWidth: '100%' },
  composerSelectRailBriefing: {
    appearance: 'none', WebkitAppearance: 'none',
    background: 'var(--t-card)', color: INK, border: `1px solid ${LINE}`,
    borderRadius: 8, padding: '5px 18px 5px 8px', fontSize: 10.5, fontWeight: 600,
    outline: 'none', cursor: 'pointer', width: '100%', minWidth: 0, maxWidth: '100%', boxSizing: 'border-box',
    backgroundImage: 'linear-gradient(45deg, transparent 50%, var(--t22) 50%), linear-gradient(135deg, var(--t22) 50%, transparent 50%)',
    backgroundPosition: 'calc(100% - 10px) 55%, calc(100% - 6px) 55%',
    backgroundSize: '4px 4px, 4px 4px', backgroundRepeat: 'no-repeat',
  },
  composerScenePickRail: { width: '100%', minWidth: 0, flex: '0 0 auto' },
  composerSceneTabRail: {
    display: 'inline-flex', alignItems: 'center', justifyContent: 'center',
    padding: '5px 3px', borderRadius: 7, border: `1px solid transparent`,
    background: 'transparent', color: 'var(--t22)', cursor: 'pointer', fontSize: 10, fontWeight: 600,
    transition: 'background .15s ease, border-color .15s ease', width: '100%', minWidth: 0, boxSizing: 'border-box',
  },
  composerSceneLabelRail: { fontSize: 10, lineHeight: 1.25, fontWeight: 600 },
  composerSceneSelectRail: {
    width: '100%', maxWidth: '100%', boxSizing: 'border-box',
    borderRadius: 8, padding: '6px 24px 6px 10px', fontSize: 11, fontWeight: 600,
    background: 'var(--t-card)', color: 'var(--t07)', border: `1px solid ${LINE}`,
    appearance: 'none', WebkitAppearance: 'none', outline: 'none', cursor: 'pointer',
    backgroundImage: 'linear-gradient(45deg, transparent 50%, var(--t22) 50%), linear-gradient(135deg, var(--t22) 50%, transparent 50%)',
    backgroundPosition: 'calc(100% - 12px) 55%, calc(100% - 8px) 55%',
    backgroundSize: '5px 5px, 5px 5px', backgroundRepeat: 'no-repeat',
  },
  composerTabsStrip: {
    display: 'flex', alignItems: 'center', gap: 4, flex: '1 1 auto', minWidth: 0,
    overflowX: 'auto', overflowY: 'visible', scrollbarWidth: 'thin',
  },
  composerToolbarActions: {
    display: 'flex', alignItems: 'center', justifyContent: 'flex-end', gap: 6,
    flex: '0 0 auto', minWidth: 0,
  },
  composerToolbarActionsStack: { flex: '1 1 100%', justifyContent: 'flex-end', flexWrap: 'wrap' },
  composerSceneTabWrap: { position: 'relative', flexShrink: 0, overflow: 'visible' },
  composerSceneTab: {
    display: 'inline-flex', alignItems: 'center', justifyContent: 'center', gap: 3,
    padding: '4px 8px', borderRadius: 8, border: `1px solid transparent`,
    background: 'transparent', color: 'var(--t22)', cursor: 'pointer', fontSize: 11.5, fontWeight: 600,
    transition: 'background .15s ease, border-color .15s ease', whiteSpace: 'nowrap',
  },
  composerSceneTabActive: {
    background: 'var(--brand-soft)', border: '1px solid var(--brand-line)', color: 'var(--brand-ink)',
  },
  composerSceneTabSplit: { padding: '4px 5px', fontSize: 10, gap: 0 },
  composerSceneIcon: {
    width: 16, height: 16, borderRadius: 5, display: 'grid', placeItems: 'center',
    fontSize: 9.5, fontWeight: 800, background: 'var(--t11)', color: 'var(--t21)', flexShrink: 0,
  },
  composerSceneIconActive: { background: 'var(--brand-grad)', color: 'var(--on-accent)' },
  composerSceneLabel: { whiteSpace: 'nowrap', lineHeight: 1.2 },
  composerMock: {
    display: 'inline-flex', alignItems: 'center', gap: 4, fontSize: 11, color: 'var(--t22)',
    cursor: 'pointer', userSelect: 'none', whiteSpace: 'nowrap', flexShrink: 0,
  },
  composerCasePick: { position: 'relative', flexShrink: 1, minWidth: 0, maxWidth: 220 },
  composerCasePickRow: {
    display: 'flex', alignItems: 'center', gap: 10, flex: '0 0 auto', width: '100%', minWidth: 0,
  },
  composerCasePickLabel: {
    flex: '0 0 auto', fontSize: 12, fontWeight: 800, color: 'var(--t21)', letterSpacing: 0.2,
  },
  composerCasePickWide: { position: 'relative', flex: '1 1 auto', minWidth: 0 },
  composerCaseSelect: {
    appearance: 'none', WebkitAppearance: 'none',
    background: 'var(--t-card)', color: INK, border: `1px solid ${LINE}`,
    borderRadius: 999, padding: '5px 24px 5px 10px', fontSize: 11.5, fontWeight: 600,
    outline: 'none', cursor: 'pointer', width: '100%', maxWidth: 220,
    backgroundImage: 'linear-gradient(45deg, transparent 50%, var(--t22) 50%), linear-gradient(135deg, var(--t22) 50%, transparent 50%)',
    backgroundPosition: 'calc(100% - 12px) 55%, calc(100% - 8px) 55%',
    backgroundSize: '5px 5px, 5px 5px', backgroundRepeat: 'no-repeat',
  },
  composerCaseSelectWide: {
    appearance: 'none', WebkitAppearance: 'none',
    background: 'var(--t-card)', color: INK, border: `1px solid ${LINE}`,
    borderRadius: 999, padding: '6px 28px 6px 12px', fontSize: 12.5, fontWeight: 600,
    outline: 'none', cursor: 'pointer', width: '100%', maxWidth: '100%',
    backgroundImage: 'linear-gradient(45deg, transparent 50%, var(--t22) 50%), linear-gradient(135deg, var(--t22) 50%, transparent 50%)',
    backgroundPosition: 'calc(100% - 14px) 55%, calc(100% - 9px) 55%',
    backgroundSize: '5px 5px, 5px 5px', backgroundRepeat: 'no-repeat',
  },
  composerCasePickBriefing: { position: 'relative', flex: '1 1 0', minWidth: 0 },
  composerCaseSelectBriefing: {
    appearance: 'none', WebkitAppearance: 'none',
    background: 'var(--t-card)', color: INK, border: `1px solid ${LINE}`,
    borderRadius: 8, padding: '5px 20px 5px 8px', fontSize: 10.5, fontWeight: 600,
    outline: 'none', cursor: 'pointer', width: '100%', boxSizing: 'border-box',
    backgroundImage: 'linear-gradient(45deg, transparent 50%, var(--t22) 50%), linear-gradient(135deg, var(--t22) 50%, transparent 50%)',
    backgroundPosition: 'calc(100% - 10px) 55%, calc(100% - 6px) 55%',
    backgroundSize: '4px 4px, 4px 4px', backgroundRepeat: 'no-repeat',
  },
  composerModelPick: { position: 'relative', flexShrink: 1, minWidth: 0, maxWidth: 132 },
  composerSelect: {
    appearance: 'none', WebkitAppearance: 'none',
    background: 'var(--t-card)', color: INK, border: `1px solid ${LINE}`,
    borderRadius: 999, padding: '5px 24px 5px 10px', fontSize: 11.5, fontWeight: 600,
    outline: 'none', cursor: 'pointer', width: '100%', maxWidth: 132,
    backgroundImage: 'linear-gradient(45deg, transparent 50%, var(--t22) 50%), linear-gradient(135deg, var(--t22) 50%, transparent 50%)',
    backgroundPosition: 'calc(100% - 12px) 55%, calc(100% - 8px) 55%',
    backgroundSize: '5px 5px, 5px 5px', backgroundRepeat: 'no-repeat',
  },
  composerSelectCompact: { maxWidth: 120, fontSize: 11 },
  composerSelectStack: { maxWidth: '100%', boxSizing: 'border-box', fontSize: 10.5 },
  composerSend: {
    padding: '6px 14px', borderRadius: 999, border: 'none', cursor: 'pointer',
    background: 'var(--brand-grad)', color: 'var(--on-accent)', fontSize: 12.5, fontWeight: 700,
    boxShadow: '0 4px 14px var(--brand-line)', whiteSpace: 'nowrap', flexShrink: 0,
  },
  composerSendCompact: { padding: '6px 12px', fontSize: 12 },
  uploadImgBtn: {
    padding: '6px 11px', borderRadius: 999, cursor: 'pointer',
    border: `1px solid ${LINE}`, background: 'var(--t-card)', color: 'var(--t12)',
    fontSize: 12, fontWeight: 600, whiteSpace: 'nowrap', flexShrink: 0,
  },
  uploadImgBtnCompact: { padding: '6px 10px', fontSize: 11.5 },
  newCaseBtn: {
    padding: '6px 11px', borderRadius: 999, cursor: 'pointer',
    border: `1px solid ${LINE}`, background: 'var(--t-card)', color: 'var(--t12)',
    fontSize: 12, fontWeight: 600, whiteSpace: 'nowrap', flexShrink: 0,
  },
  newCaseBtnCompact: { padding: '6px 10px', fontSize: 11.5 },

  imageGallery: {
    borderRadius: 16, background: 'var(--surface-glass)', border: `1px solid ${LINE}`,
    padding: '12px 14px 14px', boxShadow: 'inset 0 1px 0 var(--sheen)', width: '100%',
  },
  imageGalleryLanding: { padding: '10px 12px 12px' },
  imageGalleryCompact: { padding: '8px 10px 10px', borderRadius: 12 },
  imageGalleryHeadCompact: { marginBottom: 8 },
  imageGalleryHead: { display: 'flex', alignItems: 'baseline', gap: 10, marginBottom: 12, flexWrap: 'wrap' },
  imageGalleryTitle: { fontSize: 14, fontWeight: 700, color: 'var(--t16)' },
  imageGalleryTitleCompact: { fontSize: 12.5 },
  imageGalleryHint: { fontSize: 11.5, color: 'var(--t04)' },
  imageGalleryRow: {
    display: 'flex', flexWrap: 'wrap', gap: 10, alignItems: 'flex-start', width: '100%',
  },
  imageGalleryRowLanding: { gap: 8 },
  imageGalleryRowCompact: { gap: 6 },
  galleryItem: { display: 'flex', flexDirection: 'column', alignItems: 'stretch', minWidth: 0 },
  galleryItemFixed: { width: 148, flex: '0 0 auto' },
  galleryItemCompact: { width: 'calc(50% - 3px)', flex: '0 0 auto' },
  galleryBox: {
    width: '100%', borderRadius: 10, cursor: 'pointer', position: 'relative',
    border: '1px dashed var(--t45)', background: 'var(--t46)',
    display: 'grid', placeItems: 'center', overflow: 'hidden',
  },
  galleryBoxFixed: { height: 112 },
  galleryBoxCompact: { height: 80, borderRadius: 7 },
  galleryAddBox: {
    border: `1px dashed var(--brand-line)`, background: 'var(--brand-soft)',
  },
  galleryAddLabel: { color: 'var(--brand-ink)' },
  galleryLabel: { marginTop: 4, fontSize: 11.5, color: 'var(--t44)', fontWeight: 600, textAlign: 'center' },
  galleryLabelCompact: { marginTop: 2, fontSize: 10 },
  galleryMeta: {
    marginTop: 1, fontSize: 10, color: 'var(--t04)', textAlign: 'center',
    lineHeight: 1.3, wordBreak: 'break-word',
  },
  galleryMetaCompact: { marginTop: 1, fontSize: 9.5 },
  uploadEmptyCompact: { padding: 2 },
  uploadPlusCompact: { fontSize: 16 },
  uploadHintCompact: { fontSize: 10 },

  uploadDialogOverlay: {
    position: 'fixed', inset: 0, zIndex: 2000,
    background: 'var(--dialog-overlay)', backdropFilter: 'blur(4px)',
    display: 'grid', placeItems: 'center', padding: 20,
  },
  uploadDialog: {
    width: 'min(100%, 420px)', borderRadius: 16, padding: '18px 18px 16px',
    background: 'var(--t-card)', border: `1px solid ${LINE}`,
    boxShadow: '0 24px 60px rgba(40,60,100,0.18)', color: INK,
  },
  uploadDialogHead: { marginBottom: 14 },
  uploadDialogTitle: { fontSize: 17, fontWeight: 800, color: 'var(--t16)', letterSpacing: 0.2 },
  uploadDialogSub: { marginTop: 4, fontSize: 12.5, lineHeight: 1.55, color: 'var(--t04)' },
  uploadDialogBody: { display: 'flex', flexDirection: 'column', gap: 14 },
  uploadDialogField: { display: 'flex', flexDirection: 'column', gap: 7 },
  uploadDialogLabel: { fontSize: 12, fontWeight: 700, color: 'var(--t16)' },
  uploadDialogSelect: {
    width: '100%', boxSizing: 'border-box', padding: '9px 12px', borderRadius: 10,
    border: `1px solid ${LINE}`, background: 'var(--t40)', color: INK, fontSize: 13.5,
    outline: 'none', cursor: 'pointer',
  },
  uploadDialogPick: {
    alignSelf: 'flex-start', padding: '8px 14px', borderRadius: 9, cursor: 'pointer',
    border: `1px solid ${LINE}`, background: 'var(--t11)', color: 'var(--t12)',
    fontSize: 13, fontWeight: 600,
  },
  uploadDialogPreview: {
    marginTop: 4, borderRadius: 10, overflow: 'hidden',
    border: `1px solid ${LINE}`, background: 'var(--t40)',
  },
  uploadDialogPreviewImg: { width: '100%', maxHeight: 180, objectFit: 'contain', display: 'block', background: 'var(--t46)' },
  uploadDialogPreviewName: {
    padding: '8px 10px', fontSize: 11.5, color: 'var(--t04)',
    borderTop: `1px solid ${LINE}`, wordBreak: 'break-all',
  },
  uploadDialogEmpty: {
    marginTop: 4, padding: '18px 12px', borderRadius: 10, textAlign: 'center',
    fontSize: 12, color: 'var(--t04)', border: `1px dashed ${LINE}`, background: 'var(--t40)',
  },
  uploadDialogActions: {
    display: 'flex', justifyContent: 'flex-end', gap: 8, marginTop: 16, paddingTop: 14,
    borderTop: `1px solid ${LINE}`,
  },
  uploadDialogCancel: {
    padding: '8px 16px', borderRadius: 999, cursor: 'pointer',
    border: `1px solid ${LINE}`, background: 'var(--t-card)', color: 'var(--t12)',
    fontSize: 13, fontWeight: 600,
  },
  uploadDialogConfirm: {
    padding: '8px 18px', borderRadius: 999, border: 'none', cursor: 'pointer',
    background: 'var(--brand-grad)', color: 'var(--on-accent)', fontSize: 13, fontWeight: 700,
    boxShadow: '0 4px 14px var(--brand-line)',
  },
  uploadDialogConfirmDisabled: { opacity: 0.45, cursor: 'not-allowed', boxShadow: 'none' },

  inputTopline: {
    display: 'flex', flexDirection: 'column', gap: 12, marginBottom: 16,
    paddingBottom: 14, borderBottom: `1px solid ${LINE}`,
  },
  inputToplineMeta: { display: 'flex', alignItems: 'center', gap: 10, flexWrap: 'wrap' },
  sceneTabs: { display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(148px, 1fr))', gap: 8 },
  sceneTab: {
    display: 'flex', flexDirection: 'column', alignItems: 'flex-start', gap: 2,
    padding: '10px 12px', borderRadius: 10, cursor: 'pointer', textAlign: 'left',
    border: `1px solid ${LINE}`, background: 'var(--t40)', color: 'var(--t44)',
  },
  sceneTabActive: {
    border: '1px solid var(--brand)', background: 'linear-gradient(135deg,var(--t18),var(--t19))',
    boxShadow: '0 0 0 1px var(--brand-line)',
  },
  sceneTabTitle: { fontSize: 13.5, fontWeight: 700 },
  sceneTabMeta: { fontSize: 11.5, color: INK_SOFT, lineHeight: 1.45 },
  inputFocusGrid: { display: 'grid', gridTemplateColumns: '1fr', gap: 16 },
  inputFocusStack: { display: 'grid', gridTemplateColumns: '1fr', gap: 14 },
  inputTopPanels: { display: 'grid', gridTemplateColumns: 'minmax(0, 1.45fr) minmax(320px, .9fr)', gap: 18, alignItems: 'stretch' },
  inputTopPanelsStack: { gridTemplateColumns: '1fr' },
  inputPrimaryCard: {
    background: 'var(--surface-input)',
    border: '1px solid var(--brand-line)', borderRadius: 14, padding: 18,
    boxShadow: '0 14px 32px rgba(47,123,255,0.10)',
    height: '100%',
  },
  inputPrimaryHead: { display: 'flex', alignItems: 'flex-start', justifyContent: 'space-between', gap: 14, marginBottom: 14, flexWrap: 'wrap' },
  inputPrimaryEyebrow: { fontSize: 11.5, fontWeight: 700, color: 'var(--brand-ink)', letterSpacing: 0.6, textTransform: 'uppercase' },
  inputPrimaryTitle: { fontSize: 22, fontWeight: 850, color: 'var(--t16)', letterSpacing: 0.4, lineHeight: 1.15, marginTop: 2 },
  taskReqInline: {
    maxWidth: 420, fontSize: 12, lineHeight: 1.65, color: 'var(--t23)',
    background: 'var(--t11)', border: `1px solid ${LINE}`, borderRadius: 10, padding: '10px 12px',
  },
  inputSideCard: {
    background: 'var(--surface-side)', border: `1px solid ${LINE}`,
    borderRadius: 14, padding: 16, boxShadow: 'inset 0 1px 0 var(--sheen)',
    height: '100%',
  },
  sideTitle: { fontSize: 22, fontWeight: 850, color: 'var(--t16)', letterSpacing: 0.4, lineHeight: 1.15, marginTop: 2, marginBottom: 12 },
  actionTitleText: { marginTop: 0, marginBottom: 0 },
  actionTitleTextResult: { gridColumn: 1 },
  panel: {
    background: 'var(--t40)', border: `1px solid ${LINE}`,
    borderRadius: 11, padding: 14, minHeight: 170, boxShadow: 'inset 0 1px 0 var(--sheen)',
  },
  panelTitle: { fontSize: 13.5, fontWeight: 600, color: 'var(--t21)', marginBottom: 10 },

  taskReq: {
    marginTop: 10, padding: '8px 10px', borderRadius: 8, fontSize: 11.5, lineHeight: 1.6,
    color: 'var(--t39)', background: 'var(--t11)', border: `1px solid ${LINE}`,
  },
  taskReqLabel: {
    display: 'inline-block', marginRight: 6, fontSize: 10.5, fontWeight: 700, color: 'var(--on-accent)',
    background: 'var(--brand)', borderRadius: 5, padding: '1px 7px',
  },

  textarea: {
    width: '100%', height: 128, resize: 'none', borderRadius: 10, padding: 12,
    background: 'var(--t-card)', color: INK, fontSize: 13.5, lineHeight: 1.6,
    border: `1px solid ${LINE}`, outline: 'none', boxSizing: 'border-box',
  },
  // 情况描述分段：让该面板尽量占位、便于输入更多内容
  descPanel: { display: 'flex', flexDirection: 'column' },
  descFields: { display: 'flex', flexDirection: 'column', gap: 10, flex: 1 },
  descField: { display: 'flex', flexDirection: 'column' },
  descFieldLabel: { fontSize: 12, fontWeight: 600, color: 'var(--t39)', marginBottom: 5 },
  descTaStory: { height: 72 },
  descTaSymptom: { height: 104 },
  descTaVitals: { height: 64 },

  modalityRow: { display: 'grid', gridTemplateColumns: '1fr 1fr', gap: 12 },
  uploadCol: { flex: 1, display: 'flex', flexDirection: 'column', alignItems: 'center' },
  uploadBox: {
    width: '100%', height: 132, borderRadius: 12, cursor: 'pointer', position: 'relative',
    border: '1px dashed var(--t45)', background: 'var(--t46)',
    display: 'grid', placeItems: 'center', overflow: 'hidden',
  },
  uploadImg: { width: '100%', height: '100%', objectFit: 'cover' },
  uploadEmpty: { textAlign: 'center', color: 'var(--t47)' },
  uploadPlus: { fontSize: 22, lineHeight: 1 },
  uploadHint: { fontSize: 10.5, marginTop: 2 },
  removeBtn: {
    position: 'absolute', top: 4, right: 6, width: 20, height: 20, borderRadius: '50%',
    background: 'rgba(0,0,0,0.5)', color: 'var(--on-accent)', display: 'grid', placeItems: 'center',
    fontSize: 14, cursor: 'pointer', zIndex: 2,
  },
  replaceBtn: {
    position: 'absolute', top: 4, left: 6, minWidth: 20, height: 20, padding: '0 5px', borderRadius: 999,
    background: 'rgba(0,0,0,0.5)', color: 'var(--on-accent)', display: 'grid', placeItems: 'center',
    fontSize: 11, fontWeight: 700, cursor: 'pointer', zIndex: 2, letterSpacing: 0.2,
  },
  uploadLabel: { marginTop: 7, fontSize: 13, color: 'var(--t44)', fontWeight: 500 },
  mockTag: {
    position: 'absolute', right: 6, top: 6, fontSize: 11, fontWeight: 600, color: 'var(--on-accent)',
    background: 'var(--brand)', borderRadius: 6, padding: '2px 7px',
  },
  sliceTag: {
    position: 'absolute', left: 6, bottom: 6, zIndex: 2,
    fontSize: 10, padding: '1px 5px', borderRadius: 4,
    background: 'rgba(0,0,0,.55)', color: '#fff', letterSpacing: 0.2,
  },
  mockNote: { fontSize: 11.5, color: 'var(--t31)', fontWeight: 600 },

  actionCard: {
    display: 'flex', flexDirection: 'column', gap: 10, padding: '14px 18px 12px', borderRadius: 14,
    background: 'var(--surface-action)',
    border: '1px solid var(--brand-line)', boxShadow: '0 14px 30px rgba(47,123,255,0.10)',
    width: '100%',
  },
  actionRowCentered: { display: 'flex', justifyContent: 'stretch', width: '100%' },
  actionHeader: { display: 'flex', alignItems: 'flex-start', justifyContent: 'space-between', gap: 10, flexWrap: 'wrap' },
  actionSummary: { display: 'flex', flexDirection: 'column', gap: 0, minWidth: 220, flex: '1 1 240px' },
  actionTopRow: { display: 'grid', gridTemplateColumns: 'minmax(0,1fr) auto minmax(0,1fr)', alignItems: 'center', gap: 12, width: '100%' },
  actionTopRowResult: { gridTemplateColumns: 'max-content minmax(0,1fr) auto' },
  actionTopCenter: { display: 'flex', justifyContent: 'center' },
  actionTopCenterResult: { justifyContent: 'flex-end', gridColumn: 3 },
  actionTopSpacer: { minWidth: 0 },
  actionLead: { fontSize: 13, color: 'var(--t23)', lineHeight: 1.5, maxWidth: 560, marginTop: -2 },
  actionState: {
    alignSelf: 'flex-start', fontSize: 11.5, fontWeight: 700, borderRadius: 999,
    padding: '6px 10px', letterSpacing: 0.3,
  },
  actionStateReady: { color: '#157f52', background: 'rgba(31,157,87,0.10)', border: '1px solid rgba(31,157,87,0.22)' },
  actionStatePending: { color: 'var(--brand-ink)', background: 'var(--brand-soft)', border: '1px solid var(--brand-line)' },
  actionDock: {
    display: 'flex', justifyContent: 'space-between', alignItems: 'flex-end', gap: 18, flexWrap: 'wrap',
    width: '100%', paddingTop: 10, borderTop: `1px solid ${LINE}`,
  },
  configGroup: { display: 'flex', alignItems: 'center', gap: 12, flexWrap: 'wrap', justifyContent: 'flex-end' },
  modelPickInline: { display: 'flex', alignItems: 'center', gap: 8, flexWrap: 'wrap', justifyContent: 'flex-end' },
  configLabel: { fontSize: 11.5, fontWeight: 700, color: 'var(--t04)' },
  mockToggle: { display: 'flex', alignItems: 'center', gap: 6, fontSize: 13, color: 'var(--t21)', cursor: 'pointer', userSelect: 'none' },
  select: {
    background: 'var(--t-card)', color: INK, border: `1px solid ${LINE}`,
    borderRadius: 7, padding: '6px 10px', fontSize: 13, outline: 'none',
  },
  selectSoft: { minHeight: 40, minWidth: 220, background: 'var(--t-card)' },
  analyzeBtn: {
    padding: '10px 30px', borderRadius: 9, border: 'none', cursor: 'pointer',
    background: 'var(--brand-grad)', color: 'var(--on-accent)', fontSize: 15, fontWeight: 600,
    boxShadow: '0 6px 18px var(--brand-line)',
  },
  analyzeBtnPrimary: { minWidth: 240, minHeight: 48, fontSize: 16, fontWeight: 800, letterSpacing: 0.4, flexShrink: 0, margin: '0 auto' },
  analyzeBtnPrimarySplit: { minWidth: 148, padding: '10px 18px', fontSize: 14.5 },
  analyzeBtnDisabled: { background: 'var(--t36)', color: 'var(--t37)', cursor: 'not-allowed', boxShadow: 'none' },
  stopBtn: { background: 'linear-gradient(135deg,#e5484d,#a8232b)', boxShadow: '0 6px 18px rgba(229,72,77,0.3)' },
  errorBar: { marginTop: 12, padding: '8px 12px', borderRadius: 8, background: 'rgba(229,72,77,0.08)', border: '1px solid rgba(229,72,77,0.35)', color: '#c0353a', fontSize: 13 },
  toast: {
    position: 'fixed', bottom: 24, left: '50%', transform: 'translateX(-50%)', zIndex: 9999,
    maxWidth: 'min(92vw, 420px)', padding: '10px 16px', borderRadius: 10, fontSize: 13, fontWeight: 600,
    boxShadow: '0 8px 28px rgba(20,40,80,0.18)', pointerEvents: 'none',
  },
  toastError: { background: '#fff5f5', border: '1px solid rgba(229,72,77,0.4)', color: '#b42318' },
  toastSuccess: { background: '#f0faf4', border: '1px solid rgba(47,168,100,0.4)', color: '#1a7a45' },
  toastInfo: { background: 'var(--t-card)', border: `1px solid ${LINE}`, color: 'var(--t16)' },
  replayBadge: {
    fontSize: 11, fontWeight: 700, color: 'var(--brand-ink)', background: 'var(--brand-soft)',
    border: '1px solid var(--brand-line)', borderRadius: 999, padding: '3px 10px', whiteSpace: 'nowrap',
  },

  analysisGrid: { display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(280px, 1fr))', gap: 14 },
  analysisCard: {
    borderRadius: 10, padding: 14, background: 'var(--t40)',
    border: `1px solid ${LINE}`,
  },
  analysisCardActive: { border: '1px solid rgba(47,123,255,0.55)', boxShadow: '0 0 0 1px var(--brand-line)' },
  analysisHead: { display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: 8 },
  analysisModal: { fontSize: 14.5, fontWeight: 600, color: 'var(--t16)' },
  analysisStatus: { fontSize: 11.5, color: INK_SOFT },
  analysisText: {
    fontSize: 13, lineHeight: 1.7, color: 'var(--t23)', whiteSpace: 'pre-wrap',
    background: 'var(--t-card)', border: '1px solid var(--t48)', borderRadius: 7, padding: 10, marginBottom: 8,
    maxHeight: 220, overflowY: 'auto',
  },
  conclusionBox: {
    display: 'flex', gap: 8, alignItems: 'flex-start', padding: '9px 11px', borderRadius: 7,
    background: 'var(--brand-soft)', border: '1px solid var(--brand-line)',
  },
  conclusionLabel: {
    flexShrink: 0, fontSize: 11.5, fontWeight: 700, color: 'var(--on-accent)', background: 'var(--brand)',
    borderRadius: 4, padding: '2px 7px', marginTop: 1,
  },
  conclusionText: { fontSize: 13.5, color: 'var(--t49)', lineHeight: 1.55, fontWeight: 500 },
  toggleBtn: {
    marginTop: 8, padding: '3px 0', background: 'none', border: 'none', cursor: 'pointer',
    color: 'var(--brand)', fontSize: 12,
  },

  assessLoading: { color: 'var(--t21)', fontSize: 14, padding: '8px 4px' },

  footer: {
    marginTop: 'auto', flexShrink: 0, paddingTop: 16,
    textAlign: 'center', fontSize: 12, color: 'var(--t04)', lineHeight: 1.6,
  },
};

export { INK, INK_SOFT, LINE, CARD_BG, SOFT_SHADOW, S };
