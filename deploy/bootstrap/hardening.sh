#!/usr/bin/env bash
# The bootstrap supplies paths and options when sourcing this file.
# shellcheck disable=SC2154

tailnet_address() {
    local address=$1
    [[ $address =~ ^100\.([0-9]{2,3})\.[0-9]{1,3}\.[0-9]{1,3}$ ]] || return 1
    (( 10#${BASH_REMATCH[1]} >= 64 && 10#${BASH_REMATCH[1]} <= 127 )) || return 1
    ip -o -4 addr show dev tailscale0 | awk -v address="$address" '
        {split($4, ip, "/"); if (ip[1] == address) found=1}
        END {exit !found}'
}

key_session() {
    local since=$1 peer peer_port destination ssh_port extra auth
    read -r peer peer_port destination ssh_port extra <<< "${SSH_CONNECTION:-}"
    if [[ -n $extra || ! $peer =~ ^100\.[0-9]+\.[0-9]+\.[0-9]+$ ||
        ! $peer_port =~ ^[0-9]{1,5}$ || ! $ssh_port =~ ^[0-9]{1,5}$ ]] ||
        ! tailnet_address "$destination"; then
        die "Use a tailnet SSH session, preserving SSH_CONNECTION with sudo --preserve-env=SSH_CONNECTION"
    fi
    auth=$(journalctl --no-pager -q --since "$since" -u ssh.service -u sshd.service -o cat) ||
        die "Unable to read SSH authentication journal"
    grep -E '^(sshd[^ ]*: )?Accepted publickey for ' <<< "$auth" |
        grep -F " from $peer port $peer_port ssh2" >/dev/null ||
        die "A recent verified SSH public-key login is required. Open a fresh session with password auth disabled."
    management_port=$ssh_port
}

audit_hardening() {
    local unit status
    say "Management services"
    for unit in ssh.service ssh.socket tailscaled.service fail2ban.service apt-daily-upgrade.timer cloudflared.service; do
        status=$(systemctl is-active "$unit" 2>/dev/null) || status=${status:-unavailable}
        say "$unit: $status"
    done
    if command -v ufw >/dev/null; then ufw status verbose; else say "ufw is missing"; fi
    say "Verify the attached provider firewall and the independent SSH recovery route from the provider console."
    say "Verify Cloudflare Access/TLS and security update settings separately for this host."
}

stage_firewall() {
    local pending=$state_dir/ufw-pending boot_unit=$etc_dir/systemd/system/parallax-bootstrap-ufw-recovery.service
    local rules
    [[ ! -e $pending ]] || die "A firewall change is already pending. Confirm or roll it back first."
    key_session '5 minutes ago'
    [[ $(ufw status) == 'Status: inactive' ]] || die "An active firewall needs an operator review. Use --hardening audit."
    rules=$(ufw show added) || die "Cannot read the saved UFW rules"
    [[ $rules == *$'\n(None)' && $rules != *$'\nufw '* ]] ||
        die "Saved UFW rules already exist. Review them with the existing host firewall."
    [[ -d $etc_dir/ufw && -f $etc_dir/default/ufw && -d $etc_dir/systemd/system && ! -e $boot_unit ]] ||
        die "UFW files or the systemd recovery unit path need operator review"

    grep -qx 'IPV6=yes' "$etc_dir/default/ufw" ||
        die "Set IPV6=yes in UFW before staging so IPv6 gets the same ingress policy."
    mkdir -m 0700 -- "$pending"
    cp -a -- "$etc_dir/ufw" "$pending/ufw"
    cp -a -- "$etc_dir/default/ufw" "$pending/ufw-default"
    install -m 0700 "$bootstrap_dir/hardening.sh" "$pending/revert.sh"
    printf '%s\n' "$SSH_CONNECTION" > "$pending/original-connection"
    # A transient timer handles an unreachable operator. A boot unit handles reboots while pending.
    cat > "$boot_unit" <<UNIT
[Unit]
Description=Restore UFW if Parallax firewall trial was interrupted by a reboot
ConditionPathExists=$pending/armed
After=ufw.service

[Service]
Type=oneshot
ExecStart=/bin/bash $pending/revert.sh $state_dir $etc_dir

[Install]
WantedBy=multi-user.target
UNIT
    chmod 0644 "$boot_unit"
    systemctl daemon-reload
    systemctl enable parallax-bootstrap-ufw-recovery.service
    systemd-run --unit=parallax-bootstrap-ufw --on-active=5min --timer-property=AccuracySec=1s \
        /bin/bash "$pending/revert.sh" "$state_dir" "$etc_dir"
    systemctl is-active --quiet parallax-bootstrap-ufw.timer ||
        die "Rollback timer did not arm. Roll back or clean up before retrying."
    date +%s > "$pending/armed"
    ufw default deny incoming
    ufw allow in on tailscale0 to any port "$management_port" proto tcp
    ufw --force enable
    printf '%s\n' "$(( $(date +%s) + 1 ))" > "$pending/staged-at"
    say "Firewall staged for five minutes. Keep this session and the provider console open."
    say "Open a new key-only SSH connection over the tailnet and run --hardening confirm there."
}

confirm_firewall() {
    local pending=$state_dir/ufw-pending original timestamp
    [[ -f $pending/armed && -f $pending/staged-at ]] || die "No completed firewall trial is armed"
    read -r original < "$pending/original-connection"
    [[ ${SSH_CONNECTION:-} != "$original" ]] ||
        die "Confirmation needs an independent key-only SSH connection"
    read -r timestamp < "$pending/staged-at"
    key_session "@$timestamp"
    systemctl is-active --quiet parallax-bootstrap-ufw.timer || die "Timer expired. Check the rollback result."
    systemctl stop parallax-bootstrap-ufw.timer
    if systemctl is-active --quiet parallax-bootstrap-ufw.service; then
        die "Rollback has started. Check the rollback result."
    fi
    # Removing armed is the commit point. A queued recovery becomes a no-op.
    rm -- "$pending/armed"
    cleanup_firewall_trial "$state_dir" "$etc_dir"
    say "Firewall confirmed from a fresh key-authenticated tailnet session."
}

cleanup_firewall_trial() {
    local state=$1 etc=$2
    local boot_unit=$etc/systemd/system/parallax-bootstrap-ufw-recovery.service
    if [[ -f $boot_unit ]]; then
        systemctl disable parallax-bootstrap-ufw-recovery.service
        rm -- "$boot_unit"
        systemctl daemon-reload
    fi
    rm -rf -- "$state/ufw-pending"
}

restore_firewall() {
    local state=$1 etc=$2 pending=$1/ufw-pending
    [[ -d $pending ]] || return 0
    if [[ -f $pending/armed ]]; then
        ufw --force disable
        rm -rf -- "$etc/ufw"
        cp -a -- "$pending/ufw" "$etc/ufw"
        cp -a -- "$pending/ufw-default" "$etc/default/ufw"
        rm -- "$pending/armed"
    fi
    if systemctl is-active --quiet parallax-bootstrap-ufw.timer; then
        systemctl stop parallax-bootstrap-ufw.timer
    fi
    cleanup_firewall_trial "$state" "$etc"
    printf '%s UFW trial rolled back\n' "$(date -u +%FT%TZ)" >> "$state/bootstrap.log"
}

run_hardening() {
    local management_port
    case $hardening in
        audit) audit_hardening; return ;;
        stage|confirm|rollback) ;;
        *) die "Choose --hardening audit, stage, confirm or rollback" ;;
    esac
    if [[ $dry_run == yes ]]; then
        case $hardening in
            stage) say "Would verify key SSH on tailscale0, snapshot inactive UFW, arm timer and boot rollback, then enable tailnet-only SSH." ;;
            confirm) say "Would verify a fresh key SSH login before dismissing the UFW rollback." ;;
            rollback) say "Would restore the saved UFW configuration." ;;
        esac
        return
    fi
    command -v ufw >/dev/null || die "Install UFW before this phase."
    lock_state
    case $hardening in
        stage) stage_firewall ;;
        confirm) confirm_firewall ;;
        rollback) restore_firewall "$state_dir" "$etc_dir" ;;
    esac
}

# Entry point for the root-owned copy executed by systemd after a timeout or reboot.
if [[ ${BASH_SOURCE[0]} == "$0" ]]; then
    set -euo pipefail
    export LC_ALL=C
    umask 077
    [[ $# == 2 && $1 == /srv/parallax && $2 == /etc ]] || exit 2
    exec {recovery_lock}>"$1/.bootstrap.lock"
    flock "$recovery_lock"
    [[ -f $1/ufw-pending/armed ]] || exit 0
    restore_firewall "$1" "$2"
fi
