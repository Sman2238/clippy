#!/usr/bin/env bash
# Read-only report about this server. Changes nothing.
has() { command -v "$1" >/dev/null 2>&1; }
. /etc/os-release 2>/dev/null
echo "OS:          ${PRETTY_NAME:-unknown} ($(uname -m), kernel $(uname -r))"
echo "Init:        $(ps -p 1 -o comm=)"
echo "CPU:         $(nproc) × $(grep -m1 'model name' /proc/cpuinfo | cut -d: -f2- | xargs)"
echo "RAM:         $(free -h | awk '/^Mem/{print $2" total, "$7" available"} /^Swap/{print "             swap "$2}')"
echo "GPU:         $(has nvidia-smi && nvidia-smi --query-gpu=name,memory.total --format=csv,noheader || echo 'no NVIDIA GPU')$([ -e /dev/dri/renderD128 ] && echo ' (render node present)')"
echo "Disk /opt:   $(df -h /opt | awk 'NR==2{print $4" free of "$2}')"
echo "Disk /var:   $(df -h /var | awk 'NR==2{print $4" free of "$2}')"
echo "Python:      $(python3 --version 2>&1)"
echo "FFmpeg:      $(has ffmpeg && ffmpeg -version | head -1 || echo 'not installed')"
echo "Redis:       $(has redis-server && redis-server --version | cut -d' ' -f1-3 || echo 'not installed')"
echo "PostgreSQL:  $(ls /usr/lib/postgresql 2>/dev/null | xargs || true)$(ls /usr/lib/postgresql >/dev/null 2>&1 || echo 'not installed')"
echo "User:        $(id -un) (uid $(id -u))"
echo "Listening:"
if has ss; then ss -Hltn | awk '{print "  "$4}' | sort -u; else echo "  (ss not available)"; fi
echo "Running services:"
systemctl list-units --type=service --state=running --no-legend --plain 2>/dev/null | awk '{print "  "$1}' || echo "  (systemd not running)"
echo "In /opt:     $(ls /opt 2>/dev/null | xargs)"
echo "Outbound HTTPS:"
for h in api.telegram.org api.anthropic.com huggingface.co github.com pypi.org; do
  code="$(curl -s -o /dev/null -m 8 -w '%{http_code}' "https://$h" 2>/dev/null || true)"
  echo "  $h: $([ "${code:-000}" = 000 ] && echo unreachable || echo ok)"
done
