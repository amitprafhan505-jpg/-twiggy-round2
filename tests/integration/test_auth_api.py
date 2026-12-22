"""Phase 2 API integration & security tests for registration, login, eval tokens, and isolation."""

from __future__ import annotations

import secrets
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path

from fastapi.testclient import TestClient
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.config import Settings
from app.core.security import create_access_token, decode_access_token
from app.db.models import Cart, OrderConfirmation, User
from app.db.seed import seed_database


def test_health_ready_and_security_headers(api_client: TestClient) -> None:
    health = api_client.get("/health")
    assert health.status_code == 200
    assert health.json() == {"status": "ok", "service": "twiggy-commerce-api"}
    assert health.headers["x-content-type-options"] == "nosniff"
    assert health.headers["x-frame-options"] == "DENY"

    ready = api_client.get("/ready")
    assert ready.status_code == 200
    assert ready.json() == {"status": "ready", "database": "connected"}


def test_register_stores_bcrypt_hash_and_returns_profile(api_client: TestClient, db_session: Session) -> None:
    resp = api_client.post(
        "/api/auth/register",
        json={
            "name": "Asha Patel",
            "email": "Asha@Example.COM ",
            "password": "SafePassword#99",
            "address": "42 Janpath Rd, Bhubaneswar",
            "diet": "jain",
            "allergens": ["Dairy", "peanuts"],
            "budget": 800,
            "city": "Bhubaneswar",
        },
    )
    assert resp.status_code == 201
    body = resp.json()
    assert "token" in body
    assert body["user"]["email"] == "asha@example.com"
    assert body["user"]["is_eval"] is False
    assert body["user"]["profile"] == {
        "address": "42 Janpath Rd, Bhubaneswar",
        "diet": "jain",
        "allergens": ["milk", "peanut"],
        "budget": 800,
        "city": "Bhubaneswar",
    }

    # Verify DB persisted bcrypt hash (not plaintext) and created an isolated cart.
    user_row = db_session.execute(select(User).where(User.email == "asha@example.com")).scalar_one()
    assert user_row.password_hash is not None
    assert user_row.password_hash.startswith("$2")
    assert "SafePassword#99" not in user_row.password_hash
    cart = db_session.execute(select(Cart).where(Cart.user_id == user_row.id)).scalar_one()
    assert cart.version == 1

    # Duplicate email (case-insensitive) is rejected with 409.
    dup = api_client.post(
        "/api/auth/register",
        json={"name": "Asha 2", "email": "asha@example.com", "password": "SafePassword#99"},
    )
    assert dup.status_code == 409
    assert dup.json()["error"]["code"] == "EMAIL_ALREADY_EXISTS"


def test_login_success_and_failure_cases(api_client: TestClient, db_session: Session) -> None:
    api_client.post(
        "/api/auth/register",
        json={"name": "Rohan", "email": "rohan@example.com", "password": "LoginPass!123"},
    )

    ok = api_client.post(
        "/api/auth/login",
        json={"email": "ROHAN@example.com", "password": "LoginPass!123"},
    )
    assert ok.status_code == 200
    token = ok.json()["token"]

    me = api_client.get("/api/me", headers={"Authorization": f"Bearer {token}"})
    assert me.status_code == 200
    assert me.json()["email"] == "rohan@example.com"

    wrong_pw = api_client.post("/api/auth/login", json={"email": "rohan@example.com", "password": "WrongPassword"})
    assert wrong_pw.status_code == 401
    assert wrong_pw.json()["error"]["code"] == "INVALID_CREDENTIALS"

    unknown_email = api_client.post(
        "/api/auth/login", json={"email": "missing@example.com", "password": "LoginPass!123"}
    )
    assert unknown_email.status_code == 401
    assert unknown_email.json()["error"]["code"] == "INVALID_CREDENTIALS"

    # Deactivated users cannot log in or use existing tokens.
    user_row = db_session.execute(select(User).where(User.email == "rohan@example.com")).scalar_one()
    user_row.is_active = False
    db_session.commit()

    inactive_login = api_client.post(
        "/api/auth/login", json={"email": "rohan@example.com", "password": "LoginPass!123"}
    )
    assert inactive_login.status_code == 401
    assert inactive_login.json()["error"]["code"] == "USER_INACTIVE"

    inactive_me = api_client.get("/api/me", headers={"Authorization": f"Bearer {token}"})
    assert inactive_me.status_code == 401
    assert inactive_me.json()["error"]["code"] == "USER_INACTIVE"


