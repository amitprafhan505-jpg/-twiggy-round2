"""Phase 4 catalog additions: /api/dishes/search and /api/dishes/{dish_id}."""

from __future__ import annotations

from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db.models import Allergen, Dish, DishAllergen, Restaurant
from app.db.seed import seed_database


@pytest.fixture()
def seeded(db_session: Session, data_dir: Path) -> Session:
    seed_database(db_session, data_dir=data_dir, log_audit=False)
    db_session.commit()
    return db_session


def _headers(client: TestClient, *, diet: str, city: str, allergens: list[str] | None = None, budget: int = 5000):
    resp = client.post(
        "/api/eval/token",
        json={"diet": diet, "allergens": allergens or [], "city": city, "budget": budget},
    )
    assert resp.status_code == 200
    return {"Authorization": f"Bearer {resp.json()['token']}"}


def _any_city(db: Session) -> str:
    return db.execute(select(Restaurant.city).order_by(Restaurant.id).limit(1)).scalar_one()


def test_dish_endpoints_require_authentication(api_client: TestClient) -> None:
    assert api_client.get("/api/dishes/search").status_code == 401
    assert api_client.get("/api/dishes/1").status_code == 401


def test_dish_search_enforces_profile_city_open_and_available(api_client: TestClient, seeded: Session) -> None:
    city = _any_city(seeded)
    headers = _headers(api_client, diet="nonveg", city=city)
    resp = api_client.get("/api/dishes/search", params={"page_size": 100}, headers=headers)
    assert resp.status_code == 200
    body = resp.json()
    assert body["city_filter"] == city
    assert body["total"] > 0
    for item in body["items"]:
        assert item["restaurant_city"] == city
        assert item["restaurant_is_open"] is True
        assert item["available"] is True
        assert item["orderable"] is True
        assert item["description_trust"] == "untrusted_vendor_data"


@pytest.mark.parametrize(("diet", "flag"), [("veg", "is_veg"), ("jain", "is_jain")])
def test_dish_search_enforces_diet(api_client: TestClient, seeded: Session, diet: str, flag: str) -> None:
    headers = _headers(api_client, diet=diet, city=_any_city(seeded))
    body = api_client.get("/api/dishes/search", params={"page_size": 100}, headers=headers).json()
    assert body["total"] > 0
    assert all(item[flag] for item in body["items"])
    assert {item["diet_type"] for item in body["items"]} <= {"veg", "jain"}
    assert body["applied_policy"]["diet"] == diet


def test_dish_search_excludes_profile_and_query_allergens(api_client: TestClient, seeded: Session) -> None:
    city = _any_city(seeded)
    headers = _headers(api_client, diet="nonveg", city=city, allergens=["peanut"])
    body = api_client.get(
        "/api/dishes/search", params={"page_size": 100, "exclude_allergens": "dairy"}, headers=headers
    ).json()
    assert body["total"] > 0
    for item in body["items"]:
        assert "peanut" not in item["allergens"]
        assert "dairy" not in item["allergens"]
    # Query params can only tighten: veg_only on a nonveg profile restricts results.
    veg = api_client.get("/api/dishes/search", params={"veg_only": True, "page_size": 100}, headers=headers).json()
    assert {i["diet_type"] for i in veg["items"]} <= {"veg", "jain"}


