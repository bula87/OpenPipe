#!/bin/sh
# Ensure the persistent data volume is writable by the unprivileged app user, then drop root.
set -e
if [ "$(id -u)" = "0" ]; then
  mkdir -p /app/data
  chown -R 10001:10001 /app/data 2>/dev/null || true
  exec setpriv --reuid=10001 --regid=10001 --clear-groups "$@"
fi
exec "$@"
