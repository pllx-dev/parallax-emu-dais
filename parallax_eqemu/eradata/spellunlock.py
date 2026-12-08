"""The disputed later-dated spells and disciplines unlocked (owner 2026-11-27, coordinator DECISIONS "the disputed
later-dated spells and discs are unlocked"; tests/test_spellunlock.py). An always-on every-run step of remote/era.sh,
right after the era pack's spell lock (era.py layer C), so it wins over the lock; `spellunlock --host H undo` takes it
out (steps_off), `allow` puts it back.

Data (spellunlock_data/, made by deploy/spellunlock_extract.py, read-only on every host):
- unlock.json: the owner's 48 spells and 17 disciplines as (spell, class, learned level) pairs (the spell check's
  bucket B, spells.html); the travel retargets; the Parallax items; the class vendors.
- import.json / item_eras.csv: the scroll and tome items (PEQ's, from vanilla .72; Parallax items 500201+ for spells
  no item exists for anywhere) and the merchant rows that sell them, settled against our three servers. They go in
  through the shared import engine (eradata.imports): added once under a free key, recorded, removed by undo.

Every run:
1. the import: items and merchant rows; each merchant row carries its spell's era (0, or the travel destination's
   zone expansion), recorded as its tag original so the pack's stale-tag check accepts it;
2. the retarget (owner 2026-11-27): a Zephyr pointing at a revamped zone goes to our classic zone, at the classic druid
   ring's landing (PEQ's Ring spell, recorded in the data); the spell's values before are kept once in
   parallax_spellunlock_spells, a Dais hand edit of teleport_zone wins;
3. the unlock: each pair's class level, where the spell has no destination or its destination zone is open at the
   server's era (zone.expansion <= era or bypass_expansion_check, so the PoK hub below PoP counts). A closed travel
   spell keeps the lock. Derived from spells_new.teleport_zone at run time, never a hand list.

check_sql() (verify_era.sh): one count, the pairs not as the rule says, the opened pairs with no visible seller, the
closed ones sold anyway, and the import engine's own check. eradata.lockedtomes leaves the unlocked spells' tomes off
its hidden set while this step is on.

Spec B off: an expected FAIL (coordinator OK 2026-11-28). The warrior and monk discipline tomes (10) are sold only by
spec B's PoK tome vendors (Heldin_Swordbreaker, Beorobin_Amondson, Blane_Darkblade), which do not exist with spec B
off; no classic tome vendor is on all three servers (East Commonlands' are missing on .73). All three servers run
spec B, so the specb proof counts "spellunlock:" as a before-fail (specbproof.BEFORE_FAILS) and every verify with
spec B on must pass it. A server run without spec B needs a class vendor outside PoK first (a new decision).
"""

import json
import os
import sys

from parallax_eqemu.eradata import handedits, imports

STEP = "spellunlock"
DATA_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "spellunlock_data")
SPELLS = "parallax_spellunlock_spells"       # the retargeted spells' values before the step
LOCKED = 255
EFFECTS = ("effect_base_value1", "effect_base_value2", "effect_base_value3", "effect_base_value4")

IMPORT = imports.ImportStep(step=STEP, prefix="parallax_spellunlock", data_dir=DATA_DIR, data_file="import.json",
                            item_eras="item_eras.csv", zones={}, version="spellunlock-1", zone_versions=None,
                            row_keys={"items": ("id",), "merchantlist": ("merchantid", "slot")},
                            named={"items": "Name"}, tagged={"merchantlist": ("merchantid", "slot")})


def load(directory: str = DATA_DIR) -> dict:
    with open(os.path.join(directory, "unlock.json")) as handle:
        data = json.load(handle)
    if data.get("version") != IMPORT.version:
        raise ValueError(f"unlock.json version {data.get('version')} is not {IMPORT.version}")
    return data


def spell_ids(data: dict | None = None) -> list[int]:
    data = data or load()
    return sorted({int(p["spell_id"]) for p in data["pairs"]})


def _open(era: int) -> str:
    """The spell (alias s) has no destination, or its destination zone is open at the era."""
    return (f"(s.teleport_zone = '' OR EXISTS (SELECT 1 FROM zone z WHERE z.short_name = s.teleport_zone AND "
            f"z.version = 0 AND (z.expansion <= {int(era)} OR z.bypass_expansion_check = 1)))")


