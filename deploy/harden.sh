#!/usr/bin/env bash
# Optional security hardening for the Pi running the flight tracker.
# Raspberry Pi OS Lite 64-bit (Trixie). Independent of install.sh: run it
# before or after, and again later: a second run changes nothing, and options
# changed since the last run (TARGET_USER, ALLOW_LAN_SSH, REBOOT_TIME) take effect.
#
#   sudo TARGET_USER=<your admin user> ./deploy/harden.sh
#
# The device makes outbound connections only (flight data, weather, logos) and
# needs nothing inbound, so the firewall blocks all inbound traffic except
# Tailscale. That means: after this runs, SSH over the LAN stops working, and
# you administer the Pi over Tailscale (`tailscale ssh`, or ssh to its
# Tailscale address). The script refuses to run unless Tailscale is up, and
# unless the session you're running it from arrives over Tailscale.
#
# Options (environment variables):
#   TARGET_USER=name     required: the admin user, the only one sshd accepts;
#                        must exist, not be root, and be in the sudo group
#   ALLOW_LAN_SSH=1      also allow SSH (sshd's ports) in from the LAN, and skip the
#                        Tailscale checks: for a Pi without Tailscale
#   NO_SSH_KEYS_OK=1     run even though TARGET_USER has no SSH keys and this
#                        isn't a `tailscale ssh` session (see pre-flight)
#   KEEP_BLUETOOTH=1     leave Bluetooth on (default: turned off, at next boot)
#   KEEP_AVAHI=1         leave mDNS (avahi, name.local) on (default: off)
#   REBOOT_TIME=HH:MM    when unattended-upgrades may reboot (default 04:00)
#
# What it does, in order:
#   1. sysctl: no forwarding, no redirects or source routes, strict reverse
#      path filter, no IPv6 router advertisements in the kernel, kernel
#      pointer/dmesg restrictions
#   2. kernel modules: unused protocols dccp, sctp, rds and tipc can't load
#   3. removes telnet/ftp/rsh clients if present
#   4. cron file permissions; login banners without OS details
#   5. su only for the sudo group; sudo always uses a pty
#   6. sshd: keys only, no root, only TARGET_USER, no forwarding or tunnels
#   7. /dev/shm mounted nodev,nosuid,noexec
#   8. journald: persistent, capped at 100 MB (SD card wear)
#   9. Bluetooth and avahi off (unless kept)
#  10. unattended-upgrades for Debian security, the Raspberry Pi archive
#      (kernel and firmware) and Tailscale, with automatic reboots
#  11. ufw: deny inbound, allow outbound, allow in on tailscale0 and
#      41641/udp (Tailscale direct connections); rules it didn't add (e.g. an
#      earlier `ufw allow ssh`) are removed with a reset
#
# Before changing a file that already exists it keeps a copy next to it, named
# <file>.pre-harden (only the first time). New settings go in drop-in files
# named *hardening*, which can be deleted to undo them.
set -euo pipefail

TARGET_USER="${TARGET_USER:-}"
ALLOW_LAN_SSH="${ALLOW_LAN_SSH:-0}"
KEEP_BLUETOOTH="${KEEP_BLUETOOTH:-0}"
KEEP_AVAHI="${KEEP_AVAHI:-0}"
NO_SSH_KEYS_OK="${NO_SSH_KEYS_OK:-0}"
REBOOT_TIME="${REBOOT_TIME:-04:00}"

BACKUP_SUFFIX=.pre-harden
NEEDS_REBOOT=()

say() { printf '\n== %s\n' "$*"; }
warn() { printf 'WARNING: %s\n' "$*" >&2; }
die() { printf 'ERROR: %s\n' "$*" >&2; exit 1; }

backup() {
    # Keep the original of a file we're about to change (first time only).
    local f="$1"
    if [ -e "$f" ] && [ ! -e "$f$BACKUP_SUFFIX" ]; then
        cp -a "$f" "$f$BACKUP_SUFFIX"
    fi
}

