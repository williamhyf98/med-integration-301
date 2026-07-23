import React, { useState, useRef, useEffect, useCallback, useMemo } from 'react';

/**
 * MedSlideshow —— 聊天窗口顶部的「3D 影像输入接口」+「选择 3D 影像」选择器
 *
 * 两个层级（符合临床实际：3D 影像 = 一个体 volume = 一摞切片）：
 *  - L2 体层 multi：本轮多个 volume 时，每个 = 一张「立方体切片堆叠」卡（coverflow 横向幻灯片），点击钻入 L1。
 *  - L1 切片层 single：把一个 volume 的切片「展开」成横向可滑动浏览；单 volume 时直接进此层。点某层 → 全屏精看。
 *  二者复用底层 Coverflow（吸附 + 缩放 + 滚轮翻 + 方向键）。
 *
 * Picker3D：从内置数据集挑选若干 volume（单击切换 + 拖拽矩形框选批量）。
 *
 * volume item 形如 { dataset, case_id, n_slices, thumb_index, has_text, dataset_label }。
 */

const GAP = 12;

// 统一切片图 URL：上传的 volume（含 vid）走 /volume/{vid}/slice/{i}，数据集走 /gallery/slice/{ds}/{case}/{i}
function sliceUrl(apiBase, item, index) {
  if (item && item.vid) return `${apiBase}/volume/${item.vid}/slice/${index}`;
  return `${apiBase}/gallery/slice/${item.dataset}/${encodeURIComponent(item.case_id)}/${index}`;
}

/* ============== 底层横向滑动器（吸附 + 缩放 coverflow） ============== */
function Coverflow({ items, cardWidth, cardHeight, minHeight, initialIndex = 0, renderCard, keyOf, onCardClick }) {
  const trackRef = useRef(null);
  const rafRef = useRef(0);
  const wheelLock = useRef(false);
  const step = cardWidth + GAP;

  const applyTransforms = useCallback(() => {
    const track = trackRef.current;
    if (!track) return;
    const r = track.getBoundingClientRect();
    const mid = r.left + r.width / 2;
    track.querySelectorAll('[data-card="1"]').forEach((card) => {
      const c = card.getBoundingClientRect();
      const signed = (c.left + c.width / 2 - mid) / step; // 距中心的卡片数（带方向）
      const n = Math.abs(signed);
      const scale = Math.max(0.5, 1 - n * 0.16);
      const opacity = Math.max(0.3, 1 - n * 0.18);
      const rot = -Math.sign(signed) * Math.min(n, 2.2) * 15;
      const tx = -Math.sign(signed) * Math.min(n, 3) * 10;
      card.style.transform = `translateX(${tx.toFixed(1)}px) scale(${scale.toFixed(4)}) rotateY(${rot.toFixed(2)}deg)`;
      card.style.opacity = opacity.toFixed(3);
      card.style.zIndex = String(1000 - Math.round(n * 10));
      card.setAttribute('data-centered', n < 0.4 ? '1' : '0');
    });
  }, [step]);

  const onScroll = useCallback(() => {
    if (rafRef.current) return;
    rafRef.current = requestAnimationFrame(() => { rafRef.current = 0; applyTransforms(); });
  }, [applyTransforms]);

  const goToIndex = useCallback((idx, behavior = 'smooth') => {
    const el = trackRef.current;
    if (!el) return;
    const cards = el.querySelectorAll('[data-card="1"]');
    const card = cards[Math.max(0, Math.min(cards.length - 1, idx))];
    if (!card) return;
    const er = el.getBoundingClientRect();
    const cr = card.getBoundingClientRect();
    el.scrollTo({ left: el.scrollLeft + (cr.left + cr.width / 2 - (er.left + er.width / 2)), behavior });
  }, []);

  const currentCenterIndex = useCallback(() => {
    const el = trackRef.current;
    if (!el) return 0;
    const r = el.getBoundingClientRect();
    const mid = r.left + r.width / 2;
    let best = 0, bd = Infinity;
    el.querySelectorAll('[data-card="1"]').forEach((card, i) => {
      const c = card.getBoundingClientRect();
      const d = Math.abs(c.left + c.width / 2 - mid);
      if (d < bd) { bd = d; best = i; }
    });
    return best;
  }, []);

  // 滚轮上下 = 翻一张（mandatory snap 下小幅 scrollLeft 会被吸附回原位，故整张翻页）
  useEffect(() => {
    const el = trackRef.current;
    if (!el) return;
    const onWheel = (e) => {
      if (Math.abs(e.deltaX) > Math.abs(e.deltaY)) return;
      if (e.deltaY === 0) return;
      e.preventDefault();
      if (wheelLock.current) return;
      wheelLock.current = true;
      setTimeout(() => { wheelLock.current = false; }, 170);
      goToIndex(currentCenterIndex() + (e.deltaY > 0 ? 1 : -1));
    };
    el.addEventListener('wheel', onWheel, { passive: false });
    return () => el.removeEventListener('wheel', onWheel);
  }, [goToIndex, currentCenterIndex]);

  useEffect(() => {
    const el = trackRef.current;
    if (!el) return;
    const onKey = (e) => {
      if (e.key === 'ArrowRight') { e.preventDefault(); goToIndex(currentCenterIndex() + 1); }
      else if (e.key === 'ArrowLeft') { e.preventDefault(); goToIndex(currentCenterIndex() - 1); }
    };
    el.addEventListener('keydown', onKey);
    return () => el.removeEventListener('keydown', onKey);
  }, [goToIndex, currentCenterIndex]);

  // 挂载/数据变化后：跳到初始居中卡（instant）并应用缩放
  useEffect(() => {
    const id = requestAnimationFrame(() => { goToIndex(initialIndex, 'auto'); applyTransforms(); });
    return () => cancelAnimationFrame(id);
  }, [items, initialIndex, goToIndex, applyTransforms]);

  const padX = `calc(50% - ${cardWidth / 2}px)`;
  return (
    <div
      ref={trackRef}
      onScroll={onScroll}
      tabIndex={0}
      className="med3d-track"
      style={{ ...S.track, minHeight, paddingLeft: padX, paddingRight: padX }}
    >
      {items.map((it, i) => (
        <div
          key={keyOf(it, i)}
          data-card="1"
          className="med3d-card"
          style={{ ...S.cardOuter, flex: `0 0 ${cardWidth}px`, width: cardWidth, height: cardHeight }}
          onClick={() => onCardClick(it, i)}
        >
          {renderCard(it, i)}
        </div>
      ))}
    </div>
  );
}

