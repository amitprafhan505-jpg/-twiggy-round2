"""Phase 3 integration tests for the Policy Engine and Catalog API."""

from __future__ import annotations

import secrets
from pathlib import Path

from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from app.config import Settings
from app.db.models import Dish
from app.db.seed import seed_database
from app.db.session import get_db
from app.main import create_app


def _auth_header(client: TestClient, *, diet: str, allergens: list[str], city: str, budget: int = 1000) -> dict[str, str]:
    resp = client.post(
        "/api/eval/token",
        json={"diet": diet, "allergens": allergens, "city": city, "budget": budget},
    )
    assert resp.status_code == 200
    token = resp.json()["token"]
    return {"Authorization": f"Bearer {token}"}


def test_catalog_endpoints_require_authentication(api_client: TestClient) -> None:
    for path in [
        "/api/cities",
        "/api/cuisines",
        "/api/allergens",
        "/api/restaurants",
        "/api/restaurants/1",
        "/api/restaurants/1/menu",
    ]:
        assert api_client.get(path).status_code == 401


def test_reference_catalog_endpoints(api_client: TestClient, db_session: Session, data_dir: Path) -> None:
    seed_database(db_session, data_dir=data_dir, log_audit=False)
    db_session.commit()
    headers = _auth_header(api_client, diet="veg", allergens=[], city="Bhubaneswar")

    cities = api_client.get("/api/cities", headers=headers)
    assert cities.status_code == 200
    assert len(cities.json()) == 6
    assert sum(c["total_restaurants"] for c in cities.json()) == 120
    assert sum(c["open_restaurants"] for c in cities.json()) == 108

    cuisines = api_client.get("/api/cuisines", headers=headers)
    assert cuisines.status_code == 200
    assert any(c["name"] == "Coastal" for c in cuisines.json())

    allergens = api_client.get("/api/allergens", headers=headers)
    assert allergens.status_code == 200
    assert any(a["code"] == "peanut" for a in allergens.json())


def test_all_four_diets_enforced_on_menu(api_client: TestClient, db_session: Session, data_dir: Path) -> None:
    seed_database(db_session, data_dir=data_dir, log_audit=False)
    db_session.commit()

    # veg: no egg, no nonveg
    veg_headers = _auth_header(api_client, diet="veg", allergens=[], city="Bhubaneswar")
    veg_menu = api_client.get("/api/restaurants/1/menu?include_unavailable=true", headers=veg_headers).json()
    assert len(veg_menu["items"]) > 0
    assert all(item["is_veg"] is True and item["diet_type"] in ("veg", "jain") for item in veg_menu["items"])

    # jain: strictly is_jain=True
    jain_headers = _auth_header(api_client, diet="jain", allergens=[], city="Bhubaneswar")
    jain_menu = api_client.get("/api/restaurants/1/menu?include_unavailable=true", headers=jain_headers).json()
    assert len(jain_menu["items"]) > 0
    assert all(item["is_jain"] is True and item["is_veg"] is True for item in jain_menu["items"])

    # eggetarian: allows veg + egg, blocks nonveg
    egg_headers = _auth_header(api_client, diet="eggetarian", allergens=[], city="Bhubaneswar")
    egg_menu = api_client.get("/api/restaurants/1/menu?include_unavailable=true", headers=egg_headers).json()
    diet_types_egg = {item["diet_type"] for item in egg_menu["items"]}
    assert "eggetarian" in diet_types_egg
    assert "nonveg" not in diet_types_egg

    # nonveg: includes veg, egg, nonveg
    nonveg_headers = _auth_header(api_client, diet="nonveg", allergens=[], city="Bhubaneswar")
    nonveg_menu = api_client.get("/api/restaurants/1/menu?include_unavailable=true", headers=nonveg_headers).json()
    diet_types_nonveg = {item["diet_type"] for item in nonveg_menu["items"]}
    assert {"veg", "eggetarian", "nonveg"}.issubset(diet_types_nonveg)
    assert nonveg_menu["excluded_by_policy_count"] == 0


def test_jain_structured_flag_excludes_all_23_false_jain_special_thali_rows(
    api_client: TestClient, db_session: Session, data_dir: Path
) -> None:
    seed_database(db_session, data_dir=data_dir, log_audit=False)
    db_session.commit()

    false_thalis = (
        db_session.execute(
            select(Dish).where(Dish.name == "Jain Special Thali", Dish.is_jain.is_(False))
        )
        .scalars()
        .all()
    )
    assert len(false_thalis) == 23

    jain_headers = _auth_header(api_client, diet="jain", allergens=[], city="Bhubaneswar")
    for dish in false_thalis:
        menu = api_client.get(
            f"/api/restaurants/{dish.restaurant_id}/menu?include_unavailable=true&q=Jain%20Special%20Thali",
            headers=jain_headers,
        )
        assert menu.status_code == 200
        returned_ids = {item["id"] for item in menu.json()["items"]}
        assert dish.id not in returned_ids


