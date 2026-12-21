#!/bin/sh
# First-run helper for a new checkout. Leave existing configuration intact.
set -eu
cd "$(dirname "$0")"
docker compose version >/dev/null
umask 077
if [ ! -f .env ] && [ -z "${CW_ADMIN_TOKEN:-}" ]; then
  command -v openssl >/dev/null || { echo 'Set CW_ADMIN_TOKEN or install openssl.' >&2; exit 1; }
  owner=$(openssl rand -hex 32)
  (set -C; printf 'CW_ADMIN_TOKEN=%s\n' "$owner" > .env)
  printf '%s\n' 'New owner key saved in .env. Keep this file private.'
  if [ -t 1 ]; then
    printf 'Owner key (save it in your password manager): %s\n' "$owner"
  fi
fi
docker compose up -d --build --wait --wait-timeout 120
printf '%s\n' 'Open http://127.0.0.1:8765 and sign in with CW_ADMIN_TOKEN.'
