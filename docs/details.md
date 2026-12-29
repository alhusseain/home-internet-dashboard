# How it works

## The path of the data

Normally the router tells each device: "send everything for the internet to me". After `whole-house.sh on` and with the router's DHCP off, the server gives out the addresses instead, and names itself as the gateway. So it goes like this:

```
phone ──► server ──► router ──► internet
phone ◄── server ◄── router ◄── internet
```

The server has one cable, and the data passes over it twice, in and out. That is no problem on a gigabit cable. An old 100 Mbit/s card limits the whole house to less than that.

If the server also has Wi-Fi, that stays connected straight to the router. You can still reach the server over it when the cable has a problem, and it lets the server test the address service like a phone would.

## How it knows the app

The amounts come from counters in the Linux kernel, so they are exact. The app is recognised by the server name that a device sends openly when it opens a connection (in TLS, QUIC and HTTP). That name is looked up in the list in [`server/apps.py`](../server/apps.py). What is inside the connections is encrypted, and is not read.

To add an app for everyone, add its websites to that list. For yourself, assign a website to an app in the Websites tab.

## What is kept, and where

| What | How long |
|---|---|
| Use per device and app, per hour | 90 days |
| When apps were in use, and video quality | 35 days |
| Websites per device, unless switched off | 30 days |
| Detail of 10 seconds | the last hour |

It is in `/var/lib/homenet` (the figures) and `/var/lib/homenet-dashboard` (your names, limits and blocks) on the server. Nothing is sent anywhere.

With adult blocking on, name lookups go to Cloudflare instead of your provider. They are not recorded on the server.

## Limits

YouTube and Facebook choose the quality by the speed they get, so a limit slows only their video down. The speeds are in [`server/limits.py`](../server/limits.py): 500, 800, 1600 and 3000 kbit/s for 360p, 480p, 720p and 1080p. The app may still show another quality for a moment.

## Services

| Service | Does |
|---|---|
| `homenet-gateway` | passes on the traffic |
| `homenet-traffic` | counts, limits and blocks |
| `homenet-dashboard` | shows the page |
| `homenet-dhcp` | hands out addresses, and answers name lookups once adult blocking has been used |
| `homenet-family` | takes lookups to the family filter over HTTPS |
| `homenet-router` | the optional router guard |

## Settings for special cases

`/etc/homenet.conf` holds what you confirmed in the setup. To change something, run `sudo ./setup.sh` again, and after that `sudo ./whole-house.sh on` if the whole house uses it.

**A fixed address by hand.** `whole-house.sh on` gives the cable a fixed address through netplan, as Ubuntu Server uses it. If something else looks after your network, set the address yourself first. The script then leaves it alone.

**Slow pictures or videos with adult blocking on.** Some providers have servers of large websites in their own network, and only their own DNS gives those out. List such websites in `/etc/homenet.conf`, and they are looked up at your router instead of the filter:

```
LOCAL_SITES="facebook.com fbcdn.net cdninstagram.com tiktokcdn.com"
```

Then run `sudo ./whole-house.sh family on` again. Do not list websites that the filter must check.

**A firewall on the server.** If `ufw` is on, `setup.sh check` shows the three rules that devices need.

**Port 80 is taken.** The short address may not work then. The long one, with `:8099`, still does.

## Safety

- The dashboard listens only on the server's Tailscale address, and refuses every visitor that does not come from Tailscale. Anyone in your Tailscale network can open it and change limits, so think before you share that network.
- The page itself runs without administrator rights. The part that counts runs as root, but may only touch the network.