/* ============== L2：volume「立方体切片堆叠」卡 ============== */
const CUBE_K = 6; // 堆叠片数
function VolumeCube({ apiBase, item, index, onRemove }) {
  const { dataset, case_id, n_slices, has_text, dataset_label } = item;
  const n = n_slices || 1;
  const K = Math.min(n, CUBE_K);
  const [hover, setHover] = useState(false);
  const [coverIdx, setCoverIdx] = useState(Math.floor(n / 2));
  const timerRef = useRef(null);

  // 悬停时封面切片循环播放（cine）；复位在 onMouseLeave 做
  useEffect(() => {
    if (!hover || !n) return undefined;
    const frames = Math.min(n, 24);
    const stepF = Math.max(1, Math.floor(n / frames));
    let k = 0;
    timerRef.current = setInterval(() => { k = (k + 1) % frames; setCoverIdx(Math.min(n - 1, k * stepF)); }, 110);
    return () => { if (timerRef.current) { clearInterval(timerRef.current); timerRef.current = null; } };
  }, [hover, n]);

  const sample = Array.from({ length: K }, (_, j) => Math.round(j * (n - 1) / Math.max(1, K - 1)));
  const dx = hover ? 11 : 7;
  const dy = hover ? 8 : 5;
  const url = (i) => sliceUrl(apiBase, item, i);

  return (
    <div
      style={S.cubeWrap}
      onMouseEnter={() => setHover(true)}
      onMouseLeave={() => { setHover(false); setCoverIdx(Math.floor(n / 2)); }}
    >
      <div style={S.cubeStage}>
        {sample.map((sidx, j) => {
          const off = K - 1 - j;           // 0 = 封面(最前)
          const isCover = j === K - 1;
          return (
            <img
              key={j}
              src={url(isCover ? coverIdx : sidx)}
              alt=""
              draggable={false}
              style={{
                ...S.cubeSlice,
                transform: `translate(-50%, -50%) translate(${off * dx}px, ${-off * dy}px)`,
                zIndex: j,
                filter: `brightness(${(1 - off * 0.1).toFixed(2)})`,
                boxShadow: isCover ? '0 8px 20px rgba(0,0,0,0.5)' : 'none',
              }}
            />
          );
        })}
      </div>
      <div style={S.cubeOrder}>{index + 1}</div>
      <div style={S.cubeSlices}>{hover ? `${coverIdx + 1}/${n}` : `${n} 层`}</div>
      {has_text && <div style={S.cubeReport}>报告</div>}
      {onRemove && (
        <button style={S.cubeRemove} title="移出本轮" onClick={(e) => { e.stopPropagation(); onRemove(); }}>✕</button>
      )}
      <div style={S.cubeFoot} title={`${dataset_label || dataset} · ${case_id}`}>{dataset_label || dataset} · {case_id}</div>
      <div className="med3d-card-zoom" style={S.cubeOpen}>展开切片 →</div>
    </div>
  );
}

