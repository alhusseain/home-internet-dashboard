#!/usr/bin/env python3
"""Records how much each device downloads and uploads, per app and per website. The server itself is one of the devices.

Bytes come from kernel counters (exact). The app and the website are recognised from the server name a
device sends in clear when it opens a connection (TLS, QUIC, HTTP). Only the website is stored (bbc.co.uk),
not the full name, and never the page; page contents are encrypted and are not read. Websites can be
switched off on the dashboard, which also deletes them. Runs as root; stores hourly totals for 90 days,
websites for 30 days, time in use per app (steps of 1 or 5 minutes) for 35 days, and 10-second detail for the last hour."""
import ctypes, http.client, ipaddress, json, os, queue, re, socket, sqlite3, struct, subprocess, sys, threading, time
from collections import OrderedDict

from cryptography.hazmat.primitives import hashes, hmac
from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.exceptions import InvalidTag

import limits
from apps import ALONE, DEBRID, OTHER, SHARED, STREMIO, TORRENT, app, category, is_media, is_video, learn, owner_app, site

# from /etc/homenet.conf, which setup.sh writes
IFACE, WIFI, LAN = os.environ.get("LAN_CARD", "eth0"), os.environ.get("WIFI_CARD", ""), ipaddress.ip_network(os.environ.get("LAN_NET", "192.168.1.0/24"))
CARDS = "{ " + ", ".join(f'"{c}"' for c in (IFACE, WIFI) if c) + " }"
DB, POLL, KEEP_DAYS, SITE_DAYS = "/var/lib/homenet/traffic.db", 10, 90, 30
CHOICES = "/var/lib/homenet-dashboard/sites.json"  # written by the dashboard: {"on": record websites, "apps": {site: app}, "clear": websites to delete}
STREMIO_OPEN, PEERS_SEEN = 4 * 3600, 600         # how long Stremio, or sharing with other computers, counts as going on
RULES = f"""
table ip zflow {{
  set up   {{ type ipv4_addr . ipv4_addr; flags dynamic,timeout; timeout 30m; size 65535; counter; }}
  set down {{ type ipv4_addr . ipv4_addr; flags dynamic,timeout; timeout 30m; size 65535; counter; }}
  # what the server itself uses, with its containers; traffic that stays in the home is left out
  set self_up   {{ type ipv4_addr; flags dynamic,timeout; timeout 30m; size 65535; counter; }}
  set self_down {{ type ipv4_addr; flags dynamic,timeout; timeout 30m; size 65535; counter; }}
  chain count {{
    type filter hook forward priority 11; policy accept;
    iifname "{IFACE}" oifname "{IFACE}" ip saddr {LAN} ip daddr != {LAN} update @up {{ ip saddr . ip daddr }}
    iifname "{IFACE}" oifname "{IFACE}" ip saddr != {LAN} ip daddr {LAN} update @down {{ ip daddr . ip saddr }}
    iifname != "{IFACE}" oifname {CARDS} ip daddr != {LAN} update @self_up {{ ip daddr }}
    iifname {CARDS} oifname != "{IFACE}" ip saddr != {LAN} update @self_down {{ ip saddr }}
  }}
  chain sent {{
    type filter hook output priority 11; policy accept;
    oifname {CARDS} ip daddr != {{ {LAN}, 224.0.0.0/3 }} update @self_up {{ ip daddr }}
  }}
  chain received {{
    type filter hook input priority 11; policy accept;
    iifname {CARDS} ip saddr != {{ {LAN}, 0.0.0.0 }} update @self_down {{ ip saddr }}
  }}
}}
"""


class Lru(OrderedDict):
    def __init__(self, size): super().__init__(); self.size = size
    def __setitem__(self, k, v):
        super().__setitem__(k, v); self.move_to_end(k)
        if len(self) > self.size: self.popitem(last=False)


# ---------- reading the server name ----------
def clean(name):
    name = name.decode("ascii", "ignore").lower().strip(".")
    ok = 3 < len(name) < 254 and "." in name and all(c.isalnum() or c in "-._" for c in name)
    return name if ok else None

def hello_name(b):
    """Server name in a TLS ClientHello handshake message; None if absent or incomplete."""
    try:
        if b[0] != 1 or len(b) < 4 + int.from_bytes(b[1:4], "big"): return None
        i = 38
        i += 1 + b[i]
        i += 2 + int.from_bytes(b[i:i+2], "big")
        i += 1 + b[i]
        end = i + 2 + int.from_bytes(b[i:i+2], "big"); i += 2
        while i + 4 <= end:
            kind, size = struct.unpack_from(">HH", b, i); i += 4
            if kind == 0: return clean(b[i+5:i+5+int.from_bytes(b[i+3:i+5], "big")])
            i += size
    except IndexError: pass
    return None

