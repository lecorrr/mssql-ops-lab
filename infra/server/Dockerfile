# A server as a hosting team would hand it over: Ubuntu 22.04 with systemd, SSH that takes keys only, and
# packages of the operating system itself. SQL Server is not in here. Ansible installs it afterwards, from
# files that were checked, because these servers have no way to the internet.
#
# Ubuntu 22.04 and not 24.04, because Microsoft builds Integration Services 2022 for 22.04 and no newer.
FROM ubuntu:22.04@sha256:f8094bc50f643efc04935a4bc01e4050c7e117cfaefc6653c8215aa876f7762f

ENV DEBIAN_FRONTEND=noninteractive

# The third line is the cluster, the fourth what Microsoft's packages depend on.
RUN apt-get update -qq \
 && apt-get install -y -qq --no-install-recommends \
        systemd systemd-sysv dbus dbus-user-session openssh-server sudo python3 python3-apt ca-certificates curl jq \
        iproute2 iputils-ping iputils-arping procps less locales tzdata logrotate nftables hostname lsof \
        pacemaker pacemaker-cli-utils corosync pcs resource-agents \
        libatomic1 libunwind8 libnuma1 libc++1 libsss-nss-idmap0 libsasl2-2 libsasl2-modules-gssapi-mit libldap-2.5-0 \
        libpam0g libgssapi-krb5-2 libarchive13 libcap2-bin gdb gawk openssl unixodbc odbcinst \
 && locale-gen en_US.UTF-8 uk_UA.UTF-8 \
 && apt-get clean \
 && rm -rf /var/lib/apt/lists/* /etc/ssh/ssh_host_*

# The host keys are made at the first boot, so every server has its own. The cluster stays off until
# Ansible has given it a configuration. A container has no hardware clock, console or disks to look after.
RUN useradd --create-home --shell /bin/bash --uid 1000 ansible \
 && printf 'ansible ALL=(ALL) NOPASSWD: ALL\n' > /etc/sudoers.d/ansible \
 && chmod 0440 /etc/sudoers.d/ansible \
 && mkdir -p /etc/ssh/authorized_keys \
 && printf '%s\n' \
        'AuthorizedKeysFile /etc/ssh/authorized_keys/%u' \
        'PasswordAuthentication no' \
        'KbdInteractiveAuthentication no' \
        'PermitRootLogin no' \
        > /etc/ssh/sshd_config.d/10-lab.conf \
 && printf '[Unit]\nBefore=ssh.service\nConditionPathExists=!/etc/ssh/ssh_host_ed25519_key\n[Service]\nType=oneshot\nExecStart=/usr/bin/ssh-keygen -A\n[Install]\nWantedBy=multi-user.target\n' \
        > /etc/systemd/system/ssh-host-keys.service \
 && systemctl enable ssh.service ssh-host-keys.service \
 && systemctl disable pacemaker.service corosync.service pcsd.service pcsd-ruby.service logd.service e2scrub_all.timer \
 && systemctl mask getty.target console-getty.service systemd-udevd.service systemd-udev-trigger.service \
        systemd-logind.service systemd-resolved.service systemd-timesyncd.service e2scrub_reap.service \
        apt-daily.timer apt-daily-upgrade.timer motd-news.timer fstrim.timer

# systemd shuts down in order on this signal. On any other it would be killed with SQL Server still writing.
STOPSIGNAL SIGRTMIN+3
CMD ["/sbin/init"]