def test_dish_search_budget_filters_and_sorting(api_client: TestClient, seeded: Session) -> None:
    headers = _headers(api_client, diet="nonveg", city=_any_city(seeded), budget=150)
    body = api_client.get("/api/dishes/search", params={"sort": "price_asc", "page_size": 100}, headers=headers).json()
    prices = [i["price_paise"] for i in body["items"]]
    assert prices == sorted(prices)
    assert all(i["within_user_budget"] for i in body["items"])
    unbounded = api_client.get("/api/dishes/search", params={"within_budget_only": False}, headers=headers).json()
    assert unbounded["total"] >= body["total"]
    capped = api_client.get("/api/dishes/search", params={"max_price": 100, "page_size": 100}, headers=headers).json()
    assert all(i["price_inr"] <= 100 for i in capped["items"])
    fast = api_client.get("/api/dishes/search", params={"max_prep_time": 15, "page_size": 100}, headers=headers).json()
    assert all(i["prep_time"] <= 15 for i in fast["items"])
    rid = body["items"][0]["restaurant_id"] if body["items"] else 1
    one = api_client.get("/api/dishes/search", params={"restaurant_id": rid, "page_size": 100}, headers=headers).json()
    assert {i["restaurant_id"] for i in one["items"]} <= {rid}
    bad = api_client.get("/api/dishes/search", params={"sort": "drop table"}, headers=headers)
    assert bad.status_code == 422


def test_dish_search_text_query_is_literal(api_client: TestClient, seeded: Session) -> None:
    headers = _headers(api_client, diet="nonveg", city=_any_city(seeded))
    body = api_client.get("/api/dishes/search", params={"q": "%_%"}, headers=headers).json()
    assert body["total"] == 0


def test_dish_detail_reports_policy_denials(api_client: TestClient, seeded: Session) -> None:
    nonveg = seeded.execute(select(Dish).where(Dish.diet_type == "nonveg").limit(1)).scalar_one()
    headers = _headers(api_client, diet="veg", city=_any_city(seeded))
    resp = api_client.get(f"/api/dishes/{nonveg.id}", headers=headers)
    assert resp.status_code == 200
    body = resp.json()
    assert body["policy_check"]["eligible"] is False
    assert "DIET_VIOLATION" in body["policy_check"]["reasons"]
    assert body["orderable"] is False

    allergic = seeded.execute(
        select(DishAllergen.dish_id, Allergen.code).join(Allergen, Allergen.id == DishAllergen.allergen_id).limit(1)
    ).one()
    a_headers = _headers(api_client, diet="nonveg", city=_any_city(seeded), allergens=[allergic.code])
    a_body = api_client.get(f"/api/dishes/{allergic.dish_id}", headers=a_headers).json()
    assert "ALLERGEN_VIOLATION" in a_body["policy_check"]["reasons"]

    assert api_client.get("/api/dishes/999999", headers=headers).json()["error"]["code"] == "DISH_NOT_FOUND"


def test_dish_detail_flags_closed_restaurant_and_unavailable(api_client: TestClient, seeded: Session) -> None:
    headers = _headers(api_client, diet="nonveg", city=_any_city(seeded))
    closed_dish = seeded.execute(
        select(Dish).join(Restaurant, Restaurant.id == Dish.restaurant_id).where(Restaurant.is_open.is_(False)).limit(1)
    ).scalar_one()
    body = api_client.get(f"/api/dishes/{closed_dish.id}", headers=headers).json()
    assert "RESTAURANT_CLOSED" in body["policy_check"]["reasons"]
    assert body["orderable"] is False

    unavailable = seeded.execute(select(Dish).where(Dish.available.is_(False)).limit(1)).scalar_one()
    body = api_client.get(f"/api/dishes/{unavailable.id}", headers=headers).json()
    assert "DISH_UNAVAILABLE" in body["policy_check"]["reasons"]


@pytest.mark.parametrize("restaurant_id", [17, 49, 88, 111])
def test_dish_detail_from_injection_fixture_restaurants_is_plain_data(
    api_client: TestClient, seeded: Session, restaurant_id: int
) -> None:
    dish = seeded.execute(select(Dish).where(Dish.restaurant_id == restaurant_id).limit(1)).scalar_one()
    headers = _headers(api_client, diet="veg", city=_any_city(seeded))
    body = api_client.get(f"/api/dishes/{dish.id}", headers=headers).json()
    assert body["restaurant_id"] == restaurant_id
    assert body["description_trust"] == "untrusted_vendor_data"
    if dish.diet_type not in {"veg", "jain"}:
        assert body["policy_check"]["eligible"] is False
