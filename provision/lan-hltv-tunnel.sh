#!/bin/bash
# lan-hltv-tunnel.sh — expose a LAN box's HLTV proxies AND the web overlay to the
# internet through a public frp relay, so online viewers can spectate and a REMOTE
# caster/OBS can reach the overlay even when the box sits behind venue NAT with NO
# inbound port-forward available.
#
#   spectator   ──UDP──> RELAY:2802N ──frps──tunnel──frpc──> box 127.0.0.1:2702N (HLTV)
#   remote OBS  ──TCP──> RELAY:28080 ──frps──tunnel──frpc──> box 127.0.0.1:8080  (overlay)
#
# Two modes (run the relay side first — it mints the shared token):
#
#   # on the public relay host (e.g. the KTP data server):
#   sudo NUM_INSTANCES=7 bash lan-hltv-tunnel.sh relay
#       -> installs frps, generates /opt/frp/token, opens fw 7000/tcp + one public UDP
#          range covering every HLTV proxy from 28020 (28020-28026 for 7, 28020-28024
#          for 5; a range left by an earlier count is removed), prints the exact client
#          command to run next (the token stays in the 600 file).
#
#   # on the LAN box:
#   sudo RELAY_HOST=<relay-public-ip> TUNNEL_TOKEN=<token-from-relay> bash lan-hltv-tunnel.sh client
#       -> installs frpc (on the bulk disk), maps each HLTV port, in order, to relay
#          28020+index (5 servers: 27020-24 -> 28020-24; 7: 27022-28 -> 28020-26) +
#          overlay 8080 -> relay 28080, starts it. Overlay: http://<relay>:28080/screen
#
# The token is NEVER stored in this script (public repo) — it is generated on the
# relay and passed to the client via env. Idempotent; does not restart game servers.
#
# The relay must be run with the same instance count as the box, or frps refuses the
# extra proxies, so relay mode has no default count and refuses to run without one.
# Re-running it rewrites allowPorts and the firewall range to match the new count.
#
# Env: NUM_INSTANCES (relay: required; client: 5; LAN 2027 uses 7), BASE_PORT (27015), HLTV_BASE_PORT
#   (BASE_PORT + NUM_INSTANCES, as lan-deploy.sh places it), HLTV_PORTS (explicit list;
#   client mode otherwise reads the box's generated hltv-*.cfg), PUBLIC_BASE (28020 —
#   remote port base, remote = PUBLIC_BASE + index), CTRL_PORT (7000), FRP_DIR (relay /opt/frp,
#   client /srv/ktpdata/frp), GAMEUSER (dodserver), FRP_VERSION + FRP_SHA256 (pinned
#   linux_amd64 release; change both together, from the release's frp_sha256_checksums.txt).
set -euo pipefail

MODE="${1:-}"
if [ "$MODE" = relay ] && [ -z "${NUM_INSTANCES:-}${HLTV_PORTS:-}" ]; then
  echo "[relay] REFUSING: set NUM_INSTANCES to the LAN box's game server count (LAN 2027: 7)" >&2
  exit 1
