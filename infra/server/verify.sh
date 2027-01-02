#!/usr/bin/env bash
# Checks what harden.sh did. On the server:  sudo ./verify.sh [--user nexova-ops] [--dir /srv/nexova]
# From outside, the two that matter most:    ssh root@<server>   and   nmap -Pn -p- <server>
set -u
OPS_USER=nexova-ops DIR=/srv/nexova
while [ $# -gt 0 ]; do case "$1" in --user) OPS_USER=$2 ;; --dir) DIR=$2 ;; esac; shift 2; done
[ "$(id -u)" = 0 ] || { echo "run it with sudo" >&2; exit 2; }

bad=0
check() { if eval "$2" >/dev/null 2>&1; then echo "ok    $1"; else echo "FAIL  $1"; bad=1; fi; }
as_app() { setpriv --reuid=10001 --regid=10001 --clear-groups "$@"; }

check "root can't log in over SSH"              "sshd -T | grep -qx 'permitrootlogin no'"
check "SSH doesn't accept passwords"            "sshd -T | grep -qx 'passwordauthentication no'"
check "only $OPS_USER may use SSH"              "sshd -T | grep -qx 'allowusers $OPS_USER'"
check "$OPS_USER isn't root and has sudo"       "[ \$(id -u $OPS_USER) != 0 ] && id -nG $OPS_USER | grep -qw sudo"
check "the application's user can't log in"     "getent passwd nexova-app | grep -q nologin"
check "the application reads the code"          "as_app ls $DIR"
check "the application can't change the code"   "! as_app touch $DIR/x"
check "the application writes its state"        "as_app touch $DIR/var/state/.check && rm $DIR/var/state/.check"
check "the application writes its logs"         "as_app touch $DIR/var/log/.check && rm $DIR/var/log/.check"
check "the application can't read .env"         "[ -f $DIR/.env ] && ! as_app cat $DIR/.env"
check "other users can't enter $DIR"            "! setpriv --reuid=65534 --regid=65534 --clear-groups ls $DIR"
check "the firewall is on and denies by default" "ufw status verbose | grep -q 'deny (incoming)'"
check "only 22, 80 and 443 are allowed"         "[ \"\$(ufw status | awk '/ALLOW|LIMIT/ {print \$1}' | cut -d/ -f1 | sort -un | xargs)\" = '22 80 443' ]"
# Docker goes around ufw, so a published port must be checked apart.
if command -v docker >/dev/null; then
  check "Docker publishes nothing but 80 and 443" "[ -z \"\$(docker ps --format '{{.Ports}}' | grep -oE '(0\.0\.0\.0|\[::\]|:::?):?[0-9]+->' | grep -vE ':(80|443)->')\" ]"
fi
exit $bad
