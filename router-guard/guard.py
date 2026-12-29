#!/usr/bin/env python3
"""Notices when the router (Huawei HG630 V2) restarts and sets it up again if it lost its settings.

The router is on a cable, so a restart shows at once: the cable goes dead. When the router answers again, two things are
checked from outside, without signing in: does the internet work, and does the router hand out addresses again (it does that
only after a reset, because the server does it for the house). If all is well nothing is touched. If not, this signs in and puts
back: the internet name and password, the router's own address service off (IPv4 and IPv6), and the Wi-Fi name and password.

Names and passwords come from environment variables, which systemd reads from /etc/homenet-router.env (only root can read it).
They are never logged. Each password is tried once per restart, because three wrong ones lock the router for a minute.

  guard.py watch   run all the time (the service)
  guard.py check   look from outside only
  guard.py test    sign in, say what would be changed, change nothing
  guard.py fix     the same, and change it
"""
import base64, hashlib, json, os, re, socket, ssl, struct, subprocess, sys, time, urllib.error, urllib.parse, urllib.request

CARD, ROUTER = os.environ.get("LAN_CARD", "eth0"), os.environ.get("ROUTER_IP", "192.168.1.1")
SITES = [("1.1.1.1", 443), ("8.8.8.8", 443), ("9.9.9.9", 443)]          # any one that answers means the internet works
DIAL = int(os.environ.get("ROUTER_DIAL", 150))                          # seconds the router may need to get online by itself
AGAIN = [90, 180, 300, 600]                                             # seconds until the next look while something is wrong (a lock lasts 60)
env = lambda k: os.environ.get(k, "").strip("\r\n")

class Refused(Exception): """The router does not accept the name and password. Trying again would only lock it."""
class Busy(Exception): """The router does not let anyone sign in at the moment."""

def log(*x): print(*x, flush=True)


# ---- what can be seen without signing in

def sysfs(what):
    try:
        with open(f"/sys/class/net/{CARD}/{what}") as f: return int(f.read())
    except (OSError, ValueError): return 0                              # also when the card is switched off
plugged, changes = lambda: sysfs("carrier") == 1, lambda: sysfs("carrier_changes")

def internet():
    for to in SITES:
        try: socket.create_connection(to, 3).close(); return True
        except OSError: pass
    return False

def hands_out(tries=3):
    """Whether the router offers addresses. Asks like a new phone would; an offer that is not accepted lapses by itself."""
    s = socket.socket(socket.AF_PACKET, socket.SOCK_RAW, socket.htons(0x0800)); s.bind((CARD, 0x0800)); s.settimeout(1)
    who, xid = b"\x02" + os.urandom(5), os.urandom(4)
    def total(b):
        n = sum(struct.unpack(f">{len(b) // 2}H", b))
        while n >> 16: n = (n & 65535) + (n >> 16)
        return ~n & 65535
    ask = struct.pack(">4B4s2H16s16s", 1, 1, 6, 0, xid, 0, 0x8000, b"", who) + bytes(192) + bytes.fromhex("63825363350101370401030633ff")
    udp = struct.pack(">4H", 68, 67, 8 + len(ask), 0) + ask
    ip = lambda c: struct.pack(">2B3H2BH4s4s", 0x45, 0, 20 + len(udp), 1, 0, 64, 17, c, bytes(4), b"\xff" * 4)
    with s:
        for _ in range(tries):
            s.send(b"\xff" * 6 + s.getsockname()[4] + b"\x08\x00" + ip(total(ip(0))) + udp); end = time.time() + 3
            while time.time() < end:
                try: b = s.recv(2000)[14:]
                except TimeoutError: continue
                h = (b[0] & 15) * 4
                if b[9] != 17 or b[h:h+4] != b"\0\x43\0\x44" or b[h+12:h+16] != xid: continue
                o = b[h+248:]
                while o and o[0] != 255:
                    if o[0] == 0: o = o[1:]; continue
                    if o[0] == 54 and socket.inet_ntoa(o[2:6]) == ROUTER: return True
                    o = o[2+o[1]:]
    return False

