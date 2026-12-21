#!/bin/sh
# Manual only, on the target Bela. Never included in GUI releases.
set -eu
umask 077
test "$(id -u)" = 0
test "$#" = 4 || { echo "Usage: sh install.sh MODEL PUBLIC.pem BASELINE.zip OWNER/REPO-or-offline"; exit 2; }
case "$1" in agbau-1|agbau-2|baby) ;; *) exit 2;; esac
test -f "$2" && test -f "$3" || exit 2
src=$(dirname "$0")
home=/opt/agbau-updater
test ! -e "$home" && test ! -L "$home" || { echo "Review existing updater first."; exit 1; }
test -d /opt/agbau-app && test ! -L /opt/agbau-app || exit 1
test ! -e /etc/systemd/system/agbau-gui-update.service || exit 1
systemctl is-active --quiet agbau-app.service
/usr/bin/python3 -c 'import sys,fcntl,zipfile,ssl; assert sys.version_info >= (3,5)'
/usr/bin/node --check "$src/bridge.js"
openssl pkey -pubin -in "$2" -noout
helper=/usr/local/sbin/agbau-write-window
mode=unmanaged
if test -x "$helper"; then mode=$("$helper" open $$); fi
cleanup() { if test "$mode" = managed; then "$helper" close; fi; }
trap cleanup EXIT
mkdir -m 700 "$home"
install -m 600 "$src/package_format.py" "$src/updater.py" "$src/bridge.js" "$src/set_github_token.py" "$home/"
install -m 600 "$2" "$home/public.pem"
install -m 644 "$src/agbau-gui-update.service" /etc/systemd/system/agbau-gui-update.service
systemctl daemon-reload
systemctl enable agbau-gui-update.service
cleanup
mode=unmanaged
trap - EXIT
repo="$4"
if [ "$repo" = offline ]; then repo=""; fi
/usr/bin/python3 "$home/updater.py" bootstrap --model "$1" --archive "$3" --repository "$repo"
