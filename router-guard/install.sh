#!/bin/bash
# Installs the router guard (guard.py): after a restart of the router it signs in and sets the internet up again if needed.
#   sudo router-guard/install.sh setup    asks for the names and passwords, tests the sign-in, starts it
#   sudo router-guard/install.sh test     signs in and says what it would change; changes nothing
#   sudo router-guard/install.sh remove   takes everything off again, also the passwords
# What it did: journalctl -u homenet-router
set -euo pipefail
LIB=/usr/local/lib/homenet-router; ENV=/etc/homenet-router.env; UNIT=/etc/systemd/system/homenet-router.service; HERE=$(dirname "$(readlink -f "$0")")
[ "$(id -u)" = 0 ] || { echo 'Run with sudo.'; exit 1; }
CONF=/etc/homenet.conf; [ -f $CONF ] || { echo 'Run setup.sh first.'; exit 1; }; . $CONF
SAFE='DynamicUser=yes AmbientCapabilities=CAP_NET_RAW CapabilityBoundingSet=CAP_NET_RAW NoNewPrivileges=yes ProtectSystem=strict ProtectHome=yes PrivateTmp=yes PrivateDevices=yes RestrictAddressFamilies=AF_UNIX|AF_INET|AF_NETLINK|AF_PACKET MemoryMax=80M'
KEYS='ROUTER_USER ROUTER_PASSWORD ROUTER_DEFAULT_USER ROUTER_DEFAULT_PASSWORD INTERNET_USER INTERNET_PASSWORD WIFI_NAME WIFI_PASSWORD ROUTER_MAC'
run() { local a=(); for p in $SAFE; do a+=(-p "${p//|/ }"); done; systemd-run --quiet --wait --pipe --collect -p EnvironmentFile=$CONF -p EnvironmentFile=$ENV "${a[@]}" /usr/bin/python3 -B $LIB/guard.py "$1"; }
save() { # the file systemd turns into environment variables; only root can read it
  local k t; t=$(mktemp /etc/homenet-router.XXXXXX); chmod 600 "$t"
  for k in $KEYS; do printf '%s="%s"\n' "$k" "$(printf %s "${!k}" | sed 's/[\\"`$]/\\&/g')"; done > "$t"; mv "$t" $ENV
}
ask() { # name, question, what Enter gives
  local v; read -r -p "$2${3:+ [$3]}: " v; printf -v "$1" %s "${v:-$3}"
}
secret() { # nothing is shown while typing
  local v old=${!1}; read -r -s -p "$2$([ -n "$old" ] && echo ' [Enter: keep the one I have]' || echo "${3:-}"): " v; echo; printf -v "$1" %s "${v:-$old}"
}
case "${1:-}" in
setup)
  for k in $KEYS; do printf -v "$k" %s ''; done
  if [ -f $ENV ]; then set +u; . $ENV; set -u; fi
  echo; echo 'THE ROUTER (its page at '$ROUTER_IP')'
  ask ROUTER_USER 'User name' "${ROUTER_USER:-admin}"
  secret ROUTER_PASSWORD 'Password you use now'
  echo 'After a reset the router goes back to the name and password on its label (often the last 8 characters of the S/N).'
  ask ROUTER_DEFAULT_USER 'User name on the label' "${ROUTER_DEFAULT_USER:-$ROUTER_USER}"
  secret ROUTER_DEFAULT_PASSWORD 'Password on the label' ' [Enter: the same as above]'
  echo; echo 'THE INTERNET (from your provider)'
  while :; do
    ask INTERNET_USER 'Internet user name, only the number' "$INTERNET_USER"; INTERNET_USER=${INTERNET_USER%%@*}
    [[ $INTERNET_USER =~ ^[0-9]{0,15}$ ]] && break; echo 'The router accepts only digits here, 15 at most.'; INTERNET_USER=
  done
  secret INTERNET_PASSWORD 'Internet password'
  echo; echo 'THE WI-FI (put back only after a reset; Enter to skip)'
  ask WIFI_NAME 'Wi-Fi name' "${WIFI_NAME:-$(networkctl status "${WIFI_CARD:-none}" --no-pager 2>/dev/null | sed -n 's/.*access point: \(.*\) (.*/\1/pI' | head -1)}"
  secret WIFI_PASSWORD 'Wi-Fi password'
  [ -z "$WIFI_PASSWORD" ] || [ ${#WIFI_PASSWORD} -ge 8 ] || { echo 'A Wi-Fi password has at least 8 characters, so the Wi-Fi is skipped.'; WIFI_PASSWORD=; }
  ping -c1 -W2 -I "$LAN_CARD" "$ROUTER_IP" >/dev/null 2>&1 || true        # so that its hardware address is known: only that device gets the passwords
  ROUTER_MAC=$(ip neigh show "$ROUTER_IP" dev "$LAN_CARD" | grep -o '[0-9a-f:]\{17\}' | head -1 || true)
  [ -n "$ROUTER_MAC" ] || { echo 'The router does not answer on the cable. Nothing was installed.'; exit 1; }
  install -D -m 644 "$HERE/guard.py" $LIB/guard.py; save
  echo; echo 'Trying to sign in. Nothing is changed.'
  for i in 1 2; do
    c=0; run test || c=$?
    [ $c = 3 ] && [ $i = 1 ] && [ -t 0 ] || break
    ROUTER_PASSWORD=; secret ROUTER_PASSWORD 'Password you use now'; save
  done
  if [ $c != 0 ]; then echo; echo 'NOT INSTALLED YET. If you are signed in to the router page somewhere, sign out, wait a minute and run this again.'; exit 1; fi
  { printf '[Unit]\nDescription=Set the router up again after it restarts\nAfter=network.target homenet-dhcp.service\n[Service]\nEnvironmentFile=%s\nEnvironmentFile=%s\nExecStart=/usr/bin/python3 -B %s watch\nRestart=always\nRestartSec=10\n' $CONF $ENV $LIB/guard.py
    for p in $SAFE; do echo "${p//|/ }"; done; printf '[Install]\nWantedBy=multi-user.target\n'; } > $UNIT
  systemctl daemon-reload; systemctl enable --quiet homenet-router; systemctl restart homenet-router; sleep 3
  systemctl is-active --quiet homenet-router || { echo 'It does not stay running:'; journalctl -u homenet-router -n 10 --no-pager -o cat; exit 1; }
  echo; echo 'ROUTER GUARD READY' ;;
test) run test ;;
remove)
  systemctl disable --now homenet-router 2>/dev/null || true; rm -f $UNIT $ENV $LIB/guard.py; rmdir $LIB 2>/dev/null || true; systemctl daemon-reload; echo 'ROUTER GUARD REMOVED' ;;
*) sed -n 2,7p "$0"; exit 1 ;;
esac