def join(parts):
    """Contiguous bytes from offset 0 of {offset: bytes}."""
    out = b""
    for off in sorted(parts):
        if off > len(out): break
        out += parts[off][len(out)-off:]
    return out

def _hmac(key, data):
    h = hmac.HMAC(key, hashes.SHA256()); h.update(data); return h.finalize()

def _expand(secret, label, n):
    label = b"tls13 " + label
    return _hmac(secret, struct.pack(">HB", n, len(label)) + label + b"\0\1")[:n]

def quic_keys(dcid):
    secret = _expand(_hmac(bytes.fromhex("38762cf7f55934b34d179ae6a4c80cadccbb7f0a"), dcid), b"client in", 32)
    return _expand(secret, b"quic key", 16), _expand(secret, b"quic iv", 12), _expand(secret, b"quic hp", 16)

def varint(b, i):
    n = 1 << (b[i] >> 6)
    return int.from_bytes(b[i:i+n], "big") & ((1 << (8*n-2)) - 1), i + n

def quic_crypto(b, keys=None):
    """(keys, {offset: handshake bytes}) from a QUIC v1 Initial packet, or None."""
    try:
        if b[0] & 0xF0 != 0xC0 or b[1:5] != b"\0\0\0\1": return None
        dcid = b[6:6+b[5]]; i = 6 + b[5]; i += 1 + b[i]
        n, i = varint(b, i); i += n
        length, i = varint(b, i)
        for k in ([keys] if keys else []) + [quic_keys(dcid)]:
            key, iv, hp = k
            enc = Cipher(algorithms.AES(hp), modes.ECB()).encryptor()
            mask = enc.update(b[i+4:i+20])
            pn_len = ((b[0] ^ (mask[0] & 15)) & 3) + 1
            pn = bytes(x ^ y for x, y in zip(b[i:i+pn_len], mask[1:]))
            head = bytes([b[0] ^ (mask[0] & 15)]) + b[1:i] + pn
            nonce = (int.from_bytes(iv, "big") ^ int.from_bytes(pn, "big")).to_bytes(12, "big")
            try: p = AESGCM(key).decrypt(nonce, b[i+pn_len:i+length], head)
            except InvalidTag: continue
            parts, j = {}, 0
            while j < len(p):
                t = p[j]; j += 1
                if t in (0, 1): continue
                if t in (2, 3):
                    _, j = varint(p, j); _, j = varint(p, j); cnt, j = varint(p, j); _, j = varint(p, j)
                    for _ in range(cnt * 2 + (3 if t == 3 else 0)): _, j = varint(p, j)
                elif t == 6:
                    off, j = varint(p, j); n, j = varint(p, j); parts[off] = p[j:j+n]; j += n
                else: break
            return k, parts
    except (IndexError, ValueError): pass
    return None