/* ============== L1：单层切片卡 ============== */
function SliceFrame({ apiBase, item }) {
  const { sliceIndex, totalSlices } = item;
  const src = sliceUrl(apiBase, item, sliceIndex);
  return (
    <div style={S.frameWrap}>
      <div style={S.frameImgWrap}>
        <img src={src} alt="" style={S.frameImg} draggable={false} loading="lazy" />
        <div className="med3d-card-zoom" style={S.frameZoom}>⤢</div>
      </div>
      <div style={S.frameFoot}>第 {sliceIndex + 1} / {totalSlices} 层</div>
    </div>
  );
}

/* ============== 顶部「3D 影像输入接口」（双层） ============== */
export function Slideshow3D({ apiBase, items, onOpenSlice, onAdd, onClear, onRemove }) {
  const volumes = items || [];
  const [mode, setMode] = useState(volumes.length <= 1 ? 'single' : 'multi');
  const [activeIdx, setActiveIdx] = useState(0);

  const effMode = volumes.length <= 1 ? 'single' : mode;
  const activeVol = volumes[Math.min(activeIdx, Math.max(0, volumes.length - 1))] || null;

  const buildSliceItems = (vol) => {
    if (!vol) return [];
    const n = vol.n_slices || 1;
    const MAX = 60; // 层太多时等间隔采样为代表层（精确逐层在放大里）
    const idxs = n <= MAX
      ? Array.from({ length: n }, (_, i) => i)
      : Array.from({ length: MAX }, (_, k) => Math.round(k * (n - 1) / (MAX - 1)));
    return idxs.map((si) => ({ vid: vol.vid, dataset: vol.dataset, case_id: vol.case_id, sliceIndex: si, totalSlices: n }));
  };

  if (!volumes.length) return null;
  const sliceItems = effMode === 'single' ? buildSliceItems(activeVol) : [];

  return (
    <div style={S.band}>
      <div style={S.bandHead}>
        {effMode === 'single' && volumes.length > 1 && (
          <button style={S.backBtn} onClick={() => setMode('multi')}>← 全部影像</button>
        )}
        {effMode === 'multi' ? (
          <>
            <span style={S.bandTitle}>本轮 3D 影像 · {volumes.length} 个体(volume)</span>
            <span style={S.bandHint}>每个为一个 3D 体 · 滚轮翻体 · 点击展开其切片</span>
          </>
        ) : (
          <>
            <span style={S.bandTitle}>{activeVol?.dataset_label || activeVol?.dataset} · {activeVol?.case_id}</span>
            <span style={S.bandHint}>共 {activeVol?.n_slices} 层 · 滚轮翻层 · 点击放大精看{(activeVol?.n_slices || 0) > 60 ? '（展示等间隔代表层）' : ''}</span>
          </>
        )}
        <span style={{ flex: 1 }} />
        {onAdd && <button style={S.bandBtn} onClick={onAdd}>+ 添加</button>}
        {onClear && <button style={S.bandBtnGhost} onClick={onClear}>清空</button>}
      </div>

      {effMode === 'multi' ? (
        <Coverflow
          key="multi"
          items={volumes}
          cardWidth={200}
          cardHeight={210}
          minHeight={254}
          initialIndex={0}
          keyOf={(v, i) => `${v.dataset}/${v.case_id}/${i}`}
          renderCard={(v, i) => (
            <VolumeCube apiBase={apiBase} item={v} index={i} onRemove={onRemove ? () => onRemove(i) : null} />
          )}
          onCardClick={(v, i) => { setActiveIdx(i); setMode('single'); }}
        />
      ) : (
        <Coverflow
          key={`single-${activeVol?.dataset}-${activeVol?.case_id}`}
          items={sliceItems}
          cardWidth={150}
          cardHeight={198}
          minHeight={240}
          initialIndex={Math.floor(sliceItems.length / 2)}
          keyOf={(s, i) => `slice-${s.sliceIndex}-${i}`}
          renderCard={(s) => <SliceFrame apiBase={apiBase} item={s} />}
          onCardClick={(s) => onOpenSlice && onOpenSlice(activeVol, s.sliceIndex)}
        />
      )}
      <style>{SLIDESHOW_CSS}</style>
    </div>
  );
}

