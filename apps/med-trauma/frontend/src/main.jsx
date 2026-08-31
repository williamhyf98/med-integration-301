import { StrictMode } from 'react'
import { createRoot } from 'react-dom/client'
import './index.css'
import './warTrauma/theme.css'
import ErrorBoundary from './components/ErrorBoundary'
import { ImageLightboxProvider } from './components/ImageLightbox'
import WarTraumaDemo from './WarTraumaDemo.jsx'
import { normalizeAppPath } from './warTrauma/viewRoute'
import { onViteDevServer, viteSiblingUrl, DIALOGUE_FE_PORT } from './appNav'

normalizeAppPath()

/** 返回对话助手。网关同域用 /dialogue/；直连 trauma Vite 时改跳 dialogue 前端端口 */
function openDialogueApp() {
  const override = (import.meta.env.VITE_DIALOGUE_APP_URL && String(import.meta.env.VITE_DIALOGUE_APP_URL).trim())
    ? String(import.meta.env.VITE_DIALOGUE_APP_URL).trim()
    : '';
  if (override) {
    window.location.assign(override);
    return;
  }
  const target = onViteDevServer()
    ? viteSiblingUrl(DIALOGUE_FE_PORT, '/dialogue/')
    : '/dialogue/';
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
