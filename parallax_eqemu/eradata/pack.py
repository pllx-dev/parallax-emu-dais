"""Write the era pack and the owner's review lists."""

import hashlib
import json
import os

from parallax_eqemu import sqlsafe
from parallax_eqemu.eradata import categories, items, lint, spelleras, spells, zoneeras
# re-exported: callers use pack.read_csv, pack.write_csv and pack._atomic_write
from parallax_eqemu.eradata.csvfiles import atomic_write as _atomic_write, read_csv, write_csv  # noqa: F401

NEEDS_REVIEW_COLUMNS = ("kind", "id", "name", "suggested_era", "source", "detail", "zones", "npcs", "quests", "decision",
                        "tags", "category", "lookup")
NEEDS_REVIEW_CSV = "needs-review.csv"    # open rows only, in the narrow OPEN_COLUMNS view the owner answers in
DECIDED_CSV = "decided.csv"              # rows the owner has answered (owner 2026-10-12)
FULL_CSV = "needs-review-full.csv"       # open rows, settled ones too, with every column: the web and EQTS lookups
OPEN_COLUMNS = ("kind", "id", "name", "suggested_era", "decision", "detail", "where", "lookup")
# Rows whose outcome categories.csv already holds: a flag or name category, or unobtainable with no era hint.
SETTLED_SOURCES = ("category:gm", "category:legacy", "category:event")
SHORT_REASONS = (
    ("category suggested: unconfirmed (our server gives it, but TAKP and Quarm do not confirm when)",
     "unconfirmed: TAKP/Quarm do not date it"),
    ("category suggested: unobtainable (no evidence from any source)", "unobtainable: no source"),
    ("category suggested: unobtainable (our server gives it only in zones TAKP and Quarm have, and they do not)",
     "unobtainable: only in TAKP/Quarm zones, which do not give it"),
    ("category suggested: ", ""),
)
MAX_ERA_DECISION = 30  # eras past LDoN (6) mean "later than LDoN"
ALLOWED_DECISIONS = {"spell": ("", "keep"), "quest": ("", "keep", "fix")}


def needs_review_rows(eras, names: dict[int, str], targets, hits) -> list[dict]:
    rows = []
    for item, value in sorted(eras.items()):
        if value.era is None:
            rows.append({"kind": "custom", "id": str(item), "name": names.get(item, ""), "suggested_era": "",
                         "source": value.source, "detail": "SoM-W only; never tagged automatically", "decision": ""})
        elif value.review:
            rows.append({"kind": "item", "id": str(item), "name": names.get(item, ""),
                         "suggested_era": str(value.era), "source": value.source, "detail": value.source,
                         "decision": ""})
    # A travel spell with no classic destination (target.source "none") is not listed: it leads only to a zone past
    # LDoN, which the era locks, so there is nothing to decide (owner 2026-10-11). targets stays for the callers.
    for hit in hits:
        rows.append({"kind": "quest", "id": str(hit.item_id), "name": names.get(hit.item_id, ""),
                     "suggested_era": str(hit.era), "source": "quest", "detail": f"{hit.path}:{hit.line}",
                     "decision": ""})
    return rows


def _decision(row: dict) -> str:
    return (row.get("decision") or "").strip()


def _match(rows: list[dict], previous: list[dict]) -> tuple[list[str], set[tuple[str, str, str]]]:
    """Decision for each row, plus the keys of the previous rows that supplied one.

    A previous decision applies to a row with the same (kind, id, detail). Failing that, it applies when exactly
    one previous row with a non-empty decision has the same (kind, id), so a changed line number or source text
    keeps the owner's answer.
    """
    exact: dict[tuple[str, str, str], str] = {}
    by_id: dict[tuple[str, str], list[tuple[str, str, str]]] = {}
    for row in previous:
        decision = _decision(row)
        if not decision:
            continue
        key = (row["kind"], row["id"], row["detail"])
        exact.setdefault(key, decision)
        by_id.setdefault((row["kind"], row["id"]), []).append(key)
    decisions, used = [], set()
    for row in rows:
        key = (row["kind"], row["id"], row["detail"])
        if key in exact:
            decisions.append(exact[key])
            used.add(key)
            continue
        candidates = by_id.get((row["kind"], row["id"]), [])
        if len(set(candidates)) == 1:
            fallback = candidates[0]
            decisions.append(exact[fallback])
            used.add(fallback)
        else:
            decisions.append("")
    return decisions, used


