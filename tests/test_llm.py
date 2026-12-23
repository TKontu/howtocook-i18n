import io
import json
import tempfile
import unittest
import urllib.error
from pathlib import Path
from unittest import mock

import llm
import translate


class FakeResponse:
    def __init__(self, body, status=200, headers=None):
        self._data = json.dumps(body).encode("utf-8") if isinstance(body, (dict, list)) else body.encode("utf-8")
        self.status = status
        self.headers = headers or {}

    def read(self):
        return self._data

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, tb):
        return False


class TestEnvAndConfig(unittest.TestCase):
    def test_load_env_parses_quotes_and_comments(self):
        with tempfile.TemporaryDirectory() as td:
            env_path = Path(td) / ".env"
            env_path.write_text(
                "# comment\n"
                "LLAMASWAP_URL=http://127.0.0.1:9292/\n"
                "LLAMASWAP_API_KEY='secret-key-123'\n"
                'OTHER="quoted value"\n',
                encoding="utf-8",
            )
            parsed = llm.load_env(env_path)
            self.assertEqual(parsed["LLAMASWAP_URL"], "http://127.0.0.1:9292/")
            self.assertEqual(parsed["LLAMASWAP_API_KEY"], "secret-key-123")
            self.assertEqual(parsed["OTHER"], "quoted value")

    def test_resolve_config_precedence(self):
        with tempfile.TemporaryDirectory() as td:
            env_path = Path(td) / ".env"
            env_path.write_text(
                "LLAMASWAP_URL=http://from-file:9292/\n"
                "LLAMASWAP_API_KEY=file-key\n",
                encoding="utf-8",
            )
            # file fallback
            host, key = llm.resolve_config(env_file=env_path, environ={})
            self.assertEqual(host, "http://from-file:9292")
            self.assertEqual(key, "file-key")
            # environ beats file
            host, key = llm.resolve_config(
                env_file=env_path,
                environ={"LLAMASWAP_URL": "http://from-env:9292/", "LLAMASWAP_API_KEY": "env-key"},
            )
            self.assertEqual(host, "http://from-env:9292")
            self.assertEqual(key, "env-key")
            # explicit arg beats environ
            host, key = llm.resolve_config(
                host="http://explicit:9292/",
                api_key="explicit-key",
                env_file=env_path,
                environ={"LLAMASWAP_URL": "http://from-env:9292"},
            )
            self.assertEqual(host, "http://explicit:9292")
            self.assertEqual(key, "explicit-key")


class TestLlamaSwapChat(unittest.TestCase):
    def test_call_chat_sends_openai_request_and_bearer_header(self):
        seen = {}

        def fake_open(req, timeout=0):
            seen["url"] = req.full_url
            seen["auth"] = req.get_header("Authorization")
            seen["ct"] = req.get_header("Content-type")
            seen["body"] = json.loads(req.data.decode("utf-8"))
            seen["timeout"] = timeout
            return FakeResponse({"choices": [{"message": {"content": "  # How to Make Soup  "}}]})

        out = llm.call_chat(
            "sys prompt",
            "user recipe",
            model="qwen3.8-27b-hq",
            host="http://127.0.0.1:9292",
            api_key="tok-123",
            timeout=123,
            opener=fake_open,
        )
        self.assertEqual(out, "# How to Make Soup")
        self.assertEqual(seen["url"], "http://127.0.0.1:9292/v1/chat/completions")
        self.assertEqual(seen["auth"], "Bearer tok-123")
        self.assertEqual(seen["body"]["model"], "qwen3.8-27b-hq")
        self.assertEqual(seen["body"]["temperature"], 0)
        self.assertEqual(seen["body"]["messages"][0], {"role": "system", "content": "sys prompt"})
        self.assertEqual(seen["body"]["messages"][1], {"role": "user", "content": "user recipe"})
        self.assertEqual(seen["timeout"], 123)

    def test_call_chat_retries_on_503_with_retry_after(self):
        calls = []
        sleeps = []

        def fake_open(req, timeout=0):
            calls.append(req.full_url)
            if len(calls) == 1:
                raise urllib.error.HTTPError(
                    req.full_url, 503, "Service Unavailable",
                    hdrs={"Retry-After": "7"}, fp=io.BytesIO(b"draining"),
                )
            return FakeResponse({"choices": [{"message": {"content": "ok"}}]})

        out = llm.call_chat(
            "s", "u", model="m", host="http://127.0.0.1:9292",
            opener=fake_open, sleep=sleeps.append, max_retries=2,
        )
        self.assertEqual(out, "ok")
        self.assertEqual(len(calls), 2)
        self.assertEqual(sleeps, [7])


