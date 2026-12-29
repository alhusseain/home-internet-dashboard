"""Limits the video quality of YouTube and Facebook per device, by slowing down only their video; makes all internet of a
device slower or switches it off; and closes apps and websites for a device (Blocker, at the end).

Both pick the quality that fits the speed they get (YouTube when its quality is on Auto). So a device with a limit
gets that app's video at the speed the quality needs, and everything else at full speed.
YouTube: single connections are slowed, because it shares its addresses with Google Play and others. Its apps move a slow
connection to a new port without saying what it is. So once a device gets YouTube's video from a server, everything
between those two is slowed, except connections that are known to carry something else.
Facebook: its app gets videos, Reels and pictures from the same servers, over the same connections. So everything from those
addresses is slowed, except connections that are known to carry something else (Instagram can share the address). The first
2 MB after a pause come at full speed, enough for the pictures of a page."""
import json, queue, subprocess, sys, time
from datetime import datetime
from zoneinfo import ZoneInfo

# kbit/s. Chosen with the data rates of 24 YouTube and 192 public Facebook videos (December 2026): the quality named is the
# typical one, often one step lower or higher, because every video needs a different speed. The data used per hour cannot go
# over the limit. Too slow even for the lowest quality of a Facebook video: 21% at 360p, 5% at 480p, none from 720p.
LEVELS = {"360p": 500, "480p": 800, "720p": 1600, "1080p": 3000}
FILE = "/var/lib/homenet-dashboard/limits.json"            # written by the dashboard: {device ID: {app: level}}
BLOCKS = "/var/lib/homenet-dashboard/blocks.json"          # the same: {app or website: {device ID or "*": closed or not}}
APPS = {"YouTube": "slowed", "Facebook": "slowed_fb"}    # app: the table of devices whose video from it is slowed
BURST = {"Facebook": "2m"}                                # what may come at full speed after a pause; for others 16 kB
NET = "/var/lib/homenet-dashboard/internet.json"           # the same: {device: {"level": "off" or a speed, and maybe "from", "to", "zone"}}
SPEEDS, OFF = {"5": 5000, "2": 2000, "1": 1000, "0.5": 500}, "off"      # Mbit/s: kbit/s for everything that a device downloads
ALL, NONE = "*", "none"                                  # the choice for every device; a device that is left out of it