def test_eval_token_exact_contract_and_new_db_user_each_call(
    api_client: TestClient,
    db_session: Session,
    test_settings: Settings,
) -> None:
    payload = {
        "diet": "veg",
        "allergens": ["peanuts"],
        "city": "Bhubaneswar",
        "budget": 500,
    }
    r1 = api_client.post("/api/eval/token", json=payload)
    r2 = api_client.post("/api/eval/token", json=payload)
    assert r1.status_code == 200
    assert r2.status_code == 200

    # Strict exact response shape: ONLY {"token": "<jwt>"}.
    assert list(r1.json().keys()) == ["token"]
    assert list(r2.json().keys()) == ["token"]

    t1 = r1.json()["token"]
    t2 = r2.json()["token"]
    assert t1 != t2

    uid1 = decode_access_token(t1, test_settings).user_id
    uid2 = decode_access_token(t2, test_settings).user_id
    assert uid1 != uid2

    eval_count = db_session.execute(select(func.count()).select_from(User).where(User.is_eval.is_(True))).scalar_one()
    assert eval_count == 2

    me = api_client.get("/api/me", headers={"Authorization": f"Bearer {t1}"})
    assert me.status_code == 200
    assert me.json() == {
        "id": str(uid1),
        "name": "Eval User (veg)",
        "email": None,
        "is_eval": True,
        "profile": {
            "address": None,
            "diet": "veg",
            "allergens": ["peanut"],
            "budget": 500,
            "city": "Bhubaneswar",
        },
    }


def test_eval_token_accepts_unknown_city_and_validates_fields(api_client: TestClient) -> None:
    unknown_city = api_client.post(
        "/api/eval/token",
        json={"diet": "eggetarian", "allergens": [], "city": "AtlantisCity", "budget": 750},
    )
    assert unknown_city.status_code == 200
    token = unknown_city.json()["token"]
    me = api_client.get("/api/me", headers={"Authorization": f"Bearer {token}"})
    assert me.status_code == 200
    assert me.json()["profile"]["city"] == "AtlantisCity"

    bad_diet = api_client.post(
        "/api/eval/token",
        json={"diet": "vegan", "allergens": [], "city": "Delhi", "budget": 500},
    )
    assert bad_diet.status_code == 422

    empty_city = api_client.post(
        "/api/eval/token",
        json={"diet": "veg", "allergens": [], "city": "   ", "budget": 500},
    )
    assert empty_city.status_code == 422

    bad_budget = api_client.post(
        "/api/eval/token",
        json={"diet": "veg", "allergens": [], "city": "Delhi", "budget": 0},
    )
    assert bad_budget.status_code == 422


def test_eval_token_disabled_flag_blocks_issuance(db_engine) -> None:
    from sqlalchemy.orm import sessionmaker

    from app.db.session import get_db
    from app.main import create_app

    disabled_settings = Settings(
        _env_file=None,
        app_env="test",
        jwt_secret=secrets.token_urlsafe(48),
        enable_eval_token=False,
    )
    factory = sessionmaker(bind=db_engine, autoflush=False, autocommit=False, expire_on_commit=False)
    app = create_app(disabled_settings)

    def _override():
        s = factory()
        try:
            yield s
        finally:
            s.close()

    app.dependency_overrides[get_db] = _override
    with TestClient(app) as client:
        resp = client.post(
            "/api/eval/token",
            json={"diet": "veg", "allergens": [], "city": "Delhi", "budget": 500},
        )
        assert resp.status_code == 403
        assert resp.json()["error"]["code"] == "EVAL_TOKEN_DISABLED"


def test_me_rejects_missing_expired_invalid_revoked_and_deleted_user_tokens(
    api_client: TestClient,
    db_session: Session,
    test_settings: Settings,
) -> None:
    assert api_client.get("/api/me").status_code == 401
    assert api_client.get("/api/me", headers={"Authorization": "Bearer not-a-jwt"}).status_code == 401

    # Expired token
    expired_token, _jti, _exp = create_access_token(
        user_id=uuid.uuid4(),
        is_eval=True,
        settings=test_settings,
        expires_delta=timedelta(seconds=-5),
    )
    exp_resp = api_client.get("/api/me", headers={"Authorization": f"Bearer {expired_token}"})
    assert exp_resp.status_code == 401
    assert exp_resp.json()["error"]["code"] == "TOKEN_EXPIRED"

    # Valid signature but user does not exist in DB
    ghost_token, _jti, _exp = create_access_token(user_id=uuid.uuid4(), is_eval=True, settings=test_settings)
    ghost_resp = api_client.get("/api/me", headers={"Authorization": f"Bearer {ghost_token}"})
    assert ghost_resp.status_code == 401
    assert ghost_resp.json()["error"]["code"] == "USER_NOT_FOUND"

    # Wrong signature
    other_settings = Settings(_env_file=None, app_env="test", jwt_secret=secrets.token_urlsafe(48))
    wrong_sig_token, _jti, _exp = create_access_token(user_id=uuid.uuid4(), is_eval=True, settings=other_settings)
    sig_resp = api_client.get("/api/me", headers={"Authorization": f"Bearer {wrong_sig_token}"})
    assert sig_resp.status_code == 401
    assert sig_resp.json()["error"]["code"] == "INVALID_TOKEN"

    # Logout revokes an otherwise valid token immediately
    token = api_client.post(
        "/api/eval/token",
        json={"diet": "nonveg", "allergens": [], "city": "Kolkata", "budget": 1000},
    ).json()["token"]
    logout = api_client.post("/api/auth/logout", headers={"Authorization": f"Bearer {token}"})
    assert logout.status_code == 200
    assert logout.json() == {"revoked": True}

    after_logout = api_client.get("/api/me", headers={"Authorization": f"Bearer {token}"})
    assert after_logout.status_code == 401
    assert after_logout.json()["error"]["code"] == "TOKEN_REVOKED"

    # Deleting user row invalidates an unrevoked token immediately
    token2 = api_client.post(
        "/api/eval/token",
        json={"diet": "veg", "allergens": [], "city": "Delhi", "budget": 600},
    ).json()["token"]
    uid2 = decode_access_token(token2, test_settings).user_id
    user2 = db_session.get(User, uid2)
    assert user2 is not None
    db_session.delete(user2)
    db_session.commit()

    after_delete = api_client.get("/api/me", headers={"Authorization": f"Bearer {token2}"})
    assert after_delete.status_code == 401
    assert after_delete.json()["error"]["code"] == "USER_NOT_FOUND"