def our_addresses():
    """Whether the server hands out addresses. If not, the router must go on doing it, or no device gets one."""
    return subprocess.run(["systemctl", "is-active", "--quiet", "homenet-dhcp"], env={"PATH": "/usr/bin:/bin"}).returncode == 0


# ---- the router's own pages

class Router:
    def __init__(self, patience=15):
        c = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT); c.check_hostname = False; c.verify_mode = ssl.CERT_NONE    # its own old certificate,
        c.set_ciphers("ALL:@SECLEVEL=0"); c.options |= ssl.OP_LEGACY_SERVER_CONNECT                             # so genuine() checks the device
        self.http = urllib.request.build_opener(urllib.request.ProxyHandler({}), urllib.request.HTTPSHandler(context=c))
        self.cookie, self.csrf, self.patience = "", {}, patience

    def genuine(self):
        """The device at the router's address must have the router's own hardware address, before it gets any password."""
        want = env("ROUTER_MAC").lower()
        with open("/proc/net/arp") as f: seen = {r[3].lower() for r in map(str.split, f) if r[0] == ROUTER and r[3] != "00:00:00:00:00:00"}
        if want and seen and seen != {want}: raise Refused("Another device answers at the router's address. Nothing was sent to it.")

    def ask(self, path, body=None):
        h = {"User-Agent": "Mozilla/5.0", "X-Requested-With": "XMLHttpRequest", "Referer": f"https://{ROUTER}/", **({"Cookie": self.cookie} if self.cookie else {})}
        if body is not None: h["Content-Type"] = "application/json;charset=UTF-8"; body = json.dumps(body).encode()
        with self.http.open(urllib.request.Request(f"https://{ROUTER}{path}", body, h), timeout=self.patience) as r:
            for c in r.headers.get_all("Set-Cookie") or []:
                if c.startswith("SessionID"): self.cookie = c.split(";")[0]
            return r.read().decode("utf-8", "replace")

    def page(self, path="/"):
        """Opens a page; each one brings the two values that must go along with the next change."""
        t = self.ask(path); got = {k: m[1] for k in ("csrf_param", "csrf_token") if (m := re.search(rf'name="{k}"\s+content="([^"]*)"', t))}
        if len(got) == 2: self.csrf = got
        return len(got) == 2

    def get(self, what): return self.plain(self.ask("/api/" + what))

    def post(self, what, body):
        r = {}
        for _ in range(2):
            b = body() if callable(body) else body
            r = self.plain(self.ask("/api/" + what, {"csrf": self.csrf, **b})) or {}
            if r.get("csrf_param") and r.get("csrf_token"): self.csrf = {k: r[k] for k in ("csrf_param", "csrf_token")}
            if r.get("errcode") != 1 or r.get("errorCategory"): break                # 1: those two values were too old
        return r

    @staticmethod
    def plain(t):
        t = t.strip(); t = t[len("while(1); /*"):] if t.startswith("while(1); /*") else t
        return json.loads(t[:-2] if t.endswith("*/") else t)

    def sign_in(self):
        """Tries the password in use now, then the one it has after a reset."""
        now = env("ROUTER_USER") or "admin", env("ROUTER_PASSWORD"); fresh = env("ROUTER_DEFAULT_USER") or now[0], env("ROUTER_DEFAULT_PASSWORD") or now[1]
        self.genuine()
        for user, secret in dict.fromkeys(x for x in (now, fresh) if x[1]):
            self.cookie = ""; self.page()
            def body():
                mix = user + base64.b64encode(hashlib.sha256(secret.encode()).hexdigest().encode()).decode() + self.csrf["csrf_param"] + self.csrf["csrf_token"]
                return {"data": {"UserName": user, "Password": hashlib.sha256(mix.encode()).hexdigest()}}
            r = self.post("system/user_login", body); why = str(r.get("errorCategory", ""))
            if why == "ok": self.page("/html/wizard/wizard.html"); return
            if "user_pass" not in why: raise Busy(f"The router does not let me sign in now ({why or 'no reason given'}).")
        raise Refused("The router does not accept the name and password." if now[1] else "No router password is set in /etc/homenet-router.env.")

    def sign_out(self):
        try: self.post("system/user_logout", {})
        except (OSError, ValueError): pass