class Namer:
    """Turns packets sent by devices into {(device, server): app}."""
    def __init__(self):
        self.pair, self.server, self.video, self.fresh = Lru(50000), Lru(50000), Lru(50000), {}
        self.flows, self.ptr, self.todo = Lru(4000), Lru(20000), queue.Queue()
        self.own, self.passed = set(), Lru(20000)
        self.sites, self.site_of, self.visits = Lru(50000), Lru(50000), {}      # (device, server) and server -> website; connections opened
        self.peer, self.stremio, self.sharing = Lru(50000), {}, {}              # torrent partners; when a device last used Stremio, and shared
        self.opened = lambda dev, port, server: None     # called when a device opens a YouTube video connection
        self.opened_other = lambda dev, port, server: None                      # and for every other connection with a name
        self.closer, self.open = limits.Blocker(None), Lru(20000)               # what is closed; (device, port, server, protocol): (name, app), in memory only
        self.serves = lambda server: None                # called for a server that sends Facebook's videos and pictures

    def through(self, dev, what):
        """Torrents and debrid services belong to Stremio while a device uses Stremio."""
        return STREMIO if time.time() - self.stremio.get(dev, 0) < STREMIO_OPEN else what

    def partner(self, dev, server, greeted=True):
        if greeted: self.sharing[dev] = time.time()
        self.peer[dev, server] = True; self.pair[dev, server] = self.through(dev, TORRENT)

    def packet(self, ip):
        """ip: one IPv4 packet."""
        ihl = (ip[0] & 15) * 4; proto = ip[9]
        src, dst = socket.inet_ntoa(ip[12:16]), socket.inet_ntoa(ip[16:20])
        end = int.from_bytes(ip[2:4], "big") or len(ip)
        flow = (src, dst, proto, ip[ihl:ihl+2])
        dport = int.from_bytes(ip[ihl+2:ihl+4], "big")
        name = None
        if proto == 17:
            data = ip[ihl+8:end]
            if dport not in (443, 80):
                if data[:4] == b"d1:a": self.partner(src, dst)
                return
            st = self.flows.get(flow) or {"keys": None, "parts": {}}
            got = quic_crypto(data, st["keys"])
            if not got: return
            st["keys"] = st["keys"] or got[0]
            if len(st["parts"]) < 200: st["parts"].update(got[1])
            self.flows[flow] = st
            name = hello_name(join(st["parts"]))
        elif proto == 6:
            data = ip[ihl+(ip[ihl+12] >> 4)*4:end]
            seq = int.from_bytes(ip[ihl+4:ihl+8], "big")
            if data[:20] == b"\x13BitTorrent protocol": return self.partner(src, dst)
            if dport not in (443, 80): return
            if dport == 80:
                if data[:4] in (b"GET ", b"POST", b"HEAD"):
                    for line in data[:4000].split(b"\r\n")[1:]:
                        if line[:5].lower() == b"host:": name = clean(line[5:].strip().split(b":")[0]); break
            else:
                st = self.flows.get(flow)
                if data[:2] == b"\x16\x03" and data[5:6] == b"\x01": st = {"seq": seq, "parts": {}}
                if not st or "seq" not in st: return
                off = (seq - st["seq"]) & 0xFFFFFFFF
                if off > 20000: return
                st["parts"][off] = data; self.flows[flow] = st
                name = hello_name(join(st["parts"])[5:])
        if name:
            self.flows.pop(flow, None)
            what, page = app(name), site(name); self.server[dst] = self.fresh[dst] = what
            self.video[dst] = is_video(name) or is_media(name)
            if is_media(name): self.serves(dst)
            if what == STREMIO: self.stremio[src] = time.time()
            if what == DEBRID: what = self.through(src, what); self.video[dst] = what == STREMIO
            self.pair[src, dst] = what; self.peer.pop((src, dst), None)
            self.sites[src, dst] = self.site_of[dst] = page; self.visits[src, page, what] = self.visits.get((src, page, what), 0) + 1
            if ip[12:16] not in self.own:
                port = int.from_bytes(ip[ihl:ihl+2], "big"); self.open[src, port, dst, proto] = name, what
                if shut := self.closer.rule(src, name, what): self.closer.refuse(shut, src, port, dst, proto, what in ALONE)
                elif not is_media(name): (self.opened if self.video[dst] and what == "YouTube" else self.opened_other)(src, port, dst)

    def lookup(self, dev, server):
        """App name; None while a reverse lookup is still running."""
        name = self.pair.get((dev, server)) or self.server.get(server)
        if name: return name
        if server not in self.ptr:
            self.ptr[server] = None; self.todo.put(server)
        found = self.ptr[server]
        if found == OTHER and time.time() - self.sharing.get(dev, 0) < PEERS_SEEN:      # partners that hide their greeting
            self.partner(dev, server, False); return self.pair[dev, server]
        return found

    def told(self, dev, server):
        """(website, app, whether this address belongs to that app alone) for the connections between these two."""
        what = self.lookup(dev, server); named = (dev, server) in self.pair or server in self.server
        return (self.sites.get((dev, server)) or self.site_of.get(server) or "", what,
                bool(self.peer.get((dev, server))) or what in ALONE or not named and what not in SHARED)

    def reverse_loop(self):
        """For addresses without a name: the registered name, then the company that runs them."""
        while True:
            ip = self.todo.get()
            try:
                name = clean(socket.gethostbyaddr(ip)[0].encode()) or ""; found = app(name)
                if is_media(name): self.serves(ip)
            except (OSError, UnicodeError): found = OTHER
            for _ in range(3 if found == OTHER else 0):
                try: found = owner_app(owner(ip)); break
                except (OSError, IndexError, struct.error): time.sleep(1)
            self.ptr[ip] = found


