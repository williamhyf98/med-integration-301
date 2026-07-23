import React, { useEffect, useMemo, useState } from 'react';

const CATEGORY_LABEL = {
  orchestrator: '数据整合',
  specialist_history: '① 病史专科（SPLIT 模式第 1 步）',
  specialist_lab: '② 检验专科（SPLIT 模式并行 A）',
  specialist_exam: '③ 检查专科（SPLIT 模式并行 B）',
  vision: '④ 影像判读（SPLIT 模式并行 C）',
  rag: '⑤ 知识检索',
  scribe: '⑥ 报告撰写',
  critique: '⑦ 质控审查',
  general: '通用',
};

// 分类展示顺序（按流程图从上到下）
const CATEGORY_ORDER = [
  'orchestrator',
  'specialist_history', 'specialist_lab', 'specialist_exam',
  'vision', 'rag', 'scribe', 'critique',
  'general',
];

// 无 Prompt 可配置的节点（纯 Python 逻辑），在列表里加占位卡
const NO_PROMPT_INFO = {
  orchestrator: {
    display_name: '数据整合 · 无可配 Prompt',
    description:
      '**该智能体做什么**：把上传的病例文件夹梳理干净——识别 4 类子目录、'
      + '脱敏（去掉 IP/身份证/银行卡）、把 DICOM 影像转 PNG/MP4、把 aECG XML '
      + '波形转成 12 导联 PNG，供后面的 AI 使用。\n\n'
      + '**为什么没有 Prompt**：这一步全是纯 Python 逻辑运算，不涉及 AI 语言模型调用，'
      + '所以没有可编辑的 Prompt。',
  },
};