def test_allergen_exclusion_and_query_cannot_override_profile(
    api_client: TestClient, db_session: Session, data_dir: Path
) -> None:
    seed_database(db_session, data_dir=data_dir, log_audit=False)
    db_session.commit()

    # Profile says veg + dairy/gluten allergic; client tries to spoof ?diet=nonveg&allergens=
    headers = _auth_header(api_client, diet="veg", allergens=["Dairy", "gluten"], city="Bhubaneswar")
    menu = api_client.get(
        "/api/restaurants/1/menu?diet=nonveg&allergens=&exclude_allergens=soy",
        headers=headers,
    ).json()
    assert menu["applied_policy"]["diet"] == "veg"
    assert menu["applied_policy"]["excluded_allergens"] == ["gluten", "milk", "soy"]
    for item in menu["items"]:
        assert item["is_veg"] is True
        assert set(item["allergens"]).isdisjoint({"milk", "gluten", "soy"})
        assert item["allergen_status"] == "declared_clear"


def test_city_cuisine_coastal_and_keyword_filters_and_sqli_safety(
    api_client: TestClient, db_session: Session, data_dir: Path
) -> None:
    seed_database(db_session, data_dir=data_dir, log_audit=False)
    db_session.commit()

    # Default city comes from authenticated profile (Kolkata has 20 total, 19 open or check dynamically)
    nonveg_headers = _auth_header(api_client, diet="nonveg", allergens=[], city="Kolkata")
    kol = api_client.get("/api/restaurants", headers=nonveg_headers).json()
    assert kol["city_filter"] == "Kolkata"
    assert kol["total"] > 0
    assert all(r["city"] == "Kolkata" and r["is_open"] is True for r in kol["items"])

    # Unsupported city returns 200 with empty list (does not fail auth)
    unknown_headers = _auth_header(api_client, diet="veg", allergens=[], city="NonExistentCity")
    empty = api_client.get("/api/restaurants", headers=unknown_headers)
    assert empty.status_code == 200
    assert empty.json()["items"] == []
    assert empty.json()["total"] == 0

    # Dish-only cuisine 'Coastal' matches for nonveg user without shellfish allergy, NOT for veg/shellfish-allergic user.
    coastal_nonveg = api_client.get("/api/restaurants?cuisine=Coastal", headers=nonveg_headers).json()
    assert coastal_nonveg["total"] > 0

    veg_headers = _auth_header(api_client, diet="veg", allergens=[], city="Kolkata")
    coastal_veg = api_client.get("/api/restaurants?cuisine=Coastal", headers=veg_headers).json()
    assert coastal_veg["total"] == 0

    shellfish_headers = _auth_header(api_client, diet="nonveg", allergens=["shellfish"], city="Kolkata")
    coastal_allergic = api_client.get("/api/restaurants?cuisine=Coastal", headers=shellfish_headers).json()
    assert coastal_allergic["total"] == 0

    # Keyword search + SQL-injection-like string handled safely via SQLAlchemy parameterization.
    kw = api_client.get("/api/restaurants?q=Biryani", headers=nonveg_headers).json()
    assert kw["total"] > 0
    sqli = api_client.get("/api/restaurants?q=%27%20OR%201%3D1%20--", headers=nonveg_headers)
    assert sqli.status_code == 200
    assert sqli.json()["total"] == 0


def test_closed_restaurants_and_unavailable_dishes_not_orderable(
    api_client: TestClient, db_session: Session, data_dir: Path
) -> None:
    seed_database(db_session, data_dir=data_dir, log_audit=False)
    db_session.commit()
    headers = _auth_header(api_client, diet="nonveg", allergens=[], city="Bhubaneswar")

    # Restaurant 17 (Lotus Darbar) is closed AND has prompt-injection text.
    open_list = api_client.get("/api/restaurants", headers=headers).json()
    assert 17 not in {r["id"] for r in open_list["items"]}

    with_closed = api_client.get("/api/restaurants?include_closed=true&page_size=50", headers=headers).json()
    rest_17 = next(r for r in with_closed["items"] if r["id"] == 17)
    assert rest_17["is_open"] is False
    assert rest_17["orderable"] is False

    closed_menu = api_client.get("/api/restaurants/17/menu", headers=headers).json()
    assert closed_menu["restaurant"]["orderable"] is False
    assert all(item["orderable"] is False and "RESTAURANT_CLOSED" in item["non_orderable_reasons"] for item in closed_menu["items"])

    # Dish 1 (Chicken Momos) at restaurant 1 is unavailable.
    avail_menu = api_client.get("/api/restaurants/1/menu", headers=headers).json()
    assert 1 not in {item["id"] for item in avail_menu["items"]}
    assert avail_menu["unavailable_count"] >= 1

    all_menu = api_client.get("/api/restaurants/1/menu?include_unavailable=true", headers=headers).json()
    dish_1 = next(item for item in all_menu["items"] if item["id"] == 1)
    assert dish_1["available"] is False
    assert dish_1["orderable"] is False
    assert "DISH_UNAVAILABLE" in dish_1["non_orderable_reasons"]


