export const CASE_DEMO_HISTORY_VIEW = 'briefing_demo';

export function cloneBriefingInputs(inputs = {}) {
  return Object.fromEntries(
    Object.entries(inputs).map(([key, item]) => [
      key,
      item && typeof item === 'object'
        ? {
          ...item,
          ...(Array.isArray(item.previews) ? { previews: [...item.previews] } : {}),
          ...(Array.isArray(item.files) ? { files: [...item.files] } : {}),
        }
        : item,
    ]),
  );
}

export function replaceBriefingRoundById(rounds, roundId, replacement) {
  let replaced = false;
  const next = (rounds || []).map((round) => {
    if (round.id !== roundId) return round;
    replaced = true;
    return typeof replacement === 'function' ? replacement(round) : replacement;
  });
  return replaced ? next : (rounds || []);
}

export function historySourceViewForPhase(phase) {
  return phase === 'idle' ? 'input' : 'result';
}

export function historyReturnLabel(sourceView) {
  return sourceView === 'input' ? '返回录入' : '返回当前结果';
}
