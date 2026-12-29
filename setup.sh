#!/bin/bash
# Makes this Linux computer the gateway of your home, and shows on a dashboard who uses how much internet, and for what.
#   sudo ./setup.sh           install; run it again after a "git pull" to update, or to change an answer
#   sudo ./setup.sh check     say what was found and what is missing; changes nothing
#   sudo ./setup.sh remove    take it off again (what was recorded stays, and it says where)
# Add --yes to take every suggestion without asking. Nothing at home changes yet: that is what whole-house.sh is for.
set -euo pipefail
CONFIG=/etc/homenet.conf; LIB=/usr/local/lib/homenet; PORT=8099; HERE=$(dirname "$(readlink -f "$0")")
SYSCTL=/etc/sysctl.d/90-homenet.conf; UNITS=/etc/systemd/system
KEYS='LAN_CARD WIFI_CARD LAN_NET SERVER_IP ROUTER_IP DHCP_FIRST DHCP_LAST'
say() { printf '%s\n' "$@"; }
stop() { say "$@" >&2; exit 1; }

# The network this computer is on now: the cable with the way out, the router behind it, and Wi-Fi on the same network
find_network() { python3 -I - <<'EOF'
import ipaddress, json, os, subprocess
def ip(*a): return json.loads(subprocess.run(["ip", "-j", "-4", *a], capture_output=True, text=True, check=True).stdout or "[]")
def wifi(card): return os.path.isdir(f"/sys/class/net/{card}/wireless")
cards = {c["ifname"]: [a for a in c.get("addr_info", []) if a.get("family") == "inet"] for c in ip("addr")}
for route in sorted(ip("route", "show", "default"), key=lambda r: r.get("metric", 0)):
    card, router = route.get("dev", ""), route.get("gateway")
    if not router or wifi(card): continue
    for a in cards.get(card, []):
        net = ipaddress.ip_network(f"{a['local']}/{a['prefixlen']}", strict=False)
        if ipaddress.ip_address(router) not in net: continue
        air = next((c for c, have in cards.items() if wifi(c) and any(ipaddress.ip_address(x["local"]) in net for x in have)), "")
        first, last = (net[100], net[199]) if net.num_addresses >= 256 else ("", "")
        print(f"LAN_CARD={card}\nWIFI_CARD={air}\nLAN_NET={net}\nSERVER_IP={a['local']}\nROUTER_IP={router}\nDHCP_FIRST={first}\nDHCP_LAST={last}")
        raise SystemExit
EOF
}
# Prints what is wrong with the settings; nothing if they fit together
wrong() { python3 -I - "$@" <<'EOF'
import ipaddress, os, sys
card, wifi, net, *four = sys.argv[1:]
def end(t): print(t); raise SystemExit
if not card or not os.path.isdir(f"/sys/class/net/{card}"): end("This computer has no network card of that name.")
if wifi and not os.path.isdir(f"/sys/class/net/{wifi}"): end("This computer has no Wi-Fi card of that name.")
try: net = ipaddress.ip_network(net); server, router, first, last = map(ipaddress.ip_address, four)
except ValueError as e: end(f"An address is not right: {e}")
if net.version != 4 or net.prefixlen > 28: end("The home network must be an IPv4 network of at least 16 addresses.")
for what, a in (("this computer", server), ("the router", router), ("the first address to hand out", first), ("the last address to hand out", last)):
    if a not in net or a in (net[0], net[-1]): end(f"The address of {what} ({a}) does not belong to the home network {net}.")
if server == router: end("This computer and the router have the same address.")
if first > last: end("The first address to hand out comes after the last one.")
if first <= router <= last: end("The router's own address is among the addresses to hand out. Choose others.")
EOF
}
settings() { wrong "$LAN_CARD" "$WIFI_CARD" "$LAN_NET" "$SERVER_IP" "$ROUTER_IP" "$DHCP_FIRST" "$DHCP_LAST"; }
ask() { local v; read -r -p "  $2${!1:+ [${!1}]}: " v; [ -z "$v" ] || printf -v "$1" %s "$v"; }
load() { # first what was found, then what was chosen earlier
  local k v; for k in $KEYS LOCAL_SITES; do printf -v "$k" %s ''; done
  while IFS='=' read -r k v; do [[ " $KEYS " != *" $k "* ]] || printf -v "$k" %s "$v"; done < <(find_network)
  if [ -f $CONFIG ]; then . $CONFIG; fi
}
show() {
  say "  Network card (cable):        ${LAN_CARD:-not found}" "  Wi-Fi card, as a backup:     ${WIFI_CARD:-none}" "  Home network:                ${LAN_NET:-?}" \
      "  This computer:               ${SERVER_IP:-?}" "  Router:                      ${ROUTER_IP:-?}" "  Addresses to hand out:       ${DHCP_FIRST:-?} to ${DHCP_LAST:-?}"
}
missing() { # the packages that are not there yet
  local x; for x in nft:nftables dnsmasq:dnsmasq-base dig:bind9-dnsutils ip:iproute2 tc:iproute2; do command -v "${x%%:*}" >/dev/null || echo "${x#*:}"; done
  /usr/bin/python3 -c 'import cryptography' 2>/dev/null || echo python3-cryptography
  [ -e /usr/share/zoneinfo/UTC ] || echo tzdata
}
warnings() {
  if [ -n "$LAN_CARD" ] && ip -6 route show default dev "$LAN_CARD" 2>/dev/null | grep -q .; then
    say '' 'NOTE: your line also has IPv6. Devices that use it go around this computer, so that part is not counted, limited or' 'blocked. Turn IPv6 off on the router (often under LAN or Internet).'; fi
  if command -v ufw >/dev/null && ufw status 2>/dev/null | grep -q '^Status: active'; then
    say '' 'NOTE: the firewall ufw is on. Devices need these to get through:' "  sudo ufw allow in on $LAN_CARD to any port 67 proto udp" "  sudo ufw allow in on $LAN_CARD to any port 53" "  sudo ufw route allow in on $LAN_CARD out on $LAN_CARD"; fi
}