def test_user_profile_isolation_and_confirmation_invalidation_on_safety_change(
    api_client: TestClient,
    db_session: Session,
    data_dir: Path,
) -> None:
    seed_database(db_session, data_dir=data_dir, log_audit=False)
    db_session.commit()

    user_a = api_client.post(
        "/api/auth/register",
        json={
            "name": "User A",
            "email": "usera@example.com",
            "password": "PasswordA!123",
            "diet": "veg",
            "allergens": ["milk"],
            "budget": 600,
            "city": "Bhubaneswar",
        },
    ).json()
    user_b = api_client.post(
        "/api/auth/register",
        json={
            "name": "User B",
            "email": "userb@example.com",
            "password": "PasswordB!123",
            "diet": "nonveg",
            "allergens": ["shellfish"],
            "budget": 1500,
            "city": "Kolkata",
        },
    ).json()

    headers_a = {"Authorization": f"Bearer {user_a['token']}"}
    headers_b = {"Authorization": f"Bearer {user_b['token']}"}

    # Attempting to pass User B's ID as query param or path MUST NOT expose User B's profile.
    spoof_query = api_client.get(f"/api/me?user_id={user_b['user']['id']}", headers=headers_a)
    assert spoof_query.status_code == 200
    assert spoof_query.json()["id"] == user_a["user"]["id"]
    assert spoof_query.json()["email"] == "usera@example.com"

    assert api_client.get(f"/api/users/{user_b['user']['id']}", headers=headers_a).status_code == 404

    # Seed an active confirmation for User A, then tighten User A's diet -> must auto-cancel confirmation.
    cart_a = db_session.execute(select(Cart).where(Cart.user_id == uuid.UUID(user_a["user"]["id"]))).scalar_one()
    now = datetime.now(timezone.utc)
    conf_a = OrderConfirmation(
        user_id=uuid.UUID(user_a["user"]["id"]),
        cart_id=cart_a.id,
        restaurant_id=1,
        cart_version=1,
        profile_fingerprint="b" * 64,
        snapshot_hash="a" * 64,
        items_snapshot=[{"dish_id": 2, "qty": 1, "unit_price_paise": 20_600}],
        subtotal_paise=20_600,
        tax_paise=0,
        delivery_fee_paise=0,
        total_paise=20_600,
        requires_high_value_confirm=False,
        status="ready",
        primary_confirmed_at=now,
        created_at=now,
        expires_at=now + timedelta(minutes=5),
    )
    db_session.add(conf_a)
    db_session.commit()

    patched = api_client.patch(
        "/api/me/profile",
        headers=headers_a,
        json={"diet": "jain", "allergens": ["milk", "gluten"], "address": "10 Station Rd"},
    )
    assert patched.status_code == 200
    assert patched.json()["profile"]["diet"] == "jain"
    assert patched.json()["profile"]["allergens"] == ["gluten", "milk"]
    assert patched.json()["profile"]["address"] == "10 Station Rd"

    db_session.expire_all()
    assert db_session.get(OrderConfirmation, conf_a.id).status == "cancelled"

    # User B remains completely untouched.
    me_b = api_client.get("/api/me", headers=headers_b)
    assert me_b.status_code == 200
    assert me_b.json()["profile"]["diet"] == "nonveg"
    assert me_b.json()["profile"]["allergens"] == ["shellfish"]
    assert me_b.json()["profile"]["city"] == "Kolkata"