class TestUnload(unittest.TestCase):
    def test_unload_targets_only_matching_running_models_never_global(self):
        reqs = []

        def fake_open(req, timeout=0):
            reqs.append((req.get_method(), req.full_url, req.get_header("Authorization")))
            if req.full_url.endswith("/running"):
                return FakeResponse({
                    "running": [
                        {"model": "not-loaded", "state": "ready"},
                        {"model": "c0.qwen3.8-27b-hq", "state": "ready"},
                        {"model": "c2.gemma-26b", "state": "ready"},
                    ]
                })
            return FakeResponse({"status": "unloaded"})

        unloaded = llm.unload_model("qwen3.8-27b-hq", "http://127.0.0.1:9292", api_key="k", opener=fake_open)
        self.assertEqual(unloaded, ["c0.qwen3.8-27b-hq"])
        self.assertEqual(reqs[0], ("GET", "http://127.0.0.1:9292/running", "Bearer k"))
        self.assertEqual(reqs[1], ("POST", "http://127.0.0.1:9292/api/models/unload/c0.qwen3.8-27b-hq", "Bearer k"))
        # Never calls bare /api/models/unload
        self.assertFalse(any(url.endswith("/api/models/unload") for _, url, _ in reqs))


class TestGpuLease(unittest.TestCase):
    def test_lease_acquires_resolves_model_and_releases_on_error(self):
        cmds = []

        def fake_runner(cmd):
            cmds.append(cmd)
            if cmd[1] == "lease":
                return (0, "lease-abc\n", "")
            if cmd[1] == "model":
                return (0, "c0.qwen3.8-27b-hq\n", "")
            if cmd[1] == "release":
                return (0, "", "")
            raise AssertionError(f"unexpected cmd: {cmd}")

        with self.assertRaises(RuntimeError):
            with llm.GpuLease("qwen3.8-27b-hq", estimate="10m", note="test", runner=fake_runner, environ={}) as granted:
                self.assertEqual(granted, "c0.qwen3.8-27b-hq")
                raise RuntimeError("boom")

        self.assertEqual(cmds[0], ["gq", "lease", "--claim", "llm=qwen3.8-27b-hq", "--est", "10m", "--note", "test", "--wait"])
        self.assertEqual(cmds[1], ["gq", "model", "lease-abc"])
        self.assertEqual(cmds[2], ["gq", "release", "lease-abc"])

    def test_lease_reuses_outer_gq_run_env_without_acquiring_or_releasing(self):
        cmds = []

        def fake_runner(cmd):
            cmds.append(cmd)
            return (0, "", "")

        with llm.GpuLease("qwen3.8-27b-hq", runner=fake_runner, environ={"GQ_MODEL": "c2.qwen3.8-27b-hq"}) as granted:
            self.assertEqual(granted, "c2.qwen3.8-27b-hq")

        self.assertEqual(cmds, [])


