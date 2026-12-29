#!/bin/bash
# Makes this computer hand out the addresses at home, so that every device goes through it. Run setup.sh first.
#   on:     sudo ./whole-house.sh on              (then turn DHCP off on the router)
#   off:    sudo ./whole-house.sh off             (turn DHCP on again on the router FIRST)
#   check:  sudo ./whole-house.sh check           (shows who hands out addresses now)
#   family: sudo ./whole-house.sh family on|off   (adult sites blocked for every device, or not)
#   block:  sudo ./whole-house.sh block reddit    (closed for every device; an app as the dashboard names it, or a website)
#   allow:  sudo ./whole-house.sh allow reddit    (open again)
#   test:   ./whole-house.sh test                 (checks the settings, changes nothing)
set -euo pipefail
CONFIG=/etc/homenet.conf; [ -f $CONFIG ] || { echo 'Run setup.sh first.'; exit 1; }; . $CONFIG
HERE=$(dirname "$(readlink -f "$0")"); IF=$LAN_CARD; WIFI=${WIFI_CARD:-}; IP=$SERVER_IP; ROUTER=$ROUTER_IP; BITS=${LAN_NET#*/}
CONF=/etc/homenet-dhcp.conf; PLAN=/etc/netplan/90-homenet-fixed-address.yaml; UNIT=/etc/systemd/system/homenet-dhcp.service
# "on" or "off" once adult blocking has been used; from then on devices ask the server for names, so "off" breaks nothing
FAMILY=/etc/homenet-family; FILTER="1.1.1.3 1.0.0.3"
BLOCKED=/etc/homenet-blocked                       # websites that are closed for every device, one on each line
# On some lines plain DNS to outside services goes silent for seconds at a time, while web connections go on.
# So every lookup goes both ways at once: over HTTPS through this helper, and plain. The first answer wins.
HELPER=/usr/local/lib/homenet/family-dns.py; HUNIT=/etc/systemd/system/homenet-family.service; HPORT=5053
# Optional, in homenet.conf: websites with servers inside your provider, which only the provider's own DNS gives out.
# They are looked up at the router instead of at the filter. docs/details.md has an example.
NEAR=${LOCAL_SITES:-}

# How names are looked up. Nothing that is looked up is written down.
names() {
  case "$(cat "$FAMILY" 2>/dev/null || true)" in
  on) echo '# Adult sites are blocked by Cloudflare Family, which also turns on Google SafeSearch'
      echo "server=127.0.0.1#$HPORT"; for x in $FILTER; do echo "server=$x"; done; echo all-servers
      for x in $NEAR; do grep -qxF "$x" "$BLOCKED" 2>/dev/null || echo "server=/$x/$ROUTER"; done
      echo '# Firefox: use this DNS instead of its own'; echo 'server=/use-application-dns.net/' ;;
  off) echo "server=$ROUTER" ;;
  *) echo '# Addresses only, no DNS server'; echo port=0; echo "dhcp-option=option:dns-server,$ROUTER"; return ;;
  esac
  printf '%s\n' port=53 no-resolv no-hosts except-interface=lo domain-needed bogus-priv cache-size=10000 dns-forward-max=500 \
    "dhcp-option=option:dns-server,$IP" "dhcp-option=tag:self,option:dns-server,$ROUTER"
  if [ -s "$BLOCKED" ]; then echo '# Closed for every device'; sed 's|.*|address=/&/#|' "$BLOCKED"; fi
}
own_wifi() {
  [ -n "$WIFI" ] || return 0
  echo "# The server's own Wi-Fi is its backup: it must keep using the router directly"
  echo "dhcp-host=$(cat "/sys/class/net/$WIFI/address"),set:self"; echo "dhcp-option=tag:self,option:router,$ROUTER"
}
conf() { names; cat <<EOF
interface=$IF
bind-dynamic
dhcp-authoritative
# Needed by some devices behind the Wi-Fi extender
dhcp-broadcast
# Addresses outside this range stay free for devices with a fixed address
dhcp-range=$DHCP_FIRST,$DHCP_LAST,2h
dhcp-option=option:router,$IP
$(own_wifi)
dhcp-leasefile=/var/lib/misc/dnsmasq.leases
EOF
}
plan() { cat <<EOF
network:
  version: 2
  ethernets:
    $1:
      dhcp4: false
      addresses: [$IP/$BITS]
      routes:
        - {to: default, via: $ROUTER, metric: 100}
      nameservers: {addresses: [$ROUTER]}
EOF
}
# The name netplan has for the cable; empty if something else looks after the network
plan_id() { networkctl status "$IF" --no-pager 2>/dev/null | sed -n 's/.*Network File: .*10-netplan-\(.*\)\.network.*/\1/p' | head -1; }
fixed() { ip -4 -o addr show "$IF" | grep "inet $IP/" | grep -qv dynamic; }
online() {
  for _ in $(seq 1 15); do
    fixed && ip route get 1.1.1.1 | grep -q "dev $IF" && ping -c1 -W2 -I $IF 1.1.1.1 >/dev/null 2>&1 && return 0
    sleep 2
  done; return 1
}

