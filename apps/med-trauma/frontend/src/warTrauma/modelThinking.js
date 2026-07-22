/** Split Qwen / G9-style thinking blocks from visible answer text. */

const THINKING_CLOSE_RE = /<\/(?:think|redacted_thinking)\s*>/i;
const THINKING_OPEN_RE = /(?:\x3cthink\x3e|\x3credacted_thinking\x3e)\s*/i;
const REAL_ANSWER_HEADER_RE = /(?:^|\n)\s*(?:#+\s*)?(?:\*\*)?一[、.]?\s*(?:图像\/影像判读|图像判读)(?:\*\*)?\s*(?:\n|$)/;

/**
 * @returns {{
 *   thinking: string,
 *   answer: string,
 *   hasThinking: boolean,
 *   thinkingComplete: boolean,
 *   answerStart: number,
 * }}
 */
export function splitModelThinking(text) {
  if (!text) {
    return {
      thinking: '',
      answer: '',
      hasThinking: false,
      thinkingComplete: true,
      answerStart: 0,
    };
  }

  const closeMatch = THINKING_CLOSE_RE.exec(text);
  if (closeMatch) {
    let thinking = text.slice(0, closeMatch.index);
    thinking = thinking.replace(THINKING_OPEN_RE, '').trim();
    const answerStart = closeMatch.index + closeMatch[0].length;
    const answer = text.slice(answerStart);
    return {
      thinking,
      answer,
      hasThinking: thinking.length > 0,
      thinkingComplete: true,
      answerStart,
    };
  }

  const openMatch = THINKING_OPEN_RE.exec(text);
  if (openMatch) {
    const thinking = text.slice(openMatch.index + openMatch[0].length).trim();
    return {
      thinking,
      answer: '',
      hasThinking: true,
      thinkingComplete: false,
      answerStart: text.length,
    };
  }

  if (/<\/(?:think|redacted_thinking)?\s*$/i.test(text.trim())) {
    const thinking = text.replace(/<\/?(?:think|redacted_thinking)[^>]*>?$/i, '').trim();
    return {
      thinking,
      answer: '',
      hasThinking: thinking.length > 0,
      thinkingComplete: false,
      answerStart: text.length,
    };
  }

  const realAnswerAt = text.search(REAL_ANSWER_HEADER_RE);
  if (realAnswerAt > 0) {
    const thinking = text.slice(0, realAnswerAt).trim();
    return {
      thinking,
      answer: text.slice(realAnswerAt),
      hasThinking: thinking.length > 0,
      thinkingComplete: true,
      answerStart: realAnswerAt,
    };
  }

  if (realAnswerAt < 0 && text.trim().length > 0) {
    const looksLikeThinking = /好的，用户|按照输出格式来组织|深层需求|redacted_thinking|\x3cthink/i.test(text);
    if (looksLikeThinking) {
      return {
        thinking: text.trim(),
        answer: '',
        hasThinking: true,
        thinkingComplete: false,
        answerStart: text.length,
      };
    }
  }

  return {
    thinking: '',
    answer: text,
    hasThinking: false,
    thinkingComplete: true,
    answerStart: 0,
  };
}

/** Text used for section parsing — everything after the thinking close tag. */
export function answerForSectionParse(text) {
  const { answer, thinkingComplete } = splitModelThinking(text);
  if (!thinkingComplete && !answer) return '';
  return answer || text;
}
