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

/** 网关同域 /dialogue/；直连 med-mas :5142 时跳 :5140 */
function openDialogueApp() {
  const override = (import.meta.env.VITE_DIALOGUE_APP_URL && String(import.meta.env.VITE_DIALOGUE_APP_URL).trim())
    ? String(import.meta.env.VITE_DIALOGUE_APP_URL).trim()
    : '';
  if (override) {
    window.location.assign(override);
    return;
  }
  const { protocol, hostname, port } = window.location;
  const onGateway = !port || port === '80' || port === '443' || port === '4080';
  const target = onGateway
    ? '/dialogue/'
    : `${protocol}//${hostname}:5140/dialogue/`;
  window.location.assign(target);
}

/** 网关同域 /med-trauma/；直连时跳 :5141 */
function openWarTraumaApp() {
  const override = (import.meta.env.VITE_WAR_TRAUMA_APP_URL && String(import.meta.env.VITE_WAR_TRAUMA_APP_URL).trim())
    ? String(import.meta.env.VITE_WAR_TRAUMA_APP_URL).trim()
    : '';
  if (override) {
    window.location.assign(override);
    return;
  }
  const { protocol, hostname, port } = window.location;
  const onGateway = !port || port === '80' || port === '443' || port === '4080';
  const target = onGateway
    ? '/med-trauma/'
    : `${protocol}//${hostname}:5141/med-trauma/`;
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