# Asks for an address like a phone would, over the server's Wi-Fi, and prints who offers one.
# Over the cable only the router can be heard, never this computer itself.
# Nothing is taken: an offer that is not accepted simply lapses.
probe() { python3 - "${1:-${WIFI:-$IF}}" "${2:-4}" <<'EOF'
import os, socket, struct, sys, time
card, tries = sys.argv[1], int(sys.argv[2])
s = socket.socket(socket.AF_PACKET, socket.SOCK_RAW, socket.htons(0x0800)); s.bind((card, 0x0800)); s.settimeout(1)
src, who, xid = s.getsockname()[4], b"\x02" + os.urandom(5), os.urandom(4)
def total(b):
    n = sum(struct.unpack(f">{len(b)//2}H", b))
    while n >> 16: n = (n & 65535) + (n >> 16)
    return ~n & 65535
dhcp = struct.pack(">4B4s2H16s16s", 1, 1, 6, 0, xid, 0, 0x8000, b"", who) + bytes(192) + bytes.fromhex("63825363350101370401030633ff")
udp = struct.pack(">4H", 68, 67, 8 + len(dhcp), 0) + dhcp
ip = lambda c: struct.pack(">2B3H2BH4s4s", 0x45, 0, 20 + len(udp), 1, 0, 64, 17, c, bytes(4), b"\xff" * 4)
frame = b"\xff" * 6 + src + b"\x08\x00" + ip(total(ip(0))) + udp
seen = {}
for _ in range(tries):
    s.send(frame); end = time.time() + 5
    while time.time() < end:
        try: b = s.recv(2000)[14:]
        except TimeoutError: continue
        h = (b[0] & 15) * 4
        if b[9] != 17 or b[h:h+4] != b"\0\x43\0\x44" or b[h+12:h+16] != xid: continue
        o, d = b[h+8+240:], {}
        while o and o[0] != 255:
            if o[0] == 0: o = o[1:]; continue
            d[o[0]] = o[2:2+o[1]]; o = o[2+o[1]:]
        a = socket.inet_ntoa
        if 54 in d: seen[a(d[54])] = f"offers {a(b[h+24:h+28])}, internet through {a(d[3][:4]) if 3 in d else '?'}"
    if seen: break
for k, v in seen.items(): print(k, v)
EOF
}

