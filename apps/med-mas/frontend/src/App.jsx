/**
 * med-mas 前端主入口
 *
 * DiagnosisWorkspace 为三栏诊疗工作台；外层套与 dialogue / med-trauma
 * 同款应用壳（侧栏品牌 / 工作入口跳转 / 界面风格）。
 */
import React from 'react';
import DiagnosisWorkspace from './DiagnosisWorkspace.jsx';
import AppChromeSidebar from './components/AppChromeSidebar.jsx';
import useThemePreference from './hooks/useThemePreference.js';

const DIALOGUE_FE_PORT = String(import.meta.env.VITE_DIALOGUE_FE_PORT || '5140');
const TRAUMA_FE_PORT = String(import.meta.env.VITE_TRAUMA_FE_PORT || '5141');
const MED_MAS_FE_PORT = String(import.meta.env.VITE_MED_MAS_FE_PORT || '5142');

/**
 * 是否直连 Vite 开发前端。网关端口可任意配置（GATEWAY_PORT），不能靠端口白名单判断网关；
 * 开发态经网关访问时页面同样是 dev 构建，只看 import.meta.env.DEV 会误判。
 * 仅当当前浏览器端口等于本次启动配置的三个前端端口之一时才跨端口。
 */
function onViteDevServer() {
  if (!import.meta.env.DEV) return false;
  const port = window.location.port;
  return port === DIALOGUE_FE_PORT || port === TRAUMA_FE_PORT || port === MED_MAS_FE_PORT;
}

/** 网关同域 /dialogue/；Vite 开发前端直连时跳 dialogue 前端端口 */
function openDialogueApp() {
  const override = (import.meta.env.VITE_DIALOGUE_APP_URL && String(import.meta.env.VITE_DIALOGUE_APP_URL).trim())
    ? String(import.meta.env.VITE_DIALOGUE_APP_URL).trim()
    : '';
  if (override) {
    window.location.assign(override);
    return;
  }
  const { protocol, hostname } = window.location;
  const target = onViteDevServer()
    ? `${protocol}//${hostname}:${DIALOGUE_FE_PORT}/dialogue/`
    : '/dialogue/';
  window.location.assign(target);
}

/** 网关同域 /med-trauma/；Vite 开发前端直连时跳 trauma 前端端口 */
function openWarTraumaApp() {
  const override = (import.meta.env.VITE_WAR_TRAUMA_APP_URL && String(import.meta.env.VITE_WAR_TRAUMA_APP_URL).trim())
    ? String(import.meta.env.VITE_WAR_TRAUMA_APP_URL).trim()
    : '';
  if (override) {
    window.location.assign(override);
    return;
  }
  const { protocol, hostname } = window.location;
  const target = onViteDevServer()
    ? `${protocol}//${hostname}:${TRAUMA_FE_PORT}/med-trauma/`
    : '/med-trauma/';
  window.location.assign(target);
}

const bgUrl = `${import.meta.env.BASE_URL}war_trauma/background.png`;

const pageStyle = {
  position: 'fixed',
  inset: 0,
  zIndex: 1000,
  overflow: 'hidden',
  display: 'flex',
  flexDirection: 'column',
  backgroundColor: 'var(--t09)',
  backgroundImage: `var(--page-fx), linear-gradient(var(--page-ov1), var(--page-ov2)), url(${bgUrl})`,
  backgroundRepeat: 'no-repeat',
  backgroundSize: 'cover',
  backgroundPosition: 'center center',
  color: 'var(--t07)',
  fontFamily: "'PingFang SC','Microsoft YaHei','Inter',system-ui,sans-serif",
};

const appShellStyle = {
  display: 'flex',
  alignItems: 'stretch',
  flex: 1,
  minHeight: 0,
  width: '100%',
};

const mainColumnStyle = {
  position: 'relative',
  flex: 1,
  minWidth: 0,
  display: 'flex',
  flexDirection: 'column',
  overflow: 'hidden',
};

export default function App() {
  const [theme, setTheme] = useThemePreference();
  const [railStatus, setRailStatus] = React.useState({
    phase: 'idle',
    subStatus: '',
    progressPct: 0,
  });
  const [models, setModels] = React.useState([]);
  const [defaultModel, setDefaultModel] = React.useState('');

  React.useEffect(() => {
    const apiBase = (import.meta.env.VITE_API_BASE && String(import.meta.env.VITE_API_BASE).trim())
      ? String(import.meta.env.VITE_API_BASE).trim().replace(/\/$/, '')
      : '/api/med-mas';
    const controller = new AbortController();
    fetch(`${apiBase}/models`, { signal: controller.signal })
      .then((r) => r.json())
      .then((d) => {
        const next = Array.isArray(d.models) ? d.models : [];
        setModels(next);
        setDefaultModel(d.default_model || next[0]?.name || '');
      })
      .catch(() => {
        setModels([]);
        setDefaultModel('');
      });
    return () => controller.abort();
  }, []);

  return (
    <div className="wt-root" data-theme={theme} style={pageStyle}>
      <div style={appShellStyle}>
        <AppChromeSidebar
          theme={theme}
          setTheme={setTheme}
          onOpenDialogue={openDialogueApp}
          onOpenTrauma={openWarTraumaApp}
          railStatus={railStatus}
        />
        <div style={mainColumnStyle}>
          <DiagnosisWorkspace
            models={models}
            defaultModel={defaultModel}
            onRailStatusChange={setRailStatus}
          />
        </div>
      </div>
    </div>
  );
}
