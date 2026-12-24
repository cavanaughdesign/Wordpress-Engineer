import asyncio
import os
import sys
import pytest

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
WEB_DIR = os.path.join(REPO_ROOT, "web")
if REPO_ROOT not in sys.path:
    sys.path.insert(0, REPO_ROOT)
if WEB_DIR not in sys.path:
    sys.path.insert(0, WEB_DIR)

import main
import web.app as web_app
from tools.seed_wp_updates import seed_database


@pytest.fixture
def client():
    web_app.app.config["TESTING"] = True
    with web_app.app.test_client() as test_client:
        yield test_client


class TestWordPressUpdates:
    def test_releases_endpoint_returns_wp_7_2(self, client):
        resp = client.get("/api/wordpress/releases")
        assert resp.status_code == 200
        data = resp.get_json()
        assert data["status"] == "success"
        assert data["latest_version"] == "7.2"
        versions = {r["version"] for r in data["releases"]}
        assert {"6.7", "6.8", "6.9", "7.0", "7.1", "7.2"}.issubset(versions)

    def test_status_exposes_wp_target_version(self, client):
        resp = client.get("/api/status")
        assert resp.status_code == 200
        assert resp.get_json()["wordpress_target"] == "7.2"

    def test_validate_wordpress_code_flags_emotion_and_iframe_and_secrets(self):
        js_code = "import styled from '@emotion/styled'; const d = window.top.document;"
        res = main.validate_wordpress_code(js_code)
        assert "Emotion" in res
        assert "iframed" in res

        php_secret = "<?php $api_key = 'sk_live_1234567890abcdef'; ?>"
        res_secret = main.validate_wordpress_code(php_secret)
        assert "Secrets API" in res_secret

    def test_scaffold_wp_api_feature_generates_expected_files(self, tmp_path):
        abilities = main.scaffold_wp_api_feature(
            "abilities_api", "my-plugin", "sync-posts", str(tmp_path / "abilities")
        )
        assert abilities["status"] == "success"
        assert "wp_register_ability" in next(iter(abilities["files"].values()))
        assert len(abilities["written_files"]) == 1

        interactivity = main.scaffold_wp_api_feature(
            "interactivity_block", "my-plugin", "toggle-card"
        )
        assert set(interactivity["files"].keys()) == {"block.json", "render.php", "view.js"}
        assert "data-wp-interactive" in interactivity["files"]["render.php"]

    def test_seed_database_is_idempotent(self, tmp_path):
        db_path = str(tmp_path / "test_wp_knowledge.db")
        first = asyncio.run(seed_database(db_path))
        assert first["documents_added"] == 6
        assert first["snippets_added"] == 5

        second = asyncio.run(seed_database(db_path))
        assert second["documents_added"] == 0
        assert second["snippets_added"] == 0
