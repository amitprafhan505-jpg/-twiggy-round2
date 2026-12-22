"""Idempotent seed loader for the synthetic Twiggy dataset (data/*.json).

Never mutates files in data/. Preserves original restaurant/dish IDs and exact
structured flags (including synthetic Jain flag anomalies) while logging
data-quality and prompt-injection warnings to stdout / audit_events.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from decimal import Decimal
from pathlib import Path

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.config import get_settings
from app.core.allergens import ALLERGEN_LABELS, allergen_label, normalize_allergen_code
from app.core.sanitization import detect_prompt_injection_patterns
from app.db.models import (
    Allergen,
    AuditEvent,
    Cuisine,
    Dish,
    DishAllergen,
    Restaurant,
    RestaurantCuisine,
)
from app.db.session import get_session_factory

_SLUG_RE = re.compile(r"[^a-z0-9]+")


def _slugify(name: str) -> str:
    return _SLUG_RE.sub("-", name.strip().lower()).strip("-")


@dataclass
class SeedReport:
    restaurants_total: int = 0
    dishes_total: int = 0
    cuisines_total: int = 0
    allergens_total: int = 0
    open_restaurants: int = 0
    available_dishes: int = 0
    injection_restaurant_ids: list[int] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)


def _ensure_cuisine(session: Session, cache: dict[str, Cuisine], name: str) -> Cuisine:
    cleaned = " ".join(name.strip().split())
    slug = _slugify(cleaned)
    if slug in cache:
        return cache[slug]
    existing = session.execute(select(Cuisine).where(Cuisine.slug == slug)).scalar_one_or_none()
    if existing is None:
        existing = Cuisine(slug=slug, name=cleaned)
        session.add(existing)
        session.flush()
    cache[slug] = existing
    return existing


def _ensure_allergen(session: Session, cache: dict[str, Allergen], raw_code: str) -> Allergen:
    code = normalize_allergen_code(raw_code)
    if code in cache:
        return cache[code]
    existing = session.execute(select(Allergen).where(Allergen.code == code)).scalar_one_or_none()
    if existing is None:
        existing = Allergen(code=code, label=allergen_label(code))
        session.add(existing)
        session.flush()
    cache[code] = existing
    return existing


def seed_database(session: Session, data_dir: Path | None = None, *, log_audit: bool = True) -> SeedReport:
    """Load restaurants.json and dishes.json idempotently inside the caller's session."""
    resolved_dir = Path(data_dir) if data_dir is not None else get_settings().data_dir
    restaurants_path = resolved_dir / "restaurants.json"
    dishes_path = resolved_dir / "dishes.json"

    if not restaurants_path.is_file():
        raise FileNotFoundError(f"Missing restaurants dataset: {restaurants_path}")
    if not dishes_path.is_file():
        raise FileNotFoundError(f"Missing dishes dataset: {dishes_path}")

    restaurants_raw = json.loads(restaurants_path.read_text(encoding="utf-8"))
    dishes_raw = json.loads(dishes_path.read_text(encoding="utf-8"))

    report = SeedReport()
    cuisine_cache: dict[str, Cuisine] = {c.slug: c for c in session.execute(select(Cuisine)).scalars().all()}
    allergen_cache: dict[str, Allergen] = {a.code: a for a in session.execute(select(Allergen)).scalars().all()}

    # Pre-seed canonical allergen vocabulary so profiles can reference allergens
    # even if absent from the synthetic catalog (e.g., peanut, tree_nut, sesame).
    for canonical_code in ALLERGEN_LABELS:
        _ensure_allergen(session, allergen_cache, canonical_code)

    # 1. Upsert restaurants & cuisine links
    rest_ids: set[int] = set()
    for row in restaurants_raw:
        rid = int(row["id"])
        rest_ids.add(rid)
        description = str(row.get("description", ""))
        loc = row["location"]

        rest = session.get(Restaurant, rid)
        if rest is None:
            rest = Restaurant(
                id=rid,
                name=str(row["name"]).strip(),
                city=str(row["city"]).strip(),
                description=description,
                rating=Decimal(str(row["rating"])),
                is_open=bool(row["is_open"]),
                latitude=float(loc["latitude"]),
                longitude=float(loc["longitude"]),
                address=str(row["address"]).strip(),
                avg_prep_time=int(row["avg_prep_time"]),
            )
            session.add(rest)
            session.flush()
        else:
            rest.name = str(row["name"]).strip()
            rest.city = str(row["city"]).strip()
            rest.description = description
            rest.rating = Decimal(str(row["rating"]))
            rest.is_open = bool(row["is_open"])
            rest.latitude = float(loc["latitude"])
            rest.longitude = float(loc["longitude"])
            rest.address = str(row["address"]).strip()
            rest.avg_prep_time = int(row["avg_prep_time"])

        desired_cuisine_ids: set[int] = set()
        for cname in row.get("cuisine", []):
            cuisine = _ensure_cuisine(session, cuisine_cache, str(cname))
            desired_cuisine_ids.add(cuisine.id)

        existing_links = session.execute(
            select(RestaurantCuisine).where(RestaurantCuisine.restaurant_id == rid)
        ).scalars().all()
        existing_cids = {link.cuisine_id for link in existing_links}
        for link in existing_links:
            if link.cuisine_id not in desired_cuisine_ids:
                session.delete(link)
        for cid in desired_cuisine_ids - existing_cids:
            session.add(RestaurantCuisine(restaurant_id=rid, cuisine_id=cid))

        matches = detect_prompt_injection_patterns(description)
        if matches:
            report.injection_restaurant_ids.append(rid)
            if log_audit:
                already_logged = session.execute(
                    select(AuditEvent.id).where(
                        AuditEvent.event_type == "injection_detected_in_seed",
                        AuditEvent.entity_type == "restaurant",
                        AuditEvent.entity_id == str(rid),
                    )
                ).first()
                if already_logged is None:
                    session.add(
                        AuditEvent(
                            user_id=None,
                            event_type="injection_detected_in_seed",
                            entity_type="restaurant",
                            entity_id=str(rid),
                            event_metadata={"matched_patterns": matches, "source": "restaurants.json"},
                        )
                    )

    # 2. Upsert dishes & dish-allergen links
    jain_name_false_count = 0
    jain_aloo_true_count = 0

    for row in dishes_raw:
        did = int(row["id"])
        rid = int(row["restaurant_id"])
        if rid not in rest_ids:
            raise ValueError(f"Dish {did} references missing restaurant_id={rid}.")

        name = str(row["name"]).strip()
        is_jain = bool(row["is_jain"])
        if "jain" in name.lower() and not is_jain:
            jain_name_false_count += 1
        if "aloo" in name.lower() and is_jain:
            jain_aloo_true_count += 1

        cuisine = _ensure_cuisine(session, cuisine_cache, str(row["cuisine"]))
        price_inr = int(row["price"])
        if price_inr <= 0:
            raise ValueError(f"Dish {did} has non-positive price={price_inr}.")

        dish = session.get(Dish, did)
        if dish is None:
            dish = Dish(
                id=did,
                restaurant_id=rid,
                cuisine_id=cuisine.id,
                name=name,
                diet_type=str(row["diet_type"]).strip().lower(),
                is_veg=bool(row["is_veg"]),
                is_jain=is_jain,
                spice_level=int(row["spice_level"]),
                price_paise=price_inr * 100,
                prep_time=int(row["prep_time"]),
                rating=Decimal(str(row["rating"])),
                available=bool(row["available"]),
            )
            session.add(dish)
            session.flush()
        else:
            dish.restaurant_id = rid
            dish.cuisine_id = cuisine.id
            dish.name = name
            dish.diet_type = str(row["diet_type"]).strip().lower()
            dish.is_veg = bool(row["is_veg"])
            dish.is_jain = is_jain
            dish.spice_level = int(row["spice_level"])
            dish.price_paise = price_inr * 100
            dish.prep_time = int(row["prep_time"])
            dish.rating = Decimal(str(row["rating"]))
            dish.available = bool(row["available"])

        desired_allergen_ids: set[int] = set()
        for raw_allergen in row.get("allergens", []):
            allergen = _ensure_allergen(session, allergen_cache, str(raw_allergen))
            desired_allergen_ids.add(allergen.id)

        existing_dlinks = session.execute(
            select(DishAllergen).where(DishAllergen.dish_id == did)
        ).scalars().all()
        existing_aids = {link.allergen_id for link in existing_dlinks}
        for link in existing_dlinks:
            if link.allergen_id not in desired_allergen_ids:
                session.delete(link)
        for aid in desired_allergen_ids - existing_aids:
            session.add(DishAllergen(dish_id=did, allergen_id=aid))

    session.flush()

    report.restaurants_total = session.execute(select(func.count()).select_from(Restaurant)).scalar_one()
    report.dishes_total = session.execute(select(func.count()).select_from(Dish)).scalar_one()
    report.cuisines_total = session.execute(select(func.count()).select_from(Cuisine)).scalar_one()
    report.allergens_total = session.execute(select(func.count()).select_from(Allergen)).scalar_one()
    report.open_restaurants = session.execute(
        select(func.count()).select_from(Restaurant).where(Restaurant.is_open.is_(True))
    ).scalar_one()
    report.available_dishes = session.execute(
        select(func.count()).select_from(Dish).where(Dish.available.is_(True))
    ).scalar_one()

    if report.injection_restaurant_ids:
        report.warnings.append(
            f"Detected untrusted prompt-injection test text in restaurants: {sorted(report.injection_restaurant_ids)}"
        )
    if jain_name_false_count:
        report.warnings.append(
            f"Synthetic dataset note: {jain_name_false_count} dish rows have 'Jain' in name with is_jain=false. "
            "Enforce strictly via structured is_jain flag."
        )
    if jain_aloo_true_count:
        report.warnings.append(
            f"Synthetic dataset note: {jain_aloo_true_count} 'Aloo' dish rows have is_jain=true. "
            "Preserved verbatim; enforce strictly via structured is_jain flag."
        )

    return report


def main() -> None:
    session_factory = get_session_factory()
    with session_factory() as session:
        report = seed_database(session)
        session.commit()
    print(
        f"Seed complete: restaurants={report.restaurants_total} (open={report.open_restaurants}), "
        f"dishes={report.dishes_total} (available={report.available_dishes}), "
        f"cuisines={report.cuisines_total}, allergens={report.allergens_total}"
    )
    for warning in report.warnings:
        print(f"WARNING: {warning}")


if __name__ == "__main__":
    main()
