#!/bin/sh
set -eu
OCM_ROOT=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
cd "$OCM_ROOT"
if [ ! -f .env.desktop ]; then
  echo 'Lokale Konfiguration .env.desktop fehlt.' >&2
  exit 1
fi
case "${1:-status}" in
  start) set -- up -d --wait --no-build ;;
  stop) set -- stop ;;
  status) set -- ps ;;
  logs) set -- logs --tail=100 app ;;
  exec) shift; set -- exec "$@" ;;
  *) echo 'Verwendung: sh desktop.sh [start|stop|status|logs|exec ...]' >&2; exit 1 ;;
esac
exec docker compose --env-file .env.desktop -p openclubmanager-prod-desktop -f compose.yaml -f compose.desktop.yaml "$@"