write_file() {
    # write_file PATH MODE: write stdin to PATH if it differs; return 0 if it
    # changed, 1 if it was already the same.
    local path="$1" mode="$2" tmp
    tmp="$(mktemp)"
    cat >"$tmp"
    if [ -e "$path" ] && cmp -s "$tmp" "$path"; then
        rm -f "$tmp"
        return 1
    fi
    backup "$path"
    # Callers use `|| true` or `if`, which turns set -e off in here: check.
    install -m "$mode" -o root -g root "$tmp" "$path" || die "could not write $path"
    rm -f "$tmp"
    echo "wrote $path"
}

is_tailscale_ip() {
    # 100.64.0.0/10 (CGNAT range Tailscale uses) or fd7a:115c:a1e0::/48.
    local ip="${1#::ffff:}"
    case "$ip" in
        fd7a:115c:a1e0:*) return 0 ;;
    esac
    if [[ "$ip" =~ ^100\.([0-9]+)\. ]]; then
        local second="${BASH_REMATCH[1]}"
        [ "$second" -ge 64 ] && [ "$second" -le 127 ] && return 0
    fi
    return 1
}

in_tailscale_ssh() {
    # True if this script runs inside a `tailscale ssh` session: tailscaled
    # (or its "be-child" helper) is an ancestor process. sudo drops the SSH_*
    # variables, so the process tree is the reliable sign.
    local pid=$$ comm
    while [ "$pid" -gt 1 ] 2>/dev/null; do
        comm="$(cat "/proc/$pid/comm" 2>/dev/null || true)"
        [ "$comm" = tailscaled ] && return 0
        pid="$(awk '/^PPid:/ {print $2}' "/proc/$pid/status" 2>/dev/null || echo 1)"
    done
    return 1
}

# ---------------------------------------------------------------- pre-flight
say "pre-flight checks"
export PATH="$PATH:/usr/sbin:/sbin"
[ "$(id -u)" -eq 0 ] || die "run with sudo: sudo TARGET_USER=<user> $0"
[ -n "$TARGET_USER" ] || die "set TARGET_USER to your admin user: sudo TARGET_USER=<user> $0"
[ "$TARGET_USER" != root ] || die "TARGET_USER must not be root"
id "$TARGET_USER" >/dev/null 2>&1 || die "user '$TARGET_USER' does not exist"
[[ " $(id -nG "$TARGET_USER") " == *" sudo "* ]] \
    || die "user '$TARGET_USER' is not in the sudo group: you'd lose su/sudo"
[[ "$REBOOT_TIME" =~ ^([01][0-9]|2[0-3]):[0-5][0-9]$ ]] \
    || die "REBOOT_TIME must be HH:MM (24-hour), got '$REBOOT_TIME'"
command -v sshd >/dev/null || die "openssh-server is not installed"
# The ports sshd listens on (from ListenAddress, which sshd -T always lists
# with a port, so a Port or ListenAddress other than 22 is followed).
sshd_settings="$(sshd -T)" || die "sshd's configuration is invalid (see sshd -T above): fix it first"
mapfile -t SSH_PORTS < <(awk '$1 == "listenaddress" {n = split($2, a, ":"); print a[n]}' \
    <<<"$sshd_settings" | sort -un)
[ "${#SSH_PORTS[@]}" -gt 0 ] || SSH_PORTS=(22)
if systemctl is-enabled --quiet ssh.socket 2>/dev/null; then
    die "sshd is socket-activated (ssh.socket): its ports come from the socket unit,
       which this script doesn't read. Switch to ssh.service first:
       sudo systemctl disable --now ssh.socket && sudo systemctl enable --now ssh.service"
fi