# ---------- packets ----------
# IPv4, not a later fragment, at least 100 bytes, and TCP or UDP to port 443 or 80, or the greeting of a torrent
FILTER = [(0x28,0,0,12),(0x15,0,24,0x800),(0x28,0,0,20),(0x45,22,0,0x1fff),(0x28,0,0,16),(0x35,0,20,100),
          (0x30,0,0,23),(0xb1,0,0,14),(0x15,1,0,6),(0x15,10,16,17),
          (0x48,0,0,16),(0x15,13,0,443),(0x15,12,0,80),                                   # TCP: the port, or
          (0x50,0,0,26),(0x54,0,0,0xf0),(0x74,0,0,2),(0xc,0,0,0),(0x7,0,0,0),(0x40,0,0,14),(0x15,5,6,0x13426974),      # data that starts with "\x13Bit"
          (0x48,0,0,16),(0x15,3,0,443),(0x15,2,0,80),(0x40,0,0,22),(0x15,0,1,0x64313a61),  # UDP: the port, or data that starts with "d1:a"
          (0x6,0,0,65535),(0x6,0,0,0)]

def sniffer():
    prog = FILTER; code = b"".join(struct.pack("HBBI", *x) for x in prog)
    buf = ctypes.create_string_buffer(code)
    # 3 = every kind of packet: only then does the kernel also show what the server itself sends (the filter keeps IPv4)
    s = socket.socket(socket.AF_PACKET, socket.SOCK_RAW, socket.htons(3))
    s.setsockopt(socket.SOL_SOCKET, 26, struct.pack("HL", len(prog), ctypes.addressof(buf)))
    s.setsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF, 4 << 20)
    s.bind((IFACE, 3))
    return s

def sniff_loop(namer):
    s = sniffer()
    while True:
        b, addr = s.recvfrom(65535)
        ip = b[14:]
        try:
            # Another device's packet is seen twice: coming in, and going out with the server's address on it.
            # Only what the server sends for itself is new on the way out.
            flow = ip[9:10] + ip[16:20] + ip[(ip[0] & 15) * 4:][:2]
            if addr[2] != 4: namer.passed[flow] = True
            elif flow in namer.passed or ip[12:16] not in namer.own: continue
            if ipaddress.ip_address(ip[12:16]) in LAN and ipaddress.ip_address(ip[16:20]) not in LAN: namer.packet(ip)
        except (IndexError, ValueError, struct.error): pass


# ---------- Stremio's own service ----------
STEPS = ((r"2160p|1440p", 4), (r"1080[pi]", 3), (r"720p", 2), (r"576p|480p", 1), (r"360p|240p", 0), (r"\b4k\b|\buhd\b", 4), (r"\bdvd", 1))

def playing(body):
    """Quality step of what Stremio is loading, from its status page; None if it does not say. The title goes no further."""
    try:
        engines = [e for e in json.loads(body).values() if isinstance(e, dict) and (e.get("selections") or e.get("downloadSpeed"))]
        for e in sorted(engines, key=lambda e: -float(e.get("downloadSpeed") or 0)):
            big = max(e.get("files") or [{}], key=lambda f: f.get("length") or 0)
            text = re.sub(r"[._]", " ", f"{big.get('name')} {e.get('name')}".lower())
            for pattern, step in STEPS:
                if re.search(pattern, text): return step
    except (ValueError, TypeError, AttributeError, RecursionError): pass         # any device could answer anything
    return None

def ask_stremio(ip):
    """Computers running Stremio tell the home network what they are loading."""
    h = http.client.HTTPConnection(ip, 11470, timeout=2)
    try:
        h.request("GET", "/stats.json"); r = h.getresponse()
        return playing(r.read(4 << 20)) if r.status == 200 else None
    except (OSError, http.client.HTTPException, ValueError): return None
    finally: h.close()

def stremio_loop(namer, found):
    """Once a minute, for devices that are loading torrents. found: {address: (time, step)}."""
    while True:
        time.sleep(30); now = time.time()
        for ip in [d for d, t in list(namer.sharing.items()) if now - t < PEERS_SEEN and d not in map(socket.inet_ntoa, namer.own)]:
            step = ask_stremio(ip)
            if step is not None: found[ip] = (int(time.time()), step); namer.stremio[ip] = time.time()
        time.sleep(30)


# ---------- device names ----------
def ask(server, port, packet):
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
        s.settimeout(2); s.connect((server, port)); s.send(packet); return s.recv(4096)

def skip_name(b, i):
    while b[i] and b[i] < 192: i += 1 + b[i]
    return i + (2 if b[i] >= 192 else 1)