// 简单 markdown 渲染：**加粗** + 换行 + 列表；避免引入 remark-parser
function renderSimpleMd(text) {
  if (!text) return null;
  const html = text
    .replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;')
    .replace(/`([^`]+)`/g, '<code style="background:var(--t11);padding:1px 4px;border-radius:3px;font-size:11px;border:1px solid var(--t08);color:var(--t10)">$1</code>')
    .replace(/\*\*(.+?)\*\*/g, '<strong style="color:var(--brand-ink)">$1</strong>')
    .replace(/^- (.+)$/gm, '<div style="padding-left:12px">• $1</div>')
    .replace(/\n\n/g, '<div style="height:6px"></div>')
    .replace(/\n/g, '<br/>');
  // eslint-disable-next-line react/no-danger
  return <div style={{ fontSize: 12.5, color: 'var(--t21)', lineHeight: 1.7 }} dangerouslySetInnerHTML={{ __html: html }} />;
}

// 流程图节点
const FLOW_NODES = [
  { id: 'orchestrator',       label: 'Orchestrator', sub: '数据整合 · 脱敏' },
  { id: 'history_specialist', label: '① 病史',       sub: '抽 patient_context' },
  { id: 'lab_specialist',     label: '② 检验',       sub: '检验异常（并行）' },
  { id: 'exam_specialist',    label: '③ 检查',       sub: '检查结论（并行）' },
  { id: 'vision',             label: '④ 影像',       sub: 'AI 视觉/ECG 判读（并行）' },
  { id: 'rag',                label: 'RAG',          sub: '指南证据检索' },
  { id: 'scribe',             label: 'Scribe',       sub: '9 段报告撰写' },
  { id: 'critique',           label: 'Critique',     sub: '独立质控审查' },
];

function AgentFlowMap({ highlightNode }) {
  return (
    <div style={FS.wrap}>
      <div style={FS.header}>系统流程 · 高亮当前 Prompt 的作用环节</div>
      <div style={FS.chain}>
        {FLOW_NODES.map((n, i) => {
          const active = n.id === highlightNode;
          return (
            <React.Fragment key={n.id}>
              <div style={{ ...FS.node, ...(active ? FS.nodeActive : {}) }}>
                <div style={FS.nodeLabel}>{n.label}</div>
                <div style={FS.nodeSub}>{n.sub}</div>
                {active && <div style={FS.nodeBadge}>← 当前 Prompt</div>}
              </div>
              {i < FLOW_NODES.length - 1 && <div style={FS.arrow}>↓</div>}
            </React.Fragment>
          );
        })}
      </div>
      <div style={FS.hint}>
        <b>提示</b>：修改某 Prompt 只会影响对应环节的模型行为，其他环节不受影响。<br />
        Orchestrator / RAG 是纯 Python 逻辑（无 Prompt，不可修改）。
      </div>
    </div>
  );
}

const FS = {
  wrap: { padding: 14, background: 'var(--t11)', borderLeft: '1px solid var(--t08)', overflowY: 'auto' },
  header: { fontSize: 12, fontWeight: 700, color: 'var(--t01)', marginBottom: 12, textAlign: 'center' },
  chain: { display: 'flex', flexDirection: 'column', alignItems: 'stretch', gap: 4 },
  node: { padding: '10px 12px', borderRadius: 8, background: 'var(--t-card)', border: '1px solid var(--t08)', textAlign: 'center', color: 'var(--t07)' },
  nodeActive: { background: 'var(--violet-grad)', color: 'var(--on-accent)', border: '1px solid var(--brand)', boxShadow: 'var(--fx-hover-glow)', transform: 'scale(1.04)' },
  nodeLabel: { fontSize: 13, fontWeight: 700 },
  nodeSub: { fontSize: 10.5, opacity: 0.85, marginTop: 2 },
  nodeBadge: { fontSize: 10, marginTop: 4, background: 'rgba(255,255,255,0.25)', padding: '1px 6px', borderRadius: 4, display: 'inline-block' },
  arrow: { textAlign: 'center', color: 'var(--t04)', fontSize: 14, lineHeight: 1 },
  hint: { marginTop: 14, fontSize: 11, color: 'var(--t01)', lineHeight: 1.6, padding: '8px 10px', background: 'var(--t-card)', borderRadius: 6, border: '1px dashed var(--t08)' },
};

/**
 * PromptSettingsModal
 * -------------------
 * 弹层：让专家在前端修改所有已注册 prompt 模板。保存后立即热更新到后端
 * （无需重启，下次 build_*_messages 时自动取新值）。
 *
 * 依赖后端 3 个 endpoint：
 *   GET    /api/prompts
 *   PUT    /api/prompts/{name}   body: {template}
 *   DELETE /api/prompts/{name}   (恢复默认)
 *
 * Props:
 *   apiBase  : 后端 API 前缀，例如 '/api'
 *   onClose  : 关闭回调
 */
export default function PromptSettingsModal({ apiBase = '/api', onClose }) {
  const [items, setItems] = useState([]);       // 后端返回的完整列表
  const [loading, setLoading] = useState(false);
  const [selectedName, setSelectedName] = useState('');
  const [draft, setDraft] = useState('');        // 编辑中的模板内容
  const [saving, setSaving] = useState(false);
  const [resetting, setResetting] = useState(false);
  const [msg, setMsg] = useState('');
  const [err, setErr] = useState('');

  const selectedItem = useMemo(() => {
    // 先在真实 items 里找
    const real = items.find((it) => it.name === selectedName);
    if (real) return real;
    // 占位卡（is_placeholder）在 NO_PROMPT_INFO 里定义
    if (selectedName && selectedName.startsWith('__placeholder_')) {
      const cat = selectedName.replace('__placeholder_', '');
      const info = NO_PROMPT_INFO[cat];
      if (info) return { name: selectedName, ...info, category: cat, agent_node: cat, is_placeholder: true };
    }
    return null;
  }, [items, selectedName]);
  const dirty = selectedItem && !selectedItem.is_placeholder && draft !== selectedItem.current;

  // 按 category 分组，UI 分节渲染；顺序 = 流程图从上到下
  const grouped = useMemo(() => {
    const g = new Map();
    // 先按 CATEGORY_ORDER 建空组，保证顺序
    for (const cat of CATEGORY_ORDER) g.set(cat, []);
    for (const it of items) {
      const cat = it.category || 'general';
      if (!g.has(cat)) g.set(cat, []);
      g.get(cat).push(it);
    }
    // 给无 Prompt 的节点插占位（"orchestrator" 目前没 prompt）
    for (const [cat, info] of Object.entries(NO_PROMPT_INFO)) {
      if (!g.get(cat)?.length) {
        g.get(cat).push({
          name: `__placeholder_${cat}`,
          display_name: info.display_name,
          description: info.description,
          category: cat,
          agent_node: cat,
          default: '',
          current: '',
          is_override: false,
          is_placeholder: true,
        });
      }
    }
    // 过滤掉空组
    return Array.from(g.entries()).filter(([, list]) => list.length > 0);
  }, [items]);

  const reload = async (keepSelection = true) => {
    setLoading(true);
    setErr('');
    try {
      const res = await fetch(`${apiBase}/prompts`);
      if (!res.ok) throw new Error(`HTTP ${res.status}`);
      const data = await res.json();
      const list = data.items || [];
      setItems(list);
      // 保持当前选中，或选第一条
      if (!keepSelection || !list.find((it) => it.name === selectedName)) {
        const first = list[0];
        setSelectedName(first ? first.name : '');
        setDraft(first ? first.current : '');
      } else {
        const it = list.find((it) => it.name === selectedName);
        if (it) setDraft(it.current);
      }
    } catch (e) {
      setErr(`加载失败：${e.message}`);
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => { reload(false); /* 首次 */ // eslint-disable-next-line
  }, []);

  const onSelect = (name) => {
    if (dirty && !window.confirm('当前编辑未保存，切换将丢弃改动。继续？')) return;
    setSelectedName(name);
    const it = items.find((x) => x.name === name);
    // 占位卡：draft 保持空即可
    setDraft(it ? it.current : '');
    setMsg('');
    setErr('');
  };

  const onSave = async () => {
    if (!selectedItem || selectedItem.is_placeholder || !dirty) return;
    setSaving(true);
    setMsg('');
    setErr('');
    try {
      const res = await fetch(`${apiBase}/prompts/${encodeURIComponent(selectedItem.name)}`, {
        method: 'PUT',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ template: draft }),
      });
      if (!res.ok) {
        const detail = await res.text().catch(() => '');
        throw new Error(`HTTP ${res.status} ${detail.slice(0, 200)}`);
      }
      const rec = await res.json();
      setMsg(`已保存（${rec.chars} 字符，${new Date(rec.updated_at).toLocaleString()}）`);
      await reload(true);
    } catch (e) {
      setErr(`保存失败：${e.message}`);
    } finally {
      setSaving(false);
    }
  };

  const onReset = async () => {
    if (!selectedItem || selectedItem.is_placeholder) return;
    if (!selectedItem.is_override) {
      setMsg('该 prompt 未被覆盖，无需恢复。');
      return;
    }
    if (!window.confirm(`确认删除 override，恢复默认 prompt「${selectedItem.name}」？`)) return;
    setResetting(true);
    setMsg('');
    setErr('');
    try {
      const res = await fetch(`${apiBase}/prompts/${encodeURIComponent(selectedItem.name)}`, {
        method: 'DELETE',
      });
      if (!res.ok) throw new Error(`HTTP ${res.status}`);
      setMsg('已恢复默认。');
      await reload(true);
    } catch (e) {
      setErr(`恢复失败：${e.message}`);
    } finally {
      setResetting(false);
    }
  };

  return (
    <div style={S.mask} onClick={onClose}>
      <div style={S.modal} onClick={(e) => e.stopPropagation()}>
        <div style={S.head}>
          <div style={S.title}>Prompt 配置中心</div>
          <div style={S.subTitle}>
            共 {items.length} 个 prompt，其中 {items.filter((it) => it.is_override).length} 个已被专家覆盖。
            修改保存后立即热更新到后端，下一次生成方案生效。
          </div>
          <button style={S.close} onClick={onClose} title="关闭">✕</button>
        </div>

        <div style={S.body}>
          {/* 左侧：prompt 列表 */}
          <aside style={S.side}>
            {loading && <div style={S.hint}>加载中…</div>}
            {!loading && items.length === 0 && <div style={S.hint}>暂无已注册 prompt。</div>}
            {grouped.map(([cat, list]) => (
              <div key={cat} style={S.catBlock}>
                <div style={S.catLabel}>{CATEGORY_LABEL[cat] || cat}</div>
                {list.map((it) => (
                  <div
                    key={it.name}
                    style={{
                      ...S.item,
                      ...(it.name === selectedName ? S.itemActive : {}),
                    }}
                    onClick={() => onSelect(it.name)}
                    title={it.name}
                  >
                    <div style={S.itemName}>{it.display_name || it.name}</div>
                    <div style={S.itemMeta}>
                      {it.is_override && <span style={S.badgeOverride}>已覆盖</span>}
                      <span style={S.itemChars}>{(it.current || '').length} 字符</span>
                    </div>
                  </div>
                ))}
              </div>
            ))}
          </aside>

          {/* 中间：编辑面板 */}
          <section style={S.editor}>
            {!selectedItem && <div style={S.hint}>请从左侧选择一个 prompt。</div>}
            {selectedItem && selectedItem.is_placeholder && (
              <>
                <div style={S.editHead}>
                  <div style={{ flex: 1, minWidth: 0 }}>
                    <div style={S.editName}>{selectedItem.display_name}</div>
                  </div>
                </div>
                <div style={S.descBox}>
                  {renderSimpleMd(selectedItem.description)}
                </div>
              </>
            )}
            {selectedItem && !selectedItem.is_placeholder && (
              <>
                <div style={S.editHead}>
                  <div style={{ flex: 1, minWidth: 0 }}>
                    <div style={S.editName}>
                      {selectedItem.display_name || selectedItem.name}
                      {selectedItem.is_override && <span style={S.badgeOverrideBig}>已覆盖</span>}
                    </div>
                    <div style={S.editIdRow}>
                      <code style={S.editIdCode}>{selectedItem.name}</code>
                    </div>
                  </div>
                  <div style={S.editActions}>
                    <button
                      style={{ ...S.btn, ...S.btnGhost }}
                      onClick={() => setDraft(selectedItem.default)}
                      disabled={draft === selectedItem.default}
                      title="把编辑区还原为默认值（不落盘，仍需保存生效）"
                    >
                      填入默认值
                    </button>
                    <button
                      style={{ ...S.btn, ...S.btnGhost }}
                      onClick={onReset}
                      disabled={!selectedItem.is_override || resetting}
                      title="删除后端 override，永久恢复默认"
                    >
                      {resetting ? '恢复中…' : '恢复默认'}
                    </button>
                    <button
                      style={{ ...S.btn, ...S.btnPrimary, opacity: dirty ? 1 : 0.5 }}
                      onClick={onSave}
                      disabled={!dirty || saving}
                    >
                      {saving ? '保存中…' : '保存'}
                    </button>
                  </div>
                </div>

                {/* 说明面板：告诉医生这个 prompt 是什么、影响什么 */}
                <div style={S.descBox}>
                  {renderSimpleMd(selectedItem.description || '（暂无说明）')}
                </div>

                {msg && <div style={S.msgOK}>{msg}</div>}
                {err && <div style={S.msgErr}>{err}</div>}

                <textarea
                  style={S.textarea}
                  value={draft}
                  onChange={(e) => setDraft(e.target.value)}
                  spellCheck={false}
                  placeholder="prompt 模板内容（占位符请保留 {var} 格式）"
                />

                <details style={S.details}>
                  <summary style={S.summary}>查看默认值（只读）</summary>
                  <pre style={S.defaultPre}>{selectedItem.default}</pre>
                </details>
              </>
            )}
          </section>

          {/* 右侧：Agent 流程图 */}
          <aside style={S.flowAside}>
            <AgentFlowMap highlightNode={selectedItem?.agent_node || ''} />
          </aside>
        </div>
      </div>
    </div>
  );
}

const S = {
  mask: { position: 'fixed', inset: 0, background: 'rgba(15,23,42,0.55)', display: 'flex', alignItems: 'center', justifyContent: 'center', zIndex: 1000, padding: 24 },
  modal: { width: 'min(1400px, 98vw)', height: 'min(820px, 94vh)', background: 'var(--t-card)', borderRadius: 14, boxShadow: 'var(--shadow)', display: 'flex', flexDirection: 'column', overflow: 'hidden', color: 'var(--t07)' },
  head: { padding: '14px 20px 12px', borderBottom: '1px solid var(--t08)', position: 'relative' },
  title: { fontSize: 16, fontWeight: 700, color: 'var(--t10)' },
  subTitle: { fontSize: 12, color: 'var(--t01)', marginTop: 4, lineHeight: 1.5 },
  close: { position: 'absolute', top: 12, right: 14, background: 'none', border: 'none', fontSize: 18, color: 'var(--t01)', cursor: 'pointer' },
  body: { flex: 1, display: 'flex', minHeight: 0 },
  side: { width: 260, flexShrink: 0, borderRight: '1px solid var(--t08)', overflowY: 'auto', padding: 10 },
  hint: { padding: 12, fontSize: 12.5, color: 'var(--t01)' },
  catBlock: { marginBottom: 10 },
  catLabel: { fontSize: 11, fontWeight: 700, color: 'var(--mas-violet)', textTransform: 'uppercase', letterSpacing: 0.5, padding: '4px 6px 2px' },
  item: { padding: '8px 10px', borderRadius: 8, cursor: 'pointer', border: '1px solid transparent', marginBottom: 4 },
  itemActive: { background: 'var(--brand-soft)', border: '1px solid var(--brand-line)' },
  itemName: { fontSize: 12.5, fontWeight: 600, color: 'var(--t10)', overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap' },
  itemMeta: { display: 'flex', alignItems: 'center', gap: 8, marginTop: 3 },
  badgeOverride: { fontSize: 10, fontWeight: 600, color: 'var(--warn)', background: 'var(--warn-soft)', padding: '1px 6px', borderRadius: 8 },
  badgeOverrideBig: { fontSize: 11, fontWeight: 600, color: 'var(--warn)', background: 'var(--warn-soft)', padding: '2px 8px', borderRadius: 10, marginLeft: 8, verticalAlign: 'middle' },
  itemChars: { fontSize: 10.5, color: 'var(--t01)' },
  editor: { flex: 1, display: 'flex', flexDirection: 'column', padding: 16, minWidth: 0 },
  editHead: { display: 'flex', justifyContent: 'space-between', alignItems: 'flex-start', gap: 12, marginBottom: 10 },
  editName: { fontSize: 15, fontWeight: 700, color: 'var(--t10)' },
  editDesc: { fontSize: 12, color: 'var(--t01)', marginTop: 3, lineHeight: 1.5, maxWidth: 640 },
  editIdRow: { marginTop: 4 },
  editIdCode: { fontSize: 10.5, color: 'var(--t01)', background: 'var(--t11)', padding: '2px 6px', borderRadius: 4, fontFamily: 'ui-monospace,monospace' },
  descBox: { padding: '10px 12px', background: 'var(--brand-soft)', border: '1px solid var(--brand-line)', borderRadius: 8, marginBottom: 10 },
  flowAside: { width: 260, flexShrink: 0 },
  editActions: { display: 'flex', gap: 8, flexShrink: 0 },
  btn: { fontSize: 12.5, padding: '6px 14px', borderRadius: 7, cursor: 'pointer', border: 'none', fontWeight: 600 },
  btnGhost: { background: 'var(--t-card)', color: 'var(--t21)', border: '1px solid var(--t08)' },
  btnPrimary: { background: 'var(--brand)', color: 'var(--on-accent)' },
  msgOK: { padding: '6px 10px', fontSize: 12, background: 'var(--ok-soft)', border: '1px solid var(--ok)', color: 'var(--ok)', borderRadius: 6, marginBottom: 6 },
  msgErr: { padding: '6px 10px', fontSize: 12, background: 'var(--danger-soft)', border: '1px solid var(--danger)', color: 'var(--danger)', borderRadius: 6, marginBottom: 6 },
  textarea: { flex: 1, minHeight: 260, width: '100%', boxSizing: 'border-box', padding: 12, fontFamily: 'ui-monospace, SFMono-Regular, Menlo, Consolas, monospace', fontSize: 12.5, lineHeight: 1.6, border: '1px solid var(--t08)', borderRadius: 8, resize: 'vertical', background: 'var(--t11)', color: 'var(--t07)' },
  details: { marginTop: 10, borderTop: '1px solid var(--t08)', paddingTop: 8 },
  summary: { fontSize: 12, cursor: 'pointer', color: 'var(--t01)', padding: '4px 0' },
  defaultPre: { maxHeight: 180, overflow: 'auto', margin: '8px 0 0', padding: 10, background: 'var(--t11)', borderRadius: 6, fontSize: 11.5, whiteSpace: 'pre-wrap', lineHeight: 1.55, color: 'var(--t21)' },
};
