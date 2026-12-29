"""Time in use and estimated video quality for one app, from the recorded steps.

Quality cannot be read, because video is encrypted. It is estimated from how fast the video arrives:
a player first loads a minute or two ahead, then loads as fast as it plays. So the start of a
session is left out, and the steady speed after it gives the quality.

The YouTube limits were fitted on the data rates YouTube states for 24 videos (443 formats, December 2026).
On videos not used for the fit they gave the exact quality in 65% of cases, and in 97% at most one step off."""
from bisect import bisect_right

QUALITY = ("360p or less", "480p", "720p", "1080p", "1440p or 4K")
LIMITS = {"YouTube": (.4, .7, 1.5, 4.5), "Twitch": (1, 2, 4.2, 9), "Kick": (1, 2, 4.2, 9),
          "Stremio": (.5, .9, 1.8, 10)}                                                        # films of about two hours at their usual file sizes: a rough guide
# Mbit/s where the next quality starts
OTHERS = (.6, 1.2, 2.5, 7)                                                                      # not fitted: a rough guide
PACE, PACE_LIMITS = ("Light", "Medium", "Heavy"), {"Calls and meetings": (.3, 2), "Music": (.14, .28)}
GAP, WARMUP, WINDOW, SHORTEST = 300, 120, 150, 300                                              # seconds

def level(mbit, limits): return sum(mbit >= x for x in limits)

def sessions(rows):
    """rows: (dev, t, down, up, video, first, last, busy), sorted by dev and t. Steps closer than GAP belong together."""
    out = []
    for dev, _, down, up, video, first, last, busy in rows:
        if first is None: continue
        s = out[-1] if out else None
        if not s or s["dev"] != dev or first - 10 - s["end"] > GAP:
            s = {"dev": dev, "start": first - 10, "end": first - 10, "down": 0, "up": 0, "busy": 0, "steps": []}; out.append(s)
        s["steps"].append((max(first - 10, s["end"]) if s["steps"] else first - 10, last, down, up, video))
        s["end"] = max(s["end"], last); s["down"] += down; s["up"] += up; s["busy"] += busy
    return out

def spread(use, dev, start, end, lv):
    """Add the seconds from start to end to the clock hours they fall in."""
    while start < end:
        stop = min(end, (start // 3600 + 1) * 3600)
        k = (dev, start // 3600, lv); use[k] = use.get(k, 0) + stop - start; start = stop

def watch(s, limits, use, told={}):
    """Seconds per quality in one video session; -1 when it cannot be told: too short, or loaded faster than it plays.
    told: {(device, minute): quality} where the player itself said so."""
    a, z, seen = s["start"], s["end"], {}
    paced = sum(x[4] for x in s["steps"]) >= s["down"] * .1
    said = [told.get((s["dev"], m)) for m in range(a // 60 - 3, z // 60 + 4)] if told else []
    if any(x is not None for x in said):
        for m in range(a, z, 60):
            i = m // 60 - a // 60 + 3; near = sorted(((abs(j - i), x) for j, x in enumerate(said) if x is not None))[0]
            end = min(m + 60, z); seen[near[1]] = seen.get(near[1], 0) + end - m; spread(use, s["dev"], m, end, near[1])
        return seen, None
    if z - a < SHORTEST or not paced: spread(use, s["dev"], a, z, -1); return {-1: z - a}, None
    calm, ends, sums = a + WARMUP, [a], [0]
    for x, y, _, _, v in s["steps"]: ends += [x, y]; sums += [sums[-1], sums[-1] + v]
    def upto(t):                                 # bytes that had arrived by then
        i = bisect_right(ends, t)
        return sums[-1] if i == len(ends) else sums[i-1] + (sums[i] - sums[i-1]) * (t - ends[i-1]) / (ends[i] - ends[i-1])
    for m in range(a, z, 60):
        end = min(m + 60, z); mid = min(max((m + end) // 2, calm + WINDOW // 2), z - WINDOW // 2)
        lo, hi = max(calm, mid - WINDOW), min(z, mid + WINDOW)
        lv = level((upto(hi) - upto(lo)) * 8e-6 / (hi - lo), limits); seen[lv] = seen.get(lv, 0) + end - m; spread(use, s["dev"], m, end, lv)
    return seen, (upto(z) - upto(calm)) * 8e-6 / (z - calm)

def pace(s, limits, use):
    """Seconds of light, medium and heavy use in one session of any other app."""
    seen, before = {}, s["start"]
    for x, y, down, up, _ in s["steps"]:
        y = max(y, before); lv = level((down + up) * 8e-6 / max(y - before, 30), limits)
        seen[lv] = seen.get(lv, 0) + y - before; spread(use, s["dev"], before, y, lv); before = y
    return seen, (s["down"] + s["up"]) * 8e-6 / max(s["end"] - s["start"], 30)

def used(rows):
    """Sessions with real use; a short sign of life in the background does not count."""
    return [s for s in sessions(rows) if s["busy"] >= 30]

def report(rows, app, kind, told={}):
    use, out, video = {}, [], kind == "Video"
    for s in used(rows):
        seen, mbit = watch(s, LIMITS.get(app, OTHERS), use, told) if video else pace(s, PACE_LIMITS.get(kind, (.5, 3)), use)
        out.append([s["dev"], s["start"], s["end"], s["down"], s["up"], max(seen, key=seen.get), None if mbit is None else round(mbit, 2)])
    return {"video": video, "fitted": app == "YouTube", "told": bool(told), "levels": QUALITY if video else PACE, "use": [[*k, v] for k, v in use.items()], "sessions": sorted(out, key=lambda x: -x[1])}
