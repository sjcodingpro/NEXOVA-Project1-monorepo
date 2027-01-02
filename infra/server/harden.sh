#!/usr/bin/env bash
# Hardens an Ubuntu or Debian server for docker-compose.prod.yml. Safe to run again.
#
#   sudo ./harden.sh --user nexova-ops --key-file /root/.ssh/authorized_keys [--dir /srv/nexova] [--ssh-from 203.0.113.7]
#
# 1. A user for daily work, with its own SSH key and sudo (with password)
# 2. A user without login for the application, and folder permissions for both
# 3. Firewall: SSH, 80 and 443
# 4. SSH: no root, no passwords, only that user
#
# The order matters: root is only shut out once the new user has a key and a password. Even so, KEEP THIS SESSION
# OPEN until `ssh nexova-ops@server` and `sudo -v` work in another terminal.
set -euo pipefail

OPS_USER=nexova-ops KEY_FILE="" DIR=/srv/nexova SSH_FROM=""
APP_USER=nexova-app APP_UID=10001   # the same id as APP_UID in docker-compose.prod.yml
while [ $# -gt 0 ]; do
  case "$1" in
    --user) OPS_USER=$2 ;;
    --key-file) KEY_FILE=$2 ;;
    --dir) DIR=$2 ;;
    --ssh-from) SSH_FROM=$2 ;;
    *) echo "Unknown option: $1" >&2; exit 2 ;;
  esac
  shift 2
done

fail() { echo "STOPPED: $1" >&2; exit 1; }
step() { echo "== $1"; }

[ "$(id -u)" = 0 ] || fail "run it with sudo"
[ "$OPS_USER" != root ] || fail "--user can't be root"
[ -s "$KEY_FILE" ] && ssh-keygen -l -f "$KEY_FILE" >/dev/null || fail "--key-file needs a file with a valid public key"

step "Packages"
PACKAGES="openssh-server sudo ufw fail2ban unattended-upgrades"
# shellcheck disable=SC2086
if ! dpkg -s $PACKAGES >/dev/null 2>&1; then
  export DEBIAN_FRONTEND=noninteractive
  apt-get update -qq
  apt-get install -y -qq $PACKAGES >/dev/null
fi

step "User $OPS_USER"
id "$OPS_USER" >/dev/null 2>&1 || useradd --create-home --shell /bin/bash "$OPS_USER"
usermod -aG sudo "$OPS_USER"
home=$(getent passwd "$OPS_USER" | cut -d: -f6)
install -d -m 700 -o "$OPS_USER" -g "$OPS_USER" "$home/.ssh"
touch "$home/.ssh/authorized_keys"
# DigitalOcean and others put options before root's key that forbid a login: keep only the key itself.
grep -oE '(ssh-(ed25519|rsa)|ecdsa-sha2-[a-z0-9-]+|sk-[a-z0-9@.-]+) [A-Za-z0-9+/=]+.*' "$KEY_FILE" | while read -r key; do
  grep -qxF "$key" "$home/.ssh/authorized_keys" || echo "$key" >> "$home/.ssh/authorized_keys"
done
chown "$OPS_USER:$OPS_USER" "$home/.ssh/authorized_keys"
chmod 600 "$home/.ssh/authorized_keys"
[ -s "$home/.ssh/authorized_keys" ] || fail "no usable key was copied to $OPS_USER"
if [ "$(passwd -S "$OPS_USER" | awk '{print $2}')" != P ]; then
  [ -t 0 ] || fail "$OPS_USER has no password, and sudo will ask for it: run 'passwd $OPS_USER' first"
  echo "Choose a password for $OPS_USER. Only sudo asks for it: SSH will not accept it."
  passwd "$OPS_USER"
fi
# Docker access is as good as root, so it goes through sudo too: the user is not in the `docker` group.
if grep -qw docker <<< "$(id -nG "$OPS_USER")"; then gpasswd -d "$OPS_USER" docker >/dev/null; fi

step "Folders in $DIR"
getent group "$APP_USER" >/dev/null || groupadd --gid "$APP_UID" "$APP_USER"
id "$APP_USER" >/dev/null 2>&1 || useradd --uid "$APP_UID" --gid "$APP_UID" --no-create-home --shell /usr/sbin/nologin "$APP_USER"
mkdir -p "$DIR/var/state" "$DIR/var/log" "$DIR/data/raw/rfp"
# Code: the ops user writes, the application only reads, nobody else enters.
chown -R "$OPS_USER:$APP_USER" "$DIR"
chmod -R u=rwX,g=rX,o= "$DIR"
# State, logs and uploads: the only three places where the application writes.
chown -R "$APP_USER:$APP_USER" "$DIR/var/state" "$DIR/var/log" "$DIR/data/raw/rfp"
chmod 700 "$DIR/var/state"
chmod 750 "$DIR/var/log" "$DIR/data/raw/rfp"
# Secrets: only root. Docker Compose reads them, through sudo.
find "$DIR" -name .env -type f -exec chown root:root {} + -exec chmod 600 {} +

step "Firewall"
ufw --force reset >/dev/null
ufw default deny incoming >/dev/null
ufw default allow outgoing >/dev/null
if [ -n "$SSH_FROM" ]; then
  ufw allow from "$SSH_FROM" to any port 22 proto tcp comment 'SSH' >/dev/null
else
  ufw limit 22/tcp comment 'SSH' >/dev/null
fi
ufw allow 80/tcp comment 'HTTP: certificates and redirect' >/dev/null
ufw allow 443/tcp comment 'HTTPS' >/dev/null
ufw --force enable >/dev/null

step "SSH"
# 00-: sshd keeps the FIRST value it reads, and cloud images ship a 50-cloud-init.conf that allows passwords.
cat > /etc/ssh/sshd_config.d/00-nexova.conf <<CONF
PermitRootLogin no
PasswordAuthentication no
KbdInteractiveAuthentication no
PubkeyAuthentication yes
AllowUsers $OPS_USER
MaxAuthTries 3
X11Forwarding no
CONF
mkdir -p /run/sshd
if ! sshd -t; then rm /etc/ssh/sshd_config.d/00-nexova.conf; fail "sshd rejected the configuration: nothing changed"; fi
effective=$(sshd -T)   # not piped into grep -q: with pipefail, closing the pipe early counts as a failure
if ! grep -qx 'permitrootlogin no' <<< "$effective"; then
  rm /etc/ssh/sshd_config.d/00-nexova.conf
  fail "another setting wins over 00-nexova.conf: check that /etc/ssh/sshd_config starts with its Include line"
fi
systemctl reload ssh 2>/dev/null || service ssh reload

step "Done. Before closing this session, check in another terminal: ssh $OPS_USER@<server>, then sudo -v"