def merge_needs_review(rows: list[dict], previous: list[dict]) -> list[dict]:
    """rows with the owner's earlier decisions; a column the row lacks (an old CSV's) reads as ""."""
    decisions, _ = _match(rows, previous)
    blank = dict.fromkeys(NEEDS_REVIEW_COLUMNS, "")
    return [{**blank, **row, "decision": decision} for row, decision in zip(rows, decisions)]


def settled(row: dict) -> bool:
    """True for an unanswered row that needs no answer: categories.csv already holds its outcome."""
    if _decision(row) or row["kind"] != "item":
        return False
    return row["source"] in SETTLED_SOURCES or (row["source"] == "category:unobtainable"
                                                and not (row.get("suggested_era") or "").strip())


def open_view(row: dict) -> dict:
    """The owner's narrow view of an open row: a short reason, and zones, NPCs and quests in one cell."""
    detail = row.get("detail") or ""
    for long, short in SHORT_REASONS:
        if detail.startswith(long):
            detail = short + detail[len(long):]
            break
    where = "; ".join(part for part in (row.get(name) or "" for name in ("zones", "npcs", "quests")) if part)
    return {**{column: row.get(column) or "" for column in OPEN_COLUMNS}, "detail": detail, "where": where}


def split_decided(rows: list[dict]) -> tuple[list[dict], list[dict]]:
    """(open rows, decided rows): the owner sees only open rows in needs-review.csv."""
    return [row for row in rows if not _decision(row)], [row for row in rows if _decision(row)]


def read_review(directory: str) -> list[dict]:
    """Every review row: needs-review.csv first, so an answer written there wins over an older one in decided.csv."""
    return read_csv(os.path.join(directory, NEEDS_REVIEW_CSV)) + read_csv(os.path.join(directory, DECIDED_CSV))


def read_full(directory: str) -> list[dict]:
    """The open rows with every column, then the decided rows (the tools' copy of the review list)."""
    return read_csv(os.path.join(directory, FULL_CSV)) + read_csv(os.path.join(directory, DECIDED_CSV))


def write_review(directory: str, rows: list[dict]) -> None:
    """needs-review.csv (the narrow view of the open rows that need an answer), needs-review-full.csv (every open
    row, settled ones too, so the web lookups still reach them) and decided.csv."""
    open_rows, decided = split_decided(rows)
    write_csv(os.path.join(directory, NEEDS_REVIEW_CSV), OPEN_COLUMNS,
              [open_view(row) for row in open_rows if not settled(row)])
    write_csv(os.path.join(directory, FULL_CSV), NEEDS_REVIEW_COLUMNS, open_rows)
    write_csv(os.path.join(directory, DECIDED_CSV), NEEDS_REVIEW_COLUMNS, decided)


def orphaned_decisions(rows: list[dict], previous: list[dict]) -> list[dict]:
    """Previous rows that carry a decision but matched no current row; old spell rows are not counted (the list no
    longer has spell rows, owner 2026-10-11)."""
    _, used = _match(rows, previous)
    return [row for row in previous if _decision(row) and row["kind"] != "spell"
            and (row["kind"], row["id"], row["detail"]) not in used]


def _is_category(kind: str, decision: str) -> bool:
    """An item row may be decided with a category name, or `none` to clear the item's category."""
    return kind == "item" and (decision in categories.CATEGORIES or decision == categories.CLEAR)


def category_decisions(rows: list[dict]) -> dict[int, str]:
    """item -> category name or `none`, from item rows decided with a category (see overrides for the checks)."""
    overrides(rows)
    found: dict[int, str] = {}
    for row in rows:
        if _is_category(row["kind"], _decision(row)):
            found.setdefault(int(row["id"]), _decision(row))   # the first answer wins, as in _match
    return found


