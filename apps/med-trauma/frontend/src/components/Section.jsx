import React, { memo } from 'react';
import { S } from '../warTrauma/themeStyles';

const SECTION_TONE = {
  input: { frame: 'frameInput', idx: 'idxInput', title: 'titleInput' },
  output: { frame: 'frameOutput', idx: 'idxOutput', title: 'titleOutput' },
};

function Section({ index, title, children, extra, tone, stacked }) {
  const t = tone ? SECTION_TONE[tone] : null;
  return (
    <div style={{ ...S.section, ...(t ? S[t.frame] : {}), ...(stacked ? S.sectionStacked : {}) }}>
      <div style={S.sectionHead}>
        <span style={{ ...S.sectionIndex, ...(t ? S[t.idx] : {}) }}>{index}</span>
        <span style={{ ...S.sectionTitle, ...(t ? S[t.title] : {}) }}>{title}</span>
        {extra}
      </div>
      <div>{children}</div>
    </div>
  );
}

export default memo(Section);
