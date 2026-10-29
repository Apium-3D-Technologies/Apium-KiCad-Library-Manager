"""Independent validation, researched Responses requests and fail-closed credentials."""
import asyncio
from copy import deepcopy
from dataclasses import replace
import json
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from apium_lib import config
from apium_lib.ai_credentials import CredentialStore, CredentialError
from apium_lib.ai_pin_matching import (AIPinMatchingService, parse_response, request_data,
                                       response_schema, api_error)
from apium_lib.pin_modes import symbol_snapshot
from apium_lib.symbol_parser import PIN_MODES

SYMBOL = b'''(kicad_symbol_lib (symbol "Example"
 (property "MPN" "HC-MX3.0-2*1A") (property "Manufacturer" "HCTL")
 (symbol "Example_1_1" (pin unspecified line (name "GND") (number "1")))
 (symbol "Example_2_1" (pin unspecified line (name "IN") (number "1")))))'''
SOURCE = "https://manufacturer.example/datasheet.pdf"


def answer(snapshot, confidence=96):
    return {"schema_version": 1, "pins": [
        {"pin_id": row["pin_id"], "mode": "passive", "reason": "Verified connector contact.", "source_ids": ["s1"]}
        for row in request_data(snapshot)["pins"]], "confidence_percent": confidence,
        "confidence_reason": "Exact manufacturer and package pinout verified.",
        "sources": [{"id": "s1", "title": "Manufacturer datasheet", "url": SOURCE}]}


def envelope(data):
    return {"status": "completed", "output": [
        {"type": "web_search_call", "status": "completed", "action": {"sources": [{"url": SOURCE}]}},
        {"type": "message", "content": [{"type": "output_text", "text": json.dumps(data, ensure_ascii=False), "annotations": []}]}]}