def overrides(rows: list[dict]) -> tuple[dict[int, int], set[int]]:
    """(item -> owner era, spells to keep); raises ValueError on a cell that is not a valid decision. Category
    decisions are valid but not eras: category_decisions reads them."""
    item_eras, keep = {}, set()
    for row in rows:
        kind, item_id, decision = row["kind"], row["id"], _decision(row)
        if kind not in ("item", "custom", "spell", "quest"):
            raise ValueError(f"unknown kind {kind!r} for id {item_id!r}")
        if kind != "quest" and not (item_id.isascii() and item_id.isdigit()):
            raise ValueError(f"{kind} {item_id!r}: id is not numeric")
        if kind in ("item", "custom"):
            if not decision or _is_category(kind, decision):
                continue
            if not (decision.isascii() and decision.isdigit() and int(decision) <= MAX_ERA_DECISION):
                raise ValueError(f"{kind} {item_id}: bad era decision {decision!r} (use 0-{MAX_ERA_DECISION}"
                                 + (", a category or none)" if kind == "item" else ")"))
            item_eras.setdefault(int(item_id), int(decision))   # the first answer wins, as in _match
        elif decision not in ALLOWED_DECISIONS[kind]:
            raise ValueError(f"{kind} {item_id}: bad decision {decision!r}")
        elif kind == "spell" and decision == "keep":
            keep.add(int(item_id))
    return item_eras, keep


# spells are listed in categories.csv, but L1 switches act on items, recipes and npcs (translocators' spawn points,
# owner 2026-10-16)
SWITCHED_KINDS = ("item", "recipe", "npc")
NPC_CATEGORIES_CSV = "npc-categories.csv"


def read_npc_categories(path: str) -> list[dict]:
    if not os.path.exists(path):
        return []
    return [{"kind": row["kind"], "id": row["id"], "category": row["category"], "set_by": categories.OWNER,
             "reason": row["reason"]} for row in read_csv(path)]


def _category_rows(rows: list[dict]) -> list[dict]:
    return [row for row in rows if row["kind"] in SWITCHED_KINDS and row["category"] in categories.CATEGORIES]


def categories_sql(rows: list[dict], dated: set[int], switches: dict[str, str] | None = None) -> str:
    """Replace the server's categories (applies: categories.applies, `dated` = items with an era) and add the
    default switch states; INSERT IGNORE keeps every state the server already has."""
    states = categories.DEFAULT_SWITCHES if switches is None else switches
    categories.check_switches(states)
    values = []
    for row in _category_rows(rows):
        applies = categories.applies(row, row["kind"] == "item" and int(row["id"]) in dated)
        values.append(f"('{row['kind']}', {int(row['id'])}, '{row['category']}', {sqlsafe.literal(row['set_by'])}, "
                      f"{int(applies)})")
    lines = ["DELETE FROM parallax_item_categories;"]
    lines += [f"INSERT INTO parallax_item_categories (kind, id, category, set_by, applies) VALUES {', '.join(chunk)};"
              for chunk in items._chunks(values)]
    if states:
        defaults = ", ".join(f"('{category}', '{state}')" for category, state in states.items())
        lines.append(f"INSERT IGNORE INTO parallax_switches (category, state) VALUES {defaults};")
    return "\n".join(lines) + "\n"


def _write(directory: str, name: str, text: str) -> None:
    _atomic_write(os.path.join(directory, name), lambda handle: handle.write(text))


class PackVersionError(ValueError):
    """The pack's content changed but its version did not: a server already on that version would skip it."""


SQL_FILES = ("hardening.sql", "cleanup.sql", "tags.sql", "categories.sql", "combos.sql", "spells.sql")
AUDIT_PREFIX = "audit-"


def content_hash(directory: str) -> str:
    """sha256 of the SQL files a server applies, in their apply order, then the audit layer files by name."""
    digest = hashlib.sha256()
    names = list(SQL_FILES) + sorted(n for n in os.listdir(directory) if n.startswith(AUDIT_PREFIX))
    for name in names:
        with open(os.path.join(directory, name), "rb") as handle:
            digest.update(name.encode() + b"\0" + handle.read() + b"\0")
    return digest.hexdigest()


def carried(previous: dict | None) -> dict:
    """Manifest sections another builder owns (the audit layer, deploy/audit.py pack-layer), kept across rebuilds."""
    return {"audit": previous["audit"]} if previous and "audit" in previous else {}