def retarget_sql(data: dict | None = None) -> str:
    data = data or load()
    guard = handedits.guard("spells_new", ("id",), "teleport_zone", "s")
    lines = []
    for r in data["retarget"]:
        spell = int(r["spell_id"])
        zone = r["to_zone"]
        if not zone.replace("_", "").isalnum():
            raise ValueError(f"bad zone {zone!r}")
        values = ", ".join(f"s.{column} = {int(v)}" for column, v in zip(EFFECTS, r["to"]))
        lines.append(f"INSERT IGNORE INTO {SPELLS} (spell_id, teleport_zone, {', '.join(EFFECTS)}) SELECT id, "
                     f"teleport_zone, {', '.join(EFFECTS)} FROM spells_new WHERE id = {spell};")
        lines.append(f"UPDATE spells_new s SET s.teleport_zone = '{zone}', {values} WHERE s.id = {spell}{guard};")
    return "\n".join(lines) + "\n"


def unlock_sql(era: int, data: dict | None = None) -> str:
    data = data or load()
    return "".join(f"UPDATE spells_new s SET s.classes{int(p['class'])} = {int(p['level'])} WHERE s.id = "
                   f"{int(p['spell_id'])} AND {_open(era)};\n" for p in data["pairs"])


def apply_sql(era: int) -> str:
    data = load()
    block = imports.load(IMPORT)
    return imports.apply_sql(IMPORT, block) + retarget_sql(data) + unlock_sql(era, data)


def check_parts(era: int) -> list[str]:
    data = load()
    parts = []
    for p in data["pairs"]:
        spell, column, level = int(p["spell_id"]), f"s.classes{int(p['class'])}", int(p["level"])
        # open: at its level; closed (a travel spell whose destination is shut): still locked
        parts.append(f"(SELECT COUNT(*) FROM spells_new s WHERE s.id = {spell} AND IF({_open(era)}, {column} <> "
                     f"{level}, {column} < 254))")
    sellers = (f"SELECT 1 FROM items i JOIN merchantlist m ON m.item = i.id WHERE i.scrolleffect = s.id AND "
               f"m.min_expansion <= {int(era)} AND (m.max_expansion = -1 OR m.max_expansion >= {int(era)}) AND "
               f"EXISTS (SELECT 1 FROM npc_types n WHERE n.merchant_id = m.merchantid)")   # a list a merchant uses
    ids = ", ".join(str(s) for s in spell_ids(data))
    parts.append(f"(SELECT COUNT(*) FROM spells_new s WHERE s.id IN ({ids}) AND {_open(era)} AND NOT EXISTS "
                 f"({sellers}))")
    parts.append(f"(SELECT COUNT(*) FROM spells_new s WHERE s.id IN ({ids}) AND NOT {_open(era)} AND EXISTS "
                 f"({sellers}))")
    return parts + imports.check_parts(IMPORT, imports.load(IMPORT))


def check_sql(era: int) -> str:
    return f"SELECT /* {STEP}-check */ " + " + ".join(check_parts(era)) + ";\n"


def status_sql() -> str:
    return (f"SELECT /* {STEP}-status */ 'rows added', (SELECT COUNT(*) FROM parallax_spellunlock_added), "
            f"'zephyrs retargeted', (SELECT COUNT(*) FROM {SPELLS});\n")


def undo_sql() -> str:
    """The pairs locked again (those still at the step's level), the Zephyrs back, the added rows out, the step off."""
    data = load()
    lines = [f"UPDATE spells_new s SET s.classes{int(p['class'])} = {LOCKED} WHERE s.id = {int(p['spell_id'])} AND "
             f"s.classes{int(p['class'])} = {int(p['level'])};" for p in data["pairs"]]
    values = ", ".join(["s.teleport_zone = o.teleport_zone"] + [f"s.{c} = o.{c}" for c in EFFECTS])
    lines.append(f"UPDATE spells_new s JOIN {SPELLS} o ON o.spell_id = s.id SET {values}"
                 f"{handedits.where('spells_new', ('id',), 'teleport_zone', 's')};")
    lines.append(f"DELETE FROM {SPELLS};")
    lines.append(imports.undo_sql(IMPORT).strip())
    text = "\n".join(lines) + "\n"
    off = f"INSERT IGNORE INTO parallax_steps_off (step) VALUES ('{STEP}');"
    return text if text.rstrip().endswith(off) else text + off + "\n"


def main(argv: list[str] | None = None) -> int:
    args = argv if argv is not None else sys.argv[1:]
    commands = {"apply-sql": lambda: apply_sql(int(args[1])), "check-sql": lambda: check_sql(int(args[1])),
                "undo-sql": undo_sql, "status-sql": status_sql, "held-sql": lambda: imports.held_sql(IMPORT)}
    needs_era = {"apply-sql", "check-sql"}
    if not args or args[0] not in commands or (args[0] in needs_era and (len(args) < 2 or not args[1].isdigit())):
        print("usage: python3 -m parallax_eqemu.eradata.spellunlock apply-sql ERA | check-sql ERA | undo-sql | "
              "status-sql | held-sql", file=sys.stderr)
        return 2
    sys.stdout.write(commands[args[0]]())
    return 0


if __name__ == "__main__":
    sys.exit(main())
