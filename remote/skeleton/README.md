# Config skeletons for an install with no stock EQEmu installer (PLAN v2, 2026-12-04)

`template_install.sh` renders a new server's `eqemu_config.json` from `eqemu_config.json` here
(`server_config.py fresh`, then `base`) and its `login.json` from `login.py local_login_json`. Nothing is
downloaded at install.

`eqemu_config.json` is what Spire's installer (v4.24.2, pin `spire@95ef0be30e4a`) wrote, as fixed values:

- its sample `EQEmuTools/eqemu-install-v2/eqemu_config_docker.json` at commit 5ecfb1fa (2024-01-07; sha256
  7156a2f5f16ec80fe085d8de2d2900bc1089ef3eaefc6991220062bc3e19e8ac), which the installer fetched unpinned
  from `master` (installer.go:753 initializeServerConfig);
- with the installer's fill-ins: the database host, port and user, and `spire.http_port` 3000
  (initializeServerConfig); the launcher values of `setPostInstallConfigValues` (installer.go:2049);
- then the edits our own steps always made after it:
  - `base_install.sh` / `server_config.py base`: the public login servers gone, the console and
    servertalk on 127.0.0.1, the QueryServ database on the game's own;
  - `tob_move.sh`: `updateOpcodesOnStart` false;
  - `install_dais`: `spire.disable_auto_updates` true.

  The names, the address, the world key, the login password and the database password are left empty. The
  render fills them; `server_config.py fresh` refuses a skeleton where any of them is already set.

The installer's random `longname` ("Akka's ... Installer") is not kept. The sample's `abysmal` and `natimbi` are
`settings.NOT_STATIC_ZONES` and are left off the static list here, as `boat_zones` would drop them anyway.

The two stock login opcode files are in `remote/login/` (pinned by `settings.LOGIN_OPCODES_SHA256`). They come from
EQEmu v23.10.3's `loginserver/login_util/`, the same bytes the installer linked from its source checkout.
