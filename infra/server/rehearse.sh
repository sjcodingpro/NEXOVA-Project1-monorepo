#!/usr/bin/env bash
# Runs harden.sh on a throwaway Ubuntu container set up like a default server, attacking it from a second container
# before and after. Needs Docker. Touches no real server.   ./infra/server/rehearse.sh
set -euo pipefail
cd "$(dirname "$0")"
ID=nexova-rehearsal-$$
trap 'docker rm -f $ID-server $ID-outside >/dev/null 2>&1; docker network rm $ID >/dev/null 2>&1' EXIT
docker network create "$ID" >/dev/null

docker run -d --name $ID-outside --network $ID alpine:3.22 sleep 600 >/dev/null
docker run -d --name $ID-server --network $ID --cap-add NET_ADMIN -v "$PWD:/hardening:ro" ubuntu:24.04 sleep 600 >/dev/null
outside() { docker exec $ID-outside sh -c "$1"; }
server() { docker exec $ID-server bash -c "$1"; }

outside 'apk add -q openssh-client nmap && ssh-keygen -q -t ed25519 -N "" -f /root/.ssh/id_ed25519 2>/dev/null || { mkdir -p -m 700 /root/.ssh && ssh-keygen -q -t ed25519 -N "" -f /root/.ssh/id_ed25519; }' &
server 'export DEBIAN_FRONTEND=noninteractive; apt-get update -qq && apt-get install -y -qq openssh-server sudo ufw fail2ban unattended-upgrades python3 >/dev/null 2>&1' &
wait
outside 'cat /root/.ssh/id_ed25519.pub' | docker exec -i $ID-server sh -c 'mkdir -p -m 700 /root/.ssh /run/sshd && cat > /root/.ssh/authorized_keys && chmod 600 /root/.ssh/authorized_keys'
# A default server: root allowed, and the ports the old docker-compose.yml published.
server 'echo "PermitRootLogin yes" > /etc/ssh/sshd_config.d/50-cloud-init.conf; echo "PasswordAuthentication yes" >> /etc/ssh/sshd_config.d/50-cloud-init.conf; service ssh start >/dev/null
  mkdir -p /srv/nexova && echo "JWT_SECRET_KEY=x" > /srv/nexova/.env && chmod 644 /srv/nexova/.env
  for p in 80 443 3000 3001 5555 6333 6379 8000 8010; do (cd /tmp && nohup python3 -m http.server $p >/dev/null 2>&1 &); done; sleep 2'

attack() {
  for user in root nexova-ops; do
    echo "\$ ssh $user@server id"
    outside "ssh -o StrictHostKeyChecking=no -o UserKnownHostsFile=/dev/null -o LogLevel=ERROR -o BatchMode=yes -o ConnectTimeout=5 $user@$ID-server id 2>&1" || true
  done
  echo "\$ nmap -Pn -p 22,80,443,3000,3001,5555,6333,6379,8000,8010 server"
  outside "nmap -Pn -p 22,80,443,3000,3001,5555,6333,6379,8000,8010 $ID-server | grep /tcp"
}

echo "##### BEFORE"; attack
echo; echo "##### harden.sh"
server 'useradd -m -s /bin/bash nexova-ops && echo "nexova-ops:$(head -c 18 /dev/urandom | base64)" | chpasswd'
server 'bash /hardening/harden.sh --user nexova-ops --key-file /root/.ssh/authorized_keys'
echo; echo "##### AFTER"; attack
echo; echo "##### verify.sh"; server 'bash /hardening/verify.sh'
echo; echo "##### harden.sh a second time: still passes"
server 'bash /hardening/harden.sh --user nexova-ops --key-file /root/.ssh/authorized_keys >/dev/null && bash /hardening/verify.sh | grep -c ^ok'
