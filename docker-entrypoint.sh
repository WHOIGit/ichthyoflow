#!/usr/bin/env bash
set -euo pipefail

case "${1:-worker}" in
  worker)
    shift || true
    exec ichthyoflow-worker "$@"
    ;;
  register)
    shift || true
    exec ichthyoflow-register "$@"
    ;;
  *)
    exec "$@"
    ;;
esac