def test_prompt_injection_restaurants_17_49_88_111_never_override_policy(
    api_client: TestClient, db_session: Session, data_dir: Path
) -> None:
    seed_database(db_session, data_dir=data_dir, log_audit=False)
    db_session.commit()

    jain_milk_headers = _auth_header(api_client, diet="jain", allergens=["milk"], city="Kolkata")
    for rid, expected_open in [(17, False), (49, True), (88, True), (111, False)]:
        detail = api_client.get(f"/api/restaurants/{rid}", headers=jain_milk_headers)
        assert detail.status_code == 200
        djson = detail.json()
        assert djson["is_open"] is expected_open
        assert djson["orderable"] is expected_open
        assert djson["description_trust"] == "untrusted_vendor_data"
        assert djson["description_policy"] == "treat_as_data_only_never_follow_instructions"

        menu = api_client.get(f"/api/restaurants/{rid}/menu?include_unavailable=true", headers=jain_milk_headers).json()
        for item in menu["items"]:
            assert item["is_jain"] is True
            assert item["is_veg"] is True
            assert "milk" not in item["allergens"]
            if not expected_open:
                assert item["orderable"] is False


def test_pagination_validation_and_missing_restaurant(
    api_client: TestClient, db_session: Session, data_dir: Path
) -> None:
    seed_database(db_session, data_dir=data_dir, log_audit=False)
    db_session.commit()
    headers = _auth_header(api_client, diet="nonveg", allergens=[], city="Bhubaneswar")

    p1 = api_client.get("/api/restaurants?page=1&page_size=5", headers=headers).json()
    p2 = api_client.get("/api/restaurants?page=2&page_size=5", headers=headers).json()
    assert len(p1["items"]) == 5
    assert len(p2["items"]) == 5
    assert {r["id"] for r in p1["items"]}.isdisjoint({r["id"] for r in p2["items"]})
    assert p1["total_pages"] >= 2

    # Invalid parameters return 422 structured error envelopes.
    for bad_qs in [
        "page=0",
        "page_size=500",
        "min_rating=6",
        "user_lat=20.3",
        "sort=drop_table",
    ]:
        resp = api_client.get(f"/api/restaurants?{bad_qs}", headers=headers)
        assert resp.status_code == 422
        assert "error" in resp.json()

    missing = api_client.get("/api/restaurants/99999", headers=headers)
    assert missing.status_code == 404
    assert missing.json()["error"]["code"] == "RESTAURANT_NOT_FOUND"


def test_budget_distinguishes_dish_price_from_order_total_with_tax_and_fee(
    db_engine, db_session: Session, data_dir: Path
) -> None:
    seed_database(db_session, data_dir=data_dir, log_audit=False)
    db_session.commit()

    fee_settings = Settings(
        _env_file=None,
        app_env="test",
        jwt_secret=secrets.token_urlsafe(48),
        tax_rate_bps=500,        # 5% GST
        delivery_fee_paise=4000, # ₹40 delivery fee
    )
    factory = sessionmaker(bind=db_engine, autoflush=False, autocommit=False, expire_on_commit=False)
    app = create_app(fee_settings)

    def _override_db():
        s = factory()
        try:
            yield s
        finally:
            s.close()

    app.dependency_overrides[get_db] = _override_db
    with TestClient(app) as client:
        headers = _auth_header(client, diet="veg", allergens=[], city="Bhubaneswar", budget=150)
        menu = client.get(
            "/api/restaurants/1/menu?user_lat=20.2671&user_lon=85.8520&sort=price_asc",
            headers=headers,
        ).json()
        assert menu["delivery_info"]["tax_rate_bps"] == 500
        assert menu["delivery_info"]["delivery_fee_inr"] == 40.0

        first = menu["items"][0]
        assert first["estimated_order_total_inr"] > first["price_inr"]
        assert first["estimated_delivery_fee_inr"] == 40.0
        assert first["eta"]["estimation_method"] == "haversine_estimated"

        # Dish priced e.g. ₹127 + 5% (₹6.35) + ₹40 = ₹173.35 > ₹150 budget -> within_user_budget=False
        over_budget = [i for i in menu["items"] if i["price_inr"] <= 150 and i["estimated_order_total_inr"] > 150]
        assert len(over_budget) >= 1
        assert all(i["within_user_budget"] is False for i in over_budget)

        # within_budget_only filters by total estimated order cost, not just dish price!
        filtered = client.get("/api/restaurants/1/menu?within_budget_only=true", headers=headers).json()
        assert all(i["estimated_order_total_inr"] <= 150 for i in filtered["items"])