def mdns_name(ip):
    """Name from Apple devices, Linux, printers and many TVs."""
    q = b"".join(bytes([len(x)]) + x.encode() for x in ip.split(".")[::-1] + ["in-addr", "arpa"]) + b"\0"
    b = ask(ip, 5353, struct.pack(">6H", 7, 0, 1, 0, 0, 0) + q + struct.pack(">HH", 12, 1))
    if not int.from_bytes(b[6:8], "big"): return None
    i = 12
    for _ in range(int.from_bytes(b[4:6], "big")): i = skip_name(b, i) + 4
    i = skip_name(b, i) + 10
    if b[i] >= 192: i = int.from_bytes(b[i:i+2], "big") & 0x3FFF
    return b[i+1:i+1+b[i]].decode("utf-8", "replace")

def netbios_name(ip):
    """Name from Windows computers and Samba."""
    b = ask(ip, 137, struct.pack(">6H", 7, 0, 1, 0, 0, 0) + b"\x20CK" + b"A" * 30 + b"\0" + struct.pack(">HH", 33, 1))
    for k in range(b[56]):
        e = b[57+18*k:75+18*k]
        if e[15] == 0 and not e[16] & 0x80: return e[:15].decode("ascii", "replace").strip()
    return None

def device_name(ip):
    for f in (mdns_name, netbios_name):
        try: name = f(ip)
        except (OSError, IndexError, struct.error): continue
        name = "".join(c for c in name or "" if c.isprintable()).strip()[:40]
        if name: return name
    return None

def name_loop(path=DB):
    """Every 10 minutes, ask recently seen devices for their name."""
    db = open_db(path)
    while True:
        time.sleep(20)
        for dev, ip in db.execute("select dev, ip from device where seen > ?", (int(time.time()) - 900,)).fetchall():
            name = device_name(ip)
            if name: db.execute("update device set host=? where dev=?", (name, dev)); db.commit()
        time.sleep(580)


# ---------- owners of addresses that have no name ----------
def txt(name, server="127.0.0.53"):
    """First TXT record, '' if there is none."""
    q = b"".join(bytes([len(x)]) + x.encode() for x in name.split(".")) + b"\0" + struct.pack(">HH", 16, 1)
    b = ask(server, 53, struct.pack(">6H", 7, 0x100, 1, 0, 0, 0) + q)
    if b[3] & 15 not in (0, 3): raise OSError("lookup failed")
    i = 12 + len(q)
    for _ in range(int.from_bytes(b[6:8], "big")):
        i = skip_name(b, i); kind, _, _, size = struct.unpack_from(">HHIH", b, i); i += 10
        if kind == 16: return b[i+1:i+1+b[i]].decode("utf-8", "replace")
        i += size
    return ""

def owner(ip):
    """Company that runs an address, from Team Cymru's public directory; '' if unknown."""
    net = txt(".".join(ip.split(".")[::-1]) + ".origin.asn.cymru.com")
    if "|" not in net: return ""
    who = txt(f"AS{net.split()[0]}.asn.cymru.com").split("|")[-1].strip()
    if len(who) > 4 and who[-4:-2] == ", ": who = who[:-4]
    return (who.split(" - ", 1)[-1])[:60]


# ---------- counting ----------
def run(*c, **k): return subprocess.run(c, capture_output=True, text=True, check=True, **k).stdout

TABLES = {"traffic": "create table if not exists traffic(hour int, dev text, app text, down int, up int, primary key(hour, dev, app)) without rowid",
          "live": "create table if not exists live(t int, dev text, app text, down int, up int, primary key(t, dev, app)) without rowid",
          # minutes for video apps, 5 minutes for the rest; first and last = moments with real use, busy = seconds of it
          "site": "create table if not exists site(hour int, dev text, site text, app text, down int, up int, visits int, last int, primary key(hour, dev, site, app)) without rowid",
          "slot": "create table if not exists slot(t int, dev text, app text, down int, up int, video int, first int, last int, busy int, primary key(t, dev, app)) without rowid"}

