/**
 * med-mas 前端主入口（极简版）
 *
 * 组长原版 App.jsx 是一个包含聊天/多模式/模型加载的大型 SPA，依赖
 * /models、/task-modes、/sessions、/chat 等 10+ 个后端接口，这些接口
 * 都不在 med-mas 后端实现范围内。演示我们只需要"文件夹上传 → 前端
 * 展示 → 后端诊断 → 显示结果"这一条主链路，因此直接把 DiagnosisWorkspace
 * 作为唯一入口。
 *
 * 集成仓路径：Vite base=/med-mas/，API=/api/med-mas（网关 rewrite 到后端 /api）。
 * 顶栏「返回对话助手」与 dialogue↔med-trauma 跳转方式一致。
 */
import React from 'react';
import DiagnosisWorkspace from './DiagnosisWorkspace.jsx';

/** 网关同域 /dialogue/；直连 med-mas :5175 时跳 :5173 */
function openDialogueApp() {
  const override = (import.meta.env.VITE_DIALOGUE_APP_URL && String(import.meta.env.VITE_DIALOGUE_APP_URL).trim())
    ? String(import.meta.env.VITE_DIALOGUE_APP_URL).trim()
    : '';
  if (override) {
    window.location.assign(override);
    return;
  }
  const { protocol, hostname, port } = window.location;
  const onGateway = !port || port === '80' || port === '443' || port === '3080';
  const target = onGateway
    ? '/dialogue/'
    : `${protocol}//${hostname}:5173/dialogue/`;
  window.location.assign(target);
}

export default function App() {
  // DiagnosisWorkspace 需要 models 与 defaultModel 用于顶部下拉；
  // med-mas 后端并不暴露 /models（模型选择由后端 workflow 内部统一决策），
  // 因此给一个占位项，让下拉显示"默认模型"即可。
  const models = [
    { name: 'med-mas', display_name: 'med-mas (G9-V-Med-122B + MedRAS)' },
  ];
  return (
    <DiagnosisWorkspace
      models={models}
      defaultModel="med-mas"
      onExit={openDialogueApp}
    />
  );
}