[ "$(id -u)" = 0 ] || stop 'Run it with sudo.'
YES=no; WHAT=install; for a in "$@"; do case "$a" in --yes) YES=yes ;; install|check|remove) WHAT=$a ;; *) grep '^#  ' "$0"; exit 1 ;; esac; done
[ -t 0 ] || YES=yes
case $WHAT in
check)
  load; show; W=$(settings); [ -z "$W" ] || say '' "TO FIX: $W"
  M=$(missing | sort -u | xargs); say '' "Packages to install: ${M:-none}"
  if ! command -v tailscale >/dev/null; then say 'Tailscale: not installed'; elif ! tailscale ip -4 >/dev/null 2>&1; then say 'Tailscale: not signed in'; else say 'Tailscale: ready'; fi
  command -v netplan >/dev/null || say 'Netplan: not here, so you must give this computer a fixed address yourself'
  warnings ;;

install)
  command -v tailscale >/dev/null || stop 'Tailscale is missing. The dashboard has no password of its own: only your own devices on Tailscale can open it.' \
    'Install it first (https://tailscale.com/download/linux), then run: sudo tailscale up'
  IP=$(tailscale ip -4 2>/dev/null | head -1 || true); [ -n "$IP" ] || stop 'Tailscale is not signed in yet. Run: sudo tailscale up'
  load; say 'Your network:'; show
  if [ $YES = no ]; then
    say '' 'Press Enter to keep an answer, or type another one.'
    ask LAN_CARD 'Network card (cable)'; ask WIFI_CARD 'Wi-Fi card, none if there is none'; [ "$WIFI_CARD" != none ] || WIFI_CARD=
    ask LAN_NET 'Home network'; ask SERVER_IP 'Address of this computer, which it will keep'; ask ROUTER_IP 'Address of the router'
    ask DHCP_FIRST 'First address to hand out to devices'; ask DHCP_LAST 'Last address to hand out'
  fi
  W=$(settings); [ -z "$W" ] || stop '' "$W" 'Nothing was changed.'
  M=$(missing | sort -u | xargs); if [ -n "$M" ]; then say '' "Installing: $M"; apt-get update -qq; DEBIAN_FRONTEND=noninteractive apt-get install -y -qq $M >/dev/null; fi
  NAME=$(tailscale status --json | python3 -c 'import json,sys; print(json.load(sys.stdin)["Self"]["DNSName"].rstrip("."))')
  systemctl stop homenet-dashboard homenet-traffic 2>/dev/null || true
  if ss -ltnH "sport = :$PORT" | grep -q .; then stop "Something else already uses port $PORT. Nothing was changed."; fi
  { say '# Written by setup.sh. Run it again to change something here, then: sudo ./whole-house.sh on'; for k in $KEYS; do echo "$k=${!k}"; done; echo "LOCAL_SITES=\"${LOCAL_SITES}\""; } > $CONFIG.new
  chmod 644 $CONFIG.new; mv $CONFIG.new $CONFIG

  # ---- the gateway: passes on what devices send, and brings the answers back
  install -d $LIB; IF=$LAN_CARD
  cat > $LIB/gateway.nft <<EOF
