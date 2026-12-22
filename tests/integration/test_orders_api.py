"""Phase 4 integration and security tests: cart, two-tier confirmations, orders, audit trail."""

from __future__ import annotations

import os
import threading
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import Engine, func, select, text, update
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import Session, sessionmaker

from app.config import Settings
from app.core.errors import AppError
from app.db.models import AuditEvent, Dish, Order, OrderConfirmation, Restaurant, User
from app.db.seed import seed_database
from app.services import order_service

USE_POSTGRES = os.getenv("TWIGGY_USE_POSTGRES", "0") == "1"
THRESHOLD_PAISE = 200_000
ADDRESS = "12 Test Street, Bhubaneswar"


@pytest.fixture()
def seeded(db_session: Session, data_dir: Path) -> Session:
    seed_database(db_session, data_dir=data_dir, log_audit=False)
    db_session.commit()
    return db_session


def _code(resp) -> str:
    return resp.json()["error"]["code"]


def _headers(client: TestClient, *, city: str, diet: str = "nonveg", allergens: list[str] | None = None) -> dict[str, str]:
    resp = client.post(
        "/api/eval/token",
        json={"diet": diet, "allergens": allergens or [], "city": city, "budget": 5000},
    )
    assert resp.status_code == 200
    return {"Authorization": f"Bearer {resp.json()['token']}"}


def _orderable_dishes(db: Session, restaurant_id: int) -> list[Dish]:
    return list(
        db.execute(
            select(Dish).where(Dish.restaurant_id == restaurant_id, Dish.available.is_(True)).order_by(Dish.id)
        ).scalars()
    )


def _open_restaurant(db: Session) -> Restaurant:
    return db.execute(
        select(Restaurant).where(Restaurant.is_open.is_(True)).order_by(Restaurant.id).limit(1)
    ).scalar_one()