# ---- putting the settings back. Each returns what is (or would be) changed.

def fields(x): return {k: v for k, v in x.items() if not isinstance(v, dict)}       # what the router's own pages send back

def saved(r, what):
    if r.get("errcode") != 0: raise ValueError(f"the router did not save {what} ({', '.join(k for k in r if not k.startswith('csrf')) or 'no answer'})")

def fix_internet(r, change, reset):
    name, secret = env("INTERNET_USER").split("@")[0], env("INTERNET_PASSWORD")
    wans = [w for w in r.get("ntwk/wan") if w.get("IsDefault") and w.get("AccessType") != "UMTS"]
    if not wans: raise ValueError("the router shows no internet connection to set")
    rank = lambda w: (w.get("ConnectionStatus") != "Connected", w.get("AccessStatus") == "Down", ["DSL", "VDSL", "Ethernet"].index(w["AccessType"]) if w.get("AccessType") in ("DSL", "VDSL", "Ethernet") else 3)
    w = min(wans, key=rank)
    if w.get("ConnectionStatus") == "Connected": return []
    if w.get("AccessStatus") == "Down": log("The telephone line has no signal yet.")
    same = str(w.get("Username", "")).split("@")[0] == name
    if not name or not secret: log("The internet is down, and no internet name and password are set in /etc/homenet-router.env."); return []
    if same and not reset: log("The router still has the right internet name. It is the line or the provider that is down."); return []
    if change:
        link = next((l for l in r.get("ntwk/link") if l.get("ID") == w.get("LowerLayer")), None)
        d = {**fields(w), "Enable": True, "Username": urllib.parse.quote(name, safe=""), "EncodeUsername": True, "Password": secret,
             "PPPoEServiceName": urllib.parse.quote(str(w.get("PPPoEServiceName") or ""), safe=""), "EncodePPPoEServiceName": True}
        if link: d["linkdata"] = fields(link)
        saved(r.post("ntwk/wan", {"action": "update", "data": d}), "the internet name and password")
    return ["internet name and password"]

def fix_addresses(r, change, what, label):
    x = r.get(what)
    if not x.get("DHCPServerEnable"): return []
    if change:
        saved(r.post(what, {"data": {**fields(x), "DHCPServerEnable": False}}), label)
        if r.get(what).get("DHCPServerEnable"): raise ValueError(f"{label} did not stay off")
    return [label]

def fix_wifi(r, change):
    name, secret = env("WIFI_NAME"), env("WIFI_PASSWORD")
    if not name or not secret: return []
    x = next((w for w in r.get("ntwk/WlanBasic") if w.get("FrequencyBand") != "5GHz"), None)
    if not x or x.get("WifiSsid") == name: return []
    if change:
        kind, code = x.get("BeaconType"), {"WPA": "WpaEncryptionMode", "11i": "IEEEiEncryptionMode", "WPAand11i": "MixedEncryptionModes"}
        d = {"ID": x.get("ID"), "ssid": name, "ssidenable": True, "isolate": x.get("X_WlanIsolateControl"), "X_AssociateDeviceNum": x.get("X_AssociateDeviceNum"),
             "advertisement": 1, "beacontype": kind if kind in code else "11i", "wpaencmode": x.get(code.get(kind)) or "AES", "wpakey": secret}
        saved(r.post("ntwk/WlanBasic", {"action": "SsidSettings", "data": {"config2g": d}}), "the Wi-Fi name and password")
    return ["Wi-Fi name and password"]