table ip homenet {
  chain nat {
    type nat hook postrouting priority 100; policy accept;
    iifname "$IF" oifname "$IF" ip saddr $LAN_NET ip daddr != $LAN_NET masquerade
  }
}
EOF
  cat > $SYSCTL <<EOF
net.ipv4.ip_forward = 1
# Do not tell devices to skip this computer and use the router directly
net.ipv4.conf.all.send_redirects = 0
net.ipv4.conf.default.send_redirects = 0
net.ipv4.conf.$IF.send_redirects = 0
# Cable and Wi-Fi can be on the same network. Each card may answer only for its own address, or devices
# reach the cable's address through the slower Wi-Fi and are not counted.
net.ipv4.conf.all.arp_ignore = 1
net.ipv4.conf.all.arp_announce = 2
EOF
  cat > $LIB/gateway-up.sh <<EOF
#!/bin/bash
set -e
sysctl -q -p $SYSCTL
nft delete table ip homenet 2>/dev/null || true
nft -f $LIB/gateway.nft
# Docker and some firewalls refuse to pass anything on; allow only from the cable back to the cable
command -v iptables >/dev/null || exit 0
C=DOCKER-USER; iptables -n -L \$C >/dev/null 2>&1 || C=FORWARD
iptables -C \$C -i $IF -o $IF -j ACCEPT 2>/dev/null || iptables -I \$C -i $IF -o $IF -j ACCEPT
EOF
  cat > $LIB/gateway-down.sh <<EOF
#!/bin/bash
nft delete table ip homenet 2>/dev/null
for C in DOCKER-USER FORWARD; do iptables -D \$C -i $IF -o $IF -j ACCEPT 2>/dev/null; done
exit 0
EOF
  chmod 755 $LIB/gateway-*.sh; nft -c -f $LIB/gateway.nft
  cat > $UNITS/homenet-gateway.service <<EOF
[Unit]
Description=Pass on the internet traffic of the devices at home
After=network-online.target docker.service
Wants=network-online.target
[Service]
Type=oneshot
RemainAfterExit=yes
ExecStart=$LIB/gateway-up.sh
ExecStop=$LIB/gateway-down.sh
[Install]
WantedBy=multi-user.target
EOF

  # ---- the recorder and the dashboard
  (cd "$HERE/server"; install -m 644 collector.py web.py apps.py stats.py limits.py index.html $LIB/)
  if [ -e $UNITS/homenet-family.service ]; then install -m 644 "$HERE/server/family-dns.py" $LIB/; systemctl restart homenet-family; fi
  modprobe -a sch_htb sch_fq_codel 2>/dev/null || say 'Limits may not work: this kernel does not offer the part that slows traffic down.'
  cat > $UNITS/homenet-traffic.service <<EOF
