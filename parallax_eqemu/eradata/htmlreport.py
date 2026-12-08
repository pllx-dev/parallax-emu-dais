"""The L1 report: one JSON file per zone, and static HTML pages generated from them."""

import html
import json
import os
import re

from parallax_eqemu import era
from parallax_eqemu.eradata import coverage, pack
from parallax_eqemu.eradata.zonewalk import GROUPS

GROUP_TITLES = {"must_have": "Must have", "probably": "Probably should have", "differs": "Differs",
                "ours_only": "Ours only", "beyond_ldon": "Beyond LDoN"}

STYLE = """
:root { color-scheme: light dark; --bg: #ffffff; --fg: #1b1b1f; --muted: #4a4a55; --line: #c9c9d1; --accent: #1f4fbf; --focus: #b3530b; }
@media (prefers-color-scheme: dark) {
  :root { --bg: #16161a; --fg: #ececf1; --muted: #b8b8c4; --line: #3a3a44; --accent: #8fb0ff; --focus: #ffb36b; }
}
body { background: var(--bg); color: var(--fg); font: 16px/1.5 system-ui, sans-serif; margin: 0 auto;
       max-width: 72rem; padding: 1rem; }
a { color: var(--accent); }
a:focus, input:focus, .scroll:focus, label:focus-within { outline: 3px solid var(--focus); outline-offset: 2px; }
table { border-collapse: collapse; width: 100%; }
th, td { border-bottom: 1px solid var(--line); padding: .4rem .6rem; text-align: left; }
.muted { color: var(--muted); }
p, li { max-width: 70ch; }
p.finding { margin: .3rem 0; }
.scroll { overflow-x: auto; }
@media (prefers-reduced-motion: reduce) { * { transition: none !important; animation: none !important; } }
label { display: inline-flex; align-items: center; gap: .4rem; min-height: 44px; margin-right: 1rem; }
"""

SCRIPT = """
document.querySelectorAll('input[data-group]').forEach(function (box) {
  box.addEventListener('change', function () {
    document.querySelectorAll('[data-group="' + box.dataset.group + '"].finding-block').forEach(function (el) {
      el.hidden = !box.checked;
    });
  });
});
"""


def _era_name(value: int) -> str:
    return era.era_name(value) if 0 <= value <= era.LAST_ERA else f"after LDoN ({value})"


def zone_doc(zone: str, era_value: int, findings, boot=None) -> dict:
    order = {group: i for i, group in enumerate(GROUPS)}
    rows = sorted(({"group": f.group, "subject": f.subject, "text": f.text,
                    **({"detail": f.detail} if f.detail else {})} for f in findings),
                  key=lambda r: (order[r["group"]], r["subject"], r["text"]))
    counts = {group: sum(1 for r in rows if r["group"] == group) for group in GROUPS}
    doc = {"zone": zone, "era": era_value, "era_name": _era_name(era_value), "counts": counts, "findings": rows}
    if boot is not None:
        doc["boot"] = {"status": boot["status"], "problems": [[kind, line] for kind, line in boot["problems"]]}
    return doc


def _check_names(docs: list[dict]) -> None:
    for doc in docs:
        if not re.fullmatch(r"[A-Za-z0-9_-]+", doc["zone"]):
            raise ValueError(f"unsafe zone name {doc['zone']!r}")


def write_json(directory: str, docs: list[dict], meta: dict) -> None:
    _check_names(docs)
    os.makedirs(directory, exist_ok=True)
    for doc in docs:
        pack._atomic_write(os.path.join(directory, f"{doc['zone']}.json"),
                           lambda h, d=doc: json.dump(d, h, indent=1))
    index = {"meta": meta, "zones": [{"zone": d["zone"], "era": d["era"], "counts": d["counts"]} for d in docs]}
    pack._atomic_write(os.path.join(directory, "index.json"), lambda h: json.dump(index, h, indent=1))


def _page(title: str, body: str) -> str:
    return (f"<!doctype html><html lang=\"en\"><head><meta charset=\"utf-8\">"
            f"<meta name=\"viewport\" content=\"width=device-width, initial-scale=1\"><title>{html.escape(title)}</title>"
            f"<style>{STYLE}</style></head><body>{body}<script>{SCRIPT}</script></body></html>")


