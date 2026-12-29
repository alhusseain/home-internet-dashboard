# A fresh Ubuntu Server in a container, only for the test. RELEASE can be another Ubuntu version.
ARG RELEASE=26.04
FROM ubuntu:$RELEASE
RUN apt-get update -qq && DEBIAN_FRONTEND=noninteractive apt-get install -y -qq --no-install-recommends systemd systemd-sysv dbus udev netplan.io iproute2 iputils-ping iptables procps openssl ca-certificates curl \
    nftables dnsmasq-base bind9-dnsutils python3 python3-cryptography python3-yaml >/dev/null && rm -rf /var/lib/apt/lists/*
RUN apt-get update -qq && DEBIAN_FRONTEND=noninteractive apt-get install -y -qq --no-install-recommends udhcpc tzdata >/dev/null && rm -rf /var/lib/apt/lists/*
STOPSIGNAL SIGRTMIN+3
CMD ["/bin/bash", "-c", "mount -o remount,rw /sys/fs/cgroup; mount -o remount,rw /proc/sys; exec /sbin/init"]
