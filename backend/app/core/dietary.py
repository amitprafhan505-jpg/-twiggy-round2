"""Reusable dietary and allergen policy engine for catalog, cart, order, and MCP layers.

Security invariants:
- Eligibility is evaluated strictly from structured fields (diet_type, is_veg, is_jain, allergens).
  Dish names and restaurant descriptions are NEVER parsed or trusted to infer safety or override rules.
- Unknown or missing allergen metadata (dish_allergens=None) is handled conservatively:
  it is NEVER reported as allergen-safe, and blocks eligibility whenever a user declares allergens.
- Client-supplied query filters may only TIGHTEN a user's authenticated profile policy, never loosen it.
"""

from __future__ import annotations

from collections.abc import Collection
from dataclasses import dataclass, field
from typing import Literal

from sqlalchemy import ColumnElement, and_, exists, not_, or_, select

from app.core.allergens import normalize_allergen_list
from app.db.models import Allergen, Dish, DishAllergen

DietCategory = Literal["veg", "jain", "eggetarian", "nonveg"]
AllergenStatus = Literal["declared_clear", "contains_user_allergen", "unknown"]

# Stricter diet rank: higher number = more restrictive.
_DIET_RANK: dict[str, int] = {
    "nonveg": 0,
    "eggetarian": 1,
    "veg": 2,
    "jain": 3,
}


@dataclass(frozen=True)
class PolicyContext:
    """Effective immutable safety policy derived from the authenticated user's DB profile."""

    diet: DietCategory
    excluded_allergens: tuple[str, ...] = ()
    budget_paise: int | None = None

    def tighten(
        self,
        *,
        veg_only: bool = False,
        jain_only: bool = False,
        extra_allergens: Collection[str] | None = None,
    ) -> PolicyContext:
        """Return a new PolicyContext that can only be equal to or stricter than self."""
        effective_diet: DietCategory = self.diet
        if jain_only and _DIET_RANK["jain"] > _DIET_RANK[effective_diet]:
            effective_diet = "jain"
        elif veg_only and _DIET_RANK["veg"] > _DIET_RANK[effective_diet]:
            effective_diet = "veg"

        merged_allergens = set(self.excluded_allergens)
        if extra_allergens:
            merged_allergens.update(normalize_allergen_list(list(extra_allergens)))

        return PolicyContext(
            diet=effective_diet,
            excluded_allergens=tuple(sorted(merged_allergens)),
            budget_paise=self.budget_paise,
        )


@dataclass(frozen=True)
class DishPolicyResult:
    """Deterministic eligibility result for a single dish against a PolicyContext."""

    eligible: bool
    reasons: tuple[str, ...] = field(default_factory=tuple)
    allergen_status: AllergenStatus = "declared_clear"
    matched_allergens: tuple[str, ...] = field(default_factory=tuple)


def is_diet_compatible(
    user_diet: str,
    *,
    dish_diet_type: str,
    dish_is_veg: bool,
    dish_is_jain: bool,
) -> bool:
    """Check structured dish diet flags against a user's dietary requirement."""
    if user_diet == "nonveg":
        return dish_diet_type in ("veg", "jain", "eggetarian", "nonveg")
    if user_diet == "eggetarian":
        return dish_diet_type in ("veg", "jain", "eggetarian")
    if user_diet == "veg":
        return dish_diet_type in ("veg", "jain") and bool(dish_is_veg)
    if user_diet == "jain":
        return bool(dish_is_jain) and bool(dish_is_veg) and dish_diet_type in ("veg", "jain")
    # Fail closed for any unexpected diet value.
    return False


def evaluate_dish_policy(
    policy: PolicyContext,
    *,
    dish_diet_type: str,
    dish_is_veg: bool,
    dish_is_jain: bool,
    dish_allergens: Collection[str] | None,
    dish_available: bool | None = None,
    restaurant_is_open: bool | None = None,
) -> DishPolicyResult:
    """Evaluate a dish against dietary, allergen, and optional availability/open rules.

    Note on conservative unknown-allergen handling:
    - If dish_allergens is None (missing/uncertain), allergen_status is "unknown".
      It is NEVER reported as "declared_clear".
      If the user has any excluded_allergens, the dish is rejected with ALLERGEN_INFO_UNKNOWN.
    """
    reasons: list[str] = []

    if restaurant_is_open is False:
        reasons.append("RESTAURANT_CLOSED")
    if dish_available is False:
        reasons.append("DISH_UNAVAILABLE")

    if not is_diet_compatible(
        policy.diet,
        dish_diet_type=dish_diet_type,
        dish_is_veg=dish_is_veg,
        dish_is_jain=dish_is_jain,
    ):
        if policy.diet == "jain":
            reasons.append("JAIN_VIOLATION")
        else:
            reasons.append("DIET_VIOLATION")

    matched: tuple[str, ...] = ()
    if dish_allergens is None:
        allergen_status: AllergenStatus = "unknown"
        if policy.excluded_allergens:
            reasons.append("ALLERGEN_INFO_UNKNOWN")
    else:
        normalized_dish_allergens = set(normalize_allergen_list(list(dish_allergens)))
        overlap = sorted(normalized_dish_allergens.intersection(policy.excluded_allergens))
        if overlap:
            allergen_status = "contains_user_allergen"
            matched = tuple(overlap)
            reasons.append("ALLERGEN_VIOLATION")
        else:
            allergen_status = "declared_clear"

    return DishPolicyResult(
        eligible=len(reasons) == 0,
        reasons=tuple(reasons),
        allergen_status=allergen_status,
        matched_allergens=matched,
    )


def build_diet_sql_predicate(user_diet: str) -> ColumnElement[bool]:
    """Build SQLAlchemy predicate enforcing structured dietary flags on Dish."""
    if user_diet == "nonveg":
        return Dish.diet_type.in_(("veg", "jain", "eggetarian", "nonveg"))
    if user_diet == "eggetarian":
        return Dish.diet_type.in_(("veg", "jain", "eggetarian"))
    if user_diet == "veg":
        return and_(Dish.diet_type.in_(("veg", "jain")), Dish.is_veg.is_(True))
    if user_diet == "jain":
        return and_(
            Dish.is_jain.is_(True),
            Dish.is_veg.is_(True),
            Dish.diet_type.in_(("veg", "jain")),
        )
    # Fail closed for unrecognized diet values.
    return or_(False)


def build_allergen_exclusion_sql_predicate(excluded_allergens: Collection[str]) -> ColumnElement[bool] | None:
    """Build SQLAlchemy NOT EXISTS predicate excluding dishes containing any user allergen."""
    codes = tuple(sorted(set(excluded_allergens)))
    if not codes:
        return None
    subquery = (
        select(DishAllergen.dish_id)
        .join(Allergen, Allergen.id == DishAllergen.allergen_id)
        .where(
            DishAllergen.dish_id == Dish.id,
            Allergen.code.in_(codes),
        )
    )
    return not_(exists(subquery))


def build_dish_policy_sql_predicate(policy: PolicyContext) -> ColumnElement[bool]:
    """Combined SQLAlchemy predicate for dietary + declared allergen exclusion on Dish."""
    clauses: list[ColumnElement[bool]] = [build_diet_sql_predicate(policy.diet)]
    allergen_clause = build_allergen_exclusion_sql_predicate(policy.excluded_allergens)
    if allergen_clause is not None:
        clauses.append(allergen_clause)
    return and_(*clauses)
