#!/bin/bash
set -euo pipefail

usage() {
  echo "usage: ${0##*/} [-t|--temporary] <denial|umbriel|toggle|status>" >&2
  exit 2
}

orig_args=("$@")
temporary=0
action=""

while [ $# -gt 0 ]; do
  case "$1" in
    -t|--temporary)
      temporary=1
      shift
      ;;
    -h|--help)
      usage
      ;;
    --)
      shift
      break
      ;;
    *)
      if [ -n "$action" ]; then
        usage
      fi
      action="$1"
      shift
      ;;
  esac
done

if [ $# -gt 1 ]; then
  usage
fi
if [ $# -eq 1 ]; then
  if [ -n "$action" ]; then
    usage
  fi
  action="$1"
fi

[ -n "$action" ] || usage

current_session() {
  if systemctl is-active --quiet denial.service; then
    echo denial
  elif systemctl is-active --quiet umbriel-session.service; then
    echo umbriel
  else
    echo none
  fi
}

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

if [ "$action" = status ]; then
  boot_state() {
    local state
    state="$(systemctl is-enabled "$1" 2>/dev/null || true)"
    echo "${state:-disabled}"
  }
  echo "current: $(current_session)"
  echo "boot: denial=$(boot_state denial.service), umbriel=$(boot_state umbriel-session.service)"
  exit 0
fi

case "$action" in
  denial|umbriel)
    target="$action"
    ;;
  toggle)
    case "$(current_session)" in
      denial)  target=umbriel ;;
      umbriel) target=denial ;;
      *)
        echo "no active session; specify 'denial' or 'umbriel'" >&2
        exit 1
        ;;
    esac
    ;;
  *)
    usage
    ;;
esac

# 非 root 时带着原始参数重新以 sudo 执行
if [ "$(id -u)" -ne 0 ]; then
  exec sudo -- "$0" "${orig_args[@]}"
fi

target_unit="$(unit_for_session "$target")"
current="$(current_session)"

# 已经是目标会话：不停止、不重启任何服务
if [ "$current" = "$target" ]; then
  if [ "$temporary" -eq 1 ]; then
    echo "$target session is already active; nothing to do"
    exit 0
  fi

  systemctl disable denial.service umbriel-session.service >/dev/null 2>&1 || true
  systemctl enable "$target_unit" >/dev/null 2>&1 || true
  echo "$target session is already active; no restart; boot default set to $target"
  exit 0
fi

instance="$target"
if [ "$temporary" -eq 1 ]; then
  instance="${target}-temp"
fi

systemctl start --no-block "erhai-session-switch@${instance}.service"

if [ "$temporary" -eq 1 ]; then
  echo "Temporarily switching to ${target} (boot default unchanged)..."
else
  echo "Switching to ${target} (boot default updated)..."
fi