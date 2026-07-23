import React, { useState, useRef, useEffect, useCallback } from 'react';

/**
 * Gallery3D —— 3D 医学影像展示画廊
 *
 * 交互：
 * - 横向卡片轮播（类似 iPhone 后台多任务），鼠标滚轮上下滑动 = 卡片左右滚动。
 * - 卡片鼠标悬停时自动循环播放切片（cine 预览），离开恢复中间代表切片。
 * - 单击卡片弹出切片浏览器：大图 + 滚轮/滑块/方向键逐层浏览整套切片 + 病例报告文本。
 *
 * 数据来自后端 /gallery/* 接口（gallery3d.py）。每个「3D 影像」= 一个病例 = 一叠按深度排列的切片图。
 */

const PAGE_SIZE = 48;

export default function Gallery3D({ apiBase, onExit }) {
  const [datasets, setDatasets] = useState([]);
  const [activeDs, setActiveDs] = useState(null);
  const [cases, setCases] = useState([]);
  const [total, setTotal] = useState(0);
  const [nextOffset, setNextOffset] = useState(0);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState('');
  const [selected, setSelected] = useState(null); // 打开切片浏览器的病例卡片

  const scrollerRef = useRef(null);

  // 拉取某数据集的一页病例
  const loadCases = useCallback((dsId, off) => {
    setLoading(true);
    fetch(`${apiBase}/gallery/cases?dataset=${encodeURIComponent(dsId)}&limit=${PAGE_SIZE}&offset=${off}`)
      .then((r) => r.json())
      .then((d) => {
        setTotal(d.total || 0);
        setNextOffset((d.offset || 0) + (d.returned || 0));
        setCases((prev) => (off === 0 ? (d.cards || []) : [...prev, ...(d.cards || [])]));
      })
      .catch((e) => setError('加载病例失败：' + e))
      .finally(() => setLoading(false));
  }, [apiBase]);

  // 切换数据集（事件驱动：重置并拉第一页），避免在 effect 内同步 setState
  const selectDataset = useCallback((dsId) => {
    setActiveDs(dsId);
    setCases([]);
    setNextOffset(0);
    setError('');
    if (scrollerRef.current) scrollerRef.current.scrollLeft = 0;
    loadCases(dsId, 0);
  }, [loadCases]);

  // 拉取数据集列表，并默认进入第一个可用数据集
  useEffect(() => {
    let alive = true;
    fetch(`${apiBase}/gallery/datasets`)
      .then((r) => r.json())
      .then((d) => {
        if (!alive) return;
        const list = (d.datasets || []).filter((x) => x.available);
        setDatasets(list);
        if (list.length) selectDataset(list[0].id);
      })
      .catch((e) => alive && setError('加载数据集失败：' + e));
    return () => { alive = false; };
  }, [apiBase, selectDataset]);

  // 滚轮竖向 → 卡片横向滚动（核心交互）
  useEffect(() => {
    const el = scrollerRef.current;
    if (!el) return;
    const onWheel = (e) => {
      // 已经是横向手势（触控板左右滑）就放行原生行为
      if (Math.abs(e.deltaX) > Math.abs(e.deltaY)) return;
      if (e.deltaY === 0) return;
      e.preventDefault();
      el.scrollLeft += e.deltaY * 1.15;
    };
    el.addEventListener('wheel', onWheel, { passive: false });
    return () => el.removeEventListener('wheel', onWheel);
  }, []);

  // 滚到接近右端自动加载更多
  const handleScroll = useCallback(() => {
    const el = scrollerRef.current;
    if (!el || loading) return;
    if (cases.length >= total) return;
    if (el.scrollLeft + el.clientWidth >= el.scrollWidth - 700) {
      loadCases(activeDs, nextOffset);
    }
  }, [activeDs, cases.length, total, nextOffset, loading, loadCases]);

  const activeMeta = datasets.find((d) => d.id === activeDs);

  return (
    <div style={S.root}>
      {/* 顶部栏 */}
      <header style={S.header}>
        <div style={S.headerLeft}>
          <button style={S.backBtn} onClick={onExit} title="返回助手">← 返回</button>
          <div>
            <div style={S.title}>3D 医学影像画廊</div>
            <div style={S.subtitle}>滚轮上下滑动浏览卡片 · 单击卡片放大并逐层查看切片</div>
          </div>
        </div>
        <div style={S.headerRight}>
          {activeMeta && (
            <span style={S.countPill}>
              {activeMeta.label} · 共 {activeMeta.n_cases ?? '—'} 例
            </span>
          )}
        </div>
      </header>

      {/* 数据集筛选标签 */}
      <div style={S.dsTabs}>
        {datasets.map((d) => {
          const active = d.id === activeDs;
          return (
            <button
              key={d.id}
              style={{ ...S.dsTab, ...(active ? S.dsTabActive : {}) }}
              onClick={() => { if (d.id !== activeDs) selectDataset(d.id); }}
              title={d.desc}
            >
              <span>{d.label}</span>
              <span style={S.dsTabCount}>{d.n_cases ?? '—'}</span>
              {d.has_text && <span style={S.dsTabText}>含报告</span>}
            </button>
          );
        })}
        {!datasets.length && !error && <span style={S.dim}>正在检测可用数据集…</span>}
      </div>

      {error && <div style={S.error}>{error}</div>}

      {/* 横向轮播 */}
      <div style={S.scrollerWrap}>
        <div ref={scrollerRef} style={S.scroller} onScroll={handleScroll} className="gallery3d-scroller">
          {cases.map((card) => (
            <GalleryCard
              key={`${card.dataset}/${card.case_id}`}
              apiBase={apiBase}
              card={card}
              onClick={() => setSelected(card)}
            />
          ))}
          {loading && (
            <div style={S.loadingCard}>
              <div style={S.spinner} />
              <span style={S.dim}>加载中…</span>
            </div>
          )}
          {!loading && !cases.length && !error && (
            <div style={S.loadingCard}><span style={S.dim}>该数据集暂无可展示病例</span></div>
          )}
          {!loading && cases.length > 0 && cases.length < total && (
            <button style={S.moreCard} onClick={() => loadCases(activeDs, nextOffset)}>
              加载更多<br /><span style={S.dim}>{cases.length}/{total}</span>
            </button>
          )}
        </div>
      </div>

      <footer style={S.footer}>
        共展示 {cases.length}{total ? ` / ${total}` : ''} 例 · 每个病例为一段 3D CT 体数据，按深度切成多张切片
      </footer>

      {selected && (
        <SliceViewer
          key={`${selected.dataset}/${selected.case_id}`}
          apiBase={apiBase}
          card={selected}
          onClose={() => setSelected(null)}
        />
      )}

      {/* 隐藏滚动条 + 微交互的局部样式 */}
      <style>{GALLERY_CSS}</style>
    </div>
  );
}

