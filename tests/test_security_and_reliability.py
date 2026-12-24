import os
import sys
import pytest

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
WEB_DIR = os.path.join(REPO_ROOT, "web")
if REPO_ROOT not in sys.path:
    sys.path.insert(0, REPO_ROOT)
if WEB_DIR not in sys.path:
    sys.path.insert(0, WEB_DIR)

import web.app as web_app


@pytest.fixture
def client():
    web_app.app.config["TESTING"] = True
    with web_app.app.test_client() as test_client:
        yield test_client


class TestSecurityAndReliability:
    def test_safe_path_join_allows_nested_path(self, tmp_path):
        nested = web_app.safe_path_join(str(tmp_path), "subdir", "file.txt")
        assert nested.startswith(str(tmp_path))

    def test_safe_path_join_blocks_traversal(self, tmp_path):
        with pytest.raises(ValueError):
            web_app.safe_path_join(str(tmp_path), "..", "outside.txt")

    def test_safe_path_join_blocks_sibling_prefix_bypass(self, tmp_path):
        base = tmp_path / "project"
        base.mkdir()
        with pytest.raises(ValueError):
            web_app.safe_path_join(str(base), "..", "project-evil", "secret.txt")

    def test_safe_path_join_blocks_null_byte(self, tmp_path):
        with pytest.raises(ValueError):
            web_app.safe_path_join(str(tmp_path), "file\x00.txt")

    def test_terminal_execute_blocks_shell_injection(self, client):
        resp = client.post(
            "/api/terminal/execute",
            json={"command": "python --version & echo pwned"},
        )
        assert resp.status_code == 400
        data = resp.get_json()
        assert data["status"] == "error"

    def test_terminal_execute_blocks_disallowed_command(self, client):
        resp = client.post(
            "/api/terminal/execute",
            json={"command": "rm -rf /"},
        )
        assert resp.status_code == 403

    def test_analytics_stats_does_not_raise_name_error(self, client):
        resp = client.get("/api/analytics/stats")
        assert resp.status_code == 200
        data = resp.get_json()
        assert data["status"] == "success"
        assert "lines_of_code" in data["stats"]
        assert "activity" in data["stats"]

    def test_health_and_ready_endpoints(self, client):
        health_resp = client.get("/health")
        assert health_resp.status_code == 200
        assert health_resp.get_json()["status"] == "ok"

        ready_resp = client.get("/ready")
        assert ready_resp.status_code == 200
        assert ready_resp.get_json()["status"] == "ready"
        assert "subsystems" in ready_resp.get_json()

    def test_security_headers_present(self, client):
        resp = client.get("/health")
        assert resp.headers.get("X-Content-Type-Options") == "nosniff"
        assert resp.headers.get("X-Frame-Options") == "DENY"
        assert resp.headers.get("Referrer-Policy") == "strict-origin-when-cross-origin"