lookup() { dig +short +time=2 +tries=3 -p "${3:-53}" "@$1" "$2" A 2>/dev/null | grep -E '^[0-9.]+$' | head -1; }
restart() { conf > "$CONF"; dnsmasq --test -C "$CONF" 2>/dev/null && systemctl restart homenet-dhcp && sleep 2 && systemctl is-active --quiet homenet-dhcp; }
# The HTTPS route to the filter: "helper on <test name>" succeeds only if it really blocks
helper() {
  if [ "$1" = on ]; then
    install -D -m 644 "$HERE/server/family-dns.py" "$HELPER"
    cat > "$HUNIT" <<EOF
[Unit]
Description=Pass name lookups to the family filter over HTTPS
After=network-online.target
Wants=network-online.target
[Service]
ExecStart=/usr/bin/python3 $HELPER
Restart=always
RestartSec=2
DynamicUser=yes
NoNewPrivileges=yes
ProtectSystem=strict
ProtectHome=yes
PrivateTmp=yes
CapabilityBoundingSet=
MemoryMax=300M
[Install]
WantedBy=multi-user.target
EOF
    systemctl daemon-reload; systemctl enable homenet-family >/dev/null 2>&1; systemctl restart homenet-family
    for _ in 1 2 3 4 5; do [ "$(lookup 127.0.0.1 "$2" $HPORT)" = 0.0.0.0 ] && return 0; sleep 1; done; return 1
  fi
  systemctl disable --now homenet-family >/dev/null 2>&1 || true; rm -f "$HELPER" "$HUNIT"; systemctl daemon-reload
}
# Changes the blocking, checks it, and goes back to how it was if anything is wrong.
# The test address belongs to Cloudflare and exists only to check that blocking works.
family() {
  local t=nudity.testcategory.com old; old=$(cat "$FAMILY" 2>/dev/null || true)
  systemctl is-active --quiet homenet-dhcp || { echo 'The server does not hand out addresses; nothing changed.'; return 1; }
  if [ "$1" = on ]; then
    helper on $t || { [ "$old" = on ] || helper off; echo 'The filter does not answer properly right now; nothing changed.'; return 1; }
  elif [ -z "$old" ]; then echo 'Adult blocking was never on; nothing changed.'; return 0; fi
  echo "$1" > "$FAMILY"
  local blocked=no; if restart; then
    for _ in $(seq 1 10); do [ -n "$(lookup $IP www.google.com)" ] && break; sleep 1; done     # until it has started
    [ "$(lookup $IP $t)" = 0.0.0.0 ] && blocked=yes
    if [ $blocked = "$([ "$1" = on ] && echo yes || echo no)" ] && [ -n "$(lookup $IP www.google.com)" ] && [ -n "$(lookup $IP web.whatsapp.com)" ]; then
      [ "$1" = on ] || { helper off; echo 'ADULT BLOCKING OFF.'; return 0; }
      # The router also offers itself for name lookups over IPv6, and devices may prefer it
      local six; six=$(ip -6 neigh show dev "$IF" 2>/dev/null | awk '$NF=="router" || /router/ {print $1; exit}'); six=$(lookup "${six:-fe80::1}%$IF" $t) || true
      if [ -n "$six" ] && [ "$six" != 0.0.0.0 ]; then echo 'ONE GAP LEFT: the router still answers name lookups over IPv6, without blocking. Turn off its IPv6 address service (DHCPv6), or IPv6 as a whole.'; fi
      echo 'ADULT BLOCKING READY. Devices pick it up within an hour, or when they reconnect.'; return 0
    fi
  fi
  if [ -n "$old" ]; then echo "$old" > "$FAMILY"; else rm -f "$FAMILY"; fi
  restart || true; [ "$old" = on ] || helper off
  echo 'ADULT BLOCKING FAILED: the test did not pass, so everything is back to how it was.'; return 1
}

