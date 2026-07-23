#!/usr/bin/env bash
# 一键停止全栈：dialogue + med-trauma + med-mas + gateway
exec "$(cd "$(dirname "$0")" && pwd)/shared/deploy-scripts/stop-all.sh" "$@"
