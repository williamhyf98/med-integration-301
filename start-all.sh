#!/usr/bin/env bash
# 一键启动全栈：dialogue + med-trauma + med-mas + gateway
exec "$(cd "$(dirname "$0")" && pwd)/shared/deploy-scripts/start-all.sh" "$@"
