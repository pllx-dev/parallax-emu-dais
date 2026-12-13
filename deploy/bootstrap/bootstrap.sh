#!/usr/bin/env bash
# shellcheck source-path=SCRIPTDIR
set -Eeuo pipefail
export LC_ALL=C
umask 077

trusted_path=/usr/sbin:/usr/bin:/sbin:/bin
bootstrap_dir=$(cd -- "$(/usr/bin/dirname -- "${BASH_SOURCE[0]}")" && pwd -P)
profile_dir=$bootstrap_dir/../docker
state_dir=/srv/parallax
etc_dir=/etc
meminfo=/proc/meminfo
data_mount=/var/lib
docker_apt_fingerprint=9DC858229FC7DD38854AE2D88D81803C0EBFCD88
service_name=parallax-docker.service
service_marker='# Managed by Parallax bootstrap'
switchd_service=parallax-switchd.service
switchd_user=parallax-switchd

# shellcheck source=hardening.sh
source "$bootstrap_dir/hardening.sh"

die() { say "bootstrap: $*" >&2; exit 1; }
say() {
    printf '%s\n' "$*"
    if [[ -n ${log_file:-} ]]; then
        printf '%s %s\n' "$(date -u +%FT%TZ)" "$*" >> "$log_file"
    fi
}

log_error() {
    say "bootstrap failed at line $2 (exit $1)" >&2
    exit "$1"
}

usage() {
    cat <<'HELP'
bootstrap.sh [--dry-run] --profile vps-docker --era 0-6 --hostname NAME
             [--display-name NAME] [--timezone ZONE]
             [--bind-ip IPV4] [--advertise-address HOST] [--docker-versions FILE]
             [--mesh none|tailscale|cloudflare] [--tunnel off|cloudflared]
             [--portal-hostname NAME]
             [--shared-login IPV4 --shared-login-registered yes]

Use a private or tailnet address only after the login administrator registers
this world. Omit both flags to reuse saved settings or start with local login.
bootstrap.sh [--dry-run] --uninstall
bootstrap.sh [--dry-run] --hardening audit|stage|confirm|rollback

Run without answers on a terminal to use prompts. With answers, there are no
prompts. The VPS keeps provider networking. Use a local Tailscale IPv4 address
to bind the game to the tailnet. The game defaults to 127.0.0.1. The Dais
binds to loopback until it has an admin. The player portal (3500) binds with
the game's private address. --mesh adds an admin mesh container and --tunnel
a Cloudflare Tunnel connector for the portal only. Each starts only once the
owner puts its token in $state_dir/secrets (0600); tokens never go in argv.
HELP
}

parse_args() {
    while (($#)); do
        case $1 in
            --help|-h) usage; exit ;;
            --dry-run) dry_run=yes ;;
            --uninstall) uninstall=yes ;;
            --shared-login|--shared-login-registered|--profile|--era|--hostname|--display-name|--timezone|--bind-ip|--advertise-address|--docker-versions|--hardening|--mesh|--tunnel|--portal-hostname)
                [[ -n ${2:-} && $2 != --* ]] || die "$1 needs a value"
                case $1 in
                    --shared-login)
                        [[ -z $shared_login ]] || die "Duplicate --shared-login"
                        shared_login=$2 ;;
                    --shared-login-registered)
                        [[ -z $shared_registered ]] || die "Duplicate --shared-login-registered"
                        shared_registered=$2 ;;
                    --profile) profile_name=$2 ;;
                    --era) era=$2 ;;
                    --hostname) hostname=$2 ;;
                    --display-name) display_name=$2 ;;
                    --timezone) timezone=$2 ;;
                    --bind-ip) bind_ip=$2 ;;
                    --advertise-address) advertise=$2 ;;
                    --docker-versions) docker_versions=$2 ;;
                    --hardening) hardening=$2 ;;
                    --mesh) mesh=$2 ;;
                    --tunnel) tunnel=$2 ;;
                    --portal-hostname) portal_hostname=$2 ;;
                esac
                shift ;;
            *) die "Unknown option $1. See --help." ;;
        esac
        shift
    done
}

ask() {
    local variable=$1 label=$2 default=$3 reply
    printf '%s [%s] ' "$label" "$default" >&2
    IFS= read -r reply || die "Input ended while reading $label"
    printf -v "$variable" '%s' "${reply:-$default}"
}

