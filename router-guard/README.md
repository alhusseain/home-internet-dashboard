# Router guard

Some routers lose their internet name and password, or start handing out addresses again, after a power cut or a reset. This notices when the router restarts, looks whether it still has its settings, and puts them back if not:

- the internet name and password of your provider,
- DHCP off (IPv4 and IPv6), so that devices keep going through the server,
- the Wi-Fi name and password.

If everything is in order, it changes nothing and does not even sign in.

**Only for the Huawei HG630 V2** with the software that TE Data (WE, Egypt) puts on it. Every router has other pages, so on another model it will not get past the sign-in. It was tested against a pretend router built after the real one's pages. On a real router it has not saved any settings yet.

## Install

Finish the [setup](../README.md) first, up to and including the whole house. Then, in the main folder:

```bash
sudo router-guard/install.sh setup
```

It asks for the names and passwords, and tries the sign-in without changing anything. Only if that works does it start.

```bash
sudo router-guard/install.sh test      # sign in and say what it would change; changes nothing
sudo router-guard/install.sh remove    # take it off again, with the passwords
sudo journalctl -u homenet-router      # what it did
```

## Your passwords

They are in `/etc/homenet-router.env`, which only root can read, and are never written to the log. They go only to the device with your router's hardware address. Each password is tried once per restart, because three wrong ones lock this router for a minute.
