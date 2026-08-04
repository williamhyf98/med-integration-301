#!/usr/bin/env bash
exec "$(cd "$(dirname "$0")" && pwd)/shared/deploy-scripts/stop-med-trauma.sh" "$@"