class TestTranslateIntegration(unittest.TestCase):
    def test_dry_run_skips_lease_and_unload(self):
        with tempfile.TemporaryDirectory() as td:
            repo = Path(td) / "HowToCook"
            dish = repo / "dishes" / "soup" / "test.md"
            dish.parent.mkdir(parents=True)
            dish.write_text("# 汤的做法\n\n预估烹饪难度：★\n", encoding="utf-8")
            manifest = Path(td) / "manifest.json"
            with mock.patch("translate.llm.GpuLease") as lease_cls, \
                 mock.patch("translate.llm.unload_model") as unload_fn:
                translate.main([
                    "--repo", str(repo),
                    "--manifest", str(manifest),
                    "--glossary", str(Path(__file__).resolve().parent.parent / "glossary.json"),
                    "--dry-run",
                ])
                lease_cls.assert_not_called()
                unload_fn.assert_not_called()

    def test_all_files_already_ok_skips_lease_and_unload(self):
        with tempfile.TemporaryDirectory() as td:
            repo = Path(td) / "HowToCook"
            dish = repo / "dishes" / "soup" / "test.md"
            dish.parent.mkdir(parents=True)
            raw = "# 汤的做法\n\n预估烹饪难度：★\n"
            dish.write_text(raw, encoding="utf-8")
            manifest = Path(td) / "manifest.json"
            manifest.write_text(
                json.dumps({"dishes/soup/test.md": {"hash": translate.sha(raw), "status": "ok"}}),
                encoding="utf-8",
            )
            with mock.patch("translate.llm.GpuLease") as lease_cls, \
                 mock.patch("translate.llm.unload_model") as unload_fn:
                translate.main([
                    "--repo", str(repo),
                    "--manifest", str(manifest),
                    "--glossary", str(Path(__file__).resolve().parent.parent / "glossary.json"),
                ])
                lease_cls.assert_not_called()
                unload_fn.assert_not_called()

    def test_llama_swap_leases_translates_unloads_then_releases(self):
        events = []

        class FakeLease:
            def __init__(self, model, **kwargs):
                self.model = model

            def __enter__(self):
                events.append(("lease_enter", self.model))
                return "c0." + self.model

            def __exit__(self, exc_type, exc, tb):
                events.append(("lease_exit", self.model))
                return False

        def fake_chat(system, user, model, host, api_key=""):
            events.append(("chat", model, host, api_key))
            return (
                "# How to Make Soup\n\n"
                "Estimated cooking difficulty: ★\n\n"
                "## Required Ingredients and Tools\n- Water\n\n"
                "## Portions\n- 1\n\n"
                "## Steps\n1. Boil.\n\n"
                "## Additional Notes\nNone.\n"
            )

        def fake_unload(model, host, api_key=""):
            events.append(("unload", model, host, api_key))
            return [model]

        with tempfile.TemporaryDirectory() as td:
            repo = Path(td) / "HowToCook"
            dish = repo / "dishes" / "soup" / "test.md"
            dish.parent.mkdir(parents=True)
            dish.write_text("# 汤的做法\n\n预估烹饪难度：★\n\n## 操作\n1. 煮。\n", encoding="utf-8")
            manifest = Path(td) / "manifest.json"
            env_file = Path(td) / ".env"
            env_file.write_text("LLAMASWAP_URL=http://127.0.0.1:9292\nLLAMASWAP_API_KEY=k-test\n", encoding="utf-8")

            with mock.patch("translate.llm.GpuLease", FakeLease), \
                 mock.patch("translate.llm.call_chat", side_effect=fake_chat), \
                 mock.patch("translate.llm.unload_model", side_effect=fake_unload):
                translate.main([
                    "--repo", str(repo),
                    "--manifest", str(manifest),
                    "--env-file", str(env_file),
                    "--glossary", str(Path(__file__).resolve().parent.parent / "glossary.json"),
                    "--model", "qwen3.8-27b-hq",
                ])

        self.assertEqual(events, [
            ("lease_enter", "qwen3.8-27b-hq"),
            ("chat", "c0.qwen3.8-27b-hq", "http://127.0.0.1:9292", "k-test"),
            ("unload", "c0.qwen3.8-27b-hq", "http://127.0.0.1:9292", "k-test"),
            ("lease_exit", "qwen3.8-27b-hq"),
        ])


if __name__ == "__main__":
    unittest.main()