def forget_sites(db):
    """The first version stored site names. Turn them into app names, once, and drop the names from the file."""
    if db.execute("pragma user_version").fetchone()[0]: return
    db.execute("begin immediate"); old = {k: v for k, v in TABLES.items() if k != "site"}
    owners = dict(db.execute("select ip, name from owner")) if db.execute("pragma table_info(owner)").fetchall() else {}
    for table, create in old.items():
        if "site" not in [x[1] for x in db.execute(f"pragma table_info({table})")]: continue
        total = {}
        for when, dev, site, down, up in db.execute(f"select * from {table}"):
            t = total.setdefault((when, dev, owner_app(owners.get(site, "")) if site.replace(".", "").isdigit() else app(site)), [0, 0]); t[0] += down; t[1] += up
        db.execute(f"drop table {table}"); db.execute(create)
        db.executemany(f"insert into {table} values(?,?,?,?,?)", [(*k, *v) for k, v in total.items()])
    for table in ("owner", "known"): db.execute(f"drop table if exists {table}")
    db.execute("pragma user_version = 1"); db.commit(); db.execute("vacuum")

def open_db(path=DB):
    db = sqlite3.connect(path, timeout=20)
    forget_sites(db)
    new = not db.execute("pragma table_info(slot)").fetchall()
    for create in TABLES.values(): db.execute(create)
    if new:                                      # start with the last hour, which is still known in detail
        for t, who, what, down, up in db.execute("select * from live order by t").fetchall(): add_step(db, t, who, what, down, up, down if category(what) == "Video" else 0)
        db.commit()
    db.execute("create table if not exists device(dev text primary key, ip text, seen int)")
    db.execute("create table if not exists known(server text primary key, app text, seen int)")
    if "app" not in [c[1] for c in db.execute("pragma table_info(limited)")]: db.execute("drop table if exists limited")
    db.execute("create table if not exists limited(dev text, app text, level text, primary key(dev, app))")      # video limits really in place
    db.execute("create table if not exists refused(what text, dev text, n int, last int, primary key(what, dev))")               # connections stopped by a block
    db.execute("create table if not exists quality(t int, dev text, app text, level int, primary key(t, dev, app)) without rowid")     # told by Stremio itself
    if "video" not in [c[1] for c in db.execute("pragma table_info(known)")]: db.execute("alter table known add column video int default 0")
    if "host" not in [c[1] for c in db.execute("pragma table_info(device)")]: db.execute("alter table device add column host text")
    if "first" not in [c[1] for c in db.execute("pragma table_info(device)")]:
        db.execute("alter table device add column first int")
        db.execute("update device set first = (select min(hour) from traffic where traffic.dev = device.dev)"); db.commit()
    return db

SELF = "self"                                    # stands for the server until its ID is filled in

def read_sets():
    for way in ("up", "down"):
        for item in json.loads(run("nft", "-j", "list", "set", "ip", "zflow", way))["nftables"]:
            for e in item.get("set", {}).get("elem", []):
                e = e["elem"]; dev, server = e["val"]["concat"]
                yield way, dev, server, e["counter"]["bytes"]
        for item in json.loads(run("nft", "-j", "list", "set", "ip", "zflow", "self_" + way))["nftables"]:
            for e in item.get("set", {}).get("elem", []): yield way, SELF, e["elem"]["val"], e["elem"]["counter"]["bytes"]

def own_addresses():
    """(ID, [addresses]) of the server. Its cable and Wi-Fi count as one device."""
    cards = {c["ifname"]: c for c in json.loads(run("ip", "-j", "addr"))}
    return cards[IFACE]["address"], [a["local"] for n in (IFACE, WIFI) for a in cards.get(n, {}).get("addr_info", []) if a["family"] == "inet"]

def choices(path=CHOICES):
    """(record websites?, {site: app}) as set on the dashboard. Without a choice websites are recorded."""
    try:
        with open(path, encoding="utf-8") as f: d = json.load(f)
        return d.get("on") is not False, {k: v for k, v in (d.get("apps") or {}).items() if isinstance(v, str)}
    except (OSError, ValueError, AttributeError): return True, {}

CLEARED = 20                                     # seconds: rows this much newer than the request are later visits, and stay

def cleared(path=CHOICES):
    """[(site, device or "" for all, time)]: websites the owner took off the list."""
    try:
        with open(path, encoding="utf-8") as f: return [(str(x["site"]), str(x["dev"]), int(x["at"])) for x in json.load(f).get("clear") or []]
    except (OSError, ValueError, KeyError, TypeError, AttributeError): return []

def forget(db, gone):
    """Deletes these websites, and overwrites them in the file."""
    db.execute("pragma secure_delete = on")
    db.executemany("delete from site where site = ? and ? in ('', dev) and last <= ?", [(s, d, t + CLEARED) for s, d, t in gone]); db.commit()