if [ "$ALLOW_LAN_SSH" != 1 ]; then
    # After the firewall step only Tailscale reaches the Pi: make sure it works.
    command -v tailscale >/dev/null || die "Tailscale is not installed. Install it first, or set ALLOW_LAN_SSH=1."
    ip link show tailscale0 >/dev/null 2>&1 || die "interface tailscale0 is missing: is tailscaled running?"
    # Connected, not just configured: after `tailscale down` or with an expired
    # key the interface and address can remain while nothing gets through.
    ts_json="$(tailscale status --json 2>/dev/null)" \
        || die "'tailscale status' failed: is Tailscale up? (sudo tailscale up)"
    grep -Eq '"BackendState": *"Running"' <<<"$ts_json" \
        || die "Tailscale isn't running (BackendState: $(grep -oE '"BackendState": *"[^"]*"' <<<"$ts_json" | cut -d'"' -f4)): run 'sudo tailscale up'"
    TS_IP="$(tailscale ip -4 2>/dev/null | head -n1 || true)"
    [ -n "$TS_IP" ] || die "Tailscale has no address: run 'sudo tailscale up' first"
    echo "Tailscale is up: $TS_IP"

    # Refuse if any open SSH session to this Pi came in over the LAN: that's
    # probably the one running this script, and the next one would be blocked.
    # (`tailscale ssh` sessions are handled inside tailscaled and don't show.)
    port_filter="$(printf 'sport = :%s or ' "${SSH_PORTS[@]}")"
    port_filter="( ${port_filter% or } )"
    # A failing ss must stop the script, not look like "no sessions".
    sessions="$(ss -Htn state established "$port_filter")" \
        || die "could not list SSH sessions (ss); refusing to go on"
    lan_peers="$(awk '{print $4}' <<<"$sessions" | sed -E 's/^\[?(.*)\]?:[0-9]+$/\1/; s/\]$//')"
    for peer in $lan_peers; do
        if ! is_tailscale_ip "$peer"; then
            die "an SSH session is connected from $peer, not over Tailscale.
       Reconnect with 'tailscale ssh $TARGET_USER@<this pi>' (or ssh to $TS_IP)
       and run this again, or set ALLOW_LAN_SSH=1 to keep LAN SSH open."
        fi
    done
fi

# Password logins are turned off below. Without a key, the only way back in
# is `tailscale ssh`: go on only if that's how this session came in (so it's
# shown to work), or if asked to.
TARGET_HOME="$(getent passwd "$TARGET_USER" | cut -d: -f6)"
# A key line: optional options (from="...", etc.), then the key type and key.
if ! grep -Eqs '^[^#]*(^|[[:space:]])(ssh-|ecdsa-|sk-)[^[:space:]]+[[:space:]]+AAAA' "$TARGET_HOME/.ssh/authorized_keys"; then
    if in_tailscale_ssh; then
        warn "$TARGET_USER has no SSH keys: after this, only 'tailscale ssh' logs in (as now)"
    elif [ "$NO_SSH_KEYS_OK" = 1 ]; then
        warn "$TARGET_USER has no SSH keys (NO_SSH_KEYS_OK=1): OpenSSH logins will be impossible"
    else
        die "$TARGET_USER has no SSH keys in $TARGET_HOME/.ssh/authorized_keys, and this
       isn't a 'tailscale ssh' session. Password logins are about to be turned
       off, so you could be locked out. Add a key (ssh-copy-id), or run this
       from 'tailscale ssh' (needs 'sudo tailscale set --ssh'), or set
       NO_SSH_KEYS_OK=1 if you're sure another way in works."
    fi
fi

# ---------------------------------------------------------------- 1. sysctl
say "1. kernel and network settings (sysctl)"
# A leading '-' tells systemd-sysctl to skip a key the kernel doesn't have.
# NetworkManager handles IPv6 router advertisements itself (in user space), so
# accept_ra=0 here should not stop SLAAC on wlan0; check with
# `ip -6 addr show wlan0` (look for a "dynamic" global address) if you need IPv6.
# If Tailscale is ever made a subnet router or exit node, ip_forward must be 1
# and rp_filter 2 (loose): edit this file.
write_file /etc/sysctl.d/60-hardening.conf 644 <<'EOF' || true
# Written by deploy/harden.sh.
net.ipv4.ip_forward = 0
net.ipv6.conf.all.forwarding = 0
net.ipv4.conf.all.rp_filter = 1
net.ipv4.conf.default.rp_filter = 1
net.ipv4.conf.all.accept_redirects = 0
net.ipv4.conf.default.accept_redirects = 0
net.ipv4.conf.all.secure_redirects = 0
net.ipv4.conf.default.secure_redirects = 0
net.ipv4.conf.all.send_redirects = 0
net.ipv4.conf.default.send_redirects = 0
net.ipv6.conf.all.accept_redirects = 0
net.ipv6.conf.default.accept_redirects = 0
net.ipv4.conf.all.accept_source_route = 0
net.ipv4.conf.default.accept_source_route = 0
net.ipv6.conf.all.accept_source_route = 0
net.ipv6.conf.default.accept_source_route = 0
net.ipv6.conf.all.accept_ra = 0
net.ipv6.conf.default.accept_ra = 0
net.ipv4.conf.all.log_martians = 1
net.ipv4.conf.default.log_martians = 1
net.ipv4.icmp_echo_ignore_broadcasts = 1
net.ipv4.icmp_ignore_bogus_error_responses = 1
net.ipv4.tcp_syncookies = 1
kernel.randomize_va_space = 2
kernel.kptr_restrict = 2
kernel.dmesg_restrict = 1
fs.suid_dumpable = 0
fs.protected_hardlinks = 1
fs.protected_symlinks = 1
-kernel.yama.ptrace_scope = 1
-kernel.unprivileged_bpf_disabled = 1
-net.core.bpf_jit_harden = 2
EOF
# Applied every run (cheap), not only when the file changes: a run stopped
# between writing and applying still ends up applied next time.
systemctl restart systemd-sysctl.service

# ---------------------------------------------------------------- 2. modules
say "2. kernel modules"
# Not usb-storage: the Raspberry Pi kernel has it built in
# (CONFIG_USB_STORAGE=y), so modprobe rules can't block it.
write_file /etc/modprobe.d/hardening.conf 644 <<'EOF' || true
# Written by deploy/harden.sh: unused network protocols can't load.
install dccp /bin/false
install sctp /bin/false
install rds /bin/false
install tipc /bin/false
blacklist dccp
blacklist sctp
blacklist rds
blacklist tipc
EOF
# The file stops future loads; unload any that are loaded now. (Only loadable
# modules have an initstate; a built-in one can't be unloaded or blocked.)
for mod in dccp sctp rds tipc; do
    if [ -e "/sys/module/$mod/initstate" ]; then
        if modprobe -r "$mod" 2>/dev/null; then
            echo "unloaded $mod"
        else
            warn "$mod is loaded and in use: it stays until the next boot"
            NEEDS_REBOOT+=("unload $mod")
        fi
    fi
done

# ---------------------------------------------------------------- 3. packages
say "3. legacy clients"
purge=()
for pkg in telnet inetutils-telnet ftp tnftp inetutils-ftp rsh-client rsh-redone-client talk; do
    if dpkg-query -W -f='${Status}' "$pkg" 2>/dev/null | grep -q "install ok installed"; then
        purge+=("$pkg")
    fi
done
if [ "${#purge[@]}" -gt 0 ]; then
    apt-get purge -y "${purge[@]}"
else
    echo "none installed"
fi

# ---------------------------------------------------------------- 4. cron, banners
say "4. cron permissions and login banners"
[ -f /etc/crontab ] && chmod 600 /etc/crontab && chown root:root /etc/crontab
for d in /etc/cron.d /etc/cron.hourly /etc/cron.daily /etc/cron.weekly /etc/cron.monthly; do
    [ -d "$d" ] && chmod 700 "$d" && chown root:root "$d"
done
BANNER='Authorized access only. Activity on this system may be logged.'
for f in /etc/issue /etc/issue.net /etc/motd; do
    write_file "$f" 644 <<<"$BANNER" || true
done

# ---------------------------------------------------------------- 5. su, sudo
say "5. su and sudo"
if ! grep -Eq '^[[:space:]]*auth[[:space:]]+required[[:space:]]+pam_wheel\.so.*group=sudo' /etc/pam.d/su; then
    backup /etc/pam.d/su
    # After the pam_rootok line, so root can still su to anyone.
    sed -i '/^[[:space:]]*auth[[:space:]]\+sufficient[[:space:]]\+pam_rootok\.so/a auth       required   pam_wheel.so use_uid group=sudo' /etc/pam.d/su
    grep -q 'pam_wheel.so use_uid group=sudo' /etc/pam.d/su || die "could not add pam_wheel to /etc/pam.d/su"
    echo "su is limited to the sudo group"
else
    echo "su already limited"
fi
# sudo logs every command to the journal already (persistent after step 8:
# `journalctl _COMM=sudo`); use_pty stops a command from keeping the terminal.
tmp="$(mktemp)"
printf '# Written by deploy/harden.sh.\nDefaults use_pty\n' >"$tmp"
visudo -cqf "$tmp" || die "sudoers drop-in failed validation"
write_file /etc/sudoers.d/60-hardening 440 <"$tmp" || true
rm -f "$tmp"

# ---------------------------------------------------------------- 6. sshd
say "6. OpenSSH server"
# sshd uses the first value it reads for each setting, and reads
# sshd_config.d/*.conf in order, at the top of sshd_config: a 10- file wins
# over the 50-cloud-init.conf Raspberry Pi Imager may write.
# This applies to OpenSSH only: `tailscale ssh` is served by tailscaled and
# follows the "ssh" rules of your tailnet policy instead.
# MaxAuthTries 4 (CIS): every key your SSH agent offers counts as a try, so
# with more than 3 keys loaded the right one may never be reached ("Too many
# authentication failures"). Connect with -o IdentitiesOnly=yes -i <key>.
grep -Eq '^[[:space:]]*Include[[:space:]]+/etc/ssh/sshd_config\.d/\*\.conf' /etc/ssh/sshd_config \
    || die "/etc/ssh/sshd_config doesn't include sshd_config.d/*.conf: add the settings by hand"
SSHD_DROPIN=/etc/ssh/sshd_config.d/10-hardening.conf
# Valid before we touch it, so a failure after writing is down to our file.
sshd -t || die "sshd's configuration is already invalid (see sshd -t above): fix it first"
SSHD_PREV="$(mktemp)"
had_prev=0
if [ -e "$SSHD_DROPIN" ]; then cp -a "$SSHD_DROPIN" "$SSHD_PREV" && had_prev=1; fi
write_file "$SSHD_DROPIN" 644 <<EOF || true
# Written by deploy/harden.sh.
PermitRootLogin no
PasswordAuthentication no
KbdInteractiveAuthentication no
PermitEmptyPasswords no
PubkeyAuthentication yes
AuthenticationMethods publickey
AllowUsers $TARGET_USER
MaxAuthTries 4
LoginGraceTime 30
ClientAliveInterval 300
ClientAliveCountMax 2
X11Forwarding no
AllowAgentForwarding no
AllowTcpForwarding no
AllowStreamLocalForwarding no
GatewayPorts no
PermitTunnel no
PermitUserEnvironment no
Banner /etc/issue.net
EOF
if ! sshd -t; then
    cp -f "$SSHD_DROPIN" "$SSHD_DROPIN.rejected"
    if [ "$had_prev" = 1 ]; then
        cp -a "$SSHD_PREV" "$SSHD_DROPIN"   # keep the last good hardening in force
    else
        rm -f "$SSHD_DROPIN"
    fi
    die "sshd rejected the new settings (saved as $SSHD_DROPIN.rejected); previous ones kept, sshd not reloaded"
fi
rm -f "$SSHD_PREV"
systemctl try-reload-or-restart ssh.service
effective="$(sshd -T 2>/dev/null || true)"
[ -n "$effective" ] || warn "could not read sshd's effective settings (sshd -T)"
for want in "permitrootlogin no" "passwordauthentication no" "kbdinteractiveauthentication no"; do
    grep -qx "$want" <<<"$effective" \
        || warn "sshd's effective setting is not '$want': an earlier file in /etc/ssh/sshd_config.d overrides it"
done

# ---------------------------------------------------------------- 7. /dev/shm
say "7. /dev/shm"
if ! awk '$1 !~ /^#/ && $2 == "/dev/shm" && $4 ~ /noexec/ {f = 1} END {exit !f}' /etc/fstab; then
    backup /etc/fstab
    sed -i '\|^[^#][^[:space:]]*[[:space:]]\+/dev/shm[[:space:]]|d' /etc/fstab
    echo 'tmpfs /dev/shm tmpfs defaults,nodev,nosuid,noexec 0 0' >>/etc/fstab
    systemctl daemon-reload
fi
mount -o remount,nodev,nosuid,noexec /dev/shm
findmnt -no OPTIONS /dev/shm

# ---------------------------------------------------------------- 8. journald
say "8. journald"
mkdir -p /etc/systemd/journald.conf.d
if write_file /etc/systemd/journald.conf.d/60-hardening.conf 644 <<'EOF'
# Written by deploy/harden.sh: keep logs across reboots, capped for the SD card.
[Journal]
Storage=persistent
SystemMaxUse=100M
EOF
then
    systemctl restart systemd-journald.service
fi

# ---------------------------------------------------------------- 9. bluetooth, avahi
say "9. Bluetooth and mDNS"
if [ "$KEEP_BLUETOOTH" != 1 ]; then
    CONFIG_TXT=/boot/firmware/config.txt
    if [ -f "$CONFIG_TXT" ]; then
        if ! grep -Eq '^[[:space:]]*dtoverlay=disable-bt([[:space:]]|$)' "$CONFIG_TXT"; then
            backup "$CONFIG_TXT"
            printf '\n# Added by deploy/harden.sh: Bluetooth off (unused).\n[all]\ndtoverlay=disable-bt\n' >>"$CONFIG_TXT"
            echo "Bluetooth turns off at the next boot"
        else
            echo "Bluetooth already off in $CONFIG_TXT"
        fi
        if [ -e /sys/class/bluetooth/hci0 ]; then
            NEEDS_REBOOT+=("Bluetooth off")
        fi
    else
        warn "$CONFIG_TXT not found: Bluetooth left on"
    fi
    for unit in hciuart.service bluetooth.service; do
        if systemctl cat "$unit" >/dev/null 2>&1; then
            systemctl disable --now "$unit" 2>/dev/null || true
        fi
    done
fi
if [ "$KEEP_AVAHI" != 1 ]; then
    for unit in avahi-daemon.socket avahi-daemon.service; do
        if systemctl cat "$unit" >/dev/null 2>&1; then
            systemctl disable --now "$unit" 2>/dev/null || true
        fi
    done
    echo "avahi off (<hostname>.local no longer resolves on the LAN)"
fi

# ---------------------------------------------------------------- 10. updates
say "10. unattended-upgrades"
# Fresh package lists: needed to install, and to read the origins below (a
# run with stale or missing lists would otherwise drop them from the config).
apt-get update
DEBIAN_FRONTEND=noninteractive apt-get install -y unattended-upgrades
# Debian's default list (50unattended-upgrades) has only Debian security
# updates. The kernel and firmware come from archive.raspberrypi.com, and
# Tailscale from its own repository: add their origins, read from apt.
origin_patterns=()
for host in archive.raspberrypi.com pkgs.tailscale.com; do
    release="$(apt-cache policy | grep -A1 -F "$host" | grep -m1 -oE 'release .*' || true)"
    o="$(grep -oE 'o=[^,]+' <<<"$release" | head -n1 | cut -d= -f2- || true)"
    l="$(grep -oE 'l=[^,]+' <<<"$release" | head -n1 | cut -d= -f2- || true)"
    if [ -n "$o" ]; then
        if [ -n "$l" ]; then
            origin_patterns+=("origin=$o,label=$l")
        else
            origin_patterns+=("origin=$o")
        fi
        echo "updates from $host: origin=$o${l:+, label=$l}"
    else
        warn "no apt source for $host found: its packages won't update automatically"
    fi
done
# Built first, then passed as a here-string, not a pipe: in a pipe write_file
# would run in a subshell, and its die would only end that subshell.
uu_conf="$(
    echo '// Written by deploy/harden.sh. Adds to 50unattended-upgrades, and'
    echo '// overrides 20auto-upgrades (later files win).'
    echo 'APT::Periodic::Update-Package-Lists "1";'
    echo 'APT::Periodic::Unattended-Upgrade "1";'
    echo 'APT::Periodic::AutocleanInterval "7";'
    echo 'Unattended-Upgrade::Origins-Pattern {'
    for p in "${origin_patterns[@]}"; do
        printf '    "%s";\n' "$p"
    done
    echo '};'
    echo 'Unattended-Upgrade::Remove-Unused-Kernel-Packages "true";'
    echo 'Unattended-Upgrade::Remove-Unused-Dependencies "true";'
    echo 'Unattended-Upgrade::Automatic-Reboot "true";'
    printf 'Unattended-Upgrade::Automatic-Reboot-Time "%s";\n' "$REBOOT_TIME"
)"
write_file /etc/apt/apt.conf.d/52unattended-upgrades-hardening 644 <<<"$uu_conf" || true
systemctl enable --now apt-daily.timer apt-daily-upgrade.timer >/dev/null 2>&1 || true
echo "test it with: sudo unattended-upgrade --dry-run --debug"

