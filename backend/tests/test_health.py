"""
Phase 1 — Health endpoint tests.
Verifies:
  1. GET /api/health returns 200 and correct schema
  2. Database connectivity via SELECT 1
  3. Response fields match configuration
"""


class TestHealthEndpoint:
    """Validate GET /api/health with live DB heartbeat."""

    def test_health_returns_200(self, client):
        response = client.get("/api/health")
        assert response.status_code == 200

    def test_health_response_schema(self, client):
        response = client.get("/api/health")
        data = response.json()

        # Required fields
        assert "status" in data
        assert "app_name" in data
        assert "app_version" in data
        assert "environment" in data
        assert "database_connected" in data
        assert "database_dialect" in data
        assert "database_latency_ms" in data
        assert "server_time" in data
        assert "company" in data
        assert "state_code" in data

    def test_health_database_connected(self, client):
        response = client.get("/api/health")
        data = response.json()
        assert data["database_connected"] is True
        assert data["status"] == "healthy"

    def test_health_latency_is_numeric(self, client):
        response = client.get("/api/health")
        data = response.json()
        assert isinstance(data["database_latency_ms"], (int, float))
        assert data["database_latency_ms"] >= 0

    def test_health_app_identity(self, client):
        response = client.get("/api/health")
        data = response.json()
        assert data["app_name"] == "FactoryFlow ERP"
        assert data["state_code"] == "TN"
        assert data["company"] == "FactoryFlow Snacks Private Limited"

    def test_root_endpoint(self, client):
        response = client.get("/")
        assert response.status_code == 200
        data = response.json()
        assert data["health"] == "/api/health"
        assert data["docs"] == "/docs"