valid_host() {
    local label
    local -a labels
    [[ $1 =~ ^[[:alnum:].-]+$ && ${#1} -le 253 && $1 != .* && $1 != *. && $1 != *..* ]] || return 1
    IFS=. read -r -a labels <<< "$1"
    for label in "${labels[@]}"; do
        [[ $label =~ ^[a-zA-Z0-9]([a-zA-Z0-9-]{0,61}[a-zA-Z0-9])?$ ]] || return 1
    done
}

check_login_pair() {
    [[ -n $1 || -n $2 ]] || return 0
    [[ $2 == yes ]] || die "Shared login requires --shared-login-registered yes"
    local octet='(0|[1-9][0-9]{0,2})'
    [[ $1 =~ ^$octet\.$octet\.$octet\.$octet$ ]] || die "Invalid shared login IPv4 address"
    local a=${BASH_REMATCH[1]} b=${BASH_REMATCH[2]} c=${BASH_REMATCH[3]} d=${BASH_REMATCH[4]}
    (( b <= 255 && c <= 255 && d <= 255 &&
        (a == 10 || (a == 172 && b >= 16 && b <= 31) || (a == 192 && b == 168) ||
         (a == 100 && b >= 64 && b <= 127)) )) || die "Shared login requires a private or tailnet IPv4 address"
}

collect_answers() {
    if [[ ! -f $state_dir/answers.env ]]; then check_login_pair "$shared_login" "$shared_registered"; fi
    if [[ -t 0 && -z $profile_name && -z $era && -z $hostname ]]; then
        say "Supported profile: VPS on Docker. Provider-managed host networking is retained."
        ask profile_name "Profile" vps-docker
        ask hostname "Hostname" "$(hostname -s)"
        ask display_name "Display name" "$hostname"
        ask timezone "Timezone" "$(timedatectl show -p Timezone --value 2>/dev/null || echo Etc/UTC)"
        ask era "Era (0 Classic to 6 LDoN)" 0
        ask bind_ip "Game bind IPv4 (loopback or this host's Tailscale address)" 127.0.0.1
        ask advertise "Address advertised to game clients" "$bind_ip"
    fi
    [[ $profile_name == vps-docker ]] || die "Select --profile vps-docker"
    [[ $era =~ ^[0-6]$ ]] || die "--era must be 0 through 6"
    [[ -n $hostname ]] || die "--hostname is required"
    valid_host "$hostname" || die "Invalid --hostname"
    display_name=${display_name:-$hostname}
    [[ $display_name =~ ^[a-zA-Z0-9._\ -]{1,80}$ ]] ||
        die "--display-name must be 1–80 letters, digits, spaces, dots, underscores or hyphens"
    timezone=${timezone:-Etc/UTC}
    [[ $timezone =~ ^[A-Za-z0-9_+/-]+$ && $timezone != /* && -f /usr/share/zoneinfo/$timezone ]] ||
        die "--timezone must name an installed IANA timezone"
    [[ ${PARALLAX_DAIS_BIND_IP-127.0.0.1} == 127.0.0.1 ]] ||
        die "PARALLAX_DAIS_BIND_IP must be 127.0.0.1"
    bind_ip=${bind_ip:-127.0.0.1}
    [[ $bind_ip == 127.0.0.1 ]] || tailnet_address "$bind_ip" ||
        die "--bind-ip must be loopback or assigned to this host's tailscale0 interface"
    advertise=${advertise:-$bind_ip}
    valid_host "$advertise" || die "Invalid --advertise-address"
    mesh=${mesh:-none}
    [[ $mesh =~ ^(none|tailscale|cloudflare)$ ]] || die "--mesh must be none, tailscale or cloudflare"
    tunnel=${tunnel:-off}
    [[ $tunnel =~ ^(off|cloudflared)$ ]] || die "--tunnel must be off or cloudflared"
    [[ -z $portal_hostname ]] || valid_host "$portal_hostname" || die "Invalid --portal-hostname"
}

network_token_notes() {
    local secret
    case $mesh in
        tailscale) secret=ts_authkey ;;
        cloudflare) secret=cf_mesh_token ;;
        *) secret='' ;;
    esac
    if [[ -n $secret ]]; then
        say "Admin mesh ($mesh): put its token in $state_dir/secrets/$secret (0600); it starts once the Dais has an admin."
    fi
    if [[ $tunnel == cloudflared ]]; then
        say "Portal tunnel: put the tunnel token in $state_dir/secrets/cf_tunnel_token (0600), then run parallax-docker up."
    fi
}

os_field() {
    awk -F= -v field="$1" '$1 == field {gsub(/"/, "", $2); print $2; exit}' "$etc_dir/os-release"
}

docker_cli() {
    command -v docker >/dev/null && local_docker info --format '{{.DockerRootDir}}' 2>/dev/null
}

preflight() {
    [[ -r $etc_dir/os-release ]] || die "Unsupported OS (missing os-release)"
    os=$(os_field ID)
    release=$(os_field VERSION_ID)
    case "$os/$release" in
        ubuntu/24.04) suite=noble ;;
        debian/13) suite=trixie ;;
        *) die "Unsupported OS $os $release. Use Ubuntu 24.04 or Debian 13 for this profile." ;;
    esac
    systemd-detect-virt --container >/dev/null 2>&1 &&
        die "Unsupported container or WSL host. Run on a VPS or a full Linux VM."
    virt=$(systemd-detect-virt --vm 2>/dev/null) || virt=${virt:-none}
    cloud=$(cloud-id 2>/dev/null || true)
    [[ $cloud =~ ^[a-zA-Z0-9_.-]+$ ]] || cloud=unknown
    if [[ $virt == none && ( $cloud == unknown || $cloud == none ) ]]; then
        die "No full VM or local VPS metadata detected. This profile targets a VPS."
    fi
    [[ $(dpkg --print-architecture) == amd64 ]] || die "Published server binaries require amd64"
    services=$(systemctl list-units --type=service --state=running --no-legend --plain) ||
        die "A running systemd host is required"
    listeners=$(ss -H -lntu) || die "Unable to inventory local TCP and UDP listeners"
    docker_root=$(docker_cli) || docker_root=
    cpu=$(nproc)
    ram=$(awk '$1 == "MemTotal:" {print $2; exit}' "$meminfo")
    disk=$(df -Pk -- "${docker_root:-$data_mount}" | awk 'NR == 2 {print $4}')
    say "Host: $os $release (amd64), virtualization $virt, cloud-init provider $cloud"
    say "Capacity: $cpu CPUs, ${ram:-0} KiB RAM, ${disk:-0} KiB free on Docker storage filesystem"
    [[ $cpu =~ ^[0-9]+$ && ${ram:-} =~ ^[0-9]+$ && ${disk:-} =~ ^[0-9]+$ ]] ||
        die "Unable to determine CPU, RAM or disk capacity"
    (( cpu >= 2 )) || die "At least 2 CPUs are required for this profile"
    (( ram >= 7 * 1024 * 1024 )) || die "At least 7 GiB of usable RAM is required"
    (( disk >= 30 * 1024 * 1024 )) || die "At least 30 GiB of free disk space is required for Docker"
    say "Running services: $(awk '{print $1}' <<< "$services" | paste -sd ' ' -)"
    say "Listening sockets (protocol and local address): $(awk '{print $1 "/" $5}' <<< "$listeners" | paste -sd ' ' -)"
    if [[ -n $docker_root ]]; then
        check_docker
    else
        say "Docker: local engine unavailable"
        # Do not replace or silently reconfigure an installation bootstrap did not start.
        if [[ ! -f $state_dir/docker.approved-versions && ! -f $state_dir/docker.versions ]] &&
            { command -v dockerd >/dev/null ||
              dpkg-query -W -f='${db:Status-Status}\n' docker.io docker-ce moby-engine podman-docker containerd runc 2>/dev/null |
                grep -qx installed; }; then
            die "Existing Docker or conflicting packages detected. Supply a running supported local Docker Engine with Compose."
        fi
    fi
}

check_docker() {
    local version
    version=$(local_docker version --format '{{.Server.Version}}' 2>/dev/null) ||
        die "Unable to read local Docker Engine version"
    [[ $version =~ ^([0-9]+)\. && ${BASH_REMATCH[1]} -ge 28 ]] ||
        die "Docker Engine 28 or newer is required for loopback publishing"
    local_docker compose version >/dev/null 2>&1 || die "Docker Compose plugin is missing"
    say "Docker: local engine $version and Compose plugin available"
}

clean_command() {
    /usr/bin/env -i "PATH=$trusted_path" HOME=/root LC_ALL=C DOCKER_HOST=unix:///var/run/docker.sock \
        PYTHONDONTWRITEBYTECODE=1 "PARALLAX_HOME=$state_dir" "$@"
}

local_docker() {
    clean_command docker "$@"
}

profile_call() {
    clean_command "$profile_dir/parallax-docker" "$@"
}

require_profile() {
    command -v python3 >/dev/null || die "Python 3 is required by the Docker profile."
    [[ -x $profile_dir/parallax-docker ]] ||
        die "Docker profile missing. Put claude-docker's profile in deploy/docker beside deploy/bootstrap."
}

check_profile_service_target() {
    local installed=$etc_dir/systemd/system/$service_name marker
    if [[ -e $installed || -L $installed ]]; then
        if [[ ! -f $installed || -L $installed ]] ||
            ! IFS= read -r marker < "$installed" || [[ $marker != "$service_marker" ]]; then
            die "Unmanaged $service_name already exists at $installed"
        fi
    fi
}

install_profile_service() {
    local source=$profile_dir/$service_name installed=$etc_dir/systemd/system/$service_name temporary
    [[ -f $source ]] || return 0
    check_profile_service_target
    if ! cmp -s "$installed" <(printf '%s\n' "$service_marker"; cat -- "$source"); then
        temporary=$(mktemp "$etc_dir/systemd/system/.parallax-docker.XXXXXX")
        { printf '%s\n' "$service_marker"; cat -- "$source"; } > "$temporary"
        chmod 0644 "$temporary"
        mv -T -- "$temporary" "$installed"
        systemctl daemon-reload
    fi
    say "Starting and enabling $service_name"
    systemctl start "$service_name"
    systemctl enable "$service_name"
}

# The Dais switch broker (coordinator 2026-12-13): a hardened host unit that stands in for the native sudo rule. Installed
# before verify so the first install proves the buttons work; the game container reaches it through one bind mount.
prepare_switch_answers() {
    # Keep the canonical host path. Only non-secret answers and the broker audit
    # live in this directory, which is never mounted in the game container.
    local file=$state_dir/answers.env target=$state_dir/switchd/answers.env staging
    if [[ -L $file ]]; then
        [[ $(readlink -- "$file") == switchd/answers.env && -f $target && ! -L $target ]] ||
            die "Unexpected installer answers link"
    else
        [[ -f $file && ! -L $target ]] || die "Missing or unsafe installer answers"
        staging=$(mktemp -d "$state_dir/.login.XXXXXX")
        install -m 0600 -o "$switchd_user" -g "$switchd_user" -- "$file" "$staging/answers.env"
        mv -Tf -- "$staging/answers.env" "$target"
        ln -s switchd/answers.env "$staging/current"
        mv -Tf -- "$staging/current" "$file"
        rmdir "$staging"
    fi
    chgrp "$switchd_user" "$state_dir/.bootstrap.lock"
    chmod 0640 "$state_dir/.bootstrap.lock"
}

install_switchd() {
    local source=$profile_dir/$switchd_service installed=$etc_dir/systemd/system/$switchd_service temporary marker
    [[ -f $source ]] || return 0
    if [[ -e $installed || -L $installed ]]; then
        if [[ ! -f $installed || -L $installed ]] || ! IFS= read -r marker < "$installed" || [[ $marker != "$service_marker" ]]; then
            die "Unmanaged $switchd_service already exists at $installed"
        fi
    fi
    getent group docker >/dev/null || die "The docker group is missing; $switchd_service cannot reach Docker."
    id -u "$switchd_user" >/dev/null 2>&1 ||
        useradd --system --no-create-home --home-dir /nonexistent --shell /usr/sbin/nologin --user-group "$switchd_user"
    usermod -aG docker "$switchd_user"
    install -d -m 0750 -o "$switchd_user" -g "$switchd_user" -- "$state_dir/switchd"
    install -d -m 2750 -o "$switchd_user" -g 1000 -- "$state_dir/switch"
    prepare_switch_answers
    install -d -m 0755 -o root -g root -- /usr/local/lib/parallax-switchd
    install -m 0755 -o root -g root -- "$profile_dir/switchd/parallax_switchd.py" /usr/local/lib/parallax-switchd/parallax_switchd.py
    if ! cmp -s "$installed" <(printf '%s\n' "$service_marker"; cat -- "$source"); then
        temporary=$(mktemp "$etc_dir/systemd/system/.parallax-switchd.XXXXXX")
        { printf '%s\n' "$service_marker"; cat -- "$source"; } > "$temporary"
        chmod 0644 "$temporary"
        mv -T -- "$temporary" "$installed"
        systemctl daemon-reload
        say "Installing $switchd_service"
    fi
    systemctl enable "$switchd_service"
    systemctl restart "$switchd_service"
}

uninstall_switchd() {
    local installed=$etc_dir/systemd/system/$switchd_service
    if [[ -f $installed ]]; then
        systemctl disable --now "$switchd_service" || true
        rm -- "$installed"
        rm -rf -- /usr/local/lib/parallax-switchd
        systemctl daemon-reload
    fi
}

stop_profile_stack() {
    if [[ -f $etc_dir/systemd/system/$service_name ]] &&
        systemctl is-active --quiet "$service_name" && systemctl stop "$service_name"; then
        return
    fi
    profile_call down
}

uninstall_profile_service() {
    local installed=$etc_dir/systemd/system/$service_name
    check_profile_service_target
    say "Stopping the Docker profile."
    stop_profile_stack || die "Docker profile stop failed. Inspect local service logs before retrying."
    if [[ -f $installed ]]; then
        systemctl disable "$service_name"
        rm -- "$installed"
        systemctl daemon-reload
    fi
    uninstall_switchd
}

inventory_docker() {
    local containers container project mapping volumes
    if [[ ! -f $state_dir/stack.intent ]]; then
        volumes=$(local_docker volume ls --format '{{.Name}}') ||
            die "Unable to inventory existing Docker volumes"
        if grep -Eq '^parallax[_-]' <<< "$volumes"; then
            die "Existing Parallax Docker volumes found without bootstrap ownership"
        fi
    fi
    containers=$(local_docker ps -a --format '{{.Names}}|{{.Label "com.docker.compose.project"}}|{{.Ports}}') ||
        die "Unable to inventory existing Docker port publications"
    while IFS='|' read -r container project mapping; do
        if [[ $project == parallax || $container == parallax-game || $container == parallax-db ]]; then
            [[ $project == parallax && -f $state_dir/stack.intent ]] ||
                die "Existing Docker project parallax found without bootstrap ownership"
            own_ports+=$'\n'$mapping
        elif [[ -n $mapping ]]; then
            others+=$'\n'$mapping
        fi
    done <<< "$containers"
}

check_ports() {
    local declared protocol port first last occupied publication_bind reported_game_bind=127.0.0.1
    local own_ports='' others=''
    if [[ -f $state_dir/answers.env ]]; then
        check_saved_answers
        reported_game_bind=$bind_ip
    fi
    if [[ -n $docker_root ]]; then inventory_docker; fi
    declared=$(profile_call ports) || die "Docker profile could not enumerate its ports"
    normalise_ports "$reported_game_bind" <<< "$declared" >/dev/null ||
        die "Docker profile port inventory is invalid. Dais TCP 3000 must be on loopback (or the mesh address)."
    while read -r protocol port publication_bind; do
        first=${port%-*}
        last=${port#*-}
        say "Docker publication planned: $publication_bind $protocol/$port"
        for ((port=first; port<=last; port++)); do
            if docker_port_published "$others" "$protocol" "$port"; then
                die "$protocol/$port is already in use by another container"
            fi
            occupied=$(awk -v protocol="$protocol" -v port="$port" -v bind="$publication_bind" '
                $1 == protocol && $5 ~ (":" port "$") {
                    ip = $5; sub(/:[0-9]+$/, "", ip)
                    if (ip == bind || ip == "0.0.0.0" || ip == "*" || ip == "[::]") print ip
                }' <<< "$listeners")
            if [[ -n $occupied ]] &&
                { [[ $occupied != "$publication_bind" ]] || ! docker_port_published "$own_ports" "$protocol" "$port"; }; then
                die "$protocol/$port is already in use"
            fi
        done
    done <<< "$declared"
}

# Docker ps groups consecutive ports (e.g. 127.0.0.1:7000-7400->7000-7400/udp).
docker_port_published() {
    [[ -n $1 ]] || return 1
    awk -v protocol="$2" -v requested="$3" '
        BEGIN {RS="[ ,\n]+"}
        $0 ~ ("/" protocol "$") && /->/ {
            sub(/->.*/, ""); sub(/.*:/, ""); split($0, ports, "-")
            if (requested >= ports[1] + 0 && requested <= (ports[2] == "" ? ports[1] : ports[2]) + 0)
                found=1
        }
        END {exit !found}' <<< "$1"
}

render_answers() {
    printf '%s=%s\n' PARALLAX_SERVER_NAME "$display_name" PARALLAX_SHORT_NAME "${hostname%%.*}" \
        PARALLAX_EDITION parallax-ldon PARALLAX_ERA "$era" PARALLAX_TZ "$timezone" \
        PARALLAX_BIND_IP "$bind_ip" PARALLAX_PUBLIC_GAME off PARALLAX_ADVERTISE_ADDRESS "$advertise"
    if [[ -n $shared_login ]]; then
        printf '%s=%s\n' PARALLAX_SHARED_LOGIN "$shared_login" PARALLAX_SHARED_LOGIN_REGISTERED "$shared_registered"
    fi
    # Only choices that differ from the profile's defaults, so earlier installs resume with the same answers.
    if [[ $mesh != none ]]; then printf '%s=%s\n' PARALLAX_MESH "$mesh"; fi
    if [[ $tunnel != off ]]; then printf '%s=%s\n' PARALLAX_TUNNEL "$tunnel"; fi
    if [[ -n $portal_hostname ]]; then printf '%s=%s\n' PARALLAX_PORTAL_HOSTNAME "$portal_hostname"; fi
}

require_root() {
    [[ $(id -u) == 0 ]] || die "Root is required. Run with sudo or from a root shell."
}

lock_state() {
    require_root
    [[ ! -L $state_dir ]] || die "State directory may not be a symlink"
    if [[ ! -d $state_dir ]]; then
        if ! mkdir -m 700 -- "$state_dir"; then
            [[ -d $state_dir && ! -L $state_dir ]] || die "Cannot create $state_dir"
        fi
    fi
    [[ $(stat -c '%u:%a' "$state_dir") == "0:700" ]] ||
        die "State directory must be owned by root with mode 0700"
    exec {lock_fd}>"$state_dir/.bootstrap.lock"
    flock -n "$lock_fd" || die "Another bootstrap or hardening phase is running"
    log_file=$state_dir/bootstrap.log
    trap 'log_error "$?" "$LINENO"' ERR
}

check_saved_answers() {
    local saved line address='' registered=''
    # Read as data. Permit the two optional lines anywhere, exactly once as a pair.
    while IFS= read -r line || [[ -n $line ]]; do
        case $line in
            PARALLAX_SHARED_LOGIN=*)
                [[ -z $address && -n ${line#*=} ]] || die "Duplicate or empty shared login"
                address=${line#*=} ;;
            PARALLAX_SHARED_LOGIN_REGISTERED=*)
                [[ -z $registered && -n ${line#*=} ]] || die "Duplicate or empty registration"
                registered=${line#*=} ;;
        esac
    done < "$state_dir/answers.env"
    check_login_pair "$address" "$registered"
    [[ ( -z $shared_login || $shared_login == "$address" ) &&
       ( -z $shared_registered || $shared_registered == "$registered" ) ]] ||
        die "Existing answers differ for shared login"
    local shared_login='' shared_registered=''
    # The profile defaults this optional answer to loopback; the operator may set the --bind-ip (mesh) address,
    # which the profile uses only once the Dais has an admin.
    saved=$(awk -F= -v bind="$bind_ip" '
        $1 ~ /^[[:space:]]*PARALLAX_DAIS_BIND_IP[[:space:]]*$/ {
            if (($0 != "PARALLAX_DAIS_BIND_IP=127.0.0.1" && $0 != "PARALLAX_DAIS_BIND_IP=" bind) || seen++) exit 1
            next
        }
        /^PARALLAX_SHARED_LOGIN(_REGISTERED)?=/ {next}
        {print}
    ' "$state_dir/answers.env") ||
        die "PARALLAX_DAIS_BIND_IP must be 127.0.0.1 (or the --bind-ip address) and appear at most once"
    cmp -s <(printf '%s\n' "$saved") <(render_answers) ||
        die "Existing answers differ. Use the original settings to resume this installation."
}

prepare_answers() {
    local temporary
    if [[ -f $state_dir/answers.env ]]; then
        check_saved_answers
        return
    fi
    check_login_pair "$shared_login" "$shared_registered"
    temporary=$(mktemp "$state_dir/.answers.XXXXXX")
    render_answers > "$temporary"
    chmod 0644 "$temporary"
    mv -T -- "$temporary" "$state_dir/answers.env"
}

normalise_ports() {
    local bind=$1
    awk -v bind="$bind" '
        NF != 3 || $1 !~ /^(tcp|udp)$/ || $2 !~ /^[1-9][0-9]*(-[1-9][0-9]*)?$/ {
            invalid=1; next
        }
        {
            split($2, range, "-")
            first = range[1] + 0
            last = range[2] == "" ? first : range[2] + 0
            if (first > last || last > 65535) {invalid=1; next}
            for (port = first; port <= last; port++) {
                key = $1 " " port
                if (key == "tcp 3000") {
                    if ($2 != "3000" || ($3 != "127.0.0.1" && $3 != bind)) invalid=1
                } else if ($3 != bind) {
                    invalid=1
                }
                if (seen[key]++) invalid=1
                print key
            }
        }
        END {if (invalid || seen["tcp 3000"] != 1) exit 1}
    ' | sort
}

check_effective_ports() {
    local planned effective
    planned=$(profile_call ports | normalise_ports "$bind_ip") ||
        die "Expected Docker profile port inventory is missing or invalid"
    effective=$(profile_call ports --effective | normalise_ports "$bind_ip") ||
        die "Effective Compose bindings are unavailable, malformed, duplicated or outside the selected private address"
    [[ -n $planned && $planned == "$effective" ]] ||
        die "Effective Compose bindings do not match the expected protocol and port inventory"
    say "Effective Compose bindings match the game bind, loopback Dais and port inventory."
}

load_approved_versions() {
    local approved=$state_dir/docker.approved-versions source=$docker_versions line name version
    local -A versions=()
    local -a required=(docker-ce docker-ce-cli containerd.io docker-buildx-plugin docker-compose-plugin)
    if [[ -z $source ]]; then
        if [[ -f $approved ]]; then source=$approved
        else source=$state_dir/docker.versions.reviewed; fi
    fi
    [[ -f $source && -r $source ]] ||
        die "Docker installation requires an approved package set. Use --docker-versions FILE or stage $state_dir/docker.versions.reviewed."
    while IFS= read -r line || [[ -n $line ]]; do
        [[ $line =~ ^([a-z.-]+)=([0-9][a-zA-Z0-9.+:~_+-]*)$ ]] ||
            die "Invalid Docker package pin. Use exact package=version lines."
        name=${BASH_REMATCH[1]}
        version=${BASH_REMATCH[2]}
        case $name in
            docker-ce|docker-ce-cli|containerd.io|docker-buildx-plugin|docker-compose-plugin) ;;
            *) die "Unexpected package in the reviewed Docker package set" ;;
        esac
        [[ ! -v "versions[$name]" ]] || die "Duplicate Docker package pin for $name"
        versions[$name]=$version
    done < "$source"
    pins=()
    for name in "${required[@]}"; do
        [[ -v "versions[$name]" ]] || die "Missing Docker package pin for $name"
        pins+=("$name=${versions[$name]}")
    done
    version=${versions[docker-ce]##*:}
    [[ $version =~ ^([1-9][0-9]{0,3})\. && ${BASH_REMATCH[1]} -ge 28 ]] ||
        die "The approved Docker Engine pin must be version 28 or newer"
    if [[ -f $approved ]]; then
        cmp -s "$approved" <(printf '%s\n' "${pins[@]}") ||
            die "Approved Docker package pins differ from the saved install receipt"
    fi
}

verify_docker_key() {
    local key=$1 key_home fingerprints
    key_home=$(mktemp -d "$state_dir/.gpg.XXXXXX")
    fingerprints=$(gpg --batch --no-options --homedir "$key_home" --with-colons --show-keys "$key" |
        awk -F: '$1 == "pub" {primary=1} $1 == "fpr" && primary {print $10; primary=0}') ||
        fingerprints=
    rm -rf -- "$key_home"
    [[ $fingerprints == "$docker_apt_fingerprint" ]]
}

install_docker() {
    local source_url=https://download.docker.com/linux/$os key_tmp package version pin apt_output sources
    local apt_dir=$etc_dir/apt
    local source_file=$apt_dir/sources.list.d/parallax-docker.sources
    local key_file=$apt_dir/keyrings/parallax-docker.asc
    say "Install Docker from $source_url ($suite) using the approved package pins"
    load_approved_versions
    unset APT_CONFIG
    export DEBIAN_FRONTEND=noninteractive
    sources=$(grep -srEl '^[[:space:]]*(deb|URIs:).*download\.docker\.com' \
        "$apt_dir/sources.list" "$apt_dir/sources.list.d" 2>/dev/null || true)
    if grep -vFx "$source_file" <<< "$sources" | grep -q '[^[:space:]]'; then
        die "Existing Docker apt source found. Install or start its supported engine before retrying."
    fi
    if [[ -f $source_file ]] && { ! command -v gpg >/dev/null || ! verify_docker_key "$key_file"; }; then
        die "Existing Docker apt signing key fingerprint could not be verified"
    fi

    apt-get update
    apt-get install -y ca-certificates curl gpg
    install -d -m 0755 "$apt_dir/keyrings" "$apt_dir/sources.list.d"
    key_tmp=$(mktemp "$state_dir/.docker-key.XXXXXX")
    if ! curl --fail --silent --show-error --location --proto '=https' --proto-redir '=https' --max-time 90 \
        --output "$key_tmp" "$source_url/gpg"; then
        rm -f -- "$key_tmp"
        die "Could not fetch Docker's apt signing key"
    fi
    if ! verify_docker_key "$key_tmp"; then
        rm -f -- "$key_tmp"
        die "Docker apt signing key fingerprint does not match the approved primary key"
    fi
    install -m 0644 "$key_tmp" "$key_file"
    rm -f -- "$key_tmp"
    cat > "$state_dir/.docker.sources" <<SOURCE
Types: deb
URIs: $source_url
Suites: $suite
Components: stable
Architectures: amd64
Signed-By: $key_file $docker_apt_fingerprint
SOURCE
    install -m 0644 "$state_dir/.docker.sources" "$source_file"
    rm -f -- "$state_dir/.docker.sources"
    apt-get update
    for pin in "${pins[@]}"; do
        package=${pin%%=*}
        version=${pin#*=}
        apt_output=$(apt-cache madison "$package") || die "Could not read apt versions for $package"
        if ! awk -F'|' -v url="$source_url" -v suite="$suite/stable" -v version="$version" '
            {split($3, origin, " "); gsub(/[[:space:]]/, "", $2)}
            $2 == version && origin[1] == url && origin[2] == suite && origin[3] == "amd64" {found=1}
            END {exit !found}
        ' <<< "$apt_output"; then
            die "Approved Docker version unavailable from the official repository: $pin"
        fi
    done
    printf '%s\n' "${pins[@]}" > "$state_dir/.docker.approved-versions"
    mv -T -- "$state_dir/.docker.approved-versions" "$state_dir/docker.approved-versions"

    apt-get install -y "${pins[@]}"
    systemctl enable --now docker.service
    check_docker
}

profile_action() {
    local action=$1
    shift
    say "Docker profile phase: $action"
    profile_call "$action" "$@" || die "Docker profile $action failed. See the profile runbook and local service logs."
}

stop_incomplete_profile() {
    say "Stopping the incomplete Docker profile and keeping its volumes."
    if ! stop_profile_stack; then
        say "Docker profile down failed. Inspect the local containers and stop them before retrying." >&2
    fi
}

start_profile() {
    local phase
    trap 'stop_incomplete_profile; exit 129' HUP
    trap 'stop_incomplete_profile; exit 130' INT
    trap 'stop_incomplete_profile; exit 143' TERM
    for phase in up firstrun; do
        say "Docker profile phase: $phase"
        if ! profile_call "$phase"; then
            stop_incomplete_profile
            die "Docker profile $phase failed. See the profile runbook and local service logs."
        fi
    done
    trap - HUP INT TERM
}

main() {
    local shared_login='' shared_registered=''
    local profile_name='' era='' hostname='' display_name='' timezone='' bind_ip='' advertise=''
    local dry_run=no uninstall=no hardening='' mesh='' tunnel='' portal_hostname='' log_file='' docker_versions='' lock_fd
    local -a pins=()
    local os release suite virt cloud services listeners docker_root cpu ram disk
    local own_ports='' others=''
    parse_args "$@"
    [[ -z $hardening || $uninstall == no ]] || die "Choose either hardening or uninstall"
    if [[ -n $hardening || $uninstall == yes ]]; then
        [[ -z $profile_name$era$hostname$display_name$timezone$bind_ip$advertise$docker_versions$shared_login$shared_registered ]] ||
            die "Install answers cannot be combined with hardening or uninstall"
    fi
    if [[ -n $hardening ]]; then
        run_hardening
        return
    fi
    if [[ $uninstall == yes ]]; then
        require_root
        if [[ ! -f $state_dir/stack.intent || -f $state_dir/stack.stopped ]]; then
            say "No bootstrap stack to stop."
            return
        fi
        if [[ $dry_run == yes ]]; then
            say "Would stop the Docker profile, remove its managed host service if installed, and retain volumes, settings, secrets and Docker."
            return
        fi
        require_profile
        lock_state
        if [[ ! -f $state_dir/stack.intent || -f $state_dir/stack.stopped ]]; then
            say "No bootstrap stack to stop."
            return
        fi
        inventory_docker
        uninstall_profile_service
        # Keep ownership of stopped containers and volumes across reinstalls.
        touch -- "$state_dir/stack.stopped"
        say "Docker profile stopped. Data, answers, secrets and Docker are retained."
        return
    fi
    collect_answers
    preflight
    if [[ -z $docker_root ]]; then load_approved_versions; fi
    require_profile
    check_profile_service_target
    check_ports
    if [[ $dry_run == yes ]]; then
        say "Would persist $state_dir/answers.env and run render --check --artifacts"
        [[ -n $docker_root ]] || say "Would install pinned packages from https://download.docker.com/linux/$os ($suite)"
        say "Would check the effective Compose bindings before secrets, up, firstrun and verify"
        if [[ -f $profile_dir/$service_name ]]; then
            say "Would install $service_name and start and enable it after profile verification"
        fi
        if [[ -f $profile_dir/$switchd_service ]]; then
            say "Would install $switchd_service (the Dais switch broker) before profile verification"
        fi
        network_token_notes
        say "Hardening is a separate phase. Use --hardening audit."
        return
    fi
    lock_state
    check_profile_service_target
    prepare_answers
    profile_action render --check --artifacts
    if [[ -z $docker_root ]]; then
        if docker_cli >/dev/null; then check_docker; else install_docker; fi
    fi
    inventory_docker
    check_effective_ports
    profile_action secrets
    touch -- "$state_dir/stack.intent"
    rm -f -- "$state_dir/stack.stopped"
    start_profile
    install_switchd
    profile_action verify
    install_profile_service
    network_token_notes
    say "VPS profile verified. Run --hardening audit to check the management path."
}

if [[ ${BASH_SOURCE[0]} == "$0" ]]; then
    export PATH=$trusted_path
    main "$@"
fi
