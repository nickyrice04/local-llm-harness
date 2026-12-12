#!/bin/bash
# In a disposable temp directory as an ordinary user. No browser, accounts or servers.
set -euo pipefail
here=$(cd "$(dirname "$0")" && pwd)
qml=/usr/lib/qt6/bin/qml
export LANG=C.UTF-8
export XDG_RUNTIME_DIR="$PWD/runtime" HOME="$PWD" QT_QUICK_BACKEND=software
mkdir -m 700 "$XDG_RUNTIME_DIR"
python3 -I -B "$here/start.py"
export QT_WAYLAND_DISABLE_WINDOWDECORATION=1 QT_FORCE_STDERR_LOGGING=1
p=seymour-test-$$
case "${1:-}" in
    ""|desk) initial=0 ;;
    claude) initial=1 ;;
    codex) initial=2 ;;
    *) echo 'Expected desk, claude or codex' >&2; exit 2 ;;
esac
QT_QPA_PLATFORM=offscreen timeout 14s "$qml" "$here/Probe.qml" -- "$@" "$p" > parent.log 2>&1 &
pid=$!
for i in {1..50}; do
  test ! -S "$XDG_RUNTIME_DIR/$p-2" || break
  kill -0 "$pid" 2>/dev/null || break
  sleep .08
done
if test ! -S "$XDG_RUNTIME_DIR/$p-2"; then cat parent.log; exit 1; fi
for i in 0 1 2; do
  QT_QPA_PLATFORM=wayland WAYLAND_DISPLAY="$p-$i" timeout 12s "$qml" "$here/Client.qml" -- "$i" > "$i.log" 2>&1 &
done
status=0
wait "$pid" || status=$?
cat parent.log
test "$status" = 0
test -s tiles.png
grep -F "Initial pane $initial" parent.log
for i in 0 1 2; do
    grep -F "Client focus $i" "$i.log"
    grep -F "Client width $i 1500" "$i.log"
    grep -F "Client width $i 399" "$i.log"
done
echo 'Three Qt clients passed tab focus and resize checks.'
