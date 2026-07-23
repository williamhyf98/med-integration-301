import { StrictMode } from 'react'
import { createRoot } from 'react-dom/client'
import './index.css'
import './warTrauma/theme.css'
import ErrorBoundary from './components/ErrorBoundary'
import { ImageLightboxProvider } from './components/ImageLightbox'
import WarTraumaDemo from './WarTraumaDemo.jsx'
import { normalizeAppPath } from './warTrauma/viewRoute'

normalizeAppPath()

/** 返回对话助手。网关同域用 /dialogue/；直连 trauma Vite(:5141) 时改跳 dialogue Vite(:5140) */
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
    : `${protocol}//${hostname}:5140/dialogue/`;
  window.location.assign(target);
}

createRoot(document.getElementById('root')).render(
  <StrictMode>
    <ErrorBoundary>
      <ImageLightboxProvider>
        <WarTraumaDemo onExit={openDialogueApp} />
      </ImageLightboxProvider>
    </ErrorBoundary>
  </StrictMode>,
)
