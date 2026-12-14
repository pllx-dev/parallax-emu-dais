# Docker profile

The Docker profile runs MariaDB, the game server and the Dais.


The build, startup and first-run commands keep their logs under `PARALLAX_HOME`.


## The one command

On the Docker host, as root, from a clone of this repo at the pinned commit:

```bash
deploy/docker/parallax-docker up && deploy/docker/parallax-docker firstrun
```

Before that, once per host:
1. Install Docker Engine and the compose plugin (2.17 or newer, for `additional_contexts`) from Docker's apt repo.
   Set `{"userland-proxy": false}` in `/etc/docker/daemon.json`, because the zones publish 401 UDP ports. If
   `PARALLAX_BIND_IP` is the tailnet address, start Docker after Tailscale (a publish to a missing address fails).
2. Write `/srv/parallax/answers.env` (the bootstrap does this). Every key is optional:
   ```
   PARALLAX_SERVER_NAME=Example World
   PARALLAX_SHORT_NAME=example-world
   PARALLAX_EDITION=parallax-ldon           # or classic-pop
   PARALLAX_ERA=6                        # 0-6
   PARALLAX_TZ=UTC
   PARALLAX_BIND_IP=127.0.0.1            # the game ports: 127.0.0.1 or the tailnet IP; never 0.0.0.0
   PARALLAX_DAIS_BIND_IP=127.0.0.1       # the Dais: forced to 127.0.0.1 while it has no admin (SSH tunnel)
   PARALLAX_PUBLIC_GAME=off              # on: game ports move to PARALLAX_GAME_BIND_IP (owner decision)
   PARALLAX_GAME_BIND_IP=
   PARALLAX_ADVERTISE_ADDRESS=           # what clients are sent to; default the bind IP
   PARALLAX_SHARED_LOGIN=                # empty uses the local login server
   PARALLAX_SHARED_LOGIN_REGISTERED=no   # yes once this world's row is on it (below); firstrun refuses before
   PARALLAX_MEM_DB=2560m                 # MariaDB's limit; its buffer pool is 40% of it (needs 1.5 GiB above the pool)
   PARALLAX_MEM_GAME=5g
   ```
3. Collect the release files for your edition on the Docker host:
   `deploy/docker/parallax-docker collect /srv/parallax/artifacts --edition parallax-ldon`.
   The installer checks each file against its release digest.

`render --check --artifacts` checks all of this without Docker, so it can run before apt.

**Shared login.** Before connecting to a shared login server, ask its administrator to register your world.
Set `PARALLAX_SHARED_LOGIN_REGISTERED=yes` after registration. Clients need a route to the advertised world address.






## Commands

| Command | Does |
|---|---|
| `render [--check] [--artifacts]` | Checks the answers, secret modes, ports and (optionally) artifacts. Writes `compose.env` unless `--check`. |
| `ports [--effective]` | One line per publish: `proto port bind`. `--effective` reads compose's own model (needs Docker, creates nothing) and exits 2 if it differs from the plan. |
| `config` | compose's model checked against the plan: ports and addresses, no-new-privileges, no privileged service, no host mounts. |
| `build` | Builds the images. |
| `leakcheck` | No secret value in the images, container config, logs (installer and server logs included) or compose.env. The comparison happens inside this process, never in a command line. |
| `secrets` | Makes missing `secrets/db_password` and `secrets/dais_admin_password` (0600 in 0700). Never overwrites. |
| `up` | render + secrets, then compose's model checked against the plan; **refuses before starting anything** on a mismatch. Then builds missing images, starts db, waits for healthy, then game. |
| `firstrun` | `cli.install_on_host` inside the game container, inside an install window (see Security). Skipped once done; refuses after a partial run. |
| `verify` | verify_base / verify_pop / verify_era inside. 0 only on 0 FAIL. |
| `down` | The Dais stop contract inside, then game, then db. Volumes kept. |
| `cli COMMAND [ARGS]` | An installer command against the game container, host-side over docker exec (e.g. `cli era 6`). `--host` is refused. |
| `stop-game` | The Dais stop contract inside, then the game only; MariaDB keeps running (for backups). |
| `status` | `compose ps`. |
| `reset-firstrun --yes` | After a partial first run only: deletes the game and db volumes (not secrets, answers, artifacts or backups). |
| `purge --yes-delete-volumes` | Full uninstall, including every volume. |
| `collect DIR` | On the workstation: the pinned release files into DIR, checked. |
| `backup`, `restore DIR` | Not implemented yet (Alpha W3); exit 3. |