RULES = """
add table ip zlimit
add map ip zlimit slowed {{ type ipv4_addr : classid; }}
add map ip zlimit slowed_fb {{ type ipv4_addr : classid; }}
add map ip zlimit slowed_all {{ type ipv4_addr : classid; }}
add set ip zlimit off {{ type ipv4_addr; }}
add set ip zlimit apart {{ type ipv4_addr . inet_service . ipv4_addr; flags dynamic,timeout; timeout 1h; size 65535; }}
add set ip zlimit fb_video {{ type ipv4_addr; flags dynamic,timeout; timeout 7d; size 4096; }}
add set ip zlimit flows {{ type ipv4_addr . inet_service . ipv4_addr; flags dynamic,timeout; timeout 10m; size 65535; }}
add set ip zlimit video_from {{ type ipv4_addr . ipv4_addr; flags dynamic,timeout; timeout 1h; size 65535; }}
add set ip zlimit other {{ type ipv4_addr . inet_service . ipv4_addr; flags dynamic,timeout; timeout 1h; size 65535; }}
add set ip zlimit closed_tcp {{ type ipv4_addr . inet_service . ipv4_addr; flags dynamic,timeout; timeout 1h; size 65535; }}
add set ip zlimit closed_udp {{ type ipv4_addr . inet_service . ipv4_addr; flags dynamic,timeout; timeout 3m; size 65535; }}
add set ip zlimit closed_from {{ type ipv4_addr . ipv4_addr; flags dynamic,timeout; timeout 1h; size 65535; }}
add set ip zlimit closed_to {{ type ipv4_addr . ipv4_addr; flags dynamic,timeout; timeout 1h; size 65535; }}
add set ip zlimit cut {{ type ipv4_addr . ipv4_addr; flags timeout; timeout 30s; size 65535; }}
add chain ip zlimit refuse
flush chain ip zlimit refuse
add rule ip zlimit refuse meta l4proto tcp reject with tcp reset
add rule ip zlimit refuse reject
add chain ip zlimit slow {{ type filter hook forward priority 12; policy accept; }}
flush chain ip zlimit slow
delete set ip zlimit other
add rule ip zlimit slow iifname "{card}" oifname "{card}" ip saddr @off jump refuse
add rule ip zlimit slow iifname "{card}" oifname "{card}" ip daddr @off drop
add rule ip zlimit slow iifname "{card}" oifname "{card}" ip saddr . ip daddr @closed_to update @closed_to {{ ip saddr . ip daddr }} jump refuse
add rule ip zlimit slow iifname "{card}" oifname "{card}" ip daddr . ip saddr @closed_to drop
add rule ip zlimit slow iifname "{card}" oifname "{card}" ip saddr . ip daddr @cut jump refuse
add rule ip zlimit slow iifname "{card}" oifname "{card}" ip daddr . ip saddr @cut drop
add rule ip zlimit slow iifname "{card}" oifname "{card}" tcp flags & (syn | ack) == syn ip saddr . tcp sport . ip daddr @closed_tcp delete @closed_tcp {{ ip saddr . tcp sport . ip daddr }}
add rule ip zlimit slow iifname "{card}" oifname "{card}" ip saddr . tcp sport . ip daddr @closed_tcp jump refuse
add rule ip zlimit slow iifname "{card}" oifname "{card}" ip daddr . tcp dport . ip saddr @closed_tcp drop
add rule ip zlimit slow iifname "{card}" oifname "{card}" ip saddr . udp sport . ip daddr @closed_udp update @closed_udp {{ ip saddr . udp sport . ip daddr }} jump refuse
add rule ip zlimit slow iifname "{card}" oifname "{card}" ip daddr . udp dport . ip saddr @closed_udp drop
add rule ip zlimit slow iifname "{card}" oifname "{card}" udp dport 443 @th,64,1 0 ip saddr . ip daddr @closed_from ip saddr . udp sport . ip daddr != @apart jump refuse
add rule ip zlimit slow iifname "{card}" oifname "{card}" udp sport 443 @th,64,1 0 ip daddr . ip saddr @closed_from ip daddr . udp dport . ip saddr != @apart drop
add rule ip zlimit slow iifname "{card}" oifname "{card}" meta priority set ip daddr map @slowed_all
add rule ip zlimit slow iifname "{card}" oifname "{card}" meta l4proto {{ tcp, udp }} ip daddr . th dport . ip saddr @flows update @flows {{ ip daddr . th dport . ip saddr }} update @video_from {{ ip daddr . ip saddr }} meta priority set ip daddr map @slowed accept
add rule ip zlimit slow iifname "{card}" oifname "{card}" meta l4proto {{ tcp, udp }} ip daddr . th dport . ip saddr @apart update @apart {{ ip daddr . th dport . ip saddr }} accept
add rule ip zlimit slow iifname "{card}" oifname "{card}" meta l4proto {{ tcp, udp }} ip saddr @fb_video update @fb_video {{ ip saddr }} meta priority set ip daddr map @slowed_fb accept
add rule ip zlimit slow iifname "{card}" oifname "{card}" meta l4proto {{ tcp, udp }} ip daddr . ip saddr @video_from update @video_from {{ ip daddr . ip saddr }} meta priority set ip daddr map @slowed accept
"""

def run(*c, **k): return subprocess.run(c, capture_output=True, text=True, check=True, **k).stdout

def wanted(path=FILE):
    """{device: {app: level}} as set in the dashboard. Anything that is not a known app and level is ignored.
    A level without an app was saved when only YouTube could be limited."""
    try:
        with open(path, encoding="utf-8") as f: d = json.load(f)
        d = {k: {"YouTube": v} if isinstance(v, str) else v for k, v in d.items()}
        d = {k: {a: x for a, x in v.items() if a in APPS and isinstance(x, str) and (x in LEVELS or (x == NONE and k != ALL))} for k, v in d.items() if isinstance(v, dict)}
        return {k: v for k, v in d.items() if v}
    except (OSError, ValueError, AttributeError): return {}

def holds(levels, dev):
    """{app: level} that holds for a device: its own choice, or else the one for every device."""
    return {a: v for a, v in {**levels.get(ALL, {}), **levels.get(dev, {})}.items() if v != NONE}


def internet(path=NET):
    """{device: {"level": ...}} as set in the dashboard: how much internet a device gets, always or between two times of the day."""
    try:
        with open(path, encoding="utf-8") as f: d = json.load(f)
        return {k: r for k, r in d.items() if r.get("level") in (OFF, *SPEEDS)}
    except (OSError, ValueError, AttributeError): return {}

