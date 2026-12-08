"""EQTradeskills recipe eras (owner 2026-10-10, spec §6 rule 4b): the site's public recipe API, fetched once.

The download is untrusted: it is parsed with json only and every field the era rule reads is shape-checked. The
pages combine into one canonical JSON document whose sha256 references.json pins.
"""

import hashlib
import json

from parallax_eqemu import era
from parallax_eqemu.eradata.zonewalk import normal

ARTICLES = ("a ", "an ", "the ")


def _need(condition: bool, what: str) -> None:
    if not condition:
        raise ValueError(f"EQTradeskills data: {what}")


def created_names(recipe: dict) -> list[str]:
    """The names a recipe makes, from its created_items JSON string."""
    try:
        made = json.loads(recipe["created_items"])
    except (TypeError, ValueError):
        raise ValueError(f"EQTradeskills data: recipe {recipe.get('id')!r} created_items is not JSON") from None
    _need(isinstance(made, list) and all(isinstance(m, dict) and isinstance(m.get("name"), str) for m in made),
          f"recipe {recipe.get('id')!r} created_items is not a list of named items")
    return [m["name"] for m in made]


def _check_recipe(recipe) -> None:
    _need(isinstance(recipe, dict), "a recipe is not an object")
    _need(isinstance(recipe.get("name"), str), f"recipe {recipe.get('id')!r} has no name")
    _need(recipe.get("expansion") is None or isinstance(recipe["expansion"], str),
          f"recipe {recipe.get('id')!r} expansion is not text")
    created_names(recipe)


def combine(pages: list[dict]) -> dict:
    """One document from the API pages (any order): every page 1..total_pages once, total recipes in all."""
    _need(bool(pages), "no pages")
    for item in pages:
        _need(isinstance(item, dict) and isinstance(item.get("recipes"), list)
              and type(item.get("page")) is int and type(item.get("total_pages")) is int
              and type(item.get("total")) is int, "a page has the wrong shape")
    ordered = sorted(pages, key=lambda item: item["page"])
    count = ordered[0]["total_pages"]
    _need([item["page"] for item in ordered] == list(range(1, count + 1)), "pages are missing or repeated")
    _need(all(item["total_pages"] == count and item["total"] == ordered[0]["total"] for item in ordered),
          "pages disagree on the totals")
    recipes = [recipe for item in ordered for recipe in item["recipes"]]
    data = {"pages": count, "total": ordered[0]["total"], "recipes": recipes}
    _check(data)
    return data


def _check(data) -> None:
    _need(isinstance(data, dict) and set(data) == {"pages", "total", "recipes"}, "not a combined document")
    _need(type(data["pages"]) is int and type(data["total"]) is int and isinstance(data["recipes"], list),
          "not a combined document")
    _need(len(data["recipes"]) == data["total"], f"{len(data['recipes'])} recipes, the API said {data['total']}")
    for recipe in data["recipes"]:
        _check_recipe(recipe)


def canonical(data: dict) -> bytes:
    return json.dumps(data, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode()


def sha256(data: dict) -> str:
    return hashlib.sha256(canonical(data)).hexdigest()


def load_bytes(text: bytes) -> dict:
    try:
        data = json.loads(text)
    except ValueError:
        raise ValueError("EQTradeskills data: not JSON") from None
    _check(data)
    return data


def key(name: str) -> str:
    """The walk's name normalising, without one leading article ("A ", "An ", "The ")."""
    text = normal(name)
    for article in ARTICLES:
        if text.startswith(article) and len(text) > len(article):
            return text[len(article):]
    return text


def item_eras(recipes: list[dict], names: dict[int, str]) -> tuple[dict[int, int], dict[str, int]]:
    """(item -> earliest era of a dated recipe that makes it, name -> how many of our items it matches) for every
    name a dated recipe makes that matches no item or several; those names give no evidence."""
    by_key: dict[str, list[int]] = {}
    for item, name in names.items():
        by_key.setdefault(key(name), []).append(item)
    eras: dict[int, int] = {}
    unmatched: dict[str, int] = {}
    shown: dict[str, str] = {}
    for recipe in recipes:
        value = era.expansion_era(recipe.get("expansion"))
        if value is None:
            continue
        for name in created_names(recipe):
            found = by_key.get(key(name), [])
            if len(found) != 1:
                unmatched.setdefault(shown.setdefault(key(name), name.strip()), len(found))
                continue
            eras[found[0]] = min(value, eras.get(found[0], value))
    return eras, unmatched