Run `deploy/docker/parallax-docker cli era 6` on the Docker host to change the game container’s era.


## How it fits together

- `db` (`parallax-db`): Ubuntu's MariaDB 10.11, listening on 127.0.0.1. It owns the network namespace, so every
  publish is on it. Its socket dir is the `parallax_dbsock` volume.
- `game` (`parallax-game`): joins db's namespace (127.0.0.1:3306 is MariaDB) and mounts the socket, so `mysql peq`
  as root works unchanged. `parallax-unitd` (PID 1 under tini) answers `systemctl` for the unit files the steps
  write, with the polkit rule’s policy. The Dais runs as `dais.service` and starts `eqemu-game.service`.

- Volumes (fixed names): `parallax_db`, `parallax_dbsock`, `parallax_home` (/home/eqemu), `parallax_opt`
  (/opt: package, Perl, ToB stage), `parallax_units` (/etc/systemd/system), `parallax_backups`.
- Logs: `docker logs parallax-db|parallax-game` (json-file, 10 MB x 5). The game's own logs are in
  /home/eqemu/server/logs.
- Ports: the Dais 3000/tcp on `PARALLAX_DAIS_BIND_IP` (127.0.0.1 only, until the Dais has an admin; `up` refuses
  otherwise). Game UDP 5998, 5999, 9000, 7778 and 7000-7400 on the
  same address unless `PARALLAX_PUBLIC_GAME=on`. Never published: 3306, 9000/tcp, 9001/tcp, 5998/tcp.
- If the db container is recreated, recreate the game too (`down` then `up`): the game lives in db's network
  namespace.

## Container security

- **Controlled environment.** Compose only ever sees a fixed PATH/HOME/LANG plus the values of `compose.env`.
  Inherited `PARALLAX_*`, `COMPOSE_*`, `DOCKER_*` and `BUILDKIT_*` variables are dropped at start (only
  `PARALLAX_HOME` is read), so no shell variable can outrank the env file or redirect Docker.
- **Effective bindings before start.** `up` and the install window read compose's resolved model and refuse on any
  missing, extra or re-addressed publish. The smoke compares the runtime publishes too, and stops the stack on a
  mismatch.
- **unitd.** It loads only the approved unit files (dais, eqemu-game, spire, eqemu-login, parallax-events,
  parallax-hotzones) and their `.d/*.conf` drop-ins, never symlinks. Unit names must be plain names. The eqemu
  user may drive eqemu-game and read the status fields (LoadState, ActiveState, SubState, MainPID, UnitFileState)
  of eqemu-game, dais and mariadb; nothing else. Other non-root users get nothing; `cat` and full `show` are root
  only. Requests are capped at 64 KB, 5 s and 8 at a time.
- **No sudo, no privilege window, no installer (PLAN v2, 2026-12-04).** The game image's builder stage runs
  `remote/host_setup.sh` only: packages, the eqemu user, Perl from the pinned CPAN tarballs offline. There is no
  database and no stock EQEmu installer at build, so no credential exists to scrub. The final stage takes only
  `/home/eqemu` and `/opt/eqemu-perl`, plus the pinned ToB build. It has no sudo package and no sudoers file (the
  build checks this), and `parallax-unitd` refuses to start if one appears. The game container always runs with
  no-new-privileges.
- **First run = the template install.** `firstrun` checks the running container (no-new-privileges, no sudoers)
  before and after. It then runs `remote/template_install.sh` against the db container:
  - the edition template, checked against its pin: `schema.sql.zst`, then `content.sql.zst` at the pack's layer;
  - the image's ToB build, the template's quests and maps;
  - the configs rendered from `remote/skeleton` (0600, the password on stdin);
  - the Dais (`spire:migrate`) and the edition and pack recorded.

  Then features, the era run and verify. These run as root through `docker exec` (the management channel, as SSH
  root is for native servers), never by privilege gain inside the container. Nothing is downloaded at the first
  run. A partial first run continues: the seed never runs twice. A seed cut off part way exits 4 and prints the
  recovery; nothing is deleted.
