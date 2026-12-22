"""Phase 3 unit tests for the dietary/allergen policy engine and ETA calculations."""

from __future__ import annotations

import pytest

from app.core.dietary import PolicyContext, evaluate_dish_policy, is_diet_compatible
from app.core.eta import DEFAULT_CITY_TRAVEL_MINUTES, estimate_eta, estimate_travel_minutes, haversine_km


def test_diet_compatibility_matrix() -> None:
    # veg: allows veg/jain with is_veg=True, blocks egg and nonveg
    assert is_diet_compatible("veg", dish_diet_type="veg", dish_is_veg=True, dish_is_jain=False) is True
    assert is_diet_compatible("veg", dish_diet_type="veg", dish_is_veg=True, dish_is_jain=True) is True
    assert is_diet_compatible("veg", dish_diet_type="eggetarian", dish_is_veg=False, dish_is_jain=False) is False
    assert is_diet_compatible("veg", dish_diet_type="nonveg", dish_is_veg=False, dish_is_jain=False) is False

    # jain: requires explicit is_jain=True AND is_veg=True
    assert is_diet_compatible("jain", dish_diet_type="veg", dish_is_veg=True, dish_is_jain=True) is True
    assert is_diet_compatible("jain", dish_diet_type="veg", dish_is_veg=True, dish_is_jain=False) is False
    assert is_diet_compatible("jain", dish_diet_type="eggetarian", dish_is_veg=False, dish_is_jain=False) is False
    assert is_diet_compatible("jain", dish_diet_type="nonveg", dish_is_veg=False, dish_is_jain=False) is False

    # eggetarian: allows veg, jain, egg; blocks nonveg meat/fish
    assert is_diet_compatible("eggetarian", dish_diet_type="veg", dish_is_veg=True, dish_is_jain=False) is True
    assert is_diet_compatible("eggetarian", dish_diet_type="eggetarian", dish_is_veg=False, dish_is_jain=False) is True
    assert is_diet_compatible("eggetarian", dish_diet_type="nonveg", dish_is_veg=False, dish_is_jain=False) is False

    # nonveg: allows all four categories
    for dtype, is_veg in [("veg", True), ("jain", True), ("eggetarian", False), ("nonveg", False)]:
        assert is_diet_compatible("nonveg", dish_diet_type=dtype, dish_is_veg=is_veg, dish_is_jain=False) is True

    # Unknown diet fails closed
    assert is_diet_compatible("unknown_diet", dish_diet_type="veg", dish_is_veg=True, dish_is_jain=True) is False


def test_unknown_allergen_info_is_handled_conservatively() -> None:
    policy_with_allergen = PolicyContext(diet="veg", excluded_allergens=("peanut",))
    res = evaluate_dish_policy(
        policy_with_allergen,
        dish_diet_type="veg",
        dish_is_veg=True,
        dish_is_jain=True,
        dish_allergens=None,  # unknown / missing allergen data
    )
    assert res.eligible is False
    assert res.allergen_status == "unknown"
    assert "ALLERGEN_INFO_UNKNOWN" in res.reasons

    # Even with no declared user allergens, unknown data must NEVER claim "declared_clear".
    policy_no_allergen = PolicyContext(diet="nonveg", excluded_allergens=())
    res_no_allergen = evaluate_dish_policy(
        policy_no_allergen,
        dish_diet_type="veg",
        dish_is_veg=True,
        dish_is_jain=False,
        dish_allergens=None,
    )
    assert res_no_allergen.allergen_status == "unknown"


def test_allergen_exclusion_and_policy_tighten_only() -> None:
    jain_policy = PolicyContext(diet="jain", excluded_allergens=("milk",))
    blocked = evaluate_dish_policy(
        jain_policy,
        dish_diet_type="veg",
        dish_is_veg=True,
        dish_is_jain=True,
        dish_allergens=["dairy"],  # alias normalized to milk
    )
    assert blocked.eligible is False
    assert blocked.allergen_status == "contains_user_allergen"
    assert blocked.matched_allergens == ("milk",)
    assert "ALLERGEN_VIOLATION" in blocked.reasons

    # Tightening can only make diet stricter and union allergens — never loosen!
    tightened = jain_policy.tighten(veg_only=True, extra_allergens=["gluten", "dairy"])
    assert tightened.diet == "jain"  # veg_only must NOT downgrade jain -> veg
    assert tightened.excluded_allergens == ("gluten", "milk")

    nonveg_policy = PolicyContext(diet="nonveg", excluded_allergens=("fish",))
    assert nonveg_policy.tighten(veg_only=True).diet == "veg"
    assert nonveg_policy.tighten(jain_only=True).diet == "jain"


def test_eta_baseline_and_haversine_estimates() -> None:
    baseline = estimate_eta(20)
    assert baseline.prep_time_minutes == 20
    assert baseline.estimated_travel_minutes == DEFAULT_CITY_TRAVEL_MINUTES
    assert baseline.estimated_total_minutes == 20 + DEFAULT_CITY_TRAVEL_MINUTES
    assert baseline.estimation_method == "city_baseline_estimate"
    assert baseline.distance_km is None
    assert "baseline" in baseline.assumptions.lower()

    # ~3.1 km apart in Bhubaneswar
    dist = haversine_km(20.2671, 85.8520, 20.2950, 85.8520)
    assert 2.5 < dist < 3.5

    coord_eta = estimate_eta(
        18,
        user_lat=20.2671,
        user_lon=85.8520,
        restaurant_lat=20.2950,
        restaurant_lon=85.8520,
    )
    assert coord_eta.estimation_method == "haversine_estimated"
    assert coord_eta.distance_km is not None
    assert coord_eta.estimated_travel_minutes >= 5
    assert coord_eta.estimated_total_minutes == 18 + coord_eta.estimated_travel_minutes
    assert "Haversine" in coord_eta.assumptions

    # Clamping bounds check
    near_min, _, _ = estimate_travel_minutes(0.1)
    assert near_min == 5
    far_max, _, _ = estimate_travel_minutes(100.0)
    assert far_max == 60

    with pytest.raises(ValueError):
        estimate_eta(-1)
