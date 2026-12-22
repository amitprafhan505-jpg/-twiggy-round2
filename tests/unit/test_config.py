"""Phase 1 unit tests for environment-driven configuration and secret enforcement."""

from __future__ import annotations

import secrets

import pytest
from pydantic import ValidationError

from app.config import Settings


def _strong_secret() -> str:
    return secrets.token_urlsafe(48)


def test_development_requires_explicit_jwt_secret() -> None:
    with pytest.raises(ValidationError, match="JWT_SECRET"):
        Settings(_env_file=None, app_env="development", jwt_secret=None)


def test_production_requires_explicit_jwt_secret() -> None:
    with pytest.raises(ValidationError, match="JWT_SECRET"):
        Settings(_env_file=None, app_env="production", jwt_secret="", enable_eval_token=False)


@pytest.mark.parametrize(
    "bad_secret",
    [
        "local-dev-only-change-me",
        "replace-with-a-long-random-secret",
        "changeme",
        "too-short-secret",
    ],
)
def test_disallowed_or_short_jwt_secrets_rejected(bad_secret: str) -> None:
    with pytest.raises(ValidationError, match="JWT_SECRET"):
        Settings(_env_file=None, app_env="development", jwt_secret=bad_secret)


def test_production_disallows_eval_token() -> None:
    with pytest.raises(ValidationError, match="ENABLE_EVAL_TOKEN"):
        Settings(
            _env_file=None,
            app_env="production",
            jwt_secret=_strong_secret(),
            enable_eval_token=True,
        )


def test_test_env_generates_strong_ephemeral_secret() -> None:
    cfg = Settings(_env_file=None, app_env="test", jwt_secret=None)
    assert cfg.jwt_secret is not None
    assert len(cfg.jwt_secret.encode("utf-8")) >= 32


def test_default_pricing_is_zero_tax_and_zero_delivery_fee() -> None:
    cfg = Settings(_env_file=None, app_env="test")
    assert cfg.tax_rate_bps == 0
    assert cfg.delivery_fee_paise == 0
    tax, fee, total = cfg.compute_order_totals(150_000)
    assert (tax, fee, total) == (0, 0, 150_000)


def test_configurable_tax_and_delivery_fee() -> None:
    cfg = Settings(_env_file=None, app_env="test", tax_rate_bps=500, delivery_fee_paise=4_000)
    tax, fee, total = cfg.compute_order_totals(100_000)
    assert tax == 5_000
    assert fee == 4_000
    assert total == 109_000
    # Empty subtotal carries zero delivery fee.
    assert cfg.compute_order_totals(0) == (0, 0, 0)


def test_high_value_threshold_is_strictly_above_2000_inr() -> None:
    cfg = Settings(_env_file=None, app_env="test")
    assert cfg.requires_high_value_confirm(199_999) is False
    assert cfg.requires_high_value_confirm(200_000) is False
    assert cfg.requires_high_value_confirm(200_001) is True


def test_mcp_http_path_must_start_with_slash() -> None:
    cfg = Settings(_env_file=None, app_env="test", mcp_http_path="/mcp")
    assert cfg.mcp_http_path == "/mcp"
    with pytest.raises(ValidationError, match="MCP_HTTP_PATH"):
        Settings(_env_file=None, app_env="test", mcp_http_path="mcp")