- **No root broker inside the container (review 3).** The only thing a container process may ask unitd for is
  the eqemu user starting, stopping or restarting the game unit, and reading status. Era runs and switches run
  host-side: `parallax-docker cli COMMAND [ARGS]` runs an installer command against the game container over
  `docker exec` as root, as `firstrun` does (for example `parallax-docker cli era 6`). The Dais's own switch
  buttons (they call `sudo parallax-switch` natively) reach the helper in the Docker profile through the host
  broker `parallax-switchd` instead (2026-12-13, superseding "not available in the Docker profile"): a hardened host unit,
  one bind-mounted socket, no Docker socket, shell or sudo for the Dais; see "The Dais switch buttons" below.
- **Database password at the first run:** only in `eqemu_config.json` and `login.json`. They are written new at
  0600 by `server_config.py fresh` and `login.py local-config`, run as the eqemu user with the password on
  stdin. Neither overwrites an existing file.
- **Dais admin setup.** `dais spire:init` takes the password as an argument, so the
  first run doesn't make the admin. Keep `PARALLAX_BIND_IP=127.0.0.1` and make the admin on the Dais's own setup
  page through an SSH tunnel to 127.0.0.1:3000, until the Dais gains an initializer that reads stdin or a file.

## Networking: the portal, the admin mesh and the tunnel (2026-12-10)

| Answer | Values | What it does |
|---|---|---|
| `PARALLAX_DAIS_BIND_IP` | `127.0.0.1` (default) or the host's mesh address | The admin Dais (TCP 3000). Published on loopback until the Dais has an admin (`dais-admin` in `PARALLAX_HOME`, written by `up`'s probe), then here. Run `up` again after making the admin. |
| `PARALLAX_MESH` | `none` (default), `tailscale`, `cloudflare` | An admin mesh container on the `admin` network. Starts only once the Dais has an admin and the token file exists. |
| `PARALLAX_TUNNEL` | `off` (default), `cloudflared` | The Cloudflare Tunnel connector for the player portal only. |
| `PARALLAX_PORTAL_HOSTNAME` | a DNS name | Printed in the route the owner sets in Cloudflare. |
| `PARALLAX_PORTAL_CERT` | `self-signed` (default), `origin-ca` | How the portal proves itself to the tunnel. `origin-ca` needs `secrets/portal_origin_cert` and `secrets/portal_origin_key`. |

- **The portal** (TCP 3500, HTTPS, portal routes only) runs in every install. It is published on `PARALLAX_BIND_IP`
  (private) and never follows a public game bind.
- **Isolation.** db owns the namespace and sits on `admin` (172.31.250.10) and `edge` (172.31.251.10, internal).
  The Dais binds its admin listener to `127.0.0.1,172.31.250.10` (`DAIS_ADMIN_BIND`, passed through parallax-unitd).
  The tunnel joins `edge` and its own `egress` network only, so it reaches the portal and never :3000. `up` starts
  the tunnel only after a guard reads the namespace's sockets and finds the admin listener on those two addresses
  alone. A Dais too old to honour `DAIS_ADMIN_BIND` fails the guard, and the tunnel stays off.
- **Tokens** are files the owner makes, 0600 in `secrets/`: `cf_tunnel_token`, `ts_authkey`, `cf_mesh_token`.
  They are never generated, never in argv, the environment or `compose.env`, and `leakcheck` covers them. Without a
  token file, its container is skipped and `render` says why.
- **Routes the owner sets** (a token-managed tunnel takes its routes from the dashboard):
  - tunnel: `<hostname>` to `https://172.31.251.10:3500`, with No TLS Verify on (or the Origin CA certificate).
  - cloudflare mesh: the private network `172.31.250.10/32` on the mesh tunnel. Admins use the WARP client under an
    Access policy that names them.
  - tailscale mesh: userspace mode, with `tailscale serve` forwarding tailnet :3000 and :3500 to the Dais. Use an
    auth key tagged for admins, and tailnet ACLs that allow only admins.