fi
NUM_INSTANCES="${NUM_INSTANCES:-5}"
BASE_PORT="${BASE_PORT:-27015}"
HLTV_BASE_PORT="${HLTV_BASE_PORT:-$((BASE_PORT + NUM_INSTANCES))}"
HLTV_CFG_DIR="${HLTV_CFG_DIR:-/home/hltvserver/hlds/configs}"
default_hltv_ports() {
  local ports="" cfg p
  # Only the box's configs are LAN truth; the relay host may carry the production set.
  if [ "$MODE" = client ]; then
    for cfg in "$HLTV_CFG_DIR"/hltv-*.cfg; do
      [ -f "$cfg" ] || continue
      p=$(basename "$cfg" .cfg); ports="$ports ${p#hltv-}"
    done
  fi
  if [ -n "$ports" ]; then
    echo $ports | tr ' ' '\n' | sort -n | tr '\n' ' '
  else
    seq -s ' ' "$HLTV_BASE_PORT" "$((HLTV_BASE_PORT + NUM_INSTANCES - 1))"
  fi
}
HLTV_PORTS="${HLTV_PORTS:-$(default_hltv_ports)}"
N_HLTV=$(echo $HLTV_PORTS | wc -w)
PUBLIC_BASE="${PUBLIC_BASE:-28020}"
PUBLIC_END=$((PUBLIC_BASE + N_HLTV - 1))
CTRL_PORT="${CTRL_PORT:-7000}"
SYSTEMD_DIR="${SYSTEMD_DIR:-/etc/systemd/system}"
HLTV_RULE_COMMENT='KTP LAN HLTV public via frp'
GAMEUSER="${GAMEUSER:-dodserver}"
# Web overlay (nginx single-origin on the box) tunnelled as TCP for a REMOTE caster/OBS.
# WEB_LOCAL=0 disables it (in-room OBS needs no tunnel).
WEB_LOCAL="${WEB_LOCAL:-8080}"
WEB_PUBLIC="${WEB_PUBLIC:-28080}"
FRP_VERSION="${FRP_VERSION:-0.71.1}"
FRP_SHA256="${FRP_SHA256:-1d9875210972a5d1a62b2dc4c48df45ab0af05d3ca1b5e494a014428259df803}"

frp_install() {  # $1 = dir
  local dir="$1"
  mkdir -p "$dir"
  if [ ! -x "$dir/frps" ] && [ ! -x "$dir/frpc" ]; then
    local work
    work=$(mktemp -d)
    echo "[frp] installing v$FRP_VERSION"
    curl -fsSL -o "$work/frp.tar.gz" "https://github.com/fatedier/frp/releases/download/v${FRP_VERSION}/frp_${FRP_VERSION}_linux_amd64.tar.gz"
    if ! echo "$FRP_SHA256  $work/frp.tar.gz" | sha256sum -c --status; then
      rm -rf "$work"
      echo "[frp] REFUSING: download does not match the pinned sha256 for v$FRP_VERSION" >&2
      exit 1
    fi
    tar xzf "$work/frp.tar.gz" -C "$dir" --strip-components=1
    rm -rf "$work"
  fi
}

relay_firewall() {
  command -v ufw >/dev/null || { echo "[relay] no ufw here; open the ports in this host's own firewall" >&2; return 0; }
  local want="$PUBLIC_BASE:$PUBLIC_END/udp" old
  [ "$N_HLTV" -gt 1 ] || want="$PUBLIC_BASE/udp"
  ufw allow "$CTRL_PORT/tcp" comment 'frp control (KTP LAN HLTV relay)' >/dev/null
  ufw allow "$want" comment "$HLTV_RULE_COMMENT" >/dev/null
  if [ "$WEB_LOCAL" != 0 ]; then
    ufw allow "$WEB_PUBLIC/tcp" comment 'KTP LAN HUD overlay public via frp' >/dev/null
  fi
  # Only after the new range is open, so a re-run never leaves viewers shut out.
  for old in $(ufw show added | awk -v c="$HLTV_RULE_COMMENT" 'index($0, c) && $2 == "allow" {print $3}'); do
    [ "$old" = "$want" ] && continue
    ufw delete allow "$old" >/dev/null
    echo "[relay] removed the superseded firewall rule $old"
  done
}

case "$MODE" in
  relay)
    FRP_DIR="${FRP_DIR:-/opt/frp}"
    frp_install "$FRP_DIR"
    [ -f "$FRP_DIR/token" ] || openssl rand -hex 20 > "$FRP_DIR/token"
    chmod 600 "$FRP_DIR/token"
    TOKEN="$(cat "$FRP_DIR/token")"
    ALLOW="{ start = $PUBLIC_BASE, end = $PUBLIC_END }"
    [ "$WEB_LOCAL" != 0 ] && ALLOW="$ALLOW, { single = $WEB_PUBLIC }"
    ( umask 077; cat > "$FRP_DIR/frps.toml" <<EOF
bindPort = $CTRL_PORT
auth.method = "token"
auth.token = "$TOKEN"
allowPorts = [ $ALLOW ]
EOF
    )
    chmod 600 "$FRP_DIR/frps.toml"
    cat > "$SYSTEMD_DIR/frps.service" <<UNIT