def active(rule, now=None):
    """Whether it holds at this moment. The times are those of the clock at home, also when that changes for the summer."""
    a, b = rule.get("from"), rule.get("to")
    if not a or not b or a == b: return True
    try: t = (now or datetime.now(ZoneInfo(rule["zone"]))).strftime("%H:%M")
    except (KeyError, ValueError, OSError): return True              # better too strict than silently not at all
    return a <= t < b if a < b else t >= a or t < b


class Limiter:
    def __init__(self, card):
        self.card, self.ids, self.now, self.ready = card, {}, None, False
        self.todo, self.later = queue.Queue(5000), queue.Queue(5000)              # what must be known at once, and what may take a moment

    def start(self):
        """Limits left by an earlier run stay in place until the first sync, so that a restart leaves no gap."""
        run("nft", "-f", "-", input=RULES.format(card=self.card)); self.ready = True

    def tc(self, *c): return run("tc", *c)
    def ours(self): return "qdisc htb 10: root" in self.tc("qdisc", "show", "dev", self.card)
    def clear(self):
        if self.ours(): self.tc("qdisc", "del", "dev", self.card, "root")
        self.ids = {}

    def opened(self, dev, port, server):
        """A device starts a YouTube video connection. Remembered for every device, so a new limit works at once."""
        self.note("flows", f"{dev} . {port} . {server}"); self.note("video_from", f"{dev} . {server}", self.later)

    def carries_other(self, dev, port, server):
        """A connection with something else than video. Not slowed when it shares the server with that video."""
        self.note("apart", f"{dev} . {port} . {server}", self.later)

    def serves(self, server):
        """This address sends Facebook's videos and pictures."""
        self.note("fb_video", server)

    def note(self, name, x, todo=None):
        try: (todo or self.todo).put_nowait((name, x))
        except queue.Full: pass                          # only when limits do not work at all

    def loop(self, todo):
        """Runs once for each of the two queues, so that the one that may take a moment does not hold up the other."""
        while True:
            while not self.ready: time.sleep(.2)         # what is learned at the start is kept until then
            new = {todo.get()}
            while not todo.empty(): new.add(todo.get())
            for name in sorted({n for n, _ in new}):
                try: run("nft", "add", "element", "ip", "zlimit", name, "{ " + ", ".join(x for n, x in new if n == name) + " }")
                except subprocess.CalledProcessError as e: print("limit: connection not noted:", e.stderr.strip()[:200], file=sys.stderr, flush=True)

    def sync(self, levels, addresses, net={}):
        """levels: as from wanted(); addresses: {device: [IPv4]}; net: {device: OFF or a speed}. Returns the limits that are really
        in place. Called every few seconds. An error here must not stop the recorder: it is reported and tried again."""
        if not self.ready: self.start()
        here = {d: x for d, ips in addresses.items() if ips and (x := {**holds(levels, d), **({"Internet": net[d]} if d in net else {})})}
        shut = sorted(ip for d in here if net.get(d) == OFF for ip in addresses[d]); lanes, maps = {}, {m: {} for m in (*APPS.values(), "slowed_all")}
        for d, x in here.items():                        # lane: (lane it is a part of, what it always gets, the most it gets, burst)
            all_, inside = SPEEDS.get(x.get("Internet")), None
            if all_:                                     # video keeps its own limit, and together it is never more than the speed chosen
                inside = d, "all"; lanes[inside] = None, all_, all_, "16k"; lanes[d, "rest"] = inside, all_ // 2, all_, "16k"
                maps["slowed_all"].update({ip: (d, "rest") for ip in addresses[d]})
            for a, v in x.items():
                if a not in APPS: continue
                k = (d, a, "inside") if all_ else (d, a); most = min(LEVELS[v], all_ or LEVELS[v])
                lanes[k] = inside, min(most, all_ // 4) if all_ else most, most, BURST.get(a, "16k"); maps[APPS[a]].update({ip: k for ip in addresses[d]})
        want = lanes, maps, shut
        if want == self.now and (not lanes or self.ours()): return here
        self.now = None                                  # if anything below fails, all of it is done again next time
        if lanes:
            if not self.ids: self.clear()                # left by an earlier run
            if not self.ours():                          # everything without a class passes untouched ("default 0")
                self.tc("qdisc", "replace", "dev", self.card, "root", "handle", "10:", "htb", "default", "0"); self.ids = {}
            for k, (part_of, rate, most, burst) in lanes.items():
                new = k not in self.ids
                if new: self.ids[k] = next(n for n in range(1, 4096) if n not in self.ids.values())
                c = f"10:{self.ids[k]:x}"
                self.tc("class", "replace", "dev", self.card, "parent", f"10:{self.ids[part_of]:x}" if part_of else "10:", "classid", c, "htb", "rate", f"{rate}kbit", "ceil", f"{most}kbit", "burst", burst, "cburst", burst)
                if new and k[1:] != ("all",): self.tc("qdisc", "replace", "dev", self.card, "parent", c, "fq_codel", "limit", "1000", "target", "60ms", "interval", "400ms")
        new = "flush set ip zlimit off\n" + (f"add element ip zlimit off {{ {', '.join(shut)} }}\n" if shut else "")
        for m, x in maps.items():
            new += f"flush map ip zlimit {m}\n" + (f"add element ip zlimit {m} {{ {', '.join(f'{ip} : 10:{self.ids[k]:x}' for ip, k in x.items())} }}\n" if x else "")
        run("nft", "-f", "-", input=new)
        if not lanes: self.clear()
        for k in [k for k in reversed(self.ids) if k not in lanes]:              # the parts of a lane go before the lane itself
            self.tc("class", "del", "dev", self.card, "classid", f"10:{self.ids[k]:x}"); del self.ids[k]
        self.now = want
        return here


def blocks(path=BLOCKS):
    """{app or website: {device or "*": closed or not}} as set in the dashboard. A device's own choice wins from "*"."""
    try:
        with open(path, encoding="utf-8") as f: d = json.load(f)
        return {k: x for k, v in d.items() if (x := {a: b for a, b in v.items() if isinstance(b, bool)})}
    except (OSError, ValueError, AttributeError): return {}

def closed(rule, dev): return bool(rule) and rule.get(dev, rule.get(ALL, False))

class Blocker:
    """Closes apps and websites for a device, by the name that a connection shows when it opens. So it does not matter which
    DNS the device uses, and other websites at the same address stay open.
      closed_tcp, closed_udp: single connections (device . port . server). A new TCP connection may use the same port again.
      closed_from: QUIC may move to a new port without a name; closed unless it is known to be something else
      closed_to:   everything between a device and a server, for apps that have addresses of their own and hide their name
      cut:         the same for 30 seconds, for connections that were open before the recorder started"""
    SETS = ("closed_tcp", "closed_udp", "closed_from", "closed_to", "cut")

    def __init__(self, limiter, rules=None, dev_of=None):
        self.limiter, self.rules, self.dev_of, self.counts, self.held = limiter, rules or {}, dev_of or {}, {}, {}

    def rule(self, ip, name, app):
        """The app or website whose rule closes this connection; None if it may stay. A new device falls under "*"."""
        if not self.rules: return None
        dev, p = self.dev_of.get(ip, ""), name.split(".")
        return next((w for w in (app, *(".".join(p[i:]) for i in range(len(p)))) if closed(self.rules.get(w), dev)), None)

    def refuse(self, what, ip, port, server, proto, alone):
        self.limiter.note("closed_tcp" if proto == 6 else "closed_udp", f"{ip} . {port} . {server}")
        if proto != 6: self.limiter.note("closed_from", f"{ip} . {server}")
        if alone: self.hold(ip, server)
        self.counts[what, ip] = self.counts.get((what, ip), 0) + 1

    def hold(self, ip, server):
        if time.time() - self.held.get((ip, server), 0) > 1800: self.held[ip, server] = time.time(); self.limiter.note("closed_to", f"{ip} . {server}")

    def sync(self, rules, dev_of, opened, pairs, told):
        """opened: {(device, port, server, protocol): (name, app)}; pairs: (device, server) with recent traffic;
        told(device, server): (website, app, whether the address belongs to that app alone). Called every few seconds."""
        if not self.limiter.ready: self.limiter.start()
        changed = rules != self.rules; self.rules, self.dev_of = rules, dev_of
        if changed:
            time.sleep(.3)                               # what was noted under the old rules must be in the sets before they are emptied
            run("nft", "-f", "-", input="".join(f"flush set ip zlimit {s}\n" for s in self.SETS)); self.held = {}
            known = set()
            for (ip, port, server, proto), (name, app) in opened:
                known.add((ip, server)); what = self.rule(ip, name, app)
                if what: self.refuse(what, ip, port, server, proto, False)
        if not rules: return
        for ip, server in pairs:
            page, app, alone = told(ip, server)
            if app and self.rule(ip, page, app):
                if alone: self.hold(ip, server)
                elif changed and (ip, server) not in known: self.limiter.note("cut", f"{ip} . {server}")
