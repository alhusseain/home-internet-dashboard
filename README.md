# Home internet dashboard

Turns a spare computer into the gateway of your home, and shows who uses the internet, how much, and for what. From the same page you can limit video quality, slow a device down, switch its internet off at night, or block an app or website.

![The overview: total use, the biggest user and app, use right now, and the monthly allowance](docs/overview.png)
<sub>All devices and numbers in the pictures are made up.</sub>

- **Per device and per app:** hundreds of apps recognised, live and up to 90 days back, with your monthly allowance and a forecast.
- **Limits:** YouTube at 360p to 1080p, Facebook videos and photos, or the whole device at a speed you choose, always or between two times of day.
- **Blocking:** an app or website, for one device or all. Adult sites for the whole house, if you want.
- **Private:** everything stays on your own computer. The page opens only on your own devices.
- **Extras:** a Windows desktop widget, and a read-only link for Claude.

It is plain Python and shell on top of what Linux already has (nftables, tc, dnsmasq). There is no cloud service, and nothing to change on your phones.

## Read this first

- **Your home will depend on this computer.** Once you finish step 5, no device at home has internet while it is off. [How to get back online without it](#if-the-internet-is-gone) takes a few minutes; keep it at hand.
- **Tell the people at home.** You will see which apps they use, and which websites (only the site, such as `bbc.co.uk`, never the page or what is in it). You can switch the recording of websites off under Settings, which also deletes them. Use this only on a network that is yours, and check what the law where you live asks for.

## What you need

| | |
|---|---|
| **A computer that stays on** | Any old laptop or mini PC, connected to the router **with a cable**. |
| **Ubuntu Server 24.04 or 26.04** | [Download](https://ubuntu.com/download/server) and [install guide](https://ubuntu.com/tutorials/install-ubuntu-server). Other Linux systems may work, but were not tried. |
| **A router you can sign in to** | You must be able to turn off its DHCP (the part that gives devices their addresses). Some routers from providers do not allow it. |
| **A free [Tailscale](https://tailscale.com) account** | The dashboard has no password. Instead, only your own devices on Tailscale can open it, at home and away. |

## Set it up

Run the commands on the server, at its own keyboard or over SSH.

### 1. Connect the server with a cable

Plug it into the router. Wi-Fi may stay on as a backup, but the cable does the work.

### 2. Install Tailscale

```bash
curl -fsSL https://tailscale.com/install.sh | sh
sudo tailscale up
```

Open the link it shows and sign in. Then install Tailscale on your phone or PC too, with the same account. In the [Tailscale admin page](https://login.tailscale.com/admin/machines), choose **Disable key expiry** for the server, or it signs itself out after some months.

### 3. Get the files and look at what it finds

```bash
git clone https://github.com/alhusseain/home-internet-dashboard.git
cd home-internet-dashboard
sudo ./setup.sh check
```

This changes nothing. It shows your network card, router and addresses, and what is still missing.

### 4. Install

```bash
sudo ./setup.sh
```

It asks you to confirm what it found, and Enter accepts each answer. At the end it shows the address of your dashboard, such as `http://homeserver/`. Open it on a device with Tailscale. So far only the server itself is on it, and nothing at home has changed.

**Want to try it with one device first?** On a Windows PC, run this in the `windows` folder, with the address of your server:

```powershell
powershell -ExecutionPolicy Bypass -File one-pc.ps1 on -Gateway 192.168.1.10
```

On a phone, set the Wi-Fi to a fixed address by hand and enter the server as the gateway (router). The device appears on the dashboard within a minute.

### 5. Bring in the whole house

```bash
sudo ./whole-house.sh on
```

The server now offers addresses too. Then, in this order:

1. Sign in to your router's page and turn **DHCP** off, usually under LAN. If there is IPv6, turn that off as well: devices that use IPv6 go around the server.
2. Turn the Wi-Fi on your phone off and on. Its Wi-Fi details must show the server's address as the gateway (router).
3. Check that the router is silent now:

   ```bash
   sudo ./whole-house.sh check
   ```

The other devices follow by themselves within hours, or as soon as they reconnect.

## Use it

![The Blocking tab: restrict a device, block an app or website, and what is blocked now](docs/blocking.png)

| To do this | Go here |
|---|---|
| Give devices names, enter your monthly allowance, stop recording websites | **Settings** |
| Limit YouTube or Facebook, for one device or all | **Devices** |
| Slow a device down or switch it off, always or between two times | **Blocking** |
| Block an app or website | **Blocking** |
| Block adult sites for the whole house (Cloudflare's family filter, also SafeSearch) | `sudo ./whole-house.sh family on` |
| See which device used an app, when, and in what quality | **Apps** |

**Widget for Windows:** install [Python](https://www.python.org/downloads/), then double-click `windows/home-internet-widget.pyw`. It asks once for the address of your dashboard. Right-click it to start it with Windows.

**Claude:** lets [Claude Code](https://claude.com/claude-code) answer questions such as "who used the most this week?". It can only read, and gets no website names. Device names, apps and times do go to Claude.

```bash
claude mcp add --scope user home-internet -e HOMENET_URL=http://homeserver -- python /path/to/claude/home_internet_mcp.py
```

**Router guard:** signs in to the router and sets the internet up again if the router lost its settings. Only for the Huawei HG630 V2; see [router-guard](router-guard/README.md).

## If the internet is gone

If the server is broken or off, let the router do its old job again:

1. Your device may not get an address by itself now. In its Wi-Fi settings, enter one by hand: an unused one such as `192.168.1.50`, mask `255.255.255.0`, and the router (often `192.168.1.1`) as gateway and DNS.
2. Open the router's page and turn **DHCP** on again.
3. Set your device back to automatic, and turn the Wi-Fi off and on, on every device.

If the server does run, these show what is wrong:

```bash
systemctl status 'homenet-*'
sudo journalctl -u 'homenet-*' -n 50
```

## Update or remove

```bash
git pull && sudo ./setup.sh
```

To remove it, turn DHCP on again on the router **first**. Then:

```bash
sudo ./whole-house.sh off
sudo ./setup.sh remove
```

The recorded history stays until you delete it; the last command says how.

## What it cannot do

- **Look inside a VPN.** It counts how much goes through, but not for what, and blocks for apps or websites do not work there. Switching a device off does.
- **Mobile data.** Only what goes over your home network counts.
- **IPv6.** Only IPv4 is counted, limited and blocked, so turn IPv6 off on the router.
- **Know every app.** Some connections hide their name and are counted under "Other". You can assign a website to an app yourself in the Websites tab.

## How it was tested

`tests/run.sh` installs everything in a pretend home (a router, a phone and the server) inside a Docker container without internet, uses it, and removes it again. It passes on Ubuntu 24.04 and 26.04. The programs come from one real home, where they ran under other names; this cleaned-up version has not yet been installed in a second one. If something does not work in yours, please [open an issue](https://github.com/alhusseain/home-internet-dashboard/issues), without passwords or names in it.

[How it works, and settings for special cases](docs/details.md) · [MIT license](LICENSE)
