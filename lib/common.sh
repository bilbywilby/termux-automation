#!/data/data/com.termux/files/usr/bin/bash
set -euo pipefail
umask 077

ta_ensure_dir() {
  local dir_path="$1"
  mkdir -p "$dir_path"
  chmod 0700 "$dir_path"
}

ta_disk_used_pct() {
  local target_path="${1:-$HOME}"
  local line pct
  line="$(df -P "$target_path" 2>/dev/null | awk 'NR==2 {print $5}')"
  pct="${line%%%}"
  case "$pct" in
    ''|*[!0-9]*)
      printf '0\n'
      return 1
      ;;
    *)
      printf '%s\n' "$pct"
      return 0
      ;;
  esac
}

ta_notify_failure() {
  local tag="$1"
  local title="$2"
  local message="$3"
  if command -v termux-notification >/dev/null 2>&1; then
    termux-notification \
      --id "ta-${tag}" \
      --title "$title" \
      --content "$message" \
      --priority high >/dev/null 2>&1 || true
  fi
}
