#!/bin/sh
# Starts Honkura as the unprivileged "honkura" user (uid 1000). Folders mounted from the host often belong to
# someone else, so fix their owner first; that way a fresh server needs no manual permission step.
set -e
if [ "$(id -u)" = "0" ]; then
  for d in /data /db; do
    mkdir -p "$d"
    if [ "$(stat -c %u "$d")" != "1000" ]; then chown -R 1000:1000 "$d"; fi
  done
  export HOME=/home/honkura
  exec setpriv --reuid=1000 --regid=1000 --init-groups "$@"
fi
exec "$@"