def repair(change=True):
    """Signs in and puts back what is missing. One step that fails does not stop the others. Returns (done, failed)."""
    r = Router(); done, failed = [], []; r.sign_in()
    try:
        ours, reset = our_addresses(), bool(r.get("ntwk/lan_server").get("DHCPServerEnable"))
        if not ours: log("The server is not handing out addresses, so the router's own address service stays as it is.")
        steps = [lambda: fix_internet(r, change, reset)]
        if ours: steps += [lambda: fix_addresses(r, change, "ntwk/lan_server", "router's address service off"), lambda: fix_addresses(r, change, "ntwk/lan_dhcp6s", "router's IPv6 address service off")]
        if reset: steps.append(lambda: fix_wifi(r, change))             # last: it disconnects everyone for a moment
        for s in steps:
            try: done += s()
            except (OSError, ValueError, KeyError, TypeError, AttributeError) as e: failed.append(str(e)[:200])
    finally: r.sign_out()
    return done, failed


# ---- watching

def wait(until, seconds, step=2.0):
    """Waits for until() to be true. Stops early (None) when the cable goes dead again: the router is still restarting."""
    end, n = time.time() + seconds, changes()
    while True:
        if until(): return True
        if changes() != n or not plugged(): return None
        if time.time() >= end: return False
        time.sleep(step)

def answers():
    try: return Router(4).page()
    except (OSError, ValueError): return False

def look_after():
    """One round after a restart. True: done. False: look again later. None: it restarted again."""
    up = wait(answers, 600)
    if not up: log("The router does not answer yet.") if up is False else None; return up
    log("The router answers again.")
    reset = hands_out() and our_addresses()
    if reset: log("It hands out addresses itself: it was reset and has lost its settings.")
    else:
        ok = wait(internet, DIAL, 3)
        if ok: log("It kept its settings and the internet works. Nothing to do.")
        if ok or ok is None: return ok
        log("The internet does not come back by itself.")
    done, failed = repair()
    if done: log("Put back: " + ", ".join(done) + ".")
    for f in failed: log("Not done: " + f + ".")
    ok = wait(internet, DIAL, 3)
    if ok is None: return None
    log("The internet works." if ok else "The internet does not work yet. The router has what it needs from me, so it should follow by itself." if not failed else "The internet does not work yet.")
    return not failed

def watch():
    n = socket.socket(socket.AF_NETLINK, socket.SOCK_RAW, socket.NETLINK_ROUTE); n.bind((0, 1)); n.settimeout(30)      # 1: news about network cards
    log(f"Watching the router on {CARD}."); due, tries = time.time(), 0
    while True:
        if not plugged():
            log("The cable went dead: the router is off or restarting."); seen = time.time()
            while not plugged():
                try: n.recv(65536)
                except OSError: pass
            log(f"The cable is live again after {time.time() - seen:.0f} s."); due, tries = time.time(), 0
        if due is not None and time.time() >= due:
            try: ok = look_after()
            except Refused as e: log(f"{e} I will not try again until the next restart."); ok = True
            except (Busy, OSError, ValueError, KeyError, TypeError, AttributeError) as e: log(f"That did not work: {str(e)[:200]}"); ok = False
            if ok is False and tries >= 7: log("I stop trying until the next restart."); ok = True      # after about an hour
            due = None if ok else time.time() + (0 if ok is None else AGAIN[min(tries, len(AGAIN) - 1)]); tries += ok is False
            continue
        before = changes(); n.settimeout(30 if due is None else max(.1, min(30, due - time.time())))
        try: n.recv(65536)
        except OSError: pass
        if changes() != before: due, tries = time.time(), 0

def main(what):
    if what == "watch": watch()
    elif what == "check":
        log("The router's page answers." if answers() else "The router's page does not answer."); log("The internet works." if internet() else "The internet does not work.")
        log("The router hands out addresses." if hands_out() else "The router does not hand out addresses.")
    elif what in ("test", "fix"):
        try: done, failed = repair(what == "fix")
        except (Refused, Busy) as e: log(e); return 3 if isinstance(e, Refused) else 4
        log("Signing in to the router works."); log(("Changed: " if what == "fix" else "Would change: ") + (", ".join(done) or "nothing, all is as it should be") + ".")
        for f in failed: log("Problem: " + f + ".")
        return 1 if failed else 0
    else: log(__doc__); return 2
    return 0

if __name__ == "__main__": sys.exit(main(sys.argv[1] if len(sys.argv) > 1 else ""))
