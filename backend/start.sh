#!/usr/bin/env sh
# Production start command (Render runs this; see render.yaml).
#   One process on purpose: call rooms live in memory, so two processes would split calls.
#   --ws-max-size 1 MiB:  the app sends 3.2 KB audio pieces; refuse anything absurd.
#   --timeout-graceful-shutdown 20: on deploy, give live calls 20 s to finish (Render waits 30 s).
#   FORWARDED_ALLOW_IPS='*': trust Render's proxy for the caller's real IP (used by rate limits).
export FORWARDED_ALLOW_IPS="${FORWARDED_ALLOW_IPS:-*}"
exec uvicorn main:app --host 0.0.0.0 --port "${PORT:-8000}" \
  --proxy-headers --no-server-header \
  --ws-max-size 1048576 --ws-ping-interval 20 --ws-ping-timeout 20 \
  --timeout-keep-alive 30 --timeout-graceful-shutdown 20
