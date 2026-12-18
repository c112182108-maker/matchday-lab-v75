#!/bin/bash
# OCI Ubuntu 24.04 cloud-init. Never place credentials in user_data.
set -euo pipefail
trap 'echo "Matchday bootstrap failed at line $LINENO" >&2' ERR
revision=3bb867185b18acb107dbbbc510aad30286984009
image="matchday-v77:$revision"
export DEBIAN_FRONTEND=noninteractive
apt-get -o Acquire::Retries=4 update
apt-get -o Acquire::Retries=4 install -y --no-install-recommends \
  ca-certificates curl git docker.io docker-buildx iptables caddy python3
systemctl enable --now docker
# Ubuntu's packaged Caddy initially serves a default page. Keep it private.
systemctl stop caddy
install -d -m 700 /etc/matchday
if [[ ! -e /etc/matchday/runtime.env ]]; then
  install -m 600 /dev/null /etc/matchday/runtime.env
fi

if ! docker image inspect "$image" >/dev/null 2>&1; then
  work=$(mktemp -d)
  git init -q "$work"
  git -C "$work" fetch --depth 1 https://github.com/c112182108-maker/matchday-lab-v75.git "$revision"
  test "$(git -C "$work" rev-parse FETCH_HEAD)" = "$revision"
  git -C "$work" archive "$revision" | DOCKER_BUILDKIT=1 docker build -t "$image" -
  rm -rf "$work"
fi

# No public Docker port. The env file stays outside the image and build context.
cat >/usr/local/sbin/matchday-start <<'START'
#!/bin/bash
set -euo pipefail
image=$(cat /etc/matchday/image)
docker image inspect "$image" >/dev/null
if docker container inspect matchday-v77 >/dev/null 2>&1; then
  docker rm -f matchday-v77
fi
docker run -d --name matchday-v77 --restart unless-stopped \
  --security-opt no-new-privileges --cap-drop ALL --memory 4g --pids-limit 256 \
  --log-opt max-size=10m --log-opt max-file=3 \
  --env-file /etc/matchday/runtime.env -e MATCHDAY_CLOUD=1 \
  -p 127.0.0.1:10000:10000 "$image"
START
chmod 750 /usr/local/sbin/matchday-start
echo "$image" >/etc/matchday/image
/usr/local/sbin/matchday-start
curl -fsS --retry 30 --retry-all-errors --retry-delay 2 --max-time 10 \
  http://127.0.0.1:10000/api/ready | python3 -c '
import json, sys
d = json.load(sys.stdin)
if d["edition"] != "7.7-rc1" or set(d["trained"]) != {"EPL","LaLiga","Bundesliga","SerieA","Ligue1","UCL"} or not d["record_token_required"]:
    sys.exit("Missing models or unsafe cloud mode")
'
ip=$(curl -4fsS --max-time 15 --retry 4 https://api.ipify.org)
python3 -c 'import ipaddress,sys; sys.exit(not ipaddress.IPv4Address(sys.argv[1]).is_global)' "$ip"
host="matchday-${ip//./-}.sslip.io"
cat >/etc/caddy/Caddyfile <<CADDY
$host {
    encode gzip
    reverse_proxy 127.0.0.1:10000
}
CADDY
caddy validate --config /etc/caddy/Caddyfile
# Preserve OCI platform firewall rules and only add the web ports.
cat >/etc/systemd/system/matchday-web-ports.service <<'UNIT'
[Unit]
Description=Enable Matchday HTTP and HTTPS on this OCI host
After=network-online.target netfilter-persistent.service
Before=caddy.service

[Service]
Type=oneshot
RemainAfterExit=yes
ExecStart=/bin/sh -ec 'iptables -C INPUT -p tcp -m multiport --dports 80,443 -j ACCEPT || iptables -I INPUT 1 -p tcp -m multiport --dports 80,443 -j ACCEPT'

[Install]
WantedBy=multi-user.target
UNIT
systemctl daemon-reload
systemctl enable --now matchday-web-ports.service
systemctl enable --now caddy
curl --fail --silent --show-error --retry 30 --retry-all-errors --retry-delay 5 \
  --max-time 12 --resolve "$host:443:127.0.0.1" "https://$host/api/ready"
echo "Local TLS check passed. Verify https://$host/api/ready from an external network."
