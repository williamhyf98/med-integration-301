from __future__ import annotations

import importlib
import json
import os
import stat
import sys
import tempfile
import threading
import unittest
from concurrent.futures import ThreadPoolExecutor
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any, Dict
from unittest.mock import patch


BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from runtime_model_registry import (  # noqa: E402
    ModelConfigValidationError,
    RuntimeModelRegistry,
    validate_model_config,
)


def model_payload(name: str = "runtime-model", api_key: str = "secret-token") -> Dict[str, Any]:
    return {
        "name": name,
        "display_name": f"{name} display",
        "api_base": "http://127.0.0.1:18000",
        "model_id": f"{name}-id",
        "api_key": api_key,
        "supports_think": True,
        "default_think": False,
        "recommended_params_instruct": {
            "temperature": 0,
            "top_p": 0.8,
            "top_k": 20,
            "min_p": 0,
            "presence_penalty": 1.5,
            "frequency_penalty": 0,
            "repetition_penalty": 1,
        },
        "recommended_params_think": {
            "temperature": 1,
            "top_p": 0.95,
            "top_k": 20,
            "min_p": 0,
            "presence_penalty": 1.5,
            "frequency_penalty": 0,
            "repetition_penalty": 1,
        },
        "recommended_max_tokens": 4096,
        "recommended_max_tokens_think": 8192,
        "benchmark_max_tokens": 16384,
    }


def public_model_payload(
    display_name: str = "Runtime Model",
    api_key: str = "secret-token",
    model_id: str = "provider/模型-中文",
) -> Dict[str, Any]:
    payload = model_payload("server-generated-placeholder", api_key)
    payload.pop("name")
    payload["display_name"] = display_name
    payload["model_id"] = model_id
    return payload


