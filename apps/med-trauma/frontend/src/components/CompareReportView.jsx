import React, { memo, useMemo } from 'react';
import ReactMarkdown from 'react-markdown';
import { splitModelThinking } from '../warTrauma/modelThinking';
import {
  briefingThemeLabel,
  parseBriefingSections,
  REMARK_PLUGINS,
} from '../warTrauma/utils';

/**
 * @param {'sections' | 'markdown'} layout
 *   sections — G9 五段卡片（会拆段、整理 MD）
 *   markdown — GPT/Gemini 等：整篇按原始 Markdown 渲染，不做五段拆分/标题改写
 */
function CompareReportView({
  text,
  streaming = false,
  excludeSectionNos = [],
  animate = true,
  layout = 'sections',
}) {
  // 仍剥离 think 块以免污染正文；对比页不展示「思考过程」面板
  const thinkingSplit = useMemo(() => splitModelThinking(text), [text]);

  const nativeMarkdown = useMemo(() => {
    const answer = (thinkingSplit.answer || '').trim();
    if (answer) return answer;
    if (!thinkingSplit.hasThinking && (text || '').trim()) return text.trim();
    return '';
  }, [thinkingSplit.answer, thinkingSplit.hasThinking, text]);

  const sections = useMemo(() => {
    if (layout === 'markdown') return [];
    const exclude = new Set(excludeSectionNos);
    const parsed = parseBriefingSections(text).filter((s) => !exclude.has(s.no));
    if (streaming) {
      return parsed.filter((s) => s.body.trim().length > 0);
    }
    return parsed;
  }, [text, streaming, excludeSectionNos, layout]);

  const fallbackAnswer = useMemo(() => {
    if (layout === 'markdown') return '';
    if (sections.length) return '';
    return nativeMarkdown;
  }, [layout, sections.length, nativeMarkdown]);

  if (layout === 'markdown') {
    if (!nativeMarkdown) return null;
    return (
      <div className={animate ? 'wt-rpt-md wt-rpt-md--appear' : 'wt-rpt-md'}>
        <ReactMarkdown remarkPlugins={REMARK_PLUGINS}>{nativeMarkdown}</ReactMarkdown>
      </div>
    );
  }

  if (!sections.length && !fallbackAnswer) return null;

  return (
    <div className="wt-rpt-five-wrap">
      {sections.map((section, i) => (
        <section
          key={section.no}
          className={animate ? 'wt-rpt-five wt-rpt-five--appear' : 'wt-rpt-five'}
          style={animate ? { '--wt-rpt-delay': `${Math.min(i, 4) * 70}ms` } : undefined}
        >
          <header className="wt-rpt-five-hd">
            <h2 className="wt-rpt-five-title">
              {section.no}
              、
              {briefingThemeLabel(section)}
            </h2>
          </header>
          <div className="wt-rpt-five-bd">
            {section.body ? (
              <ReactMarkdown remarkPlugins={REMARK_PLUGINS}>{section.body}</ReactMarkdown>
            ) : (
              <p className="wt-rpt-five-empty">（本段暂无输出）</p>
            )}
          </div>
        </section>
      ))}
      {!sections.length && fallbackAnswer ? (
        <section className={animate ? 'wt-rpt-five wt-rpt-five--appear' : 'wt-rpt-five'}>
          <div className="wt-rpt-five-bd">
            <ReactMarkdown remarkPlugins={REMARK_PLUGINS}>{fallbackAnswer}</ReactMarkdown>
          </div>
        </section>
      ) : null}
    </div>
  );
}

export default memo(CompareReportView);
