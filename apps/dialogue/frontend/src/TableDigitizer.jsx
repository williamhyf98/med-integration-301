import React, { useState, useEffect, useRef } from 'react';
import axios from 'axios';
import { message } from 'antd';

/**
 * 表格电子化工作台（独立模块）。
 * 流程：上传表格图片 → 调用后端 /table/ocr（当前多模态模型识别） → 生成可编辑电子表格 → 保存 / 导出 CSV。
 * 该组件自包含，不依赖聊天 / RAG 逻辑。
 */
export default function TableDigitizer({ apiBase, models = [], defaultModel, onExit, initialDocId = null }) {
  const [model, setModel] = useState(defaultModel || '');
  const [docs, setDocs] = useState([]);
  const [current, setCurrent] = useState(null); // {doc_id,title,columns,rows,thumb,warnings,raw_text,status}
  const [ocrLoading, setOcrLoading] = useState(false);
  const [saving, setSaving] = useState(false);
  const [dirty, setDirty] = useState(false);
  const [showRaw, setShowRaw] = useState(false);
  const [pendingFile, setPendingFile] = useState(null);
  const [pendingPreview, setPendingPreview] = useState('');
  const [previewImage, setPreviewImage] = useState('');
  const fileInputRef = useRef(null);

  const fetchDocs = async () => {
    try {
      const res = await axios.get(`${apiBase}/table/docs`);
      setDocs(Array.isArray(res.data?.docs) ? res.data.docs : []);
    } catch (e) {
      console.error('加载表格列表失败', e);
    }
  };

  const onPickFile = (e) => {
    const f = e.target.files && e.target.files[0];
    if (f) {
      setPendingFile(f);
      setPendingPreview(URL.createObjectURL(f));
    }
  };

  const runOcr = async () => {
    if (!pendingFile) { message.warning('请先选择一张表格图片'); return; }
    if (!model) { message.warning('请选择用于识别的模型'); return; }
    setOcrLoading(true);
    try {
      const fd = new FormData();
      fd.append('model', model);
      fd.append('image', pendingFile);
      const res = await axios.post(`${apiBase}/table/ocr`, fd, { timeout: 180000 });
      setCurrent(res.data);
      setDirty(false);
      setShowRaw(false);
      setPendingFile(null);
      setPendingPreview('');
      if (fileInputRef.current) fileInputRef.current.value = '';
      fetchDocs();
      const warns = res.data?.warnings || [];
      if (res.data?.format === 'raw') message.warning('未能自动结构化，请在右侧手动整理或查看原始输出');
      else if (warns.length) message.warning(warns[0]);
      else message.success('识别完成，可在右侧编辑');
    } catch (e) {
      const detail = e.response?.data?.detail || e.message;
      message.error('识别失败：' + detail);
    }
    setOcrLoading(false);
  };

  const openDoc = async (id) => {
    if (dirty && !window.confirm('当前表格有未保存修改，确定切换吗？')) return;
    try {
      const res = await axios.get(`${apiBase}/table/${id}`);
      setCurrent(res.data);
      setDirty(false);
      setShowRaw(false);
    } catch (e) {
      message.error('打开失败：' + (e.response?.data?.detail || e.message));
    }
  };

  const mutate = (fn) => {
    setCurrent(prev => {
      if (!prev) return prev;
      const next = { ...prev, columns: [...(prev.columns || [])], rows: (prev.rows || []).map(r => [...r]) };
      fn(next);
      return next;
    });
    setDirty(true);
  };

  const updateCell = (ri, ci, v) => mutate(n => { n.rows[ri][ci] = v; });
  const updateHeader = (ci, v) => mutate(n => { n.columns[ci] = v; });
  const updateTitle = (v) => { setCurrent(prev => prev ? { ...prev, title: v } : prev); setDirty(true); };

  const addRow = () => mutate(n => { n.rows.push(new Array(n.columns.length).fill('')); });
  const addCol = () => mutate(n => {
    n.columns.push(`列${n.columns.length + 1}`);
    n.rows.forEach(r => r.push(''));
  });
  const delRow = (ri) => mutate(n => { n.rows.splice(ri, 1); });
  const delCol = (ci) => mutate(n => {
    n.columns.splice(ci, 1);
    n.rows.forEach(r => r.splice(ci, 1));
  });

  const save = async () => {
    if (!current) return;
    setSaving(true);
    try {
      await axios.put(`${apiBase}/table/${current.doc_id}`, {
        title: current.title, columns: current.columns, rows: current.rows,
      });
      setDirty(false);
      fetchDocs();
      message.success('已保存');
    } catch (e) {
      message.error('保存失败：' + (e.response?.data?.detail || e.message));
    }
    setSaving(false);
  };

  const exportCsv = () => {
    if (!current) return;
    const esc = (v) => {
      const s = (v == null ? '' : String(v));
      return /[",\n]/.test(s) ? '"' + s.replace(/"/g, '""') + '"' : s;
    };
    const lines = [];
    if (current.columns?.length) lines.push(current.columns.map(esc).join(','));
    (current.rows || []).forEach(r => lines.push(r.map(esc).join(',')));
    const blob = new Blob(['\ufeff' + lines.join('\n')], { type: 'text/csv;charset=utf-8' });
    const url = URL.createObjectURL(blob);
    const a = document.createElement('a');
    a.href = url;
    a.download = `${current.title || 'table'}.csv`;
    a.click();
    URL.revokeObjectURL(url);
  };

  const delDoc = async (id, e) => {
    if (e) e.stopPropagation();
    if (!window.confirm('确定删除这张电子表格吗？')) return;
    try {
      await axios.delete(`${apiBase}/table/${id}`);
      if (current?.doc_id === id) { setCurrent(null); setDirty(false); }
      fetchDocs();
    } catch (err) {
      message.error('删除失败：' + (err.response?.data?.detail || err.message));
    }
  };

  const handleExit = () => {
    if (dirty && !window.confirm('当前表格有未保存修改，确定离开吗？')) return;
    onExit && onExit();
  };

  const openImagePreview = (src, e) => {
    if (e) e.stopPropagation();
    if (src) setPreviewImage(src);
  };

  // 挂载时加载历史列表 + 深链打开指定表格（async 数据加载副作用）
  // eslint-disable-next-line react-hooks/exhaustive-deps
  useEffect(() => { fetchDocs(); if (initialDocId) openDoc(initialDocId); }, []);

  return (
    <div style={S.shell}>
      {/* 顶部工具条 */}
      <div style={S.topbar}>
        <button style={S.backBtn} onClick={handleExit}>← 返回对话</button>
        <div style={S.title}>表格电子化</div>
        <div style={{ flex: 1 }} />
        <span style={S.modelLabel} title="OCR 需要支持图像输入的多模态模型">识别模型</span>
        <select style={S.modelSelect} value={model} onChange={e => setModel(e.target.value)}>
          {!model && <option value="">请选择模型</option>}
          {models.map(m => <option key={m.name} value={m.name}>{m.name}</option>)}
        </select>
      </div>

      <div style={S.body}>
        {/* 左侧：上传 + 历史 */}
        <div style={S.left}>
          <div style={S.panelTitle}>上传表格图片</div>
          <div style={S.uploadBox} onClick={() => fileInputRef.current && fileInputRef.current.click()}>
            {pendingPreview
              ? <img src={pendingPreview} alt="待识别" style={S.uploadPreview} onClick={(e) => openImagePreview(pendingPreview, e)} title="点击放大预览" />
              : <div style={S.uploadHint}>点击选择 / 或拖入一张表格图片</div>}
            <input ref={fileInputRef} type="file" accept="image/*" style={{ display: 'none' }} onChange={onPickFile} />
          </div>
          <button
            style={{ ...S.primaryBtn, opacity: (ocrLoading || !pendingFile) ? 0.5 : 1, cursor: (ocrLoading || !pendingFile) ? 'not-allowed' : 'pointer' }}
            onClick={ocrLoading ? undefined : runOcr}
          >
            {ocrLoading ? '识别中…' : '开始识别'}
          </button>

          <div style={{ ...S.panelTitle, marginTop: 20 }}>历史电子表格</div>
          <div style={S.docList}>
            {docs.length === 0 && <div style={S.empty}>暂无记录</div>}
            {docs.map(d => (
              <div
                key={d.doc_id}
                style={{ ...S.docCard, ...(current?.doc_id === d.doc_id ? S.docCardActive : {}) }}
                onClick={() => openDoc(d.doc_id)}
              >
                {d.thumb
                  ? <img src={d.thumb} alt="" style={S.docThumb} onClick={(e) => openImagePreview(d.thumb, e)} title="点击放大预览" />
                  : <div style={{ ...S.docThumb, ...S.docThumbEmpty }}>表</div>}
                <div style={S.docMeta}>
                  <div style={S.docTitle} title={d.title}>{d.title || '(未命名)'}</div>
                  <div style={S.docSub}>{d.rows_count} 行 × {d.cols_count} 列</div>
                </div>
                <span style={S.docDel} title="删除" onClick={(e) => delDoc(d.doc_id, e)}>×</span>
              </div>
            ))}
          </div>
        </div>

        {/* 右侧：编辑器 */}
        <div style={S.right}>
          {!current ? (
            <div style={S.placeholder}>
              <div style={{ fontSize: 40, marginBottom: 12 }}>▦</div>
              <div>上传一张表格图片并识别，或从左侧历史中选择一张表格开始编辑</div>
            </div>
          ) : (
            <>
              <div style={S.editorHead}>
                {current.thumb && <img src={current.thumb} alt="原图" style={S.editorThumb} onClick={(e) => openImagePreview(current.thumb, e)} title="点击放大原始图片" />}
                <input style={S.titleInput} value={current.title || ''} onChange={e => updateTitle(e.target.value)} placeholder="表格标题" />
                <div style={{ flex: 1 }} />
                <button style={S.toolBtn} onClick={addRow}>+ 行</button>
                <button style={S.toolBtn} onClick={addCol}>+ 列</button>
                <button style={S.toolBtn} onClick={exportCsv}>导出 CSV</button>
                <button
                  style={{ ...S.saveBtn, opacity: (saving || !dirty) ? 0.5 : 1, cursor: (saving || !dirty) ? 'default' : 'pointer' }}
                  onClick={(saving || !dirty) ? undefined : save}
                >{saving ? '保存中…' : (dirty ? '保存' : '已保存')}</button>
              </div>

              {(current.warnings && current.warnings.length > 0) && (
                <div style={S.warnBar}>
                  ⚠ {current.warnings.join('；')}
                  {current.raw_text && (
                    <span style={S.rawToggle} onClick={() => setShowRaw(v => !v)}>
                      {showRaw ? '收起原始输出' : '查看原始输出'}
                    </span>
                  )}
                </div>
              )}
              {showRaw && current.raw_text && <pre style={S.rawBox}>{current.raw_text}</pre>}

              <div style={S.tableScroll}>
                <table style={S.table}>
                  <thead>
                    <tr>
                      <th style={S.cornerCell}></th>
                      {current.columns.map((col, ci) => (
                        <th key={ci} style={S.headCell}>
                          <div style={S.headInner}>
                            <input style={S.headInput} value={col} onChange={e => updateHeader(ci, e.target.value)} />
                            <span style={S.colDel} title="删除该列" onClick={() => delCol(ci)}>×</span>
                          </div>
                        </th>
                      ))}
                    </tr>
                  </thead>
                  <tbody>
                    {current.rows.map((row, ri) => (
                      <tr key={ri}>
                        <td style={S.rowHeadCell}>
                          <span style={S.rowDel} title="删除该行" onClick={() => delRow(ri)}>×</span>
                        </td>
                        {current.columns.map((_, ci) => (
                          <td key={ci} style={S.bodyCell}>
                            <input style={S.cellInput} value={row[ci] ?? ''} onChange={e => updateCell(ri, ci, e.target.value)} />
                          </td>
                        ))}
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </>
          )}
        </div>
      </div>
      {previewImage && (
        <div style={S.previewOverlay} onClick={() => setPreviewImage('')}>
          <div style={S.previewPanel} onClick={(e) => e.stopPropagation()}>
            <div style={S.previewHead}>
              <span>原始图片预览</span>
              <button style={S.previewClose} onClick={() => setPreviewImage('')}>关闭</button>
            </div>
            <img src={previewImage} alt="原始图片放大预览" style={S.previewImg} />
            <div style={S.previewTip}>可对照左侧图片与右侧电子表格内容；点击遮罩或关闭按钮返回编辑。</div>
          </div>
        </div>
      )}
    </div>
  );
}

const PURPLE = '#722ed1';
const S = {
  shell: { position: 'fixed', inset: 0, background: '#f5f6fa', display: 'flex', flexDirection: 'column', zIndex: 50 },
  topbar: { display: 'flex', alignItems: 'center', gap: 12, padding: '12px 20px', background: '#fff', borderBottom: '1px solid #eee', flexShrink: 0 },
  backBtn: { border: '1px solid #ddd', background: '#fff', borderRadius: 8, padding: '6px 12px', cursor: 'pointer', fontSize: 13, color: '#555' },
  title: { fontSize: 16, fontWeight: 600, color: '#222' },
  modelLabel: { fontSize: 12, color: '#999' },
  modelSelect: { padding: '6px 10px', borderRadius: 8, border: '1px solid #ddd', fontSize: 13, maxWidth: 240 },
  body: { flex: 1, display: 'flex', minHeight: 0 },
  left: { width: 300, flexShrink: 0, borderRight: '1px solid #eee', background: '#fff', padding: 16, display: 'flex', flexDirection: 'column', overflowY: 'auto' },
  panelTitle: { fontSize: 12, fontWeight: 600, color: '#999', marginBottom: 8 },
  uploadBox: { border: '2px dashed #d3adf7', borderRadius: 12, minHeight: 120, display: 'flex', alignItems: 'center', justifyContent: 'center', cursor: 'pointer', background: '#faf7ff', overflow: 'hidden', padding: 8 },
  uploadHint: { color: '#aaa', fontSize: 13, textAlign: 'center' },
  uploadPreview: { maxWidth: '100%', maxHeight: 200, borderRadius: 8, cursor: 'zoom-in' },
  primaryBtn: { marginTop: 12, background: PURPLE, color: '#fff', border: 'none', borderRadius: 10, padding: '10px 0', fontSize: 14, fontWeight: 600 },
  docList: { display: 'flex', flexDirection: 'column', gap: 8, overflowY: 'auto' },
  empty: { color: '#bbb', fontSize: 13, padding: '8px 0' },
  docCard: { display: 'flex', alignItems: 'center', gap: 10, padding: 8, borderRadius: 10, cursor: 'pointer', border: '1px solid #f0f0f0', position: 'relative' },
  docCardActive: { background: '#f9f5ff', border: `1px solid ${'#efdbff'}` },
  docThumb: { width: 44, height: 44, objectFit: 'cover', borderRadius: 6, flexShrink: 0, background: '#fafafa', cursor: 'zoom-in' },
  docThumbEmpty: { display: 'flex', alignItems: 'center', justifyContent: 'center', color: '#bbb', fontSize: 12 },
  docMeta: { flex: 1, minWidth: 0 },
  docTitle: { fontSize: 13, color: '#333', fontWeight: 500, whiteSpace: 'nowrap', overflow: 'hidden', textOverflow: 'ellipsis' },
  docSub: { fontSize: 11, color: '#999', marginTop: 2 },
  docDel: { color: '#ccc', fontSize: 18, lineHeight: 1, padding: '0 4px', cursor: 'pointer' },
  right: { flex: 1, minWidth: 0, display: 'flex', flexDirection: 'column', padding: 16, overflow: 'hidden' },
  placeholder: { flex: 1, display: 'flex', flexDirection: 'column', alignItems: 'center', justifyContent: 'center', color: '#bbb', fontSize: 14, textAlign: 'center' },
  editorHead: { display: 'flex', alignItems: 'center', gap: 8, marginBottom: 10, flexWrap: 'wrap' },
  editorThumb: { width: 40, height: 40, objectFit: 'cover', borderRadius: 6, border: '1px solid #eee', cursor: 'zoom-in' },
  titleInput: { fontSize: 16, fontWeight: 600, border: 'none', borderBottom: '1px solid transparent', outline: 'none', padding: '4px 2px', minWidth: 180 },
  toolBtn: { border: '1px solid #ddd', background: '#fff', borderRadius: 8, padding: '6px 12px', cursor: 'pointer', fontSize: 13, color: '#555' },
  saveBtn: { border: 'none', background: PURPLE, color: '#fff', borderRadius: 8, padding: '6px 16px', fontSize: 13, fontWeight: 600 },
  warnBar: { background: '#fffbe6', border: '1px solid #ffe58f', color: '#ad8b00', borderRadius: 8, padding: '8px 12px', fontSize: 13, marginBottom: 10 },
  rawToggle: { marginLeft: 10, color: PURPLE, cursor: 'pointer', textDecoration: 'underline' },
  rawBox: { background: '#1e1e1e', color: '#ddd', padding: 12, borderRadius: 8, fontSize: 12, maxHeight: 200, overflow: 'auto', marginBottom: 10, whiteSpace: 'pre-wrap' },
  tableScroll: { flex: 1, overflow: 'auto', border: '1px solid #eee', borderRadius: 10, background: '#fff' },
  table: { borderCollapse: 'collapse', width: '100%' },
  cornerCell: { width: 36, background: '#fafafa', borderBottom: '1px solid #eee', borderRight: '1px solid #eee', position: 'sticky', top: 0, zIndex: 2 },
  headCell: { background: '#f9f5ff', borderBottom: '1px solid #efdbff', borderRight: '1px solid #f0f0f0', padding: 0, position: 'sticky', top: 0, zIndex: 1 },
  headInner: { display: 'flex', alignItems: 'center', minWidth: 110 },
  headInput: { flex: 1, border: 'none', background: 'transparent', padding: '8px 8px', fontSize: 13, fontWeight: 600, color: PURPLE, outline: 'none', minWidth: 70 },
  colDel: { color: '#d3adf7', cursor: 'pointer', padding: '0 6px', fontSize: 14 },
  rowHeadCell: { width: 36, textAlign: 'center', background: '#fafafa', borderBottom: '1px solid #f0f0f0', borderRight: '1px solid #eee' },
  rowDel: { color: '#ddd', cursor: 'pointer', fontSize: 14 },
  bodyCell: { borderBottom: '1px solid #f0f0f0', borderRight: '1px solid #f5f5f5', padding: 0 },
  cellInput: { width: '100%', minWidth: 110, border: 'none', padding: '7px 8px', fontSize: 13, color: '#333', outline: 'none', background: 'transparent' },
  previewOverlay: { position: 'fixed', inset: 0, zIndex: 1000, background: 'rgba(0, 0, 0, 0.72)', display: 'flex', alignItems: 'center', justifyContent: 'center', padding: 24 },
  previewPanel: { maxWidth: '92vw', maxHeight: '92vh', background: '#fff', borderRadius: 12, boxShadow: '0 16px 48px rgba(0,0,0,0.35)', display: 'flex', flexDirection: 'column', overflow: 'hidden' },
  previewHead: { display: 'flex', alignItems: 'center', justifyContent: 'space-between', gap: 16, padding: '10px 14px', borderBottom: '1px solid #f0f0f0', fontSize: 14, fontWeight: 600, color: '#333' },
  previewClose: { border: '1px solid #ddd', background: '#fff', borderRadius: 8, padding: '4px 10px', cursor: 'pointer', fontSize: 12, color: '#555' },
  previewImg: { maxWidth: '92vw', maxHeight: '78vh', objectFit: 'contain', background: '#111' },
  previewTip: { padding: '8px 14px', color: '#888', fontSize: 12, borderTop: '1px solid #f0f0f0' },
};