class RuntimeModelRegistryTests(unittest.TestCase):
    def test_atomic_mode_0600_secret_persistence_and_restart(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            registry_file = Path(temp_dir) / "registry.json"
            registry = RuntimeModelRegistry(registry_file)
            registry.create(model_payload())

            self.assertEqual(
                stat.S_IMODE(registry_file.stat().st_mode),
                0o600,
            )
            persisted = json.loads(registry_file.read_text(encoding="utf-8"))
            self.assertEqual(persisted["models"][0]["api_key"], "secret-token")
            self.assertEqual(list(Path(temp_dir).glob("*.tmp")), [])

            restarted = RuntimeModelRegistry(registry_file)
            self.assertEqual(
                restarted.get("runtime-model")["api_key"],
                "secret-token",
            )

    def test_corrupt_file_is_ignored(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            registry_file = Path(temp_dir) / "registry.json"
            registry_file.write_text("{not-json", encoding="utf-8")

            registry = RuntimeModelRegistry(registry_file)

            self.assertEqual(registry.snapshot(), {})

    def test_concurrent_creates_keep_valid_json(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            registry_file = Path(temp_dir) / "registry.json"
            registry = RuntimeModelRegistry(registry_file)

            def create(index: int) -> None:
                registry.create(model_payload(f"model-{index}", f"key-{index}"))

            with ThreadPoolExecutor(max_workers=8) as executor:
                list(executor.map(create, range(20)))

            self.assertEqual(len(registry.snapshot()), 20)
            persisted = json.loads(registry_file.read_text(encoding="utf-8"))
            self.assertEqual(len(persisted["models"]), 20)
            self.assertEqual(list(Path(temp_dir).glob("*.tmp")), [])

    def test_validation_rejects_unknown_and_unsafe_values(self) -> None:
        unsafe = model_payload("../unsafe")
        with self.assertRaises(ModelConfigValidationError):
            validate_model_config(unsafe)

        extra = model_payload()
        extra["unexpected"] = True
        with self.assertRaises(ModelConfigValidationError):
            validate_model_config(extra)

        invalid_url = model_payload()
        invalid_url["api_base"] = "file:///tmp/model"
        with self.assertRaises(ModelConfigValidationError):
            validate_model_config(invalid_url)

        invalid_sampling = model_payload()
        invalid_sampling["recommended_params_instruct"]["temperature"] = 3
        with self.assertRaises(ModelConfigValidationError):
            validate_model_config(invalid_sampling)


class _ModelsHandler(BaseHTTPRequestHandler):
    authorization = None
    request_path = None

    def do_GET(self) -> None:  # noqa: N802
        type(self).authorization = self.headers.get("Authorization")
        type(self).request_path = self.path
        body = json.dumps(
            {"data": [{"id": "remote-model-id"}, {"id": "other-model"}]}
        ).encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, format: str, *args: Any) -> None:
        return


class ModelConfigApiTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        try:
            from fastapi.testclient import TestClient
        except ImportError as exc:
            raise unittest.SkipTest(f"FastAPI test dependencies unavailable: {exc}")

        cls._env_names = (
            "DB_FILE",
            "DEMO_SKIP_MODEL_STARTUP",
            "DIALOGUE_MODEL_REGISTRY_FILE",
        )
        cls._previous_env = {name: os.environ.get(name) for name in cls._env_names}
        cls._class_temp = tempfile.TemporaryDirectory()
        os.environ["DB_FILE"] = str(Path(cls._class_temp.name) / "history.db")
        os.environ["DEMO_SKIP_MODEL_STARTUP"] = "1"
        os.environ["DIALOGUE_MODEL_REGISTRY_FILE"] = str(
            Path(cls._class_temp.name) / "initial-registry.json"
        )
        cls.module = importlib.import_module("serve_vllm")
        cls._original_registry = cls.module.RUNTIME_MODEL_REGISTRY
        cls._original_default = cls.module.DEMO_DEFAULT_MODEL
        with cls.module._status_lock:
            cls._original_status = dict(cls.module._backend_status)
        cls.client = TestClient(cls.module.app)

    @classmethod
    def tearDownClass(cls) -> None:
        cls.client.close()
        cls.module.RUNTIME_MODEL_REGISTRY = cls._original_registry
        cls.module.DEMO_DEFAULT_MODEL = cls._original_default
        cls.module._refresh_model_registry_state()
        with cls.module._status_lock:
            cls.module._backend_status.clear()
            cls.module._backend_status.update(cls._original_status)
        for name, value in cls._previous_env.items():
            if value is None:
                os.environ.pop(name, None)
            else:
                os.environ[name] = value
        cls._class_temp.cleanup()

    def setUp(self) -> None:
        self._temp = tempfile.TemporaryDirectory()
        self.registry_file = Path(self._temp.name) / "registry.json"
        self.module.RUNTIME_MODEL_REGISTRY = RuntimeModelRegistry(self.registry_file)
        self.module.DEMO_DEFAULT_MODEL = next(iter(self.module.BUILTIN_MODELS))
        self.module._refresh_model_registry_state()
        with self.module._status_lock:
            self.module._backend_status.update(
                {"current_model": None, "loading": False, "error": None}
            )

    def tearDown(self) -> None:
        self._temp.cleanup()

    def test_crud_secret_redaction_and_restart_reload(self) -> None:
        payload = public_model_payload()
        created = self.client.post("/model-configs", json=payload)
        self.assertEqual(created.status_code, 200, created.text)
        created_body = created.json()
        internal_id = created_body["internal_id"]
        self.assertEqual(created_body["name"], internal_id)
        self.assertRegex(internal_id, r"^runtime-runtime-model-[0-9a-f]{12}$")
        self.assertEqual(created_body["source"], "runtime")
        self.assertEqual(created_body["api_base"], "http://127.0.0.1:18000/v1")
        self.assertNotIn("secret-token", created.text)
        self.assertNotIn('"api_key"', created.text)

        listing = self.client.get("/model-configs")
        self.assertEqual(listing.status_code, 200)
        self.assertEqual(listing.json()["registry_persistence"], "file")
        self.assertTrue(listing.json()["registry_file_configured"])
        self.assertNotIn("secret-token", listing.text)
        listed = next(
            item
            for item in listing.json()["models"]
            if item["internal_id"] == internal_id
        )
        self.assertEqual(listed["name"], listed["internal_id"])
        chat_models = self.client.get("/models").json()["models"]
        chat_model = next(
            item for item in chat_models if item["name"] == internal_id
        )
        self.assertEqual(chat_model["display_name"], "Runtime Model")

        preserved = self.client.put(
            f"/model-configs/{internal_id}",
            json={"display_name": "updated display", "api_key": ""},
        )
        self.assertEqual(preserved.status_code, 200, preserved.text)
        self.assertTrue(preserved.json()["api_key_configured"])
        self.assertEqual(
            self.module.RUNTIME_MODEL_REGISTRY.get(internal_id)["api_key"],
            "secret-token",
        )

        restarted_registry = RuntimeModelRegistry(self.registry_file)
        self.assertEqual(
            restarted_registry.get(internal_id)["name"],
            internal_id,
        )
        self.module.RUNTIME_MODEL_REGISTRY = restarted_registry
        self.module._refresh_model_registry_state()
        reloaded = self.client.get("/model-configs").json()["models"]
        self.assertEqual(
            next(item for item in reloaded if item["internal_id"] == internal_id)[
                "display_name"
            ],
            "updated display",
        )

        cleared = self.client.put(
            f"/model-configs/{internal_id}",
            json={"clear_api_key": True},
        )
        self.assertEqual(cleared.status_code, 200, cleared.text)
        self.assertFalse(cleared.json()["api_key_configured"])

        deleted = self.client.delete(f"/model-configs/{internal_id}")
        self.assertEqual(deleted.status_code, 200, deleted.text)
        self.assertEqual(deleted.json()["status"], "deleted")
        self.assertEqual(deleted.json()["internal_id"], internal_id)
        self.assertNotIn(
            internal_id,
            [item["name"] for item in self.client.get("/models").json()["models"]],
        )

    def test_generated_name_is_safe_for_unicode_public_fields(self) -> None:
        response = self.client.post(
            "/model-configs",
            json=public_model_payload(
                display_name="  肿瘤模型 / α  ",
                model_id="供应商/肿瘤模型 中文",
            ),
        )

        self.assertEqual(response.status_code, 200, response.text)
        body = response.json()
        self.assertRegex(body["internal_id"], r"^runtime-model-[0-9a-f]{12}$")
        self.assertEqual(body["name"], body["internal_id"])
        self.assertEqual(body["display_name"], "肿瘤模型 / α")
        self.assertEqual(body["model_id"], "供应商/肿瘤模型 中文")

    def test_generated_name_collision_is_retried(self) -> None:
        builtin_name = next(iter(self.module.BUILTIN_MODELS))
        retry_name = "runtime-retry-safe-000000000001"
        with patch(
            "runtime_model_registry.generate_runtime_model_name",
            return_value=builtin_name,
        ), patch.object(
            self.module,
            "generate_runtime_model_name",
            return_value=retry_name,
        ):
            response = self.client.post(
                "/model-configs",
                json=public_model_payload(display_name="Retry Model"),
            )

        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(response.json()["internal_id"], retry_name)

    def test_display_name_is_casefold_unique_on_create_and_update(self) -> None:
        first = self.client.post(
            "/model-configs",
            json=public_model_payload(display_name="  Straße  "),
        )
        self.assertEqual(first.status_code, 200, first.text)
        self.assertEqual(first.json()["display_name"], "Straße")

        duplicate = self.client.post(
            "/model-configs",
            json=public_model_payload(
                display_name="STRASSE",
                model_id="other/model",
            ),
        )
        self.assertEqual(duplicate.status_code, 409, duplicate.text)
        self.assertEqual(duplicate.json()["detail"], "显示名已存在")

        second = self.client.post(
            "/model-configs",
            json=public_model_payload(
                display_name="Second Model",
                model_id="second/model",
            ),
        )
        self.assertEqual(second.status_code, 200, second.text)
        conflict = self.client.put(
            f"/model-configs/{second.json()['internal_id']}",
            json={"display_name": " strasse "},
        )
        self.assertEqual(conflict.status_code, 409, conflict.text)
        self.assertEqual(conflict.json()["detail"], "显示名已存在")

    def test_builtin_display_name_conflict_is_rejected(self) -> None:
        builtin_name = next(iter(self.module.BUILTIN_MODELS))
        builtin_display = self.module.BUILTIN_MODEL_DISPLAY_NAME_OVERRIDES[
            builtin_name
        ]
        response = self.client.post(
            "/model-configs",
            json=public_model_payload(
                display_name=f"  {builtin_display.swapcase()}  ",
            ),
        )

        self.assertEqual(response.status_code, 409, response.text)
        self.assertEqual(response.json()["detail"], "显示名已存在")

    def test_builtin_override_reset_and_default_fallback(self) -> None:
        builtin_name = next(iter(self.module.BUILTIN_MODELS))
        original_display = self.module.BUILTIN_MODEL_DISPLAY_NAME_OVERRIDES[
            builtin_name
        ]

        override = self.client.put(
            f"/model-configs/{builtin_name}",
            json={"display_name": "overridden builtin"},
        )
        self.assertEqual(override.status_code, 200, override.text)
        self.assertEqual(override.json()["source"], "runtime_override")

        reset = self.client.delete(f"/model-configs/{builtin_name}")
        self.assertEqual(reset.status_code, 200, reset.text)
        self.assertEqual(reset.json()["status"], "reset")
        self.assertEqual(reset.json()["model"]["source"], "builtin")
        self.assertEqual(reset.json()["model"]["display_name"], original_display)
        self.assertEqual(
            self.client.delete(f"/model-configs/{builtin_name}").status_code,
            400,
        )

        temporary = self.client.post(
            "/model-configs",
            json=public_model_payload(display_name="Temporary Default"),
        )
        self.assertEqual(temporary.status_code, 200, temporary.text)
        temporary_id = temporary.json()["internal_id"]
        self.module.DEMO_DEFAULT_MODEL = temporary_id
        with self.module._status_lock:
            self.module._backend_status["current_model"] = temporary_id
        self.client.delete(f"/model-configs/{temporary_id}")
        self.assertIn(self.module.DEMO_DEFAULT_MODEL, self.module.MODELS)
        with self.module._status_lock:
            self.assertIn(
                self.module._backend_status["current_model"],
                self.module.MODELS,
            )

    def test_connection_probe_sends_bearer_and_checks_model_id(self) -> None:
        _ModelsHandler.authorization = None
        _ModelsHandler.request_path = None
        server = ThreadingHTTPServer(("127.0.0.1", 0), _ModelsHandler)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            registered = public_model_payload(
                display_name="Authenticated Model",
                api_key="registered-secret",
            )
            registered["api_base"] = (
                f"http://127.0.0.1:{server.server_port}"
            )
            registered["model_id"] = "remote-model-id"
            created = self.client.post("/model-configs", json=registered)
            self.assertEqual(created.status_code, 200, created.text)
            internal_id = created.json()["internal_id"]
            self.assertEqual(
                self.module._resolve_model_id(
                    internal_id,
                    refresh=True,
                ),
                "remote-model-id",
            )
            self.assertEqual(
                _ModelsHandler.authorization,
                "Bearer registered-secret",
            )
            named_response = self.client.post(
                "/model-configs/test",
                json={"internal_id": internal_id},
            )
            self.assertTrue(named_response.json()["ok"])
            self.assertNotIn("registered-secret", named_response.text)

            response = self.client.post(
                "/model-configs/test",
                json={
                    "api_base": f"http://127.0.0.1:{server.server_port}",
                    "model_id": "remote-model-id",
                    "api_key": "probe-secret",
                },
            )
        finally:
            server.shutdown()
            server.server_close()
            thread.join(timeout=5)

        self.assertEqual(response.status_code, 200, response.text)
        self.assertTrue(response.json()["ok"])
        self.assertTrue(response.json()["matched"])
        self.assertEqual(
            response.json()["available_model_ids"],
            ["remote-model-id", "other-model"],
        )
        self.assertEqual(_ModelsHandler.authorization, "Bearer probe-secret")
        self.assertEqual(_ModelsHandler.request_path, "/v1/models")
        self.assertNotIn("probe-secret", response.text)

        _ModelsHandler.authorization = None
        previous_global_key = self.module.VLLM_API_KEY
        self.module.VLLM_API_KEY = "global-fallback-secret"
        server = ThreadingHTTPServer(("127.0.0.1", 0), _ModelsHandler)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            fallback_response = self.client.post(
                "/model-configs/test",
                json={
                    "api_base": f"http://127.0.0.1:{server.server_port}",
                    "model_id": "remote-model-id",
                },
            )
        finally:
            self.module.VLLM_API_KEY = previous_global_key
            server.shutdown()
            server.server_close()
            thread.join(timeout=5)
        self.assertTrue(fallback_response.json()["ok"])
        self.assertEqual(
            _ModelsHandler.authorization,
            "Bearer global-fallback-secret",
        )
        self.assertNotIn("global-fallback-secret", fallback_response.text)

    def test_connection_error_and_client_cache_do_not_leak_or_mix_keys(self) -> None:
        secret = "never-return-this-key"
        with patch.object(
            self.module,
            "_request_model_ids",
            side_effect=RuntimeError(f"upstream echoed {secret}"),
        ):
            response = self.client.post(
                "/model-configs/test",
                json={
                    "api_base": "http://127.0.0.1:1",
                    "model_id": "missing",
                    "api_key": secret,
                },
            )
        self.assertEqual(response.status_code, 200)
        self.assertFalse(response.json()["ok"])
        self.assertNotIn(secret, response.text)

        first = self.module._get_client("http://127.0.0.1:18001/v1", "key-one")
        same = self.module._get_client("http://127.0.0.1:18001/v1", "key-one")
        second = self.module._get_client("http://127.0.0.1:18001/v1", "key-two")
        self.assertIs(first, same)
        self.assertIsNot(first, second)

    def test_unknown_fields_and_name_changes_are_rejected(self) -> None:
        extra = public_model_payload()
        extra["server_path"] = "/secret/path"
        self.assertEqual(
            self.client.post("/model-configs", json=extra).status_code,
            400,
        )

        named = public_model_payload()
        named["name"] = "client-chosen-name"
        specified_name = self.client.post("/model-configs", json=named)
        self.assertEqual(specified_name.status_code, 400)
        self.assertIn("不允许客户端指定", specified_name.json()["detail"])

        blank_display = self.client.post(
            "/model-configs",
            json=public_model_payload(display_name="   "),
        )
        self.assertEqual(blank_display.status_code, 400)

        created = self.client.post("/model-configs", json=public_model_payload())
        self.assertEqual(created.status_code, 200, created.text)
        renamed = self.client.put(
            f"/model-configs/{created.json()['internal_id']}",
            json={"name": created.json()["internal_id"]},
        )
        self.assertEqual(renamed.status_code, 400)


if __name__ == "__main__":
    unittest.main()