# ---------------------------------------------------------------- 11. firewall
say "11. firewall (ufw)"
DEBIAN_FRONTEND=noninteractive apt-get install -y ufw
# The exact rules wanted, as `ufw show added` prints them. Any other rule (an
# earlier `ufw allow ssh`, or LAN SSH from a run with ALLOW_LAN_SSH=1) would
# keep a LAN port open, so if there is one, reset ufw to its defaults (it
# keeps a copy of the old rules, *.rules.<date>, in /etc/ufw) and add these
# again. The reset only runs when such a rule exists.
# Each rule: its ufw arguments (split on spaces) and its comment.
ufw_rules=("allow in on tailscale0" "allow 41641/udp")
ufw_comments=("Tailscale" "Tailscale direct connections")
if [ "$ALLOW_LAN_SSH" = 1 ]; then
    for port in "${SSH_PORTS[@]}"; do
        ufw_rules+=("limit $port/tcp")
        ufw_comments+=("SSH from the LAN")
    done
fi
wanted=()
for i in "${!ufw_rules[@]}"; do
    wanted+=("ufw ${ufw_rules[$i]} comment '${ufw_comments[$i]}'")
done
foreign="$(ufw show added 2>/dev/null | sed 1d | grep -vx '(None)' \
    | grep -vxF -f <(printf '%s\n' "${wanted[@]}") || true)"