/* ============== 选择 3D 影像（支持框选批量） ============== */
const keyOf = (c) => (c && c.vid ? `upload/${c.vid}` : `${c.dataset}/${c.case_id}`);

export function Picker3D({ apiBase, onConfirm, onClose, initialSelected = [] }) {
  const [datasets, setDatasets] = useState([]);
  const [activeDs, setActiveDs] = useState(null);
  const [cards, setCards] = useState([]);
  const [uploaded, setUploaded] = useState(() => initialSelected.filter((it) => it.vid));
  const [uploading, setUploading] = useState(false);
  const [uploadErr, setUploadErr] = useState('');
  const [loading, setLoading] = useState(false);
  const [picked, setPicked] = useState(() => {
    const m = new Map();
    initialSelected.forEach((it) => m.set(keyOf(it), it));
    return m;
  });
  const [box, setBox] = useState(null);
  const [marqueeKeys, setMarqueeKeys] = useState(() => new Set());
  const [marqueeMode, setMarqueeMode] = useState('add');

  const gridRef = useRef(null);
  const fileInputRef = useRef(null);
  // 网格展示 = 上传的 volume（置顶）+ 当前数据集病例
  const displayCards = useMemo(() => [...uploaded, ...cards], [uploaded, cards]);
  const cardsRef = useRef(displayCards);
  const dsRef = useRef(datasets);
  useEffect(() => { cardsRef.current = displayCards; }, [displayCards]);
  useEffect(() => { dsRef.current = datasets; }, [datasets]);

  const handleUpload = async (fileList) => {
    const files = Array.from(fileList || []);
    if (!files.length) return;
    setUploadErr('');
    setUploading(true);
    for (const f of files) {
      try {
        const fd = new FormData();
        fd.append('file', f);
        const resp = await fetch(`${apiBase}/volume/upload`, { method: 'POST', body: fd });
        if (!resp.ok) {
          const t = await resp.text();
          setUploadErr(`「${f.name}」上传失败：${t.slice(0, 120)}`);
          continue;
        }
        const meta = await resp.json();
        const vol = { ...meta, dataset_label: '本地上传', case_id: meta.filename || meta.vid };
        setUploaded((prev) => (prev.some((x) => x.vid === vol.vid) ? prev : [...prev, vol]));
        setPicked((prev) => { const m = new Map(prev); m.set(keyOf(vol), vol); return m; });
      } catch (e) {
        setUploadErr(`「${f.name}」上传出错：${e}`);
      }
    }
    setUploading(false);
  };

  const loadCards = useCallback((dsId) => {
    setLoading(true);
    fetch(`${apiBase}/gallery/cases?dataset=${encodeURIComponent(dsId)}&limit=48`)
      .then((r) => r.json())
      .then((d) => setCards(d.cards || []))
      .catch(() => setCards([]))
      .finally(() => setLoading(false));
  }, [apiBase]);

  useEffect(() => {
    let alive = true;
    fetch(`${apiBase}/gallery/datasets`)
      .then((r) => r.json())
      .then((d) => {
        if (!alive) return;
        const list = (d.datasets || []).filter((x) => x.available);
        setDatasets(list);
        if (list.length) { setActiveDs(list[0].id); loadCards(list[0].id); }
      })
      .catch(() => {});
    return () => { alive = false; };
  }, [apiBase, loadCards]);

  // 拉取历史上传的 volume（含 vid），并入网格顶部供复用（不默认选中）
  useEffect(() => {
    let alive = true;
    fetch(`${apiBase}/volume/list`)
      .then((r) => r.json())
      .then((d) => {
        if (!alive) return;
        const vols = (d.volumes || []).map((meta) => ({ ...meta, dataset_label: '本地上传', case_id: meta.filename || meta.vid }));
        if (!vols.length) return;
        setUploaded((prev) => {
          const seen = new Set(prev.map((x) => x.vid));
          const merged = [...prev];
          vols.forEach((v) => { if (!seen.has(v.vid)) merged.push(v); });
          return merged;
        });
      })
      .catch(() => {});
    return () => { alive = false; };
  }, [apiBase]);

  const selectDs = (dsId) => { setActiveDs(dsId); loadCards(dsId); };
  const itemFromKey = (key) => cardsRef.current.find((x) => keyOf(x) === key);
  const withLabel = (c) => ({ ...c, dataset_label: c.dataset_label || dsRef.current.find((d) => d.id === c.dataset)?.label });

  const toggleKey = (key) => {
    setPicked((prev) => {
      const m = new Map(prev);
      if (m.has(key)) m.delete(key);
      else { const c = itemFromKey(key); if (c) m.set(key, withLabel(c)); }
      return m;
    });
  };

  const computeIntersect = (rect) => {
    const set = new Set();
    const els = gridRef.current ? gridRef.current.querySelectorAll('[data-key]') : [];
    els.forEach((el) => {
      const r = el.getBoundingClientRect();
      const noOverlap = r.right < rect.left || r.left > rect.right || r.bottom < rect.top || r.top > rect.bottom;
      if (!noOverlap) set.add(el.getAttribute('data-key'));
    });
    return set;
  };

  const onGridMouseDown = (e) => {
    if (e.button !== 0) return;
    const startEl = e.target.closest ? e.target.closest('[data-key]') : null;
    const startKey = startEl ? startEl.getAttribute('data-key') : null;
    const dragMode = startKey && picked.has(startKey) ? 'remove' : 'add';
    const x0 = e.clientX, y0 = e.clientY;
    let moved = false;
    let curKeys = new Set();
    const move = (ev) => {
      if (!moved && Math.hypot(ev.clientX - x0, ev.clientY - y0) < 6) return;
      moved = true;
      ev.preventDefault();
      const left = Math.min(x0, ev.clientX), top = Math.min(y0, ev.clientY);
      const right = Math.max(x0, ev.clientX), bottom = Math.max(y0, ev.clientY);
      setBox({ left, top, width: right - left, height: bottom - top });
      setMarqueeMode(dragMode);
      curKeys = computeIntersect({ left, top, right, bottom });
      setMarqueeKeys(curKeys);
    };
    const up = () => {
      window.removeEventListener('mousemove', move);
      window.removeEventListener('mouseup', up);
      document.body.style.userSelect = '';
      if (moved) {
        setPicked((prev) => {
          const m = new Map(prev);
          curKeys.forEach((k) => {
            if (dragMode === 'remove') {
              m.delete(k);
            } else {
              const c = itemFromKey(k);
              if (c) m.set(k, withLabel(c));
            }
          });
          return m;
        });
      } else if (startKey) {
        toggleKey(startKey);
      }
      setBox(null);
      setMarqueeKeys(new Set());
      setMarqueeMode('add');
    };
    window.addEventListener('mousemove', move);
    window.addEventListener('mouseup', up);
    document.body.style.userSelect = 'none';
  };

  const pickedList = Array.from(picked.values());

  return (
    <div style={S.pkOverlay} onClick={onClose}>
      <div style={S.pkModal} onClick={(e) => e.stopPropagation()}>
        <div style={S.pkHead}>
          <div>
            <div style={S.pkTitle}>选择 3D 影像（本轮提问对象）</div>
            <div style={S.pkSub}>单击勾选 · 从空白/未选项拖框批量加入 · 从已选项拖框批量取消 · 已选 {pickedList.length} 个体(volume)</div>
          </div>
          <button style={S.pkClose} onClick={onClose}>✕</button>
        </div>

        <div style={S.pkTabs}>
          <button
            style={{ ...S.pkUploadBtn, ...(uploading ? { opacity: 0.6, cursor: 'wait' } : {}) }}
            onClick={() => !uploading && fileInputRef.current && fileInputRef.current.click()}
            title="上传本地 3D 体数据（.nii / .nii.gz / .npy）"
          >{uploading ? '上传中…' : '⬆ 上传本地 3D'}</button>
          <input
            ref={fileInputRef}
            type="file"
            accept=".nii,.nii.gz,.npy"
            multiple
            style={{ display: 'none' }}
            onChange={(e) => { handleUpload(e.target.files); e.target.value = ''; }}
          />
          {datasets.map((d) => (
            <button
              key={d.id}
              style={{ ...S.pkTab, ...(d.id === activeDs ? S.pkTabActive : {}) }}
              onClick={() => d.id !== activeDs && selectDs(d.id)}
              title={d.desc}
            >{d.label}</button>
          ))}
        </div>
        {uploadErr && <div style={S.pkUploadErr}>{uploadErr}</div>}

        <div ref={gridRef} style={S.pkGrid} onMouseDown={onGridMouseDown} className="med3d-pk-grid">
          {loading && cards.length === 0 && <div style={S.pkDim}>加载中…</div>}
          {displayCards.map((c) => {
            const key = keyOf(c);
            const on = picked.has(key);
            const inBox = marqueeKeys.has(key);
            const src = sliceUrl(apiBase, c, c.thumb_index);
            const isUpload = !!c.vid;
            const boxStyle = inBox && marqueeMode === 'remove' && on
              ? S.pkItemRemoveBox
              : (inBox && !on ? S.pkItemBox : {});
            return (
              <div
                key={key}
                data-key={key}
                style={{ ...S.pkItem, ...(on ? S.pkItemOn : {}), ...boxStyle, ...(isUpload ? S.pkItemUpload : {}) }}
              >
                <img src={src} alt={c.case_id} style={S.pkItemImg} draggable={false} />
                {on && <div style={S.pkCheck}>✓</div>}
                {isUpload && <div style={S.pkUploadTag}>本地</div>}
                <div style={S.pkItemName}>{c.case_id}</div>
                <div style={S.pkItemMeta}>{c.n_slices} 层{c.has_text ? ' · 报告' : ''}</div>
              </div>
            );
          })}
        </div>

        <div style={S.pkFoot}>
          <span style={S.pkDim}>勾选/框选若干 3D 体后「加入对话」，会在聊天顶部展示</span>
          <span style={{ flex: 1 }} />
          <button style={S.pkCancel} onClick={onClose}>取消</button>
          <button
            style={{ ...S.pkConfirm, opacity: pickedList.length ? 1 : 0.5, cursor: pickedList.length ? 'pointer' : 'not-allowed' }}
            onClick={() => pickedList.length && onConfirm(pickedList)}
          >加入对话（{pickedList.length}）</button>
        </div>

        {box && (
          <div
            style={{
              ...S.marquee,
              ...(marqueeMode === 'remove' ? S.marqueeRemove : {}),
              left: box.left,
              top: box.top,
              width: box.width,
              height: box.height,
            }}
          />
        )}
      </div>
    </div>
  );
}

