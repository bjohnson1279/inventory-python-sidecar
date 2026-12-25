import json

from app.lambda_handler import handler


def _apigw_v2_event(method: str, path: str, headers: dict | None = None, body: str | None = None) -> dict:
    return {
        "version": "2.0",
        "routeKey": f"{method} {path}",
        "rawPath": path,
        "rawQueryString": "",
        "headers": headers or {},
        "requestContext": {
            "accountId": "123456789012",
            "apiId": "sidecar-test",
            "domainName": "sidecar.execute-api.us-east-1.amazonaws.com",
            "domainPrefix": "sidecar",
            "http": {
                "method": method,
                "path": path,
                "protocol": "HTTP/1.1",
                "sourceIp": "127.0.0.1",
                "userAgent": "pytest",
            },
            "requestId": "req-sidecar-1",
            "routeKey": f"{method} {path}",
            "stage": "$default",
            "time": "24/Dec/2026:00:00:00 +0000",
            "timeEpoch": 1798070400000,
        },
        "body": body,
        "isBase64Encoded": False,
    }


def test_lambda_health_endpoint_returns_200_with_security_headers(monkeypatch):
    monkeypatch.setenv("DISABLE_IN_MEMORY_RATE_LIMIT", "true")
    response = handler(_apigw_v2_event("GET", "/health"), {})
    assert response["statusCode"] == 200
    payload = json.loads(response["body"])
    assert payload["status"] in ("ok", "healthy")
    headers = {k.lower(): v for k, v in response["headers"].items()}
    assert headers["x-content-type-options"] == "nosniff"


def test_lambda_rejects_missing_api_key_on_protected_route(monkeypatch):
    monkeypatch.setenv("INVENTORY_API_KEY", "lambda-secret")
    monkeypatch.setenv("DISABLE_IN_MEMORY_RATE_LIMIT", "true")
    response = handler(_apigw_v2_event("POST", "/anomaly-detect", body="{}"), {})
    assert response["statusCode"] == 403