def index_html(meta: dict, docs: list[dict]) -> str:
    e = html.escape
    refs = "".join(f"<li>{e(name)}: <code>{e(str(value))}</code></li>" for name, value in meta["references"].items())
    head = "".join(f"<th scope=\"col\">{e(GROUP_TITLES[g])}</th>" for g in GROUPS)
    rows = "".join(
        f"<tr><td><a href=\"zones/{e(d['zone'])}.html\">{e(d['zone'])}</a></td><td>{e(d['era_name'])}</td>"
        + "".join(f"<td>{d['counts'][g]}</td>" for g in GROUPS) + "</tr>"
        for d in sorted(docs, key=lambda d: (d["era"], d["zone"])))
    body = (f"<h1>SoM-W against TAKP and Quarm ({e(meta['date'])})</h1>"
            f"<p>{e(meta['coverage_line'])}</p><p><a href=\"datamap.html\">Data map</a></p>"
            f"<h2>References</h2><ul>{refs}</ul><h2>Zones</h2>"
            f"<div class=\"scroll\" tabindex=\"0\" role=\"region\" aria-label=\"Zones\"><table><thead><tr><th scope=\"col\">Zone</th><th scope=\"col\">Era</th>{head}</tr></thead>"
            f"<tbody>{rows}</tbody></table></div>")
    return _page("Era report", body)


def zone_html(doc: dict) -> str:
    e = html.escape
    filters = "".join(f"<label><input type=\"checkbox\" checked data-group=\"{g}\">{e(GROUP_TITLES[g])} "
                      f"({doc['counts'][g]})</label>" for g in GROUPS)
    sections = []
    for group in GROUPS:
        lines = "".join(f"<p class=\"finding\">{e(r['text'])}</p>" for r in doc["findings"] if r["group"] == group)
        if lines:
            sections.append(f"<section class=\"finding-block\" data-group=\"{group}\"><h2>{e(GROUP_TITLES[group])}</h2>"
                            f"{lines}</section>")
    boot = doc.get("boot")
    if boot is not None:
        items = "".join(f"<li><strong>{e(kind)}</strong>: <code>{e(line)}</code></li>" for kind, line in boot["problems"])
        sections.append(f"<section><h2>Boot log</h2><p>Boot status: {e(boot['status'])}.</p>"
                        + (f"<ul>{items}</ul>" if items else "<p>No problems found in the boot log.</p>") + "</section>")
    body = (f"<p><a href=\"../index.html\">All zones</a></p><h1>{e(doc['zone'])} "
            f"<span class=\"muted\">({e(doc['era_name'])})</span></h1>"
            f"<fieldset><legend>Show</legend>{filters}</fieldset>{''.join(sections) or '<p>No findings.</p>'}")
    return _page(doc["zone"], body)


def datamap_html(classification: dict, fmap: dict) -> str:
    e = html.escape
    chains = coverage.walked(classification)
    walked = "".join(f"<h3>{e(chain)}</h3><ul>" + "".join(_table_item(t, fmap) for t in sorted(tables)) + "</ul>"
                     for chain, tables in sorted(chains.items()))
    excluded = "".join(f"<li><code>{e(t)}</code>: {e(entry['reason'])}</li>"
                       for t, entry in sorted(classification["tables"].items()) if entry["status"] == "excluded")
    body = ("<p><a href=\"index.html\">All zones</a></p><h1>Data map</h1>"
            "<p>How a zone reaches its content: zone → spawn points → spawn groups → NPCs → loot, merchants, factions, "
            "spell lists and patrol paths → items; plus doors, zone lines, ground items, forage, fishing, traps, objects "
            "and zone settings.</p>"
            f"<h2>Walked tables, by chain</h2>{walked}<h2>Excluded tables</h2><ul>{excluded}</ul>")
    return _page("Data map", body)


def _table_item(table: str, fmap: dict) -> str:
    e = html.escape
    entry = fmap["tables"].get(table)
    if entry is None:
        return f"<li><code>{e(table)}</code> <span class=\"muted\">(not in {e(fmap['schema'])})</span></li>"
    mapped = ", ".join(f"{e(col)}" + ("" if f["compare"] == "same" else f" ({e(f['compare'])})")
                       for col, f in entry["fields"].items())
    unmapped = "; ".join(f"{e(col)}: {e(reason)}" for col, reason in
                         {**entry.get("unmapped_theirs", {}), **entry.get("unmapped_ours", {})}.items())
    return (f"<li><code>{e(table)}</code>: compared {mapped or 'nothing'}"
            + (f"<br><span class=\"muted\">not compared: {unmapped}</span>" if unmapped else "") + "</li>")


def write_html(directory: str, meta: dict, docs: list[dict], classification: dict, fmap: dict) -> None:
    _check_names(docs)
    os.makedirs(os.path.join(directory, "zones"), exist_ok=True)
    pack._atomic_write(os.path.join(directory, "index.html"), lambda h: h.write(index_html(meta, docs)))
    for doc in docs:
        pack._atomic_write(os.path.join(directory, "zones", f"{doc['zone']}.html"),
                           lambda h, d=doc: h.write(zone_html(d)))
    pack._atomic_write(os.path.join(directory, "datamap.html"), lambda h: h.write(datamap_html(classification, fmap)))