def _exact_combo(db: Session, target_paise: int) -> tuple[Restaurant, list[tuple[int, int]]]:
    """Find (dish_id, qty) lines from one open restaurant whose subtotal is exactly target_paise."""
    for rest in db.execute(select(Restaurant).where(Restaurant.is_open.is_(True)).order_by(Restaurant.id)).scalars():
        dishes = _orderable_dishes(db, rest.id)
        for d in dishes:
            if target_paise % d.price_paise == 0 and target_paise // d.price_paise <= 50:
                return rest, [(d.id, target_paise // d.price_paise)]
        for i, a in enumerate(dishes):
            for b in dishes[i + 1 :]:
                for qa in range(1, 51):
                    rem = target_paise - a.price_paise * qa
                    if rem <= 0:
                        break
                    if rem % b.price_paise == 0 and rem // b.price_paise <= 50:
                        return rest, [(a.id, qa), (b.id, rem // b.price_paise)]
    raise AssertionError("no exact combination found in synthetic dataset")


def _fill_cart(client: TestClient, headers: dict[str, str], lines: list[tuple[int, int]]) -> dict:
    resp = None
    for dish_id, qty in lines:
        resp = client.post("/api/cart/items", json={"dish_id": dish_id, "quantity": qty}, headers=headers)
        assert resp.status_code == 200, resp.text
    assert resp is not None
    return resp.json()


def _preview(client: TestClient, headers: dict[str, str]) -> dict:
    resp = client.post("/api/confirmations", headers=headers)
    assert resp.status_code == 201, resp.text
    return resp.json()


def _confirm(client: TestClient, headers: dict[str, str], conf_id: str):
    return client.post(f"/api/confirmations/{conf_id}/confirm", json={"explicit_confirm": True}, headers=headers)


def _place(client: TestClient, headers: dict[str, str], conf_id: str, key: str | None = None):
    return client.post(
        "/api/orders",
        json={"confirmation_id": conf_id, "idempotency_key": key or uuid.uuid4().hex, "delivery_address": ADDRESS},
        headers=headers,
    )


def _audit_types(db: Session, entity_id: str) -> list[str]:
    db.expire_all()
    return list(
        db.execute(select(AuditEvent.event_type).where(AuditEvent.entity_id == entity_id)).scalars()
    )


def _simple_ready_confirmation(client: TestClient, db: Session) -> tuple[dict[str, str], dict, Restaurant]:
    rest = _open_restaurant(db)
    headers = _headers(client, city=rest.city)
    dish = _orderable_dishes(db, rest.id)[0]
    _fill_cart(client, headers, [(dish.id, 1)])
    conf = _preview(client, headers)
    assert _confirm(client, headers, conf["confirmation_id"]).status_code == 200
    return headers, conf, rest


def test_phase4_endpoints_require_authentication(api_client: TestClient) -> None:
    some_id = str(uuid.uuid4())
    for method, path in [
        ("get", "/api/cart"),
        ("post", "/api/cart/items"),
        ("delete", "/api/cart"),
        ("post", "/api/confirmations"),
        ("get", f"/api/confirmations/{some_id}"),
        ("post", f"/api/confirmations/{some_id}/confirm"),
        ("post", f"/api/confirmations/{some_id}/confirm-high-value"),
        ("post", f"/api/confirmations/{some_id}/cancel"),
        ("post", "/api/orders"),
        ("get", "/api/orders"),
        ("get", f"/api/orders/{some_id}"),
        ("post", f"/api/orders/{some_id}/cancel"),
    ]:
        assert getattr(api_client, method)(path).status_code == 401, path


def test_full_order_flow_with_authoritative_prices_and_audit(api_client: TestClient, seeded: Session) -> None:
    rest = _open_restaurant(seeded)
    headers = _headers(api_client, city=rest.city)
    dish = _orderable_dishes(seeded, rest.id)[0]

    added = api_client.post(
        "/api/cart/items",
        json={"dish_id": dish.id, "quantity": 2, "price_paise": 1, "unit_price_paise": 1, "total": 1},
        headers=headers,
    )
    assert added.status_code == 200
    cart = api_client.get("/api/cart", headers=headers).json()
    assert cart["items"][0]["unit_price_paise"] == dish.price_paise
    assert cart["items"][0]["quantity"] == 2

    conf = _preview(api_client, headers)
    conf_id = conf["confirmation_id"]
    assert conf["status"] == "pending"
    assert conf["total_paise"] == dish.price_paise * 2
    assert conf["requires_high_value_confirm"] is False

    # Preview alone never places an order.
    not_confirmed = _place(api_client, headers, conf_id)
    assert not_confirmed.status_code == 409
    assert _code(not_confirmed) == "EXPLICIT_CONFIRMATION_REQUIRED"

    refused = api_client.post(f"/api/confirmations/{conf_id}/confirm", json={"explicit_confirm": False}, headers=headers)
    assert refused.status_code in (409, 422)

    confirmed = _confirm(api_client, headers, conf_id)
    assert confirmed.status_code == 200
    assert confirmed.json()["status"] == "ready"
    assert api_client.get(f"/api/confirmations/{conf_id}", headers=headers).json()["status"] == "ready"

    placed = _place(api_client, headers, conf_id)
    assert placed.status_code == 201, placed.text
    order = placed.json()
    assert order["status"] == "placed"
    assert order["total_paise"] == dish.price_paise * 2
    assert order["confirmation_id"] == conf_id
    assert order["delivery_address"] == ADDRESS

    listed = api_client.get("/api/orders", headers=headers)
    assert listed.status_code == 200
    assert [o["id"] for o in listed.json()["items"]] == [order["id"]]
    detail = api_client.get(f"/api/orders/{order['id']}", headers=headers)
    assert detail.status_code == 200
    assert detail.json()["order_number"] == order["order_number"]

    conf_events = _audit_types(seeded, conf_id)
    assert "order_preview_created" in conf_events
    assert "order_primary_confirmed" in conf_events
    assert "order_placed" in _audit_types(seeded, order["id"]) + conf_events


def test_missing_or_malformed_order_request_is_rejected(api_client: TestClient, seeded: Session) -> None:
    headers, _conf, _rest = _simple_ready_confirmation(api_client, seeded)
    assert api_client.post("/api/orders", json={"idempotency_key": "k"}, headers=headers).status_code == 422
    bad = api_client.post("/api/orders", json={"confirmation_id": "not-a-uuid", "idempotency_key": "k"}, headers=headers)
    assert bad.status_code == 422
    unknown = _place(api_client, headers, str(uuid.uuid4()))
    assert unknown.status_code == 404
    assert _code(unknown) == "CONFIRMATION_NOT_FOUND"


def test_exact_2000_total_does_not_require_high_value_confirmation(
    api_client: TestClient, seeded: Session, test_settings: Settings
) -> None:
    assert test_settings.high_value_threshold_paise == THRESHOLD_PAISE
    rest, lines = _exact_combo(seeded, THRESHOLD_PAISE)
    headers = _headers(api_client, city=rest.city)
    _fill_cart(api_client, headers, lines)

    conf = _preview(api_client, headers)
    assert conf["total_paise"] == THRESHOLD_PAISE
    assert conf["requires_high_value_confirm"] is False

    confirmed = _confirm(api_client, headers, conf["confirmation_id"])
    assert confirmed.json()["status"] == "ready"

    not_needed = api_client.post(
        f"/api/confirmations/{conf['confirmation_id']}/confirm-high-value",
        json={"high_value_confirm": True, "acknowledged_total_inr": "2000.00"},
        headers=headers,
    )
    assert not_needed.status_code == 409
    assert _code(not_needed) == "HIGH_VALUE_CONFIRM_NOT_REQUIRED"

    placed = _place(api_client, headers, conf["confirmation_id"])
    assert placed.status_code == 201, placed.text
    assert placed.json()["total_paise"] == THRESHOLD_PAISE
    assert "high_value_confirmed" not in _audit_types(seeded, conf["confirmation_id"])


def _above_threshold_flow(api_client: TestClient, db: Session, lines: list[tuple[int, int]], city: str) -> tuple[dict, dict]:
    headers = _headers(api_client, city=city)
    _fill_cart(api_client, headers, lines)
    conf = _preview(api_client, headers)
    assert conf["total_paise"] > THRESHOLD_PAISE
    assert conf["requires_high_value_confirm"] is True
    primary = _confirm(api_client, headers, conf["confirmation_id"])
    assert primary.status_code == 200
    assert primary.json()["status"] == "primary_confirmed"
    blocked = _place(api_client, headers, conf["confirmation_id"])
    assert blocked.status_code == 409
    assert _code(blocked) == "HIGH_VALUE_CONFIRMATION_REQUIRED"
    return headers, conf


def test_total_above_2000_requires_second_confirmation_with_exact_total(api_client: TestClient, seeded: Session) -> None:
    rest, lines = _exact_combo(seeded, THRESHOLD_PAISE)
    # One more unit of the last line pushes the subtotal strictly above the threshold.
    above = [*lines[:-1], (lines[-1][0], lines[-1][1] + 1)]
    headers, conf = _above_threshold_flow(api_client, seeded, above, rest.city)
    total_inr = conf["total_inr"]

    for wrong in ["2000.00", "1.00", str(int(conf["total_paise"]) // 100 + 1)]:
        mismatch = api_client.post(
            f"/api/confirmations/{conf['confirmation_id']}/confirm-high-value",
            json={"high_value_confirm": True, "acknowledged_total_inr": wrong},
            headers=headers,
        )
        assert mismatch.status_code in (409, 422), wrong
        assert _code(mismatch) == "ACKNOWLEDGED_TOTAL_MISMATCH"

    declined = api_client.post(
        f"/api/confirmations/{conf['confirmation_id']}/confirm-high-value",
        json={"high_value_confirm": False, "acknowledged_total_inr": str(total_inr)},
        headers=headers,
    )
    assert declined.status_code in (409, 422)

    ok = api_client.post(
        f"/api/confirmations/{conf['confirmation_id']}/confirm-high-value",
        json={"high_value_confirm": True, "acknowledged_total_inr": str(total_inr)},
        headers=headers,
    )
    assert ok.status_code == 200, ok.text
    assert ok.json()["status"] == "ready"

    placed = _place(api_client, headers, conf["confirmation_id"])
    assert placed.status_code == 201, placed.text
    events = _audit_types(seeded, conf["confirmation_id"])
    assert "high_value_confirmed" in events
    assert "order_primary_confirmed" in events


def test_one_paisa_above_2000_requires_second_confirmation(api_client: TestClient, seeded: Session) -> None:
    rest = _open_restaurant(seeded)
    dish = _orderable_dishes(seeded, rest.id)[0]
    seeded.execute(update(Dish).where(Dish.id == dish.id).values(price_paise=THRESHOLD_PAISE + 1))
    seeded.commit()
    headers, conf = _above_threshold_flow(api_client, seeded, [(dish.id, 1)], rest.city)
    assert conf["total_paise"] == THRESHOLD_PAISE + 1
    ok = api_client.post(
        f"/api/confirmations/{conf['confirmation_id']}/confirm-high-value",
        json={"high_value_confirm": True, "acknowledged_total_inr": "2000.01"},
        headers=headers,
    )
    assert ok.status_code == 200, ok.text
    assert _place(api_client, headers, conf["confirmation_id"]).status_code == 201


def test_expired_confirmation_cannot_be_used(api_client: TestClient, seeded: Session) -> None:
    headers, conf, _rest = _simple_ready_confirmation(api_client, seeded)
    conf_id = uuid.UUID(conf["confirmation_id"])
    now = datetime.now(timezone.utc)
    seeded.execute(
        update(OrderConfirmation)
        .where(OrderConfirmation.id == conf_id)
        .values(created_at=now - timedelta(minutes=20), expires_at=now - timedelta(minutes=10))
    )
    seeded.commit()

    assert api_client.get(f"/api/confirmations/{conf_id}", headers=headers).json()["status"] == "expired"
    resp = _place(api_client, headers, str(conf_id))
    assert resp.status_code == 410
    assert _code(resp) == "CONFIRMATION_EXPIRED"
    assert "confirmation_expired" in _audit_types(seeded, str(conf_id))
    assert seeded.execute(select(func.count()).select_from(Order)).scalar_one() == 0


def test_confirmation_is_single_use(api_client: TestClient, seeded: Session) -> None:
    headers, conf, _rest = _simple_ready_confirmation(api_client, seeded)
    first = _place(api_client, headers, conf["confirmation_id"], key="key-1")
    assert first.status_code == 201
    reuse = _place(api_client, headers, conf["confirmation_id"], key="key-2")
    assert reuse.status_code == 409
    assert _code(reuse) == "CONFIRMATION_ALREADY_USED"
    assert api_client.get(f"/api/confirmations/{conf['confirmation_id']}", headers=headers).json()["status"] == "consumed"
    assert seeded.execute(select(func.count()).select_from(Order)).scalar_one() == 1


def test_duplicate_order_request_is_idempotent(api_client: TestClient, seeded: Session) -> None:
    headers, conf, _rest = _simple_ready_confirmation(api_client, seeded)
    first = _place(api_client, headers, conf["confirmation_id"], key="same-key")
    second = _place(api_client, headers, conf["confirmation_id"], key="same-key")
    assert first.status_code == 201
    assert second.status_code == 200
    assert second.json()["id"] == first.json()["id"]
    assert seeded.execute(select(func.count()).select_from(Order)).scalar_one() == 1
    assert _audit_types(seeded, first.json()["id"]).count("order_placed") + _audit_types(
        seeded, conf["confirmation_id"]
    ).count("order_placed") == 1


@pytest.mark.parametrize("change", ["add_item", "update_quantity", "remove_item", "clear_cart"])
def test_cart_modification_after_preview_invalidates_confirmation(
    api_client: TestClient, seeded: Session, change: str
) -> None:
    rest = _open_restaurant(seeded)
    headers = _headers(api_client, city=rest.city)
    d1, d2 = _orderable_dishes(seeded, rest.id)[:2]
    _fill_cart(api_client, headers, [(d1.id, 1), (d2.id, 1)])
    conf = _preview(api_client, headers)
    assert _confirm(api_client, headers, conf["confirmation_id"]).status_code == 200

    if change == "add_item":
        r = api_client.post("/api/cart/items", json={"dish_id": d1.id, "quantity": 1}, headers=headers)
    elif change == "update_quantity":
        r = api_client.patch(f"/api/cart/items/{d1.id}", json={"quantity": 3}, headers=headers)
    elif change == "remove_item":
        r = api_client.delete(f"/api/cart/items/{d2.id}", headers=headers)
    else:
        r = api_client.delete("/api/cart", headers=headers)
    assert r.status_code == 200, r.text

    status = api_client.get(f"/api/confirmations/{conf['confirmation_id']}", headers=headers).json()["status"]
    assert status == "cancelled"
    resp = _place(api_client, headers, conf["confirmation_id"])
    assert resp.status_code == 409
    assert _code(resp) == "CONFIRMATION_INVALIDATED"
    assert "confirmation_invalidated" in _audit_types(seeded, conf["confirmation_id"])
    assert seeded.execute(select(func.count()).select_from(Order)).scalar_one() == 0


def test_price_drift_after_confirmation_invalidates(api_client: TestClient, seeded: Session) -> None:
    headers, conf, _rest = _simple_ready_confirmation(api_client, seeded)
    dish_id = conf["items"][0]["dish_id"]
    seeded.execute(update(Dish).where(Dish.id == dish_id).values(price_paise=Dish.price_paise + 100))
    seeded.commit()
    resp = _place(api_client, headers, conf["confirmation_id"])
    assert resp.status_code == 409
    assert _code(resp) == "CONFIRMATION_INVALIDATED"


def test_closed_restaurant_and_unavailable_dish_cannot_be_added(api_client: TestClient, seeded: Session) -> None:
    closed = seeded.execute(select(Restaurant).where(Restaurant.is_open.is_(False)).limit(1)).scalar_one()
    headers = _headers(api_client, city=closed.city)
    closed_dish = seeded.execute(select(Dish).where(Dish.restaurant_id == closed.id).limit(1)).scalar_one()
    resp = api_client.post("/api/cart/items", json={"dish_id": closed_dish.id, "quantity": 1}, headers=headers)
    assert resp.status_code == 422
    assert _code(resp) == "RESTAURANT_CLOSED"

    unavailable = seeded.execute(
        select(Dish)
        .join(Restaurant, Restaurant.id == Dish.restaurant_id)
        .where(Dish.available.is_(False), Restaurant.is_open.is_(True))
        .limit(1)
    ).scalar_one()
    resp = api_client.post("/api/cart/items", json={"dish_id": unavailable.id, "quantity": 1}, headers=headers)
    assert resp.status_code == 422
    assert _code(resp) == "DISH_UNAVAILABLE"
    assert api_client.get("/api/cart", headers=headers).json()["items"] == []
    seeded.expire_all()
    assert (
        seeded.execute(
            select(func.count()).select_from(AuditEvent).where(AuditEvent.event_type == "policy_violation_blocked")
        ).scalar_one()
        >= 2
    )


@pytest.mark.parametrize("change", ["close_restaurant", "dish_unavailable"])
def test_restaurant_closing_or_dish_unavailable_after_confirmation_blocks_order(
    api_client: TestClient, seeded: Session, change: str
) -> None:
    headers, conf, rest = _simple_ready_confirmation(api_client, seeded)
    if change == "close_restaurant":
        seeded.execute(update(Restaurant).where(Restaurant.id == rest.id).values(is_open=False))
        expected = {"RESTAURANT_CLOSED"}
    else:
        seeded.execute(update(Dish).where(Dish.id == conf["items"][0]["dish_id"]).values(available=False))
        expected = {"DISH_UNAVAILABLE"}
    seeded.commit()
    preview_again = api_client.post("/api/confirmations", headers=headers)
    assert preview_again.status_code == 422
    assert _code(preview_again) in expected
    resp = _place(api_client, headers, conf["confirmation_id"])
    assert resp.status_code in (409, 422)
    assert seeded.execute(select(func.count()).select_from(Order)).scalar_one() == 0


def test_user_isolation_for_confirmations_and_orders(api_client: TestClient, seeded: Session) -> None:
    owner_headers, conf, rest = _simple_ready_confirmation(api_client, seeded)
    attacker = _headers(api_client, city=rest.city)
    conf_id = conf["confirmation_id"]

    assert api_client.get(f"/api/confirmations/{conf_id}", headers=attacker).status_code == 404
    assert _confirm(api_client, attacker, conf_id).status_code == 404
    assert api_client.post(f"/api/confirmations/{conf_id}/cancel", headers=attacker).status_code == 404
    stolen = _place(api_client, attacker, conf_id)
    assert stolen.status_code == 404
    assert _code(stolen) == "CONFIRMATION_NOT_FOUND"

    order = _place(api_client, owner_headers, conf_id).json()
    assert api_client.get(f"/api/orders/{order['id']}", headers=attacker).status_code == 404
    cancel = api_client.post(f"/api/orders/{order['id']}/cancel", headers=attacker)
    assert cancel.status_code == 404
    assert api_client.get("/api/orders", headers=attacker).json()["items"] == []
    assert api_client.get("/api/cart", headers=attacker).json()["items"] == []
    assert api_client.get(f"/api/orders/{order['id']}", headers=owner_headers).json()["status"] == "placed"
    assert "cross_user_access_denied" in _audit_types(seeded, conf_id)


def test_cancel_confirmation_and_cancel_order(api_client: TestClient, seeded: Session) -> None:
    headers, conf, _rest = _simple_ready_confirmation(api_client, seeded)
    cancelled = api_client.post(f"/api/confirmations/{conf['confirmation_id']}/cancel", headers=headers)
    assert cancelled.status_code == 200
    assert _code(_place(api_client, headers, conf["confirmation_id"])) == "CONFIRMATION_INVALIDATED"
    assert "confirmation_cancelled" in _audit_types(seeded, conf["confirmation_id"])

    conf2 = _preview(api_client, headers)
    _confirm(api_client, headers, conf2["confirmation_id"])
    order = _place(api_client, headers, conf2["confirmation_id"]).json()
    first = api_client.post(f"/api/orders/{order['id']}/cancel", headers=headers)
    assert first.status_code == 200
    assert first.json()["status"] == "cancelled"
    again = api_client.post(f"/api/orders/{order['id']}/cancel", headers=headers)
    assert again.status_code == 409
    assert _code(again) == "ORDER_NOT_CANCELLABLE"
    assert "order_cancelled" in _audit_types(seeded, order["id"])
    assert api_client.post(f"/api/orders/{uuid.uuid4()}/cancel", headers=headers).status_code == 404


# ---------------------------------------------------------------------------
# PostgreSQL-only: real row locks and concurrent placement (SQLite cannot model these).
# ---------------------------------------------------------------------------

postgres_only = pytest.mark.skipif(not USE_POSTGRES, reason="requires TWIGGY_USE_POSTGRES=1 (real PostgreSQL)")


def _ready_conf_ids(api_client: TestClient, db: Session) -> tuple[uuid.UUID, uuid.UUID]:
    _unused_headers, conf, _rest = _simple_ready_confirmation(api_client, db)
    conf_id = uuid.UUID(conf["confirmation_id"])
    user_id = db.execute(select(OrderConfirmation.user_id).where(OrderConfirmation.id == conf_id)).scalar_one()
    return conf_id, user_id


@postgres_only
def test_pg_confirmation_fetch_takes_row_lock(api_client: TestClient, seeded: Session, db_engine: Engine) -> None:
    conf_id, user_id = _ready_conf_ids(api_client, seeded)
    factory = sessionmaker(bind=db_engine, expire_on_commit=False)
    holder, contender = factory(), factory()
    try:
        order_service._fetch_owned_confirmation(holder, holder.get(User, user_id), conf_id, for_update=True)
        contender.execute(text("SET LOCAL lock_timeout = '300ms'"))
        with pytest.raises(OperationalError, match="lock"):
            contender.execute(select(OrderConfirmation).where(OrderConfirmation.id == conf_id).with_for_update())
        contender.rollback()
        holder.rollback()
        contender.execute(text("SET LOCAL lock_timeout = '300ms'"))
        contender.execute(select(OrderConfirmation).where(OrderConfirmation.id == conf_id).with_for_update())
    finally:
        holder.close()
        contender.close()


def _race(db_engine: Engine, test_settings: Settings, user_id: uuid.UUID, conf_id: uuid.UUID, keys: list[str]) -> list:
    factory = sessionmaker(bind=db_engine, expire_on_commit=False)
    barrier = threading.Barrier(len(keys))
    results: list = [None] * len(keys)

    def worker(i: int) -> None:
        session = factory()
        try:
            user = session.get(User, user_id)
            barrier.wait()
            results[i] = order_service.place_order(
                session, user, test_settings, confirmation_id=conf_id, idempotency_key=keys[i], delivery_address=ADDRESS
            )
        except AppError as exc:
            results[i] = exc
        finally:
            session.close()

    threads = [threading.Thread(target=worker, args=(i,)) for i in range(len(keys))]
    for t in threads:
        t.start()
    for t in threads:
        t.join(timeout=30)
    return results


@postgres_only
def test_pg_concurrent_placement_with_different_keys_creates_one_order(
    api_client: TestClient, seeded: Session, db_engine: Engine, test_settings: Settings
) -> None:
    conf_id, user_id = _ready_conf_ids(api_client, seeded)
    results = _race(db_engine, test_settings, user_id, conf_id, [f"k-{i}" for i in range(6)])
    created = [r for r in results if isinstance(r, tuple) and r[1]]
    errors = [r for r in results if isinstance(r, AppError)]
    assert len(created) == 1
    assert len(errors) == 5
    assert {e.code for e in errors} == {"CONFIRMATION_ALREADY_USED"}
    seeded.expire_all()
    assert seeded.execute(select(func.count()).select_from(Order)).scalar_one() == 1


@postgres_only
def test_pg_concurrent_placement_with_same_key_replays_one_order(
    api_client: TestClient, seeded: Session, db_engine: Engine, test_settings: Settings
) -> None:
    conf_id, user_id = _ready_conf_ids(api_client, seeded)
    results = _race(db_engine, test_settings, user_id, conf_id, ["same"] * 6)
    assert all(isinstance(r, tuple) for r in results), results
    assert sum(1 for r in results if r[1]) == 1
    assert len({r[0].id for r in results}) == 1
    seeded.expire_all()
    assert seeded.execute(select(func.count()).select_from(Order)).scalar_one() == 1