class AIValidationTests(unittest.TestCase):
    def setUp(self):
        self.snapshot = symbol_snapshot(SYMBOL, "Example")

    def result(self, data):
        return parse_response(self.snapshot, envelope(data))

    def test_complete_occurrences_and_exact_special_mpn(self):
        request = request_data(self.snapshot)
        self.assertEqual(request["metadata"]["MPN"], "HC-MX3.0-2*1A")
        self.assertEqual([p["number"] for p in request["pins"]], ["1", "1"])
        self.assertEqual(len({p["pin_id"] for p in request["pins"]}), 2)
        result = self.result(answer(self.snapshot))
        self.assertTrue(result.can_apply(95))
        self.assertEqual(set(result.suggestions), {pin.identity for pin in self.snapshot.pins})
        self.assertEqual(result.sources[0]["url"], SOURCE)

    def test_confidence_boundaries_are_strict(self):
        for threshold, confidence, accepted in [(95, 94, False), (95, 95, False), (95, 96, True),
                (0, 0, False), (0, 1, True), (100, 100, False)]:
            with self.subTest(threshold=threshold, confidence=confidence):
                self.assertEqual(self.result(answer(self.snapshot, confidence)).can_apply(threshold), accepted)

    def test_all_enum_modes_and_unspecified_gate(self):
        for mode in PIN_MODES:
            data = answer(self.snapshot)
            data["pins"][0]["mode"] = mode
            result = self.result(data)
            self.assertEqual(result.suggestions[self.snapshot.pins[0].identity].mode, mode)
            self.assertEqual(result.can_apply(95), mode != "unspecified")
        self.assertEqual(response_schema()["properties"]["pins"]["items"]["properties"]["mode"]["enum"], list(PIN_MODES))

    def test_missing_duplicate_unknown_and_invalid_pins(self):
        mutations = {
            "missing_pins": lambda d: d["pins"].pop(),
            "duplicate_pins": lambda d: d["pins"].append(deepcopy(d["pins"][0])),
            "unknown_pins": lambda d: d["pins"].append({**d["pins"][0], "pin_id": "p9999"}),
            "invalid_mode": lambda d: d["pins"][0].update(mode="push_pull"),
            "invalid_pin_sources": lambda d: d["pins"][0].update(source_ids=["invented"]),
        }
        for code, mutate in mutations.items():
            with self.subTest(code=code):
                data = answer(self.snapshot)
                mutate(data)
                result = self.result(data)
                self.assertFalse(result.can_apply(95))
                self.assertIn(code, [i.code for i in result.issues])
        data = answer(self.snapshot)
        data["pins"].append(deepcopy(data["pins"][0]))
        result = self.result(data)
        self.assertNotIn(self.snapshot.pins[0].identity, result.suggestions)
        self.assertIn(self.snapshot.pins[1].identity, result.suggestions)

    def test_invalid_confidence_and_schema(self):
        for confidence in (True, -1, 101, 95.5, "99", None, float("inf")):
            with self.subTest(confidence=confidence):
                self.assertFalse(self.result(answer(self.snapshot, confidence)).can_apply(95))
        for mutation in (lambda d: d.update(extra="ignored?"), lambda d: d.update(schema_version=True),
                         lambda d: d.update(pins={}), lambda d: d.update(confidence_reason="")):
            data = answer(self.snapshot)
            mutation(data)
            self.assertFalse(self.result(data).can_apply(95))

    def test_truncation_refusal_and_broken_json_are_not_salvaged(self):
        response = envelope(answer(self.snapshot))
        response["status"] = "incomplete"
        self.assertEqual(parse_response(self.snapshot, response).issues[0].code, "incomplete")
        response = envelope(answer(self.snapshot))
        response["output"][1]["content"] = [{"type": "refusal", "refusal": "No"}]
        self.assertEqual(parse_response(self.snapshot, response).issues[0].code, "refusal")
        for text in ("```json\n{}\n```", '{"schema_version":1,"schema_version":1}', "{", "null", "[]"):
            response = envelope(answer(self.snapshot))
            response["output"][1]["content"][0]["text"] = text
            result = parse_response(self.snapshot, response)
            self.assertEqual(result.issues[0].code, "invalid_json")
            self.assertFalse(result.suggestions)

    def test_sources_must_come_from_actual_completed_web_research(self):
        data = answer(self.snapshot)
        data["sources"][0]["url"] = "https://invented.example/looks-valid"
        self.assertFalse(self.result(data).can_apply(95))
        response = envelope(answer(self.snapshot))
        response["output"].pop(0)
        self.assertFalse(parse_response(self.snapshot, response).can_apply(95))
        data = answer(self.snapshot)
        data["sources"][0]["url"] = "javascript:alert(1)"
        self.assertFalse(self.result(data).sources)
        response = envelope(answer(self.snapshot))
        response["output"][0]["action"]["sources"] = []
        response["output"][1]["content"][0]["annotations"] = [{"type": "url_citation", "url": SOURCE}]
        self.assertTrue(parse_response(self.snapshot, response).can_apply(95))

    def test_inherited_and_empty_symbols_require_review(self):
        for snapshot in (replace(self.snapshot, inherited=True), replace(self.snapshot, pins=())):
            self.assertFalse(parse_response(snapshot, envelope(answer(snapshot))).can_apply(95))

    def test_settings_compatibility_validation_and_secret_free_json(self):
        with tempfile.TemporaryDirectory() as temp:
            store = config.SettingsStore(Path(temp) / "settings.json")
            store.path.write_text('{"version":2,"language":"English"}', encoding="utf-8")
            settings = store.load()
            self.assertEqual(settings.ai, config.AISettings())
            settings.ai = config.AISettings(True, "gpt-5.5", "high", 97)
            store.save(settings)
            self.assertEqual(store.load().ai, settings.ai)
            self.assertNotIn("api_key", store.path.read_text())
        for value in (-1, 101, True, 1.5):
            with self.assertRaises(ValueError):
                config.AISettings(minimum_confidence=value).validate()