if [ -n "$foreign" ]; then
    warn "removing firewall rules this script doesn't want:"
    while IFS= read -r line; do printf '    %s\n' "$line" >&2; done <<<"$foreign"
    ufw --force reset
fi
ufw default deny incoming
ufw default allow outgoing
for i in "${!ufw_rules[@]}"; do
    # shellcheck disable=SC2086  # the arguments are meant to split
    ufw ${ufw_rules[$i]} comment "${ufw_comments[$i]}"
done
ufw --force enable
ufw status verbose

# ---------------------------------------------------------------- report
say "done"
# Anyone who can run code as a user with passwordless sudo is root.
# sudo skips files in sudoers.d whose names contain '.' or end in '~'.
sudoers_files=(/etc/sudoers)
for f in /etc/sudoers.d/*; do
    name="${f##*/}"
    [[ "$name" == *.* || "$name" == *~ ]] && continue
    [ -f "$f" ] && sudoers_files+=("$f")
done
nopasswd="$(grep -lsE '^[^#]*NOPASSWD' "${sudoers_files[@]}" || true)"
if [ -n "$nopasswd" ]; then
    warn "passwordless sudo is granted in: $(echo "$nopasswd" | tr '\n' ' ')"
    warn "Any process running as such a user (including the flight tracker, if it"
    warn "runs as that user) can become root without a password."
fi
if [ "${#NEEDS_REBOOT[@]}" -gt 0 ]; then
    echo "Reboot to finish (${NEEDS_REBOOT[*]}): sudo reboot"
fi
echo "Backups of changed files: find /etc /boot/firmware -name '*$BACKUP_SUFFIX'"
