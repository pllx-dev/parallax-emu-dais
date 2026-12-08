"""The switch registry the Dais reads (owner requirement via the coordinator, 2026-11-18; shape agreed with the Dais,
DECISIONS 2026-11-18): every opt-in step and content switch this repo owns, with its parent, a one-line description
and its era. switches.json is the source; every era run reloads it into parallax_switch_registry (remote/era.sh),
which the Dais reads per server and never writes.

A node: id (^[a-z0-9_.]{1,48}$), parent (an id or None), kind (step: an opt-in era step; switch: a value one flips;
part: rows a step brings that cannot be flipped alone), label, description (one line, <= 200), era (the lowest era
whose content the node needs, 0-6; None: any era), state_source (below), toggle (the CLI that changes it), sort.

state_source, how the Dais reads the state (each read returns on or off; anything unreadable is "unknown"):
- server:<column>[:<default>]  on when COALESCE(parallax_server.<column>, default) = 1 (id 1; default 0);
- step:<name>                  on when parallax_steps_on has the step and parallax_steps_off does not;
- event:<name>                 on when the parallax_events row's mode is 'on', or 'auto' and today (the database's
                               CURDATE()) is in start_md..end_md (MM-DD, inclusive; a window may wrap the year end);
- ornament:<name>              on when parallax_ornament_switches.state = 1 for the name (no row: off);
- startlight:<light>           on when parallax_startlight.light (id 1; no row: 'candle') equals light;
- aa:<name>[:<default>]        on when COALESCE(parallax_aa_switches.state for the name, default) = 1 (default 0;
                               eradata/aaswitch.py, owner 2026-11-23);
- tovdollhouse:<name>          on when parallax_tov_dollhouse.enabled = 1 for the name (no table or no row: off). That
                               table is the dollhouse's own and the authoritative store (parallax_eqemu/tovrun;
                               coordinator 2026-11-27, Codex prime's option b): nothing mirrors it into
                               parallax_server.
- none                         a part: no state of its own (it follows its parent).
section (optional, owner 2026-11-23): a display group label. No new node kind: a section is an id prefix plus this
label; the Dais groups by the label and falls back to the prefix, so an older Dais lists the nodes flat. Nodes under
a known prefix (SECTIONS) must carry its label. The table gained a nullable section column; FORMAT stays 1 because an
added column changes nothing an older Dais reads.
Cascade: switching a parent off stores nothing on its children. They keep their values and do nothing while the
parent is off, and act again as they were when it comes back on.
"""

import json
import os
import re
import sys

from parallax_eqemu import sqlsafe

DATA = os.path.join(os.path.dirname(__file__), "switches.json")
FORMAT = 1                       # the table's shape; the Dais refuses a newer one ("update the era pack")
KINDS = ("step", "switch", "part")
COLUMNS = ("id", "parent", "kind", "label", "description", "era", "state_source", "toggle", "sort")
OPTIONAL = ("section",)
SECTIONS = {"qol": "Player UI / quality of life", "aa.later": "Later AAs", "aa.grant": "Granted AAs",
            "adventures": "Adventures"}
_ID = re.compile(r"[a-z0-9_.]{1,48}")
_SOURCES = (re.compile(r"server:[a-z_]+(:[01])?"), re.compile(r"step:[a-z_]+"), re.compile(r"event:[a-z_]+"),
            re.compile(r"ornament:[a-z_]+"), re.compile(r"startlight:(candle|lantern)"), re.compile(r"aa:[a-z0-9_]+(:[01])?"),
            re.compile(r"tovdollhouse:tov_dollhouse"), re.compile(r"none"))
ERAS = range(0, 7)


def load(path: str = DATA) -> list[dict]:
    with open(path) as handle:
        block = json.load(handle)
    if block.get("format") != FORMAT:
        raise ValueError(f"{path}: format {block.get('format')}, not {FORMAT}")
    nodes = block["nodes"]
    validate(nodes)
    return nodes