# The websites of an app, by the name it has on the dashboard, or the website itself
sites_of() { python3 -I -B - "$HERE/server" "$1" <<'EOF'
import re, sys; sys.path.insert(0, sys.argv[1]); from apps import CATALOG
want = sys.argv[2].lower().strip()
for apps in CATALOG.values():
    for app, sites in apps.items():
        if app.lower() == want: print(*sites.split(), sep="\n"); sys.exit()
if not re.fullmatch(r"([a-z0-9-]{1,63}\.)+[a-z]{2,}", want): sys.exit(1)
print(want)
EOF
}
# Closes or opens an app or website for every device, checks it, and goes back to how it was if anything is wrong.
closing() {
  local sites old x good=no t=nudity.testcategory.com
  systemctl is-active --quiet homenet-dhcp && [ -s "$FAMILY" ] || { echo 'Devices do not ask the server for names; nothing changed.'; return 1; }
  sites=$(sites_of "$2") || { echo "Unknown: $2. Give an app as the dashboard names it, or a website such as example.com. Nothing changed."; return 1; }
  old=$(cat "$BLOCKED" 2>/dev/null || true)
  { if [ "$1" = block ]; then printf '%s\n' "$old" "$sites"; else grep -vxF "$sites" <<<"$old" || true; fi; } | sed '/^$/d' | sort -u > "$BLOCKED.new"
  chmod 644 "$BLOCKED.new"; mv "$BLOCKED.new" "$BLOCKED"
  if restart; then
    for _ in $(seq 1 10); do [ -n "$(lookup $IP www.google.com)" ] && { good=yes; break; }; sleep 1; done
    for x in $sites; do
      if [ "$1" = block ]; then [ "$(lookup $IP "$x")" = 0.0.0.0 ] || good=no; else [ "$(lookup $IP "$x")" != 0.0.0.0 ] || good=no; fi
    done
    [ "$(cat "$FAMILY")" != on ] || [ "$(lookup $IP $t)" = 0.0.0.0 ] || good=no        # adult blocking must still work
  fi
  if [ $good = yes ]; then
    [ -s "$BLOCKED" ] || rm -f "$BLOCKED"
    if [ "$1" = block ]; then echo "BLOCKED: $2, for every device ($(echo $sites)). What is open now can go on for some minutes."; else echo "ALLOWED AGAIN: $2."; fi; return 0
  fi
  if [ -n "$old" ]; then echo "$old" > "$BLOCKED"; else rm -f "$BLOCKED"; fi
  restart || true; echo 'IT FAILED: the test did not pass, so everything is back to how it was.'; return 1
}

# Says READY only if a device on Wi-Fi was really offered an address by the server.
# Otherwise the service stays on (it does no harm next to the router) and the exit code is 3.
verdict() {
  [ -z "$1" ] || echo "$1"
  if [ -z "$WIFI" ]; then
    echo "WHOLE HOUSE ON, but only your phone can prove it: this computer has no Wi-Fi of its own to try with."
    ! grep -q "^$ROUTER " <<<"$1" || echo 'The router still hands out addresses too. Turn its DHCP off.'
    echo "Then turn the Wi-Fi on a phone off and on. Its details must show $IP as the gateway (router)."; return 0
  fi
  if grep -q "^$IP .*through $IP" <<<"$1"; then echo 'WHOLE HOUSE READY. Next: turn DHCP off on the router.'; return 0; fi
  if grep -q "^$ROUTER " <<<"$1"; then echo 'NOT PROVEN YET: this computer is ready, but the router answers Wi-Fi devices itself.'
  else echo 'NOT PROVEN YET: this computer is ready, but nobody answered on Wi-Fi.'; fi
  echo 'Do not leave DHCP off on the router until this test passes.'; return 3
}

case "${1:-}" in
conf) conf ;;
probe) probe "${2:-}" "${3:-}" ;;
check)
  [ "$(id -u)" = 0 ] || { echo 'Run with sudo.'; exit 1; }
  R=$(probe '' 3); echo "${R:-Nobody answered.}"
  if grep -q "^$ROUTER " <<<"$R"; then echo 'The router still hands out addresses too. Turn its DHCP off.'
  elif grep -q "^$IP " <<<"$R"; then echo 'Good: only the server hands out addresses.'
  elif [ -z "$WIFI" ]; then echo 'Good: the router is silent.'; fi ;;
