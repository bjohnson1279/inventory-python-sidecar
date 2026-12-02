import asyncio
import os
from types import SimpleNamespace
from unittest.mock import patch
import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient

os.environ.setdefault("INVENTORY_API_KEY", "test_key")

from app.main import app, RateLimitMiddleware, get_api_key

client = TestClient(app, headers={"X-API-Key": os.environ["INVENTORY_API_KEY"]})


def test_rate_limit_middleware_sliding_window_and_stale_cleanup():
    asyncio.run(_rate_limit_middleware_scenario())


async def _rate_limit_middleware_scenario():
    async def dummy_app(scope, receive, send):
        return None

    mw = RateLimitMiddleware(dummy_app, requests=2, window=10)
    req_a = SimpleNamespace(client=SimpleNamespace(host="10.0.0.1"))
    req_b = SimpleNamespace(client=SimpleNamespace(host="10.0.0.2"))

    async def call_next(req):
        return SimpleNamespace(status_code=200)

    with patch("app.main.time.time", return_value=100.0):
        mw.last_cleanup = 100.0
        assert (await mw.dispatch(req_a, call_next)).status_code == 200
        assert (await mw.dispatch(req_a, call_next)).status_code == 200
        # 3rd request within window hits 429
        assert (await mw.dispatch(req_a, call_next)).status_code == 429

    # Advance past window for req_a without triggering global cleanup (window=10, last_cleanup=105)
    mw.last_cleanup = 105.0
    with patch("app.main.time.time", return_value=111.0):
        # Triggers per-client sliding window trim (lines 47, 49)
        assert (await mw.dispatch(req_a, call_next)).status_code == 200

    # Advance past global cleanup window -> removes stale req_a, keeps active req_b
    mw.clients["10.0.0.2"] = [125.0]
    with patch("app.main.time.time", return_value=130.0):
        assert (await mw.dispatch(req_b, call_next)).status_code == 200
        assert "10.0.0.1" not in mw.clients
        assert "10.0.0.2" in mw.clients


def test_get_api_key_missing_config_returns_500(monkeypatch):
    monkeypatch.delenv("INVENTORY_API_KEY", raising=False)
    monkeypatch.delenv("APP_ENV", raising=False)
    monkeypatch.delenv("PYTEST_CURRENT_TEST", raising=False)
    req = SimpleNamespace(url=SimpleNamespace(path="/optimize"))
    with pytest.raises(HTTPException) as exc:
        asyncio.run(get_api_key(req, api_key_header="anything"))
    assert exc.value.status_code == 500


def test_slotting_optimize_compact_iso_date_fallback():
    # Compact ISO date where date[:10] ('20261001T1') fails fromisoformat, hitting lines 196-201
    res = client.post(
        "/optimize",
        json={
            "locations": [
                {"id": "LOC-NEAR", "grid_x": 1, "grid_y": 1, "grid_z": 0},
                {"id": "LOC-FAR", "grid_x": 50, "grid_y": 50, "grid_z": 0},
            ],
            "inventory": [
                {"sku": "SKU-SLOW", "location_id": "LOC-NEAR"},
                {"sku": "SKU-FAST", "location_id": "LOC-FAR"},
            ],
            "dispatches": [
                {"sku": "SKU-FAST", "location_id": "LOC-FAR", "quantity": 200, "date": "20261001T120000"},
                {"sku": "SKU-SLOW", "location_id": "LOC-NEAR", "quantity": 1, "date": "20261001T120000Z"},
            ],
        },
    )
    assert res.status_code == 200
    assert len(res.json()) == 1
    assert res.json()[0]["sku"] == "SKU-FAST"


