"""Canonical allergen normalization and display labels."""

from __future__ import annotations

import re

ALLERGEN_LABELS: dict[str, str] = {
    "gluten": "Gluten",
    "soy": "Soy",
    "milk": "Milk / Dairy",
    "egg": "Egg",
    "fish": "Fish",
    "shellfish": "Shellfish",
    "peanut": "Peanut",
    "tree_nut": "Tree Nuts",
    "sesame": "Sesame",
}

ALLERGEN_ALIASES: dict[str, str] = {
    "dairy": "milk",
    "lactose": "milk",
    "milk": "milk",
    "egg": "egg",
    "eggs": "egg",
    "wheat": "gluten",
    "gluten": "gluten",
    "soya": "soy",
    "soy": "soy",
    "soybean": "soy",
    "soybeans": "soy",
    "fish": "fish",
    "shellfish": "shellfish",
    "prawn": "shellfish",
    "prawns": "shellfish",
    "shrimp": "shellfish",
    "crab": "shellfish",
    "lobster": "shellfish",
    "peanut": "peanut",
    "peanuts": "peanut",
    "groundnut": "peanut",
    "groundnuts": "peanut",
    "tree nut": "tree_nut",
    "tree nuts": "tree_nut",
    "tree_nut": "tree_nut",
    "treenut": "tree_nut",
    "nuts": "tree_nut",
    "almond": "tree_nut",
    "almonds": "tree_nut",
    "cashew": "tree_nut",
    "cashews": "tree_nut",
    "walnut": "tree_nut",
    "sesame": "sesame",
}

_NON_CODE_CHARS = re.compile(r"[^a-z0-9_]+")


def normalize_allergen_code(raw: str) -> str:
    """Normalize a free-form allergen string to a canonical lowercase code."""
    cleaned = " ".join(raw.strip().lower().split())
    if not cleaned:
        raise ValueError("Allergen name cannot be empty.")
    if cleaned in ALLERGEN_ALIASES:
        return ALLERGEN_ALIASES[cleaned]
    slug = _NON_CODE_CHARS.sub("_", cleaned).strip("_")
    if not slug:
        raise ValueError(f"Invalid allergen value: {raw!r}")
    return slug


def normalize_allergen_list(values: list[str]) -> list[str]:
    """Deduplicate and sort normalized allergen codes deterministically."""
    normalized = {normalize_allergen_code(item) for item in values if item is not None}
    return sorted(normalized)


def allergen_label(code: str) -> str:
    """Return a human-friendly display label for a normalized allergen code."""
    if code in ALLERGEN_LABELS:
        return ALLERGEN_LABELS[code]
    return code.replace("_", " ").title()