/* ---------------- 单张病例卡片（含悬停 cine 预览） ---------------- */
function GalleryCard({ apiBase, card, onClick }) {
  const { dataset, case_id, n_slices, thumb_index, has_text } = card;
  const [idx, setIdx] = useState(thumb_index);
  const [hover, setHover] = useState(false);
  const timerRef = useRef(null);

  // 悬停时循环播放切片（cine 预览）；非悬停时复位在 onMouseLeave 里做，避免 effect 内同步 setState
  useEffect(() => {
    if (!hover) return undefined;
    // 稀疏采样最多 24 帧循环，避免一次性请求几百张切片
    const frames = Math.min(n_slices, 24);
    const step = Math.max(1, Math.floor(n_slices / frames));
    let k = 0;
    timerRef.current = setInterval(() => {
      k = (k + 1) % frames;
      setIdx(Math.min(n_slices - 1, k * step));
    }, 110);
    return () => {
      if (timerRef.current) { clearInterval(timerRef.current); timerRef.current = null; }
    };
  }, [hover, n_slices]);

  const src = `${apiBase}/gallery/slice/${dataset}/${encodeURIComponent(case_id)}/${idx}`;

  return (
    <div
      className="gallery3d-card"
      style={S.card}
      onMouseEnter={() => setHover(true)}
      onMouseLeave={() => { setHover(false); setIdx(thumb_index); }}
      onClick={onClick}
    >
      <div style={S.cardThumb}>
        <img src={src} alt={case_id} style={S.cardImg} loading="lazy" draggable={false} />
        <div style={S.cardSliceBadge}>{n_slices} 层</div>
        {has_text && <div style={S.cardTextBadge}>报告</div>}
        <div style={{ ...S.cardPlay, opacity: hover ? 1 : 0 }}>⊙ 浏览中</div>
        <div style={S.cardZoom}>点击放大 ⤢</div>
      </div>
      <div style={S.cardMeta}>
        <span style={S.cardName} title={case_id}>{case_id}</span>
      </div>
    </div>
  );
}