class AIServiceTests(unittest.IsolatedAsyncioTestCase):
    async def test_real_sdk_serialization_with_offline_http_transport(self):
        import httpx
        from openai import AsyncOpenAI
        snapshot = symbol_snapshot(SYMBOL, "Example")
        requests = []
        async def respond(request):
            requests.append(json.loads(request.content))
            result = envelope(answer(snapshot))
            result.update(id="resp_offline", object="response", created_at=1, model="gpt-5.4-mini")
            result["output"][0].update(id="ws_offline")
            result["output"][0]["action"].update(type="search", query="Exact component datasheet")
            result["output"][0]["action"]["sources"][0]["type"] = "url"
            result["output"][1].update(id="msg_offline", status="completed", role="assistant")
            return httpx.Response(200, json=result)
        def factory(**kwargs):
            return AsyncOpenAI(**kwargs, http_client=httpx.AsyncClient(transport=httpx.MockTransport(respond)))
        service = AIPinMatchingService(SimpleNamespace(get=lambda: "offline-test-key"), factory)
        result = await service.match(snapshot, config.AISettings())
        self.assertTrue(result.can_apply(95), result.issues)
        self.assertEqual(len(requests), 1)
        self.assertEqual(requests[0]["include"], ["web_search_call.action.sources"])

    async def test_sdk_arguments_research_schema_and_no_threshold_leak(self):
        snapshot = symbol_snapshot(SYMBOL, "Example")
        calls = []
        class Client:
            def __init__(self, **kwargs):
                calls.append(kwargs)
                self.responses = self
            async def __aenter__(self):
                return self
            async def __aexit__(self, *args):
                pass
            async def create(self, **kwargs):
                calls.append(kwargs)
                return envelope(answer(snapshot))
        service = AIPinMatchingService(SimpleNamespace(get=lambda: "test-key-not-real"), Client)
        result = await service.match(snapshot, config.AISettings(minimum_confidence=73))
        self.assertTrue(result.can_apply(95))
        self.assertEqual(calls[0]["max_retries"], 0)
        self.assertEqual(calls[0]["timeout"], 120)
        self.assertEqual(calls[1]["tool_choice"], "required")
        self.assertTrue(calls[1]["text"]["format"]["strict"])
        self.assertFalse(calls[1]["store"])
        self.assertNotIn("minimum_confidence", json.dumps(calls[1]))
        self.assertNotIn("73", json.dumps(calls[1]))
        self.assertNotIn("test-key", json.dumps(calls[1]))

    async def test_timeout_no_key_and_network_errors_are_safe(self):
        snapshot = symbol_snapshot(SYMBOL, "Example")
        service = AIPinMatchingService(SimpleNamespace(get=lambda: ""))
        self.assertEqual((await service.match(snapshot, config.AISettings())).issues[0].code, "credentials")
        async def delayed(*args):
            await asyncio.sleep(1)
        with patch.object(service, "_request", delayed), patch("apium_lib.ai_pin_matching.TIMEOUT_SECONDS", 0.02):
            self.assertEqual((await service.match(snapshot, config.AISettings())).issues[0].code, "timeout")
        for code, status in (("authentication", 401), ("authentication", 403), ("rate_limit", 429), ("api_error", 400)):
            error = RuntimeError("private server response with sk-secret")
            error.status_code = status
            result = api_error(error)
            self.assertEqual(result.issues[0].code, code)
            self.assertNotIn("sk-secret", str(result))
        ConnectionErrorType = type("APIConnectionError", (Exception,), {})
        self.assertEqual(api_error(ConnectionErrorType()).issues[0].code, "network")


class CredentialTests(unittest.TestCase):
    def test_plaintext_and_fail_backends_are_rejected(self):
        for module in ("keyrings.alt.file", "keyring.backends.fail", "my_custom_backend"):
            Backend = type("Backend", (), {"__module__": module, "priority": 10})
            with patch("keyring.get_keyring", return_value=Backend()):
                with self.assertRaises(CredentialError):
                    CredentialStore().get()
                with self.assertRaises(CredentialError):
                    CredentialStore().set("never-written")

    def test_chainer_selects_secure_backend_and_never_uses_plaintext(self):
        calls = []
        Backend = type("Backend", (), {"__module__": "keyring.backends.Windows", "priority": 5,
            "get_password": lambda *args: "test-key", "set_password": lambda *args: calls.append(args)})
        with patch("keyring.get_keyring", return_value=SimpleNamespace(backends=[SimpleNamespace(priority=100), Backend()])):
            self.assertEqual(CredentialStore().get(), "test-key")
            CredentialStore().set("new-key")
            self.assertEqual(calls[0][-1], "new-key")


if __name__ == "__main__":
    unittest.main()