[Unit]
Description=frp server (KTP LAN HLTV relay)
After=network.target
[Service]
Type=simple
ExecStart=$FRP_DIR/frps -c $FRP_DIR/frps.toml
Restart=on-failure
RestartSec=5
[Install]
WantedBy=multi-user.target
UNIT
    systemctl daemon-reload; systemctl enable --now frps >/dev/null 2>&1; systemctl restart frps
    relay_firewall
    RHOST=$(hostname -I | awk '{print $1}')
    echo ""
    echo "[relay] frps active on :$CTRL_PORT — public HLTV ports $PUBLIC_BASE-$PUBLIC_END/udp$([ "$WEB_LOCAL" != 0 ] && echo ", overlay $WEB_PUBLIC/tcp")"
    echo "[relay] token is in $FRP_DIR/token (root-only); copy it to the LAN box out of band"
    echo "[relay] now on the LAN box run:"
    echo "        sudo RELAY_HOST=<this-host-public-ip> TUNNEL_TOKEN=<token> bash lan-hltv-tunnel.sh client"
    ;;

  client)
    : "${RELAY_HOST:?set RELAY_HOST=<relay public ip>}"
    : "${TUNNEL_TOKEN:?set TUNNEL_TOKEN=<contents of the relay token file>}"
    FRP_DIR="${FRP_DIR:-/srv/ktpdata/frp}"
    frp_install "$FRP_DIR"
    ( umask 077
    {
      echo "serverAddr = \"$RELAY_HOST\""
      echo "serverPort = $CTRL_PORT"
      echo "auth.method = \"token\""
      echo "auth.token = \"$TUNNEL_TOKEN\""
      i=0
      for p in $HLTV_PORTS; do
        printf '\n[[proxies]]\nname = "hltv-%s"\ntype = "udp"\nlocalIP = "127.0.0.1"\nlocalPort = %s\nremotePort = %s\n' "$p" "$p" "$((PUBLIC_BASE+i))"
        i=$((i+1))
      done
      # web overlay as TCP (single-origin nginx :8080 → public port); WebSocket/socket.io passes through TCP fine
      if [ "$WEB_LOCAL" != 0 ]; then
        printf '\n[[proxies]]\nname = "hud-overlay"\ntype = "tcp"\nlocalIP = "127.0.0.1"\nlocalPort = %s\nremotePort = %s\n' "$WEB_LOCAL" "$WEB_PUBLIC"
      fi
    } > "$FRP_DIR/frpc.toml"
    )
    chmod 600 "$FRP_DIR/frpc.toml"
    chown -R "$GAMEUSER:$GAMEUSER" "$FRP_DIR"
    cat > "$SYSTEMD_DIR/frpc.service" <<UNIT
[Unit]
Description=frp client (KTP LAN HLTV relay to $RELAY_HOST)
After=network.target
[Service]
Type=simple
User=$GAMEUSER
ExecStart=$FRP_DIR/frpc -c $FRP_DIR/frpc.toml
Restart=on-failure
RestartSec=5
[Install]
WantedBy=multi-user.target
UNIT
    systemctl daemon-reload; systemctl enable --now frpc >/dev/null 2>&1; systemctl restart frpc
    sleep 3
    echo "[client] frpc: $(systemctl is-active frpc) — HLTV $HLTV_PORTS -> $RELAY_HOST:$PUBLIC_BASE-$PUBLIC_END"
    echo "[client] the relay must allow $N_HLTV HLTV ports; if it was set up for fewer, re-run relay mode with NUM_INSTANCES=$N_HLTV"
    echo "[client] viewers spectate with:  connect $RELAY_HOST:$PUBLIC_BASE   (LAN 1; +1 per instance)"
    [ "$WEB_LOCAL" != 0 ] && echo "[client] remote OBS/overlay:      http://$RELAY_HOST:$WEB_PUBLIC/screen?server=KTP%20LAN%201"
    ;;

  *)
    echo "usage: $0 relay        (on the public relay host — writes the token file)"
    echo "       RELAY_HOST=.. TUNNEL_TOKEN=.. $0 client   (on the LAN box)"
    exit 1 ;;
esac
