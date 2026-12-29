# Runs inside the container of run.sh. Builds the pretend home, then installs and uses everything like a new user would.
cd /root; cp -r /repo /root/copy; R=/root/copy; bad=0; T=nudity.testcategory.com
ok() { if [ "$2" = "$3" ]; then echo "ok   $1"; else echo "FAIL $1: got [$2], wanted [$3]"; bad=$((bad+1)); fi; }
has() { if grep -q -- "$3" <<<"$2"; then echo "ok   $1"; else echo "FAIL $1: [$3] is not in:"; tail -8 <<<"$2"; bad=$((bad+1)); fi; }
until_() { local n=$1; shift; for _ in $(seq "$n"); do "$@" >/dev/null 2>&1 && return 0; sleep 1; done; return 1; }
until_ 30 systemctl is-active dbus

# ---- the home: a switch with the router, a phone and this server on it
router() { ip netns exec router "$@"; }; phone() { ip netns exec phone "$@"; }
for x in switch router phone; do ip netns add $x; ip netns exec $x ip link set lo up; done
ip netns exec switch ip link add br0 type bridge; ip netns exec switch ip link set br0 up
plug() { ip link add "$2" type veth peer name "p$1"; ip link set "p$1" netns switch; ip netns exec switch ip link set "p$1" master br0 up; }
plug r wan0; ip link set wan0 netns router; router ip addr add 192.168.77.1/24 dev wan0; router ip link set wan0 up
for a in 1.1.1.1 1.1.1.3 1.0.0.3 5.5.5.5; do router ip addr add $a/32 dev lo; done
router dnsmasq --listen-address=192.168.77.1 --bind-interfaces --no-resolv --no-hosts --address=/$T/9.9.9.9 --address=/#/5.5.5.5 --dhcp-range=192.168.77.20,192.168.77.60,1h --dhcp-leasefile=/run/r.leases --pid-file=/run/r.pid
for a in 1.1.1.3 1.0.0.3; do router dnsmasq --listen-address=$a --bind-interfaces --no-resolv --no-hosts --address=/$T/0.0.0.0 --address=/#/5.5.5.5 --pid-file=/run/f$a.pid; done
openssl req -x509 -newkey rsa:2048 -nodes -keyout k.pem -out /usr/local/share/ca-certificates/pretend.crt -days 2 -subj /CN=pretend -addext "subjectAltName=DNS:family.cloudflare-dns.com" 2>/dev/null; update-ca-certificates >/dev/null 2>&1
router python3 /repo/tests/internet.py /usr/local/share/ca-certificates/pretend.crt k.pem >internet.log 2>&1 &
plug p eth9; ip link set eth9 netns phone; phone ip link set eth9 up
printf '#!/bin/sh\nexit 0\n' > /usr/local/bin/udevadm; chmod +x /usr/local/bin/udevadm      # a container has no udev
printf 'network:\n  version: 2\n  ethernets:\n    cable0:\n      dhcp4: true\n' > /etc/netplan/50-cloud-init.yaml; chmod 600 /etc/netplan/*.yaml
plug s cable0; systemctl enable --now systemd-networkd >/dev/null 2>&1; netplan apply >/dev/null 2>&1
until_ 30 ping -c1 -W1 1.1.1.1; ok "the server is online, with an address from the router" "$(ip -4 -o addr show cable0 | grep -c 'inet 192.168.77.*dynamic')" 1; [ $bad = 0 ] || { netplan apply; networkctl status cable0 --no-pager; exit 1; }
ME=$(ip -4 -o addr show cable0 | grep -o '192[0-9.]*' | head -1)
cat > /usr/bin/udhcpc-set <<'S'
#!/bin/sh
[ "$1" = bound ] || exit 0; ip addr flush dev "$interface"; ip addr add "$ip/$subnet" dev "$interface"; ip route replace default via "$router"; echo "$ip $router $dns" > /run/phone
S
chmod +x /usr/bin/udhcpc-set; join() { rm -f /run/phone; phone udhcpc -i eth9 -n -q -t 6 -T 1 -x hostname:my-phone -s /usr/bin/udhcpc-set >/dev/null 2>&1; }
load() { phone curl -sk --max-time "${3:-20}" --resolve "$1:443:5.5.5.5" -o /dev/null -w '%{size_download} %{speed_download}' "https://$1/$2"; }

# ---- setup.sh
OUT=$($R/setup.sh 2>&1); has "without Tailscale it stops, and says what to do" "$OUT" 'tailscale.com/download'
ip link add ts0 type dummy; ip addr add 100.64.0.9/32 dev ts0; ip link set ts0 up
cat > /usr/bin/tailscale <<'S'
#!/bin/sh
case "$1" in ip) echo 100.64.0.9 ;; status) echo '{"Self": {"DNSName": "homeserver.example.ts.net."}}' ;; esac
S
chmod +x /usr/bin/tailscale
OUT=$($R/setup.sh check 2>&1); has "check finds the cable" "$OUT" 'cable): *cable0'; has "check finds the router" "$OUT" 'Router: *192.168.77.1$'; has "check: nothing to install" "$OUT" 'to install: none'
ok "check changes nothing" "$(ls -d /etc/homenet* /usr/local/lib/homenet /etc/systemd/system/homenet* 2>/dev/null | wc -l)" 0
printf 'DHCP_FIRST=10.0.0.1\n' > /etc/homenet.conf; OUT=$($R/setup.sh --yes 2>&1); has "settings that do not fit are refused" "$OUT" 'does not belong to the home network'; ok "and nothing is installed" "$(ls -d /usr/local/lib/homenet 2>/dev/null | wc -l)" 0; rm /etc/homenet.conf
OUT=$($R/setup.sh --yes 2>&1); has "setup" "$OUT" 'DASHBOARD READY: http://homeserver/'
for u in gateway traffic dashboard; do ok "homenet-$u runs" "$(systemctl is-active homenet-$u)" active; done
web() { curl -s --max-time 5 "http://100.64.0.9:8099$1"; }
has "the dashboard opens" "$(web /)" '<title>'; ok "its short name is accepted" "$(curl -s -o /dev/null -w '%{http_code}' -H 'Host: homeserver' http://100.64.0.9:8099/)" 200
OUT=$($R/setup.sh remove 2>&1); has "remove" "$OUT" REMOVED; ok "nothing is left running" "$(systemctl list-units --all --plain --no-legend 'homenet-*' | grep -c ' active ')" 0
OUT=$(python3 /repo/tests/by-hand.py $R/setup.sh 2>&1); has "setup again, with Enter at every question" "$OUT" 'DASHBOARD READY'; has "it did ask" "$OUT" 'Last address to hand out .192.168.77.199.'

# ---- whole-house.sh
OUT=$($R/whole-house.sh on 2>&1); has "whole house on" "$OUT" 'WHOLE HOUSE ON'; has "it sees that the router still answers" "$OUT" 'Turn its DHCP off'
ok "the server keeps its address, now fixed" "$(ip -4 -o addr show cable0 | grep -v dynamic | grep -c "inet $ME/")" 1
kill "$(cat /run/r.pid)"; router dnsmasq --listen-address=192.168.77.1 --bind-interfaces --no-resolv --no-hosts --address=/$T/9.9.9.9 --address=/#/5.5.5.5 --pid-file=/run/r.pid      # its DHCP turned off
OUT=$($R/whole-house.sh check 2>&1); has "check: the router is silent now" "$OUT" 'Good'
join; ok "a phone gets its address from the server, and goes through it" "$(cut -d' ' -f2 /run/phone)" "$ME"
ok "the phone opens a website" "$(load www.youtube.com 6000000 | cut -d' ' -f1)" 6000000
db() { python3 -c 'import sqlite3,sys; print(*[x for r in sqlite3.connect("file:/var/lib/homenet/traffic.db?mode=ro",uri=True).execute(sys.argv[1]) for x in r])' "$1"; }
seen() { [ "$(db "select count(*) from traffic t join device d using(dev) where host='my-phone' and app='YouTube' and down > 6000000")" -ge 1 ]; }
until_ 30 seen; ok "the dashboard counts it: my-phone, YouTube, 6 MB" "$(db "select round(sum(down)/1e6) from traffic t join device d using(dev) where host='my-phone' and app='YouTube'")" 6.0
ok "a phone at home cannot open the dashboard" "$(phone curl -s -o /dev/null --max-time 4 -w '%{http_code}' http://100.64.0.9:8099/)" 000
DEV=$(db "select dev from device where host='my-phone'"); post() { curl -s -o /dev/null -w '%{http_code}' -H 'Content-Type: application/json' -d "$2" "http://100.64.0.9:8099$1"; }
mbit() { load www.example.org "$1" 25 | awk '{printf "%.1f", $2*8/1e6}'; }; between() { awk -v v="$1" -v a="$2" -v b="$3" 'BEGIN{print (v>=a && v<=b) ? "yes" : "no: " v}'; }
ok "at most 2 Mbit/s: accepted" "$(post /api/internet "{\"dev\":\"$DEV\",\"level\":\"2\"}")" 200; sleep 13; ok "at most 2 Mbit/s: it is" "$(between "$(mbit 2000000)" 1 2.3)" yes
post /api/internet "{\"dev\":\"$DEV\",\"level\":\"off\"}" >/dev/null; sleep 13; ok "internet off for the phone" "$(load www.example.org 1000 4 | cut -d' ' -f1)" 0
post /api/internet "{\"dev\":\"$DEV\",\"level\":\"\"}" >/dev/null; sleep 13; ok "normal again" "$(between "$(mbit 6000000)" 8 99999)" yes
post /api/block "{\"dev\":\"$DEV\",\"what\":\"TikTok\",\"on\":true}" >/dev/null; sleep 13; ok "TikTok blocked for the phone" "$(load www.tiktok.com 1000 4 | cut -d' ' -f1)" 0; ok "other things still open" "$(load www.example.org 1000 5 | cut -d' ' -f1)" 1000
ask() { phone dig +short +time=2 +tries=2 "@$ME" "$1" A | tail -1; }
OUT=$($R/whole-house.sh family on 2>&1); has "adult blocking on" "$OUT" 'ADULT BLOCKING READY'; ok "blocked: the test address" "$(ask $T)" 0.0.0.0; ok "open: the rest" "$(ask www.example.org)" 5.5.5.5
OUT=$($R/whole-house.sh block reddit 2>&1); has "reddit closed for all" "$OUT" '^BLOCKED'; ok "reddit has no address" "$(ask www.reddit.com)" 0.0.0.0
OUT=$($R/setup.sh --yes 2>&1); has "an update keeps everything" "$OUT" 'DASHBOARD READY'; ok "still blocked after the update" "$(ask $T) $(ask reddit.com)" "0.0.0.0 0.0.0.0"
# the same with a Wi-Fi card in the server
plug a air0; sed -i 's/^WIFI_CARD=.*/WIFI_CARD=air0/' /etc/homenet.conf; OUT=$($R/setup.sh --yes 2>&1); has "a Wi-Fi card is added" "$OUT" 'backup: *air0'
printf '    air0:\n      dhcp4: true\n      dhcp4-overrides: {route-metric: 600}\n' >> /etc/netplan/50-cloud-init.yaml; netplan apply; until_ 20 sh -c 'ip -4 -o addr show air0 | grep -q inet'
OUT=$($R/whole-house.sh on 2>&1); has "with Wi-Fi the server proves it itself" "$OUT" 'WHOLE HOUSE READY'; OUT=$($R/whole-house.sh check 2>&1); has "check over Wi-Fi" "$OUT" 'only the server hands out'
networkctl reconfigure air0; sleep 6; ok "the server's own Wi-Fi goes straight to the router" "$(ip route show default dev air0 | cut -d' ' -f3)" 192.168.77.1
OUT=$($R/whole-house.sh allow reddit 2>&1); ok "reddit open again" "$(ask www.reddit.com)" 5.5.5.5
OUT=$($R/setup.sh remove 2>&1); has "remove refuses while devices depend on it" "$OUT" 'whole-house.sh off'
OUT=$($R/whole-house.sh off 2>&1); has "whole house off" "$OUT" 'WHOLE HOUSE OFF'
OUT=$($R/setup.sh remove 2>&1); has "removed" "$OUT" REMOVED
ok "no file is left behind" "$(ls -d /etc/homenet* /usr/local/lib/homenet* /etc/systemd/system/homenet* /etc/netplan/90-* /etc/sysctl.d/90-homenet* 2>/dev/null | wc -l)" 0
ok "no rule is left behind" "$(nft list tables | grep -cE 'homenet|zflow|zlimit'; tc qdisc show dev cable0 | grep -c 'htb 10:'; iptables -S FORWARD | grep -c cable0)" "$(printf '0\n0\n0')"
echo; if [ $bad = 0 ]; then echo "ALL PASSED on $(. /etc/os-release; echo "$PRETTY_NAME")"; else echo "$bad FAILED"; journalctl -u 'homenet-*' -n 25 --no-pager -o cat; exit 1; fi