/* ============== 样式 ============== */
const ACCENT = '#722ed1';
const S = {
  band: {
    flexShrink: 0, borderBottom: '1px solid #eef0f4',
    background: 'linear-gradient(180deg, #f7f8fc 0%, #ffffff 100%)', padding: '10px 0 14px',
  },
  bandHead: { display: 'flex', alignItems: 'center', gap: 12, padding: '0 24px 6px', flexWrap: 'wrap' },
  bandTitle: { fontSize: 13.5, fontWeight: 700, color: '#3f2a78' },
  bandHint: { fontSize: 11.5, color: '#9aa0ad' },
  backBtn: {
    fontSize: 12.5, color: '#722ed1', border: '1px solid #efdbff', background: '#fff',
    borderRadius: 8, padding: '4px 10px', cursor: 'pointer', fontWeight: 600,
  },
  bandBtn: {
    fontSize: 12.5, color: '#fff', border: 'none', cursor: 'pointer', borderRadius: 8, padding: '5px 12px',
    background: `linear-gradient(135deg, ${ACCENT}, #9254de)`,
  },
  bandBtnGhost: {
    fontSize: 12.5, color: '#8c8c8c', border: '1px solid #e3e6ec', cursor: 'pointer', borderRadius: 8,
    padding: '5px 12px', background: '#fff',
  },
  track: {
    display: 'flex', gap: GAP, overflowX: 'auto', overflowY: 'visible',
    scrollSnapType: 'x mandatory', scrollBehavior: 'smooth', perspective: '1400px',
    padding: '22px 0 12px', alignItems: 'center', outline: 'none',
  },
  cardOuter: {
    position: 'relative', scrollSnapAlign: 'center', cursor: 'pointer',
    willChange: 'transform, opacity', transformOrigin: 'center center',
    transition: 'transform .2s cubic-bezier(.22,.61,.36,1), opacity .2s',
  },

  // L2 立方体卡
  cubeWrap: { position: 'relative', width: '100%', height: '100%' },
  cubeStage: { position: 'absolute', left: 0, right: 0, top: 0, bottom: 26 },
  cubeSlice: {
    position: 'absolute', top: '50%', left: '50%', width: '64%', height: '74%',
    objectFit: 'cover', borderRadius: 8, border: '1px solid rgba(255,255,255,0.2)',
    background: '#05070d',
  },
  cubeOrder: {
    position: 'absolute', top: 6, left: 6, width: 22, height: 22, borderRadius: '50%',
    background: 'rgba(114,46,209,0.95)', color: '#fff', fontSize: 12, fontWeight: 700,
    display: 'flex', alignItems: 'center', justifyContent: 'center', zIndex: 50,
  },
  cubeSlices: {
    position: 'absolute', bottom: 30, left: 8, fontSize: 11, color: '#e6ebf5',
    background: 'rgba(0,0,0,0.6)', borderRadius: 6, padding: '1px 7px', zIndex: 50,
  },
  cubeReport: {
    position: 'absolute', top: 6, right: 36, fontSize: 10, color: '#062d1c',
    background: '#7ef0bf', borderRadius: 6, padding: '1px 6px', fontWeight: 700, zIndex: 50,
  },
  cubeRemove: {
    position: 'absolute', top: 5, right: 5, width: 23, height: 23, borderRadius: '50%',
    background: 'rgba(0,0,0,0.6)', color: '#fff', border: 'none', cursor: 'pointer', fontSize: 12, zIndex: 60,
  },
  cubeFoot: {
    position: 'absolute', left: 0, right: 0, bottom: 0, height: 26, lineHeight: '26px',
    textAlign: 'center', fontSize: 12, fontWeight: 600, color: '#3f2a78',
    whiteSpace: 'nowrap', overflow: 'hidden', textOverflow: 'ellipsis', padding: '0 6px',
  },
  cubeOpen: {
    position: 'absolute', bottom: 30, right: 8, fontSize: 11, color: '#fff',
    background: 'rgba(114,46,209,0.85)', borderRadius: 6, padding: '1px 7px', opacity: 0,
    transition: 'opacity .2s', zIndex: 50,
  },

  // L1 切片卡
  frameWrap: { position: 'relative', width: '100%', height: '100%' },
  frameImgWrap: {
    position: 'relative', width: '100%', height: 'calc(100% - 24px)', background: '#05070d',
    borderRadius: 12, overflow: 'hidden', border: '1px solid rgba(255,255,255,0.1)',
  },
  frameImg: { width: '100%', height: '100%', objectFit: 'contain', display: 'block' },
  frameZoom: {
    position: 'absolute', bottom: 6, right: 6, fontSize: 12, color: '#fff',
    background: 'rgba(0,0,0,0.5)', borderRadius: 6, padding: '1px 6px', opacity: 0, transition: 'opacity .2s',
  },
  frameFoot: {
    height: 24, lineHeight: '24px', textAlign: 'center', fontSize: 11.5, fontWeight: 600,
    color: '#5b6b8c', fontVariantNumeric: 'tabular-nums',
  },

  // 选择器
  pkOverlay: {
    position: 'fixed', inset: 0, zIndex: 1200, background: 'rgba(15,23,42,0.5)',
    display: 'flex', alignItems: 'center', justifyContent: 'center', padding: 24, backdropFilter: 'blur(3px)',
  },
  pkModal: {
    position: 'relative', width: 'min(960px, 96vw)', height: 'min(720px, 90vh)', background: '#fff', borderRadius: 16,
    display: 'flex', flexDirection: 'column', overflow: 'hidden', boxShadow: '0 24px 70px rgba(0,0,0,0.3)',
  },
  pkHead: {
    display: 'flex', justifyContent: 'space-between', alignItems: 'center',
    padding: '16px 20px', borderBottom: '1px solid #f0f0f0', flexShrink: 0,
  },
  pkTitle: { fontSize: 16, fontWeight: 700, color: '#1f2937' },
  pkSub: { fontSize: 12.5, color: '#8c8c8c', marginTop: 3 },
  pkClose: { width: 32, height: 32, borderRadius: 8, border: '1px solid #eee', background: '#fafafa', cursor: 'pointer', fontSize: 15 },
  pkTabs: { display: 'flex', gap: 8, padding: '12px 20px', flexWrap: 'wrap', flexShrink: 0 },
  pkTab: {
    fontSize: 13, color: '#595959', border: '1px solid #e8e8e8', background: '#fff',
    borderRadius: 10, padding: '6px 14px', cursor: 'pointer',
  },
  pkTabActive: { color: '#fff', background: `linear-gradient(135deg, ${ACCENT}, #9254de)`, borderColor: 'transparent' },
  pkUploadBtn: {
    fontSize: 13, color: '#722ed1', border: '1px dashed #b37feb', background: '#fbf6ff',
    borderRadius: 10, padding: '6px 14px', cursor: 'pointer', fontWeight: 600,
  },
  pkUploadErr: { fontSize: 12, color: '#ff4d4f', padding: '0 20px 6px' },
  pkItemUpload: { outline: '2px solid #b37feb', outlineOffset: -2 },
  pkUploadTag: {
    position: 'absolute', top: 6, left: 6, fontSize: 10, color: '#fff', fontWeight: 700,
    background: 'rgba(114,46,209,0.9)', borderRadius: 6, padding: '1px 6px',
  },
  pkGrid: {
    flex: 1, minHeight: 0, overflowY: 'auto', padding: '4px 20px 16px',
    display: 'grid', gridTemplateColumns: 'repeat(auto-fill, minmax(140px, 1fr))', gap: 12, alignContent: 'start',
    userSelect: 'none',
  },
  pkItem: {
    position: 'relative', borderRadius: 12, overflow: 'hidden', cursor: 'pointer',
    border: '2px solid transparent', background: '#0e1424',
  },
  pkItemOn: { borderColor: ACCENT, boxShadow: `0 0 0 3px rgba(114,46,209,0.18)` },
  pkItemBox: { borderColor: '#b37feb' },
  pkItemRemoveBox: { borderColor: '#ff7875', boxShadow: '0 0 0 3px rgba(255,77,79,0.18)' },
  pkItemImg: { width: '100%', height: 120, objectFit: 'contain', display: 'block', background: '#05070d', pointerEvents: 'none' },
  pkCheck: {
    position: 'absolute', top: 6, right: 6, width: 22, height: 22, borderRadius: '50%',
    background: ACCENT, color: '#fff', display: 'flex', alignItems: 'center', justifyContent: 'center', fontSize: 13,
  },
  pkItemName: { fontSize: 12, color: '#dbe2f2', fontWeight: 600, padding: '5px 8px 0', whiteSpace: 'nowrap', overflow: 'hidden', textOverflow: 'ellipsis', pointerEvents: 'none' },
  pkItemMeta: { fontSize: 10.5, color: '#8b94a8', padding: '0 8px 7px', pointerEvents: 'none' },
  pkFoot: { display: 'flex', alignItems: 'center', gap: 10, padding: '12px 20px', borderTop: '1px solid #f0f0f0', flexShrink: 0 },
  pkDim: { fontSize: 12, color: '#9aa0ad' },
  pkCancel: { fontSize: 13.5, color: '#595959', border: '1px solid #e3e6ec', background: '#fff', borderRadius: 9, padding: '8px 16px', cursor: 'pointer' },
  pkConfirm: { fontSize: 13.5, color: '#fff', border: 'none', borderRadius: 9, padding: '8px 18px', background: `linear-gradient(135deg, ${ACCENT}, #9254de)` },
  marquee: {
    position: 'fixed', border: `1.5px solid ${ACCENT}`, background: 'rgba(114,46,209,0.12)',
    borderRadius: 4, pointerEvents: 'none', zIndex: 1300,
  },
  marqueeRemove: {
    border: '1.5px solid #ff4d4f',
    background: 'rgba(255,77,79,0.12)',
  },
};

const SLIDESHOW_CSS = `
.med3d-track::-webkit-scrollbar { height: 8px; }
.med3d-track::-webkit-scrollbar-thumb { background: #d6d9e2; border-radius: 999px; }
.med3d-track::-webkit-scrollbar-track { background: transparent; }
.med3d-card:hover .med3d-card-zoom { opacity: 1; }
.med3d-card[data-centered="1"] { outline: 2px solid rgba(114,46,209,0.55); outline-offset: 2px; border-radius: 12px; }
.med3d-pk-grid { cursor: default; }
`;