[Unit]
Description=Record internet use per device and app
After=homenet-gateway.service
Wants=homenet-gateway.service
[Service]
EnvironmentFile=$CONFIG
ExecStart=/usr/bin/python3 $LIB/collector.py
ExecStopPost=-/usr/sbin/nft delete table ip zflow
Restart=always
RestartSec=5
StateDirectory=homenet
CapabilityBoundingSet=CAP_NET_ADMIN CAP_NET_RAW
NoNewPrivileges=yes
ProtectSystem=strict
ProtectHome=yes
PrivateTmp=yes
[Install]
WantedBy=multi-user.target
EOF
  cat > $UNITS/homenet-dashboard.service <<EOF
[Unit]
Description=Home internet dashboard (only over Tailscale)
After=tailscaled.service homenet-traffic.service
[Service]
EnvironmentFile=$CONFIG
ExecStart=/usr/bin/python3 $LIB/web.py $IP $PORT $NAME
Restart=always
RestartSec=10
DynamicUser=yes
# only to use port 80, for forwarding the short name
AmbientCapabilities=CAP_NET_BIND_SERVICE
CapabilityBoundingSet=CAP_NET_BIND_SERVICE
StateDirectory=homenet-dashboard
ProtectHome=yes
NoNewPrivileges=yes
[Install]
WantedBy=multi-user.target
EOF
  systemctl daemon-reload
  systemctl enable homenet-gateway homenet-traffic homenet-dashboard >/dev/null 2>&1
  systemctl restart homenet-gateway; systemctl restart homenet-traffic homenet-dashboard
  answers() { python3 -I -c 'import sys, urllib.request; urllib.request.build_opener(urllib.request.ProxyHandler({})).open(sys.argv[1], timeout=3).read()' "http://$IP:$PORT/" 2>/dev/null; }
  UP=no; sleep 2; for _ in $(seq 1 30); do if answers; then UP=yes; break; fi; sleep 1; done
  for u in gateway traffic dashboard; do systemctl is-active --quiet homenet-$u || { journalctl -u homenet-$u -n 15 --no-pager; stop "INSTALL FAILED: homenet-$u does not run."; }; done
  [ $UP = yes ] || { journalctl -u homenet-dashboard -n 15 --no-pager; stop 'INSTALL FAILED: the dashboard does not answer.'; }
  timeout 20 tailscale serve --bg --http=80 "http://$IP:$PORT" >/dev/null 2>&1 || say "The short name could not be set up, so use the long address."
  warnings
  say '' "DASHBOARD READY: http://${NAME%%.*}/  (or http://$IP:$PORT)" 'It shows only this computer for now. To bring in every device at home: sudo ./whole-house.sh on' ;;

remove)
  [ ! -e $UNITS/homenet-dhcp.service ] || stop 'This computer still hands out the addresses at home. Turn DHCP on again on the router, then run: sudo ./whole-house.sh off'
  [ ! -e $UNITS/homenet-router.service ] || stop 'The router guard is still installed. Remove it first: sudo router-guard/install.sh remove'
  tailscale serve --http=80 off >/dev/null 2>&1 || true
  systemctl disable --now homenet-dashboard homenet-traffic homenet-gateway 2>/dev/null || true
  nft delete table ip zlimit 2>/dev/null || true
  if [ -f $CONFIG ]; then . $CONFIG
    if tc qdisc show dev "$LAN_CARD" 2>/dev/null | grep -q 'qdisc htb 10: root'; then tc qdisc del dev "$LAN_CARD" root; fi
    sysctl -q -w "net.ipv4.conf.$LAN_CARD.send_redirects=1" || true
  fi
  # ip_forward stays on: Docker may need it. A restart decides it anew.
  sysctl -q -w net.ipv4.conf.all.send_redirects=1 net.ipv4.conf.default.send_redirects=1 net.ipv4.conf.all.arp_ignore=0 net.ipv4.conf.all.arp_announce=0 || true
  rm -f $UNITS/homenet-{gateway,traffic,dashboard}.service $SYSCTL $CONFIG; rm -rf $LIB; systemctl daemon-reload
  say 'REMOVED. What was recorded is still in /var/lib/homenet and /var/lib/private/homenet-dashboard. To delete that too:' \
      '  sudo rm -r /var/lib/homenet /var/lib/private/homenet-dashboard /var/lib/homenet-dashboard' ;;
esac