def test_anomaly_detector_single_count_zero_std_and_date_only_fallback():
    res = client.post(
        "/anomaly-detect",
        json={
            "ledger_entries": [
                {
                    "sku": "SKU-D",
                    "location_id": "LOC-1",
                    "quantity": -5,
                    "reason": "adjustment",
                    "actor_id": "actor-d",
                    # Date-only string fails int(occurred_at[11:13]) and falls back to fromisoformat (lines 234-235)
                    "occurred_at": "2026-10-01",
                }
            ],
            "cycle_counts": [
                # Single count at LOC-SINGLE -> len(data) == 1 (branch 197->196)
                {
                    "sku": "SKU-1",
                    "location_id": "LOC-SINGLE",
                    "expected_quantity": 10,
                    "counted_quantity": 10,
                    "counted_at": "2026-10-01T10:00:00Z",
                    "actor_id": "a1",
                },
                # Two identical counts at LOC-ZERO-STD -> std_ratio == 0 (branch 202->196)
                {
                    "sku": "SKU-2",
                    "location_id": "LOC-ZERO-STD",
                    "expected_quantity": 10,
                    "counted_quantity": 10,
                    "counted_at": "2026-10-01T10:00:00Z",
                    "actor_id": "a1",
                },
                {
                    "sku": "SKU-3",
                    "location_id": "LOC-ZERO-STD",
                    "expected_quantity": 20,
                    "counted_quantity": 20,
                    "counted_at": "2026-10-01T10:00:00Z",
                    "actor_id": "a2",
                },
            ],
            "scan_events": [],
        },
    )
    assert res.status_code == 200
    assert res.json()["alerts"] == []


def test_rebalance_optimizer_multiple_surpluses_unknown_warehouse_and_zero_needed_qty():
    res = client.post(
        "/rebalance-optimize",
        json={
            "warehouses": [
                {"id": "WH-S1", "name": "Surplus 1"},
                {"id": "WH-S2", "name": "Surplus 2"},
                {"id": "WH-D1", "name": "Deficit 1"},
                {"id": "WH-D2", "name": "Deficit Tiny"},
            ],
            "stock_levels": [
                # Two surplus warehouses for SKU-M -> hits branch 155->157 and 2nd candidate exhausted (line 248)
                {"warehouse_id": "WH-S1", "sku": "SKU-M", "on_hand": 500, "allocated": 0, "safety_stock": 0},
                {"warehouse_id": "WH-S2", "sku": "SKU-M", "on_hand": 500, "allocated": 0, "safety_stock": 0},
                {"warehouse_id": "WH-D1", "sku": "SKU-M", "on_hand": 0, "allocated": 0, "safety_stock": 0},
                # Tiny velocity deficit where needed_qty == int(10 * 0.01) == 0 -> hits line 185
                {"warehouse_id": "WH-D2", "sku": "SKU-M", "on_hand": 0, "allocated": 0, "safety_stock": 0},
                # Unknown warehouse_id not in req.warehouses -> hits branch 165->140
                {"warehouse_id": "WH-UNKNOWN", "sku": "SKU-M", "on_hand": 100, "allocated": 0, "safety_stock": 0},
            ],
            "demand_forecasts": [
                {"warehouse_id": "WH-S1", "sku": "SKU-M", "daily_velocity_30d": 5.0},
                {"warehouse_id": "WH-S2", "sku": "SKU-M", "daily_velocity_30d": 5.0},
                {"warehouse_id": "WH-D1", "sku": "SKU-M", "daily_velocity_30d": 2.0},
                {"warehouse_id": "WH-D2", "sku": "SKU-M", "daily_velocity_30d": 0.0},
                {"warehouse_id": "WH-UNKNOWN", "sku": "SKU-M", "daily_velocity_30d": 1.0},
            ],
            "lead_times": [],
            "shipping_costs": [],
            "constraints": {
                "target_days_of_cover": 10,
                "min_transfer_quantity": 5,
                "max_transfers_per_run": 10,
            },
        },
    )
    assert res.status_code == 200
    body = res.json()
    # WH-D1 needs 20 units; satisfied by a single surplus source, second candidate skipped at line 248
    assert len(body["recommendations"]) == 1
    assert body["recommendations"][0]["quantity"] == 28
