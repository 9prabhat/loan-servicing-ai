#!/usr/bin/env bash
# Start Mailpit for local email (SMTP :1025, UI :8025) if it is installed and not already running.
run_dir="${1:-.run}"
if ! command -v mailpit >/dev/null 2>&1; then
  echo "Mailpit not installed: emails from voice calls will fail honestly (brew install mailpit)"
  exit 0
fi
if pgrep -f "mailpit --smtp" >/dev/null 2>&1; then
  exit 0
fi
nohup mailpit --smtp 127.0.0.1:1025 --listen 127.0.0.1:8025 > "$run_dir/mailpit.log" 2>&1 &
echo "Mailpit started"