def validate(nodes: list[dict]) -> None:
    by_id = {}
    for n in nodes:
        if not set(COLUMNS) <= set(n) <= set(COLUMNS) | set(OPTIONAL):
            raise ValueError(f"{n.get('id')}: columns {sorted(n)} are not {sorted(COLUMNS)} (+ optional {OPTIONAL})")
        if not isinstance(n["id"], str) or not _ID.fullmatch(n["id"]):
            raise ValueError(f"bad id {n['id']!r} (^[a-z0-9_.]{{1,48}}$)")
        if n["id"] in by_id:
            raise ValueError(f"{n['id']} is listed twice")
        by_id[n["id"]] = n
    for n in nodes:
        name = n["id"]
        if n["kind"] not in KINDS:
            raise ValueError(f"{name}: kind {n['kind']!r} is not one of {KINDS}")
        if n["era"] is not None and (isinstance(n["era"], bool) or not isinstance(n["era"], int) or n["era"] not in ERAS):
            raise ValueError(f"{name}: era {n['era']!r} (0-6 or null)")
        source = n["state_source"]
        if not isinstance(source, str) or not any(p.fullmatch(source) for p in _SOURCES):
            raise ValueError(f"{name}: bad state_source {source!r}")
        if (n["kind"] == "part") != (source == "none"):
            raise ValueError(f"{name}: a part has state_source none, and only a part does")
        for text, longest in (("label", 64), ("description", 200), ("toggle", 160)):
            value = n[text]
            if not isinstance(value, str) or not value or "\n" in value or len(value) > longest:
                raise ValueError(f"{name}: bad {text} {value!r} (one line)")
        section = n.get("section")
        if section is not None and (not isinstance(section, str) or not section or "\n" in section
                                    or len(section) > 64):
            raise ValueError(f"{name}: bad section {section!r} (one line, <= 64)")
        for prefix, title in SECTIONS.items():
            if name.startswith(prefix + ".") and section != title:
                raise ValueError(f"{name}: under {prefix}.* the section is {title!r}, not {section!r}")
        if isinstance(n["sort"], bool) or not isinstance(n["sort"], int):
            raise ValueError(f"{name}: sort must be a number")
        parent = n["parent"]
        if parent is not None and parent not in by_id:
            raise ValueError(f"{name}: parent {parent!r} is not in the registry")
    for n in nodes:
        seen, at = {n["id"]}, n["parent"]
        while at is not None:
            if at in seen:
                raise ValueError(f"{n['id']}: a cycle through {at}")
            seen.add(at)
            parent = by_id[at]
            if n["era"] is not None and parent["era"] is not None and n["era"] < parent["era"]:
                raise ValueError(f"{n['id']}: era {n['era']} is below its parent {at}'s era {parent['era']}")
            at = parent["parent"]


def registry_sql(nodes: list[dict]) -> str:
    """Reload the table (the caller runs it in one transaction)."""
    validate(nodes)
    rows = []
    for n in nodes:
        values = [sqlsafe.value(n.get(c)) if n.get(c) is not None else "NULL" for c in (*COLUMNS, *OPTIONAL)]
        rows.append("(" + ", ".join(values + [str(FORMAT)]) + ")")
    return ("DELETE FROM parallax_switch_registry;\n"
            f"INSERT INTO parallax_switch_registry ({', '.join((*COLUMNS, *OPTIONAL))}, format) VALUES "
            f"{', '.join(rows)};\n")


def check_sql(nodes: list[dict]) -> str:
    """One count of problems (must be 0): the table holds another number of rows, a row of another format, or an id
    the package does not list. verify prints a NOTE on a nonzero count, never a FAIL: the table is display data for
    the Dais, and a package ahead of it (a new switch, no era run yet) must not stop a ToB swap (coordinator
    2026-11-18). The next era run reloads it."""
    validate(nodes)
    ids = ", ".join(f"'{n['id']}'" for n in nodes)          # validate held them to ^[a-z0-9_.]{1,48}$
    return (f"SELECT /* switchreg-check */ ((SELECT COUNT(*) FROM parallax_switch_registry) <> {len(nodes)}) + "
            "(SELECT COUNT(*) FROM "
            f"parallax_switch_registry WHERE format <> {FORMAT} OR id NOT IN ({ids}));\n")


def main(argv: list[str] | None = None) -> int:
    args = argv if argv is not None else sys.argv[1:]
    commands = {"registry-sql": registry_sql, "check-sql": check_sql}
    if len(args) != 1 or args[0] not in commands:
        print("usage: python3 -m parallax_eqemu.eradata.switchreg registry-sql | check-sql", file=sys.stderr)
        return 2
    try:
        sys.stdout.write(commands[args[0]](load()))
    except (ValueError, OSError, KeyError) as error:
        print(f"switchreg: {error}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
