/** 跨应用（dialogue / med-trauma / med-mas）跳转时的 origin 判定 */

const DIALOGUE_FE_PORT = String(import.meta.env.VITE_DIALOGUE_FE_PORT || '5140');
const TRAUMA_FE_PORT = String(import.meta.env.VITE_TRAUMA_FE_PORT || '5141');
const MED_MAS_FE_PORT = String(import.meta.env.VITE_MED_MAS_FE_PORT || '5142');

/**
 * 是否直连 Vite 开发前端。网关端口可任意配置（GATEWAY_PORT），不能靠端口白名单判断网关；
 * 开发态经网关访问时页面同样是 dev 构建，只看 import.meta.env.DEV 会误判。
 * 仅当当前浏览器端口等于本次启动配置的三个前端端口之一时才跨端口。
 */
export function onViteDevServer() {
  if (!import.meta.env.DEV) return false;
  const port = window.location.port;
  return port === DIALOGUE_FE_PORT || port === TRAUMA_FE_PORT || port === MED_MAS_FE_PORT;
}

export function viteSiblingUrl(port, pathname) {
  const { protocol, hostname } = window.location;
  return `${protocol}//${hostname}:${port}${pathname}`;
}

export { DIALOGUE_FE_PORT, TRAUMA_FE_PORT, MED_MAS_FE_PORT };