- **A tunnel needs the Dais published on loopback.** A container on any Docker network can reach a port the host
  publishes on its own addresses. So
  `PARALLAX_TUNNEL=cloudflared` is refused together with a non-loopback `PARALLAX_DAIS_BIND_IP`. Admins come in
  through a mesh container, which forwards inside the admin network, or the host's `tailscale serve` to
  127.0.0.1:3000.
- No mesh and no tunnel keeps the old behaviour: loopback plus an SSH tunnel.

## The host bridge unit

`parallax-docker.service` (in this folder): a oneshot the bootstrap installs verbatim. It runs
`/opt/parallax/profile/deploy/docker/parallax-docker`, so the host keeps a root-owned checkout of parallax-eqemu at
the pinned commit at `/opt/parallax/profile`. Start runs `up` (an exit 2, compose's model differing from the plan, is a failed start); stop runs `down`.

## Rollback

- **Stop everything, keep data:** `parallax-docker down`. Undo it with `parallax-docker up`.
- **A failed first run:** fix the cause and run `firstrun` again: it continues where it stopped. After a seed cut off
  part way (exit 4), or to start from nothing: `parallax-docker reset-firstrun --yes`, then `up` and `firstrun`.
- **Volumes from an image built before PLAN v2** (one with the installer's server folder in it) are not a fresh
  target: `template_install.sh` refuses them. Run `reset-firstrun --yes` once.
- **Back to the previous profile commit:** check out that commit, then `parallax-docker down && parallax-docker
  up`. Images are tagged by commit, so the old images are rebuilt or reused. After each successful `up` the profile
  keeps the current and the previous parallax/game and parallax/db tags and removes the others (never forced: an
  image a container uses stays), then prunes Docker build cache older than the current build. That cache prune is
  host-wide, so other projects' older build cache on the same host goes too. Database contents are not rolled back:
  that needs a backup (W3). Until then, take one before a change with `remote/backup.sh` through the docker host
  (`cli._backup(remote.Host("docker:parallax-game"))`).
- **Remove it from a host:** `parallax-docker purge --yes-delete-volumes`, then
  `docker image rm parallax/db:<tag> parallax/game:<tag>`, then remove `/srv/parallax` (this deletes the secrets).
  Apart from the build-cache prune after `up`, nothing else on the host is changed by the profile.

## Smoke

`EXPECT_COMMIT=<sha> deploy/docker/smoke.sh [--quick]` on the Docker host: preconditions, render check, `compose
config`, build, up, published ports equal to `ports` (and nothing on 0.0.0.0), secret values absent from images,
container config, logs and compose.env, checks inside the container, then (without `--quick`) firstrun, verify, a
stop/start, and a second firstrun that must be a no-op. The log goes to `/srv/parallax/smoke-<UTC>.log`.

## The Dais switch buttons (2026-12-13, coordinator D1)

- **Path.** Dais (eqemu, in the game container) -> unix socket `/run/parallax-switch/switch.sock` -> `parallax-switchd`
  on the host -> `docker exec -u root parallax-game /opt/parallax-eqemu/bin/parallax-switch ARGS`. The socket directory
  is `$PARALLAX_HOME/switch` (setgid, 2750, owned by the broker user, group 1000): the container's group may connect and
  cannot create files. It is the only bind mount; `parallax-docker`'s model check allows exactly that source and target.
- **Broker.** `deploy/docker/switchd/parallax_switchd.py`, unit `parallax-switchd.service` (installed by the bootstrap before
  `verify`, user `parallax-switchd` in the docker group, no capabilities, strict sandbox, AF_UNIX only). It accepts one JSON
  request per connection, rebuilds the helper's argument list from a strict grammar (the Dais's shapes; no `--force`, no other
  flag), requires the peer to be uid 1000 inside the game container's cgroup, runs changes one at a time (a second change is
  refused as busy; reads and previews still answer), and appends every request to `/srv/parallax/switchd/audit.log`. The
  helper still enforces dais_buttons, nobody online, backup and the power lock, and logs to `parallax_switch_log`.
- **Operator view.** Nothing to run. `parallax-docker verify` prints `PASS Dais buttons: ...` or `FAIL Dais buttons need
  repair: <reason>`, and the Dais shows the same words on the cards.
- **Residual risk.** A docker-group process is root-equivalent, which is why the broker is small, sandboxed and
  grammar-checked. A host process that is uid 1000 *and* in the game container's cgroup is the container itself.