def add_step(db, now, who, what, down, up, video, torrent=0):
    """video: bytes that arrive as fast as they are watched, so that their speed tells the quality. A torrent loads faster than that."""
    film = category(what) == "Video"
    used = now if (video + torrent if film else down + up) >= 20000 else None  # less is an app idling in the background
    db.execute("insert into slot values(?,?,?,?,?,?,?,?,?) on conflict do update set down=down+excluded.down, up=up+excluded.up, video=video+excluded.video, "
               "first=coalesce(first, excluded.first), last=coalesce(excluded.last, last), busy=busy+excluded.busy",
               (now - now % (60 if film else 300), who, what, down, up, video, used, used, POLL if used else 0))

def store(db, readings, namer, last, mac, now, sites=True):
    now, seen, total, pages = int(now), set(), {}, {}
    for way, dev, server, count in readings:
        key = (way, dev, server); seen.add(key)
        old = last.get(key, 0); add = count - old if count >= old else count
        if not add: continue
        what = namer.lookup(dev, server)
        if what is None: continue                # still looking it up: count it next time
        last[key] = count
        ip = mac.get("self_ip", dev) if dev == SELF else dev
        x = total.setdefault((mac.get(dev, dev), what), [ip, 0, 0, 0, 0])
        x[1 if way == "down" else 2] += add
        if way == "down" and namer.peer.get((ip, server)): x[4] += add
        elif way == "down" and namer.video.get(server): x[3] += add
        page = "" if namer.peer.get((ip, server)) else namer.sites.get((ip, server)) or namer.site_of.get(server) or ""
        if page or what == OTHER:                # "" = a connection that never gave a name
            y = pages.setdefault((mac.get(dev, dev), page, what), [0, 0]); y[way == "up"] += add
    for (who, what), (ip, down, up, video, torrent) in total.items():
        for table, when in (("traffic", now // 3600), ("live", now)):
            db.execute(f"insert into {table} values(?,?,?,?,?) on conflict do update set down=down+excluded.down, up=up+excluded.up", (when, who, what, down, up))
        db.execute("insert into device(dev, ip, seen, first) values(?,?,?,?) on conflict do update set ip=excluded.ip, seen=excluded.seen", (who, ip, now, now // 3600))
        add_step(db, now, who, what, down, up, video, torrent)
    visits, namer.visits = namer.visits, {}
    if sites:
        opened = {}
        for (dev, *key), n in list(visits.items()): opened[mac.get(dev, dev), *key] = opened.get((mac.get(dev, dev), *key), 0) + n
        db.executemany("insert into site values(?,?,?,?,?,?,?,?) on conflict do update set down=down+excluded.down, up=up+excluded.up, visits=visits+excluded.visits, last=excluded.last",
                       [(now // 3600, *k, *pages.get(k, (0, 0)), opened.get(k, 0), now) for k in {**pages, **opened}])
    for key in [k for k in last if k not in seen]: del last[key]
    db.execute("delete from live where t < ?", (now - 3700,))
    fresh, namer.fresh = namer.fresh, {}
    db.executemany("replace into known(server, app, seen, video) values(?,?,?,?)", [(ip, what, now, int(bool(namer.video.get(ip)))) for ip, what in list(fresh.items()) if what != OTHER])
    db.commit()

def leases(path="/var/lib/misc/dnsmasq.leases"):
    """{ip: (mac, name)} from the server's own address list. More reliable than the network's
    address table: a Wi-Fi extender can show its own ID for every device behind it."""
    try:
        with open(path, encoding="utf-8", errors="replace") as f: rows = [x.split() for x in f]
    except OSError: return {}
    return {r[2]: (r[1].lower(), "" if r[3] == "*" else r[3][:40]) for r in rows if len(r) >= 4 and r[2].count(".") == 3}

def main():
    subprocess.run(["nft", "delete", "table", "ip", "zflow"], capture_output=True)
    run("nft", "-f", "-", input=RULES)
    namer, last, mac, db, purge = Namer(), {}, {}, open_db(), 0
    slow = limits.Limiter(IFACE); namer.opened, namer.opened_other, namer.serves = slow.opened, slow.carries_other, slow.serves; placed = None
    closer = namer.closer = limits.Blocker(slow, limits.blocks(), {ip: m for ip, (m, _) in leases().items()}); found = {}; kept = True; forgotten = set()
    # Connections that are already open: use the apps learned in the last day.
    for server, what, video in db.execute("select server, app, video from known where seen > ? order by seen", (int(time.time()) - 86400,)).fetchall():
        namer.server[server] = what; namer.video[server] = bool(video)
        if video and what == "Facebook": slow.serves(server)
    def guarded(f, *a):
        try: f(*a)
        except BaseException as e: print("stopping:", repr(e), file=sys.stderr, flush=True)
        os._exit(1)                   # systemd starts it again
    namer.own = {socket.inet_aton(a) for a in own_addresses()[1]}      # before listening, so that nothing is missed
    learn(choices()[1])
    threading.Thread(target=guarded, args=(stremio_loop, namer, found), daemon=True).start()
    for todo in (slow.todo, slow.later): threading.Thread(target=guarded, args=(slow.loop, todo), daemon=True).start()
    threading.Thread(target=guarded, args=(sniff_loop, namer), daemon=True).start()
    threading.Thread(target=guarded, args=(name_loop,), daemon=True).start()
    for _ in range(4): threading.Thread(target=namer.reverse_loop, daemon=True).start()
    while True:
        time.sleep(POLL)
        # keep earlier entries: a device that just left still belongs to its own ID, not to its address
        mac.update({n["dst"]: n["lladdr"] for n in json.loads(run("ip", "-j", "-4", "neigh")) if "lladdr" in n})
        lease = leases(); mac.update({ip: m for ip, (m, _) in lease.items()})
        me, mine = own_addresses(); namer.own = {socket.inet_aton(a) for a in mine}
        mac.update({a: me for a in [SELF, *mine]}); mac["self_ip"] = mine[0] if mine else SELF
        lease[mac["self_ip"]] = (me, socket.gethostname())
        sites, given = choices(); learn(given)
        if kept and not sites:                   # switched off: forget them, and leave no trace in the file
            db.execute("pragma secure_delete = on"); db.execute("delete from site"); db.commit()
            try: db.execute("vacuum")
            except sqlite3.OperationalError: pass                                # someone is reading; the rows are already overwritten
        kept = sites
        gone = [x for x in cleared() if x not in forgotten]
        if gone: forget(db, gone); forgotten.update(x for x in gone if time.time() > x[2] + CLEARED + 10)
        store(db, list(read_sets()), namer, last, mac, time.time(), sites)
        for a, (t, step) in list(found.items()): db.execute("insert or replace into quality values(?,?,?,?)", (t - t % 60, mac.get(a, a), STREMIO, step)); found.pop(a, None)
        where = {}
        for a, m in mac.items():
            if m != me and a.count(".") == 3 and ipaddress.ip_address(a) in LAN: where.setdefault(m, []).append(a)
        try: got = slow.sync(limits.wanted(), where, {d: r["level"] for d, r in limits.internet().items() if limits.active(r)})
        except (OSError, subprocess.SubprocessError) as e:                      # counting goes on; tried again in the next round
            print("limit not set:", repr(e)[:120], (getattr(e, "stderr", "") or "").strip()[:200], file=sys.stderr, flush=True); got = {}
        rules = limits.blocks()
        try: closer.sync(rules, dict(mac), list(namer.open.items()), {(d, s) for _, d, s in last if d != SELF and socket.inet_aton(d) not in namer.own}, namer.told)
        except (OSError, subprocess.SubprocessError) as e:
            print("block not set:", repr(e)[:120], (getattr(e, "stderr", "") or "").strip()[:200], file=sys.stderr, flush=True); closer.rules = {}
        counts, closer.counts = closer.counts, {}
        db.executemany("insert into refused values(?,?,?,?) on conflict do update set n=n+excluded.n, last=excluded.last", [(w, mac.get(a, a), n, int(time.time())) for (w, a), n in counts.items()])
        for (w,) in db.execute("select distinct what from refused").fetchall():
            if w not in rules: db.execute("delete from refused where what = ?", (w,))
        if got != placed:
            db.execute("delete from limited"); db.executemany("insert into limited values(?,?,?)", [(d, a, v) for d, x in got.items() for a, v in x.items()]); placed = got
        db.executemany("update device set host=? where dev=? and host is not ?", [(h, m, h) for m, h in lease.values() if h]); db.commit()
        if time.time() - purge > 86400:
            purge = time.time()
            db.execute("delete from traffic where hour < ?", (int(purge // 3600) - KEEP_DAYS * 24,))
            db.execute("delete from site where hour < ?", (int(purge // 3600) - SITE_DAYS * 24,))
            for t in ("slot", "quality"): db.execute(f"delete from {t} where t < ?", (int(purge) - 35 * 86400,))
            db.execute("delete from known where seen < ?", (int(purge) - 86400,)); db.commit()

if __name__ == "__main__": main()