def read_manifest(directory: str) -> dict | None:
    path = os.path.join(directory, "pack.json")
    if not os.path.exists(path):
        return None
    with open(path) as handle:
        return json.load(handle)


def write_pack(directory: str, version: str, *, eras, tags, targets, throne, keep, combos, review_rows, fetch_row,
               lint_kept: int, originals, cascaded=(), category_rows=(), dated=frozenset(), switches=None,
               spell_eras=(), spell_originals=None, spell_overrides=(), zone_eras=None, zone_originals=(),
               previous: dict | None = None, rebuild: bool = False, teleport_originals=None) -> dict:
    """Write every pack file, pack.json last. previous: the pack.json being replaced; raises PackVersionError (before
    pack.json is written) when the SQL changed but the version did not, unless rebuild (a version no server has
    applied yet)."""
    os.makedirs(directory, exist_ok=True)
    _write(directory, "hardening.sql",
           spells.hardening_sql(targets, throne, keep, teleport_originals)
           + zoneeras.sql(zone_eras or {}, list(zone_originals)))
    cleanup, removed = lint.cleanup_sql(review_rows, fetch_row, version)
    _write(directory, "cleanup.sql", cleanup)
    _write(directory, "cleanup_check.sql", lint.cleanup_check_sql(review_rows))
    _write(directory, "tags.sql", items.item_eras_sql(eras) + items.tags_sql(tags, originals))
    _write(directory, "categories.sql", categories_sql(list(category_rows), set(dated), switches))
    _write(directory, "combos.sql", spells.combos_sql(combos))
    _write(directory, "spells.sql",
           spelleras.spells_sql(list(spell_eras), spell_originals or {}, list(spell_overrides)))
    write_csv(os.path.join(directory, "combos.csv"),
              ("allocation_id", "race", "class", "deity", "start_zone", "expansions_req", "min_era"),
              [{"allocation_id": c.allocation_id, "race": c.race, "class": c.klass, "deity": c.deity,
                "start_zone": c.start_zone, "expansions_req": c.expansions_req, "min_era": c.min_era} for c in combos])
    write_csv(os.path.join(directory, "item_eras.csv"), ("item_id", "era", "source", "review"),
              [{"item_id": item, "era": "" if value.era is None else value.era, "source": value.source,
                "review": int(value.review)} for item, value in sorted(eras.items())])
    write_csv(os.path.join(directory, "spell_targets.csv"),
              ("spell_id", "name", "old_zone", "zone", "x", "y", "z", "heading", "source"),
              [{"spell_id": t.spell_id, "name": t.name, "old_zone": t.old_zone, "zone": t.zone or "", "x": t.x,
                "y": t.y, "z": t.z, "heading": t.heading, "source": t.source} for t in targets])
    cascaded_rows = lint.cleanup_sql(list(cascaded), fetch_row, version)[1]
    write_csv(os.path.join(directory, "cascade.csv"), ("table", "key", "check", "fix_set", "detail"),
              [{"table": r.table, "key": r.key, "check": r.check, "fix_set": r.fix_set, "detail": r.detail}
               for r in cascaded])
    manifest = {"version": version, "tag_rows": len(tags), "original_rows": len(originals),
                "lint_kept": lint_kept, "removed_rows": removed,
                "cascaded_rows": cascaded_rows,
                "category_rows": len(_category_rows(list(category_rows))),
                "spell_keep": sorted(keep), "spell_eras": len(spell_eras),
                "spells_locked": sum(1 for row in spell_eras if row.era > spelleras.era.LAST_ERA),
                "spell_overrides": len(spell_overrides), "zone_eras": len(zone_eras or {})}
    manifest.update(carried(previous))
    manifest["content_hash"] = content_hash(directory)
    if (previous and previous.get("version") == version and previous.get("content_hash")
            and previous["content_hash"] != manifest["content_hash"] and not rebuild):
        raise PackVersionError(f"the pack's SQL changed but its version is still {version}: a server already on "
                               f"{version} would skip it. Set a new version in pack.json, or pass --rebuild if no "
                               f"server has applied {version}")
    # pack.json goes last: its presence means every other file in the pack has been written.
    _write(directory, "pack.json", json.dumps(manifest, indent=1) + "\n")
    return manifest