family) [ "$(id -u)" = 0 ] || { echo 'Run with sudo.'; exit 1; }
  case "${2:-}" in on|off) family "$2" ;; *) echo 'Use: family on, or family off'; exit 1 ;; esac ;;
block|allow) [ "$(id -u)" = 0 ] || { echo 'Run with sudo.'; exit 1; }
  [ $# = 2 ] || { echo "Use: $1 reddit, or $1 example.com"; exit 1; }; closing "$1" "$2" ;;
test) T=$(mktemp); conf > "$T"; /usr/sbin/dnsmasq --test -C "$T"; rm -f "$T" ;;
on)
  [ "$(id -u)" = 0 ] || { echo 'Run with sudo.'; exit 1; }
  systemctl is-active --quiet homenet-gateway || { echo 'The gateway is not running.'; exit 1; }
  conf > "$CONF"; dnsmasq --test -C "$CONF" 2>/dev/null || { echo 'Address settings are wrong; nothing changed.'; exit 1; }
  if ss -lnuH 'sport = :67' | grep -v dnsmasq | grep -q . && ! systemctl is-active --quiet homenet-dhcp; then echo 'Another address server already runs here; nothing changed.'; exit 1; fi
  if fixed; then echo "The cable already has the fixed address $IP."
  else
    ID=$(plan_id)
    [ -n "$ID" ] || { echo "Netplan does not look after $IF here. Give it the fixed address $IP yourself, then run this again. Nothing changed."; exit 1; }
    echo "Giving this computer the fixed address $IP ..."
    umask 077; plan "$ID" > "$PLAN"; umask 022
    if ! { netplan generate && netplan apply && online; }; then
      echo 'No internet with the fixed address; undoing.'; rm -f "$PLAN"; netplan apply; exit 1
    fi
  fi
  sysctl -q -p /etc/sysctl.d/90-homenet.conf
  cat > "$UNIT" <<EOF
[Unit]
Description=Hand out home network addresses
After=network-online.target homenet-gateway.service
Wants=network-online.target
[Service]
ExecStart=/usr/sbin/dnsmasq -k -C $CONF --user=dnsmasq
Restart=always
RestartSec=5
[Install]
WantedBy=multi-user.target
EOF
  systemctl daemon-reload; systemctl enable homenet-dhcp >/dev/null 2>&1; systemctl restart homenet-dhcp; sleep 3
  if ! systemctl is-active --quiet homenet-dhcp || ! ss -lnuH 'sport = :67' | grep -q .; then
    journalctl -u homenet-dhcp -n 10 --no-pager; systemctl disable --now homenet-dhcp >/dev/null 2>&1 || true
    echo 'WHOLE HOUSE FAILED: address service did not start. The router still does this job.'; exit 1
  fi
  echo 'Asking for an address like a phone would (up to a minute) ...'
  # The network change above restarts the Wi-Fi, so wait for it
  for _ in $(seq 1 20); do [ -n "$WIFI" ] || break; ip -4 -o addr show "$WIFI" 2>/dev/null | grep -q inet && break; sleep 2; done
  R=''; if ip -4 -o addr show "${WIFI:-$IF}" 2>/dev/null | grep -q inet; then R=$(probe '' 4); fi
  verdict "$R" ;;
off)
  [ "$(id -u)" = 0 ] || { echo 'Run with sudo.'; exit 1; }
  systemctl disable --now homenet-dhcp 2>/dev/null || true; helper off
  had=no; [ ! -e "$PLAN" ] || had=yes
  rm -f "$UNIT" "$CONF" "$PLAN" "$FAMILY" "$BLOCKED"; systemctl daemon-reload; [ $had = no ] || netplan apply
  echo 'WHOLE HOUSE OFF. DHCP must be on again on the router; reconnect devices to its Wi-Fi.' ;;
*) grep '^#  ' "$0"; exit 1 ;;
esac