/* ---------------- 切片浏览器（放大 + 逐层 + 报告文本） ---------------- */
export function SliceViewer({ apiBase, card, onClose }) {
  const { dataset, case_id, n_slices, vid } = card;
  const [idx, setIdx] = useState(card.startIndex ?? card.thumb_index ?? Math.floor(n_slices / 2));
  // 上传 volume 无报告文本，初值即为本地占位；数据集病例异步拉取详情
  const [detail, setDetail] = useState(() => (vid ? { dataset_label: '本地上传', modality: card.modality || '', text: '' } : null));
  const [showText, setShowText] = useState(true);
  const imgWrapRef = useRef(null);

  const sliceAt = (i) => (vid
    ? `${apiBase}/volume/${vid}/slice/${i}`
    : `${apiBase}/gallery/slice/${dataset}/${encodeURIComponent(case_id)}/${i}`);

  // 组件按 key 随病例重挂载；仅数据集病例需异步拉取详情
  useEffect(() => {
    if (vid) return undefined;
    let alive = true;
    fetch(`${apiBase}/gallery/case/${dataset}/${encodeURIComponent(case_id)}`)
      .then((r) => r.json())
      .then((d) => { if (alive) setDetail(d); })
      .catch(() => {});
    return () => { alive = false; };
  }, [apiBase, dataset, case_id, vid]);

  // 键盘：Esc 关闭，方向键逐层
  useEffect(() => {
    const onKey = (e) => {
      if (e.key === 'Escape') onClose();
      else if (e.key === 'ArrowRight' || e.key === 'ArrowDown') setIdx((i) => Math.min(n_slices - 1, i + 1));
      else if (e.key === 'ArrowLeft' || e.key === 'ArrowUp') setIdx((i) => Math.max(0, i - 1));
    };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, [n_slices, onClose]);

  // 滚轮在图上逐层
  useEffect(() => {
    const el = imgWrapRef.current;
    if (!el) return;
    const onWheel = (e) => {
      e.preventDefault();
      setIdx((i) => Math.max(0, Math.min(n_slices - 1, i + (e.deltaY > 0 ? 1 : -1))));
    };
    el.addEventListener('wheel', onWheel, { passive: false });
    return () => el.removeEventListener('wheel', onWheel);
  }, [n_slices]);

  // 预加载相邻切片，滚动更顺滑
  useEffect(() => {
    [idx - 1, idx + 1, idx + 2].forEach((j) => {
      if (j >= 0 && j < n_slices) {
        const im = new Image();
        im.src = sliceAt(j);
      }
    });
  }, [idx, n_slices, apiBase, dataset, case_id, vid]); // eslint-disable-line react-hooks/exhaustive-deps

  const src = sliceAt(idx);
  const text = detail?.text || '';

  return (
    <div style={S.overlay} onClick={onClose}>
      <div style={S.viewer} onClick={(e) => e.stopPropagation()}>
        {/* 头部 */}
        <div style={S.viewerHead}>
          <div>
            <span style={S.viewerTitle}>{case_id}</span>
            <span style={S.viewerDs}>{detail?.dataset_label || dataset}</span>
            {detail?.modality && <span style={S.viewerTag}>{detail.modality}</span>}
          </div>
          <div style={S.viewerHeadRight}>
            {text && (
              <button style={S.ghostBtn} onClick={() => setShowText((v) => !v)}>
                {showText ? '隐藏报告' : '显示报告'}
              </button>
            )}
            <button style={S.closeBtn} onClick={onClose} title="关闭 (Esc)">✕</button>
          </div>
        </div>

        {/* 主体：左图 + 右文本 */}
        <div style={S.viewerBody}>
          <div style={S.viewerImageCol}>
            <div ref={imgWrapRef} style={S.viewerImageWrap} title="滚轮 / 方向键逐层浏览">
              <img src={src} alt={`${case_id}-${idx}`} style={S.viewerImage} draggable={false} />
              <div style={S.sliceCounter}>{idx + 1} / {n_slices}</div>
            </div>
            {/* 切片滑块 */}
            <div style={S.sliderRow}>
              <button style={S.stepBtn} onClick={() => setIdx((i) => Math.max(0, i - 1))}>‹</button>
              <input
                type="range"
                min={0}
                max={n_slices - 1}
                value={idx}
                onChange={(e) => setIdx(Number(e.target.value))}
                style={S.slider}
                className="gallery3d-slider"
              />
              <button style={S.stepBtn} onClick={() => setIdx((i) => Math.min(n_slices - 1, i + 1))}>›</button>
            </div>
            <div style={S.sliderHint}>拖动滑块、滚动鼠标滚轮或按 ← → 键逐层查看（Z 轴深度）</div>
          </div>

          {text && showText && (
            <div style={S.viewerTextCol}>
              <div style={S.textColTitle}>病例报告 / 描述</div>
              <pre style={S.textPre}>{text}</pre>
            </div>
          )}
        </div>
      </div>
    </div>
  );
}

/* ---------------- 样式 ---------------- */
const ACCENT = '#7c5cff';
const S = {
  root: {
    position: 'fixed', inset: 0, zIndex: 1000,
    display: 'flex', flexDirection: 'column',
    background: 'radial-gradient(1200px 600px at 20% -10%, #1b2540 0%, #0b0f1a 60%)',
    color: '#e6ebf5', fontFamily: 'inherit', overflow: 'hidden',
  },
  header: {
    display: 'flex', justifyContent: 'space-between', alignItems: 'center',
    padding: '16px 24px', borderBottom: '1px solid rgba(255,255,255,0.08)', flexShrink: 0,
  },
  headerLeft: { display: 'flex', alignItems: 'center', gap: 16 },
  backBtn: {
    background: 'rgba(255,255,255,0.06)', color: '#e6ebf5', border: '1px solid rgba(255,255,255,0.14)',
    borderRadius: 10, padding: '8px 14px', cursor: 'pointer', fontSize: 14, whiteSpace: 'nowrap',
  },
  title: { fontSize: 20, fontWeight: 700, letterSpacing: 0.5 },
  subtitle: { fontSize: 12.5, color: '#9aa6bf', marginTop: 3 },
  headerRight: { display: 'flex', alignItems: 'center', gap: 12 },
  countPill: {
    fontSize: 12.5, color: '#cdd6ea', background: 'rgba(124,92,255,0.16)',
    border: '1px solid rgba(124,92,255,0.4)', borderRadius: 999, padding: '5px 12px',
  },
  dsTabs: { display: 'flex', gap: 10, flexWrap: 'wrap', padding: '14px 24px 6px', flexShrink: 0 },
  dsTab: {
    display: 'flex', alignItems: 'center', gap: 8, cursor: 'pointer',
    background: 'rgba(255,255,255,0.05)', color: '#c7d0e6', border: '1px solid rgba(255,255,255,0.1)',
    borderRadius: 12, padding: '8px 14px', fontSize: 13.5, transition: 'all .15s',
  },
  dsTabActive: {
    background: 'linear-gradient(135deg, rgba(124,92,255,0.9), rgba(99,102,241,0.9))',
    color: '#fff', borderColor: 'transparent', boxShadow: '0 6px 18px rgba(124,92,255,0.35)',
  },
  dsTabCount: {
    fontSize: 11, background: 'rgba(0,0,0,0.25)', borderRadius: 999, padding: '1px 7px', fontWeight: 600,
  },
  dsTabText: { fontSize: 10.5, color: '#9be7c4', border: '1px solid rgba(155,231,196,0.4)', borderRadius: 6, padding: '0 5px' },
  dim: { color: '#7e89a3', fontSize: 13 },
  error: { color: '#ff9b9b', padding: '8px 24px', fontSize: 13 },
  scrollerWrap: { flex: 1, minHeight: 0, display: 'flex', alignItems: 'center', padding: '6px 0' },
  scroller: {
    display: 'flex', gap: 18, overflowX: 'auto', overflowY: 'hidden',
    padding: '18px 24px 26px', width: '100%', alignItems: 'stretch', scrollBehavior: 'auto',
  },
  card: {
    flex: '0 0 auto', width: 230, background: '#141b2e', border: '1px solid rgba(255,255,255,0.08)',
    borderRadius: 16, overflow: 'hidden', cursor: 'pointer', transition: 'transform .18s, box-shadow .18s, border-color .18s',
    display: 'flex', flexDirection: 'column',
  },
  cardThumb: { position: 'relative', width: '100%', height: 230, background: '#05070d', overflow: 'hidden' },
  cardImg: { width: '100%', height: '100%', objectFit: 'cover', display: 'block', background: '#05070d' },
  cardSliceBadge: {
    position: 'absolute', top: 8, left: 8, fontSize: 11, color: '#dfe6f5',
    background: 'rgba(0,0,0,0.55)', borderRadius: 7, padding: '2px 7px', backdropFilter: 'blur(2px)',
  },
  cardTextBadge: {
    position: 'absolute', top: 8, right: 8, fontSize: 10.5, color: '#062d1c',
    background: '#7ef0bf', borderRadius: 7, padding: '2px 7px', fontWeight: 700,
  },
  cardPlay: {
    position: 'absolute', bottom: 8, left: 8, fontSize: 11, color: '#fff',
    background: 'rgba(124,92,255,0.85)', borderRadius: 7, padding: '2px 8px', transition: 'opacity .2s',
  },
  cardZoom: {
    position: 'absolute', bottom: 8, right: 8, fontSize: 11, color: '#cdd6ea',
    background: 'rgba(0,0,0,0.5)', borderRadius: 7, padding: '2px 8px',
  },
  cardMeta: { padding: '10px 12px', display: 'flex', alignItems: 'center', justifyContent: 'space-between' },
  cardName: {
    fontSize: 13, color: '#dbe2f2', fontWeight: 600, whiteSpace: 'nowrap',
    overflow: 'hidden', textOverflow: 'ellipsis', maxWidth: '100%',
  },
  loadingCard: {
    flex: '0 0 auto', width: 230, height: 282, borderRadius: 16, display: 'flex',
    flexDirection: 'column', alignItems: 'center', justifyContent: 'center', gap: 12,
    border: '1px dashed rgba(255,255,255,0.12)',
  },
  moreCard: {
    flex: '0 0 auto', width: 150, alignSelf: 'stretch', borderRadius: 16, cursor: 'pointer',
    background: 'rgba(255,255,255,0.04)', border: '1px dashed rgba(255,255,255,0.18)',
    color: '#c7d0e6', fontSize: 14, lineHeight: 1.8,
  },
  spinner: {
    width: 26, height: 26, borderRadius: '50%', border: '3px solid rgba(255,255,255,0.15)',
    borderTopColor: ACCENT, animation: 'g3dspin 0.8s linear infinite',
  },
  footer: { padding: '10px 24px 14px', fontSize: 12, color: '#6f7a93', borderTop: '1px solid rgba(255,255,255,0.06)', flexShrink: 0 },

  // 切片浏览器
  overlay: {
    position: 'fixed', inset: 0, zIndex: 1100, background: 'rgba(3,5,10,0.86)',
    display: 'flex', alignItems: 'center', justifyContent: 'center', padding: 28, backdropFilter: 'blur(4px)',
  },
  viewer: {
    width: 'min(1180px, 96vw)', height: 'min(860px, 92vh)', background: '#0e1424',
    border: '1px solid rgba(255,255,255,0.1)', borderRadius: 18, display: 'flex', flexDirection: 'column',
    overflow: 'hidden', boxShadow: '0 24px 80px rgba(0,0,0,0.6)',
  },
  viewerHead: {
    display: 'flex', justifyContent: 'space-between', alignItems: 'center',
    padding: '14px 18px', borderBottom: '1px solid rgba(255,255,255,0.08)', flexShrink: 0,
  },
  viewerTitle: { fontSize: 17, fontWeight: 700, color: '#fff' },
  viewerDs: { fontSize: 12.5, color: '#9aa6bf', marginLeft: 12 },
  viewerTag: {
    fontSize: 11, color: '#cdd6ea', background: 'rgba(124,92,255,0.18)', border: '1px solid rgba(124,92,255,0.4)',
    borderRadius: 6, padding: '1px 8px', marginLeft: 10,
  },
  viewerHeadRight: { display: 'flex', alignItems: 'center', gap: 10 },
  ghostBtn: {
    background: 'rgba(255,255,255,0.06)', color: '#dbe2f2', border: '1px solid rgba(255,255,255,0.14)',
    borderRadius: 9, padding: '6px 12px', cursor: 'pointer', fontSize: 13,
  },
  closeBtn: {
    background: 'rgba(255,255,255,0.06)', color: '#fff', border: '1px solid rgba(255,255,255,0.14)',
    borderRadius: 9, width: 34, height: 34, cursor: 'pointer', fontSize: 16,
  },
  viewerBody: { flex: 1, minHeight: 0, display: 'flex' },
  viewerImageCol: {
    flex: 1, minWidth: 0, display: 'flex', flexDirection: 'column',
    padding: '16px 18px', gap: 12,
  },
  viewerImageWrap: {
    flex: 1, minHeight: 0, position: 'relative', background: '#000', borderRadius: 12,
    display: 'flex', alignItems: 'center', justifyContent: 'center', overflow: 'hidden', cursor: 'ns-resize',
  },
  viewerImage: { maxWidth: '100%', maxHeight: '100%', objectFit: 'contain', display: 'block' },
  sliceCounter: {
    position: 'absolute', top: 10, right: 12, fontSize: 13, color: '#fff',
    background: 'rgba(0,0,0,0.55)', borderRadius: 8, padding: '3px 10px', fontVariantNumeric: 'tabular-nums',
  },
  sliderRow: { display: 'flex', alignItems: 'center', gap: 12, flexShrink: 0 },
  stepBtn: {
    width: 34, height: 34, borderRadius: 9, cursor: 'pointer', fontSize: 18, lineHeight: 1,
    background: 'rgba(255,255,255,0.06)', color: '#fff', border: '1px solid rgba(255,255,255,0.14)',
  },
  slider: { flex: 1, accentColor: ACCENT, cursor: 'pointer' },
  sliderHint: { fontSize: 11.5, color: '#7e89a3', textAlign: 'center', flexShrink: 0 },
  viewerTextCol: {
    width: 360, flexShrink: 0, borderLeft: '1px solid rgba(255,255,255,0.08)',
    padding: '16px 18px', display: 'flex', flexDirection: 'column', minHeight: 0,
  },
  textColTitle: { fontSize: 13.5, fontWeight: 700, color: '#c7d0e6', marginBottom: 10, flexShrink: 0 },
  textPre: {
    flex: 1, minHeight: 0, overflowY: 'auto', margin: 0, whiteSpace: 'pre-wrap', wordBreak: 'break-word',
    fontSize: 13, lineHeight: 1.7, color: '#b9c2d8', fontFamily: 'inherit',
  },
};

const GALLERY_CSS = `
@keyframes g3dspin { to { transform: rotate(360deg); } }
.gallery3d-card:hover { transform: translateY(-6px); box-shadow: 0 16px 40px rgba(0,0,0,0.5); border-color: ${ACCENT} !important; }
.gallery3d-scroller::-webkit-scrollbar { height: 10px; }
.gallery3d-scroller::-webkit-scrollbar-thumb { background: rgba(255,255,255,0.18); border-radius: 999px; }
.gallery3d-scroller::-webkit-scrollbar-track { background: transparent; }
.gallery3d-slider { height: 6px; }
`;
