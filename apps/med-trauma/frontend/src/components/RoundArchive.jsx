import React, { memo, useState } from 'react';
import ReactMarkdown from 'react-markdown';
import { S } from '../warTrauma/themeStyles';
import { REMARK_PLUGINS, toReportMd } from '../warTrauma/utils';

function RoundArchive({
  round,
  index,
  active = false,
  disabled = false,
  onRestore,
}) {
  const [open, setOpen] = useState(false);
  const t = round.triage;
  const evidence = round.evidence || [];
  return (
    <div style={{ ...S.round, ...(active ? S.roundActive : {}) }}>
      <div className="wt-hit wt-hit--row" style={S.roundHead} onClick={() => setOpen((o) => !o)}>
        <span style={S.roundNo}>{index + 1}</span>
        <span style={S.roundScene}>{round.sceneLabel}</span>
        {round.level && <span style={S.roundLevelTag}>{round.level} 级</span>}
        {t && <span style={{ ...S.roundTriage, background: t.color }}>{t.label} / {t.zh}</span>}
        <span style={S.roundConcl}>{round.topRisk || evidence[0]?.conclusion || '已归档'}</span>
        {round.finishedAt && <span style={S.roundTime}>{round.finishedAt}</span>}
        {onRestore ? (
          <button
            type="button"
            className="wt-hit wt-hit--outline"
            style={{ ...S.roundRestoreBtn, ...(active ? S.roundRestoreBtnActive : {}) }}
            onClick={(event) => {
              event.stopPropagation();
              onRestore(round);
            }}
            disabled={disabled || active}
            aria-label={`${active ? '正在查看' : '查看并编辑'}${round.sceneLabel || '历史场景'}`}
          >
            {active ? '正在查看' : '查看并编辑'}
          </button>
        ) : null}
        <span style={S.roundToggle}>{open ? '收起 ▴' : '展开 ▾'}</span>
      </div>
      {open && (
        <div style={S.roundBody}>
          {evidence.length > 0 && (
            <div style={S.cotSummary}>
              {evidence.map((e) => (
                <div key={e.key} style={S.cotSummaryRow}>
                  <span style={{ ...S.cotSummaryDot, background: e.color }} />
                  <span style={S.cotSummaryLabel}>{e.label}</span>
                  <span style={S.cotSummaryText}>{e.conclusion || '—'}</span>
                </div>
              ))}
            </div>
          )}
          {round.assessment && (
            <div className="wt-report" style={{ ...S.report, marginTop: 12 }}>
              <ReactMarkdown remarkPlugins={REMARK_PLUGINS}>{toReportMd(round.assessment)}</ReactMarkdown>
            </div>
          )}
        </div>
      )}
    </div>
  );
}

export default memo(RoundArchive);
