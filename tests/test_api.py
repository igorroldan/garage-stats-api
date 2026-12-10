"""Endpoint tests: status codes, response shape, filters, ordering, Query limits and 503."""

import pytest
from fastapi.testclient import TestClient

from job.build_obt import K_ANONYMITY_MIN

STATS_ENDPOINTS = ["/stats/makes", "/stats/models", "/stats/recurrences"]


def assert_envelope(body: dict) -> None:
    """Every /stats/* response has updated_at (UTC), count and data."""
    assert set(body) == {"updated_at", "count", "data"}
    assert body["updated_at"].endswith("Z")
    assert body["count"] == len(body["data"])


# --- /health ---------------------------------------------------------------


def test_health_with_dataset(client: TestClient) -> None:
    response = client.get("/health")
    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "ok"
    assert body["dataset_available"] is True
    assert body["updated_at"].endswith("Z")


def test_health_without_dataset_is_still_200(client_without_dataset: TestClient) -> None:
    response = client_without_dataset.get("/health")
    assert response.status_code == 200
    assert response.json() == {"status": "ok", "dataset_available": False, "updated_at": None}


# --- 503 without Parquet -----------------------------------------------------


@pytest.mark.parametrize("endpoint", STATS_ENDPOINTS)
def test_stats_return_503_without_dataset(client_without_dataset: TestClient, endpoint: str) -> None:
    response = client_without_dataset.get(endpoint)
    assert response.status_code == 503
    assert "Dataset not available yet" in response.json()["detail"]


# --- /stats/makes ------------------------------------------------------------


def test_makes_default_limit_and_order(client: TestClient) -> None:
    response = client.get("/stats/makes")
    assert response.status_code == 200
    body = response.json()
    assert_envelope(body)
    assert 0 < body["count"] <= 10
    totals = [row["total_occurrences"] for row in body["data"]]
    assert totals == sorted(totals, reverse=True)
    assert set(body["data"][0]) == {"make", "total_occurrences", "avg_ticket_amount"}


def test_makes_respects_limit(client: TestClient) -> None:
    assert client.get("/stats/makes", params={"limit": 3}).json()["count"] == 3


# --- /stats/models -----------------------------------------------------------


def test_models_filters_are_case_insensitive(client: TestClient) -> None:
    body = client.get("/stats/models", params={"make": "TOYOTA", "issue_category": "Brakes"}).json()
    assert_envelope(body)
    assert body["count"] > 0
    assert {row["make"] for row in body["data"]} == {"Toyota"}


def test_models_order(client: TestClient) -> None:
    data = client.get("/stats/models").json()["data"]
    totals = [row["total_occurrences"] for row in data]
    assert totals == sorted(totals, reverse=True)


@pytest.mark.parametrize("make", ["nosuchmake", "x' OR '1'='1"])
def test_models_unknown_or_malicious_filter_returns_empty(client: TestClient, make: str) -> None:
    response = client.get("/stats/models", params={"make": make})
    assert response.status_code == 200
    assert response.json()["count"] == 0


# --- /stats/recurrences ------------------------------------------------------


def test_recurrences_order_and_default_min_occurrences(client: TestClient) -> None:
    body = client.get("/stats/recurrences").json()
    assert_envelope(body)
    rates = [row["recurrence_rate_pct"] for row in body["data"]]
    assert rates == sorted(rates, reverse=True)
    assert all(row["total_occurrences"] >= 5 for row in body["data"])


def test_recurrences_filters(client: TestClient) -> None:
    params = {"make": "ford", "issue_category": "ROUTINE_SERVICE", "min_occurrences": 10}
    data = client.get("/stats/recurrences", params=params).json()["data"]
    assert data
    for row in data:
        assert row["make"] == "Ford"
        assert row["issue_category"] == "routine_service"
        assert row["total_occurrences"] >= 10


# --- Query validation (422) --------------------------------------------------


@pytest.mark.parametrize(
    ("endpoint", "params"),
    [
        ("/stats/makes", {"limit": 0}),
        ("/stats/makes", {"limit": 51}),
        ("/stats/models", {"limit": 0}),
        ("/stats/models", {"limit": 101}),
        ("/stats/models", {"make": ""}),
        ("/stats/models", {"make": "x" * 51}),
        ("/stats/recurrences", {"limit": 101}),
        ("/stats/recurrences", {"min_occurrences": K_ANONYMITY_MIN - 1}),
        ("/stats/recurrences", {"limit": "abc"}),
    ],
)
def test_invalid_query_params_return_422(client: TestClient, endpoint: str, params: dict) -> None:
    assert client.get(endpoint, params=params).status_code == 422


@pytest.mark.parametrize(
    ("endpoint", "params"),
    [
        ("/stats/makes", {"limit": 50}),
        ("/stats/models", {"limit": 100}),
        ("/stats/recurrences", {"min_occurrences": K_ANONYMITY_MIN, "limit": 1}),
    ],
)
def test_query_param_bounds_are_accepted(client: TestClient, endpoint: str, params: dict) -> None:
    assert client.get(endpoint, params=params).status_code == 200
