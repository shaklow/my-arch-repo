#!/bin/bash
set -euo pipefail

instance="${1:?usage: apply-switch <denial|umbriel|denial-temp|umbriel-temp>}"

temporary=0
target="$instance"

case "$target" in
  *-temp)
    temporary=1
    target="${target%-temp}"
    ;;
esac

unit_for_session() {
  case "$1" in
    denial)  echo denial.service ;;
    umbriel) echo umbriel-session.service ;;
    *)
      echo "unknown session: $1" >&2
      return 1
      ;;
  esac
}

case "$target" in
  denial|umbriel)
    target_unit="$(unit_for_session "$target")"
    ;;
  *)
    echo "unknown session: $target" >&2
    exit 2
    ;;
esac

other_target=denial
if [ "$target" = denial ]; then
  other_target=umbriel
fi
other_unit="$(unit_for_session "$other_target")"

# 已经是目标会话：直接返回，不 stop/start，不杀进程或服务
if systemctl is-active --quiet "$target_unit"; then
  echo "$target session is already active; no restart"
  if [ "$temporary" -eq 0 ]; then
    systemctl disable denial.service umbriel-session.service >/dev/null 2>&1 || true
    systemctl enable "$target_unit" >/dev/null 2>&1 || true
  fi
  exit 0
fi

# 记录当前会话，用于失败时回退并恢复开机默认
previous=""
if systemctl is-active --quiet denial.service; then
  previous=denial
elif systemctl is-active --quiet umbriel-session.service; then
  previous=umbriel
fi

# 先停两个会话，释放 tty1 和 DRM
for unit in denial.service umbriel-session.service; do
  systemctl stop "$unit" 2>/dev/null || true
done
systemctl reset-failed denial.service umbriel-session.service 2>/dev/null || true

# 只有持久切换才修改开机默认
if [ "$temporary" -eq 0 ]; then
  systemctl disable denial.service umbriel-session.service >/dev/null 2>&1 || true
  systemctl enable "$target_unit" >/dev/null
fi

fallback_session="$other_target"
if [ -n "$previous" ]; then
  fallback_session="$previous"
fi
fallback_unit="$(unit_for_session "$fallback_session")"

if ! systemctl start "$target_unit"; then
  echo "failed to start $target_unit; falling back to $fallback_unit" >&2
  journalctl -u "$target_unit" -n 100 --no-pager >&2 || true
  systemctl stop "$target_unit" 2>/dev/null || true
  systemctl reset-failed "$target_unit" 2>/dev/null || true

  if [ "$temporary" -eq 0 ] && [ -n "$previous" ]; then
    systemctl disable denial.service umbriel-session.service >/dev/null 2>&1 || true
    systemctl enable "$fallback_unit" >/dev/null 2>&1 || true
  fi

  systemctl reset-failed "$fallback_unit" 2>/dev/null || true
  systemctl start "$fallback_unit" 2>/dev/null || true
  exit 1
fi

sleep 2

if ! systemctl is-active --quiet "$target_unit"; then
  echo "failed to keep $target_unit active; falling back to $fallback_unit" >&2
  journalctl -u "$target_unit" -n 100 --no-pager >&2 || true
  systemctl stop "$target_unit" 2>/dev/null || true
  systemctl reset-failed "$target_unit" 2>/dev/null || true

  if [ "$temporary" -eq 0 ] && [ -n "$previous" ]; then
    systemctl disable denial.service umbriel-session.service >/dev/null 2>&1 || true
    systemctl enable "$fallback_unit" >/dev/null 2>&1 || true
  fi

  systemctl reset-failed "$fallback_unit" 2>/dev/null || true
  systemctl start "$fallback_unit" 2>/dev/null || true
  exit 1
fi

exit 0