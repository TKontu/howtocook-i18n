#!/usr/bin/env python3
"""Local LLM client for llama-swap with gq lease management and targeted model unload.

Stdlib only. Gateway URL and bearer key come from CLI args, environment variables
(LLAMASWAP_URL / LLAMASWAP_API_KEY), or this repo's untracked .env file.
"""
import json
import os
import subprocess
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

DEFAULT_LLAMASWAP_URL = "http://127.0.0.1:9292"
PLACEHOLDER_MODEL = "not-loaded"
MAX_RETRY_AFTER_S = 120


def load_env(path: Path) -> dict[str, str]:
    """Parse a simple KEY=VALUE .env file. Returns {} if missing."""
    if not path or not path.exists():
        return {}
    out: dict[str, str] = {}
    for raw in path.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        k, v = line.split("=", 1)
        k = k.strip()
        v = v.strip()
        if len(v) >= 2 and v[0] == v[-1] and v[0] in ("'", '"'):
            v = v[1:-1]
        if k:
            out[k] = v
    return out


def resolve_config(
    host: str = "",
    api_key: str = "",
    env_file: Path | None = None,
    environ: dict[str, str] | None = None,
) -> tuple[str, str]:
    """Resolve (host, api_key) with precedence: explicit arg > env > .env > default."""
    env = os.environ if environ is None else environ
    file_env = load_env(env_file) if env_file else {}

    resolved_host = (
        host
        or env.get("LLAMASWAP_URL")
        or env.get("LLAMA_SWAP_URL")
        or file_env.get("LLAMASWAP_URL")
        or file_env.get("LLAMA_SWAP_URL")
        or DEFAULT_LLAMASWAP_URL
    ).rstrip("/")

    resolved_key = (
        api_key
        or env.get("LLAMASWAP_API_KEY")
        or env.get("LLAMA_SWAP_API_KEY")
        or file_env.get("LLAMASWAP_API_KEY")
        or file_env.get("LLAMA_SWAP_API_KEY")
        or ""
    )
    return resolved_host, resolved_key


def _auth_headers(api_key: str, content_type: bool = False) -> dict[str, str]:
    headers: dict[str, str] = {}
    if content_type:
        headers["Content-Type"] = "application/json"
    if api_key:
        headers["Authorization"] = f"Bearer {api_key}"
    return headers


def call_chat(
    system: str,
    user: str,
    model: str,
    host: str,
    api_key: str = "",
    timeout: int = 600,
    max_retries: int = 2,
    opener=None,
    sleep=None,
) -> str:
    """Call OpenAI-compatible POST /v1/chat/completions on llama-swap."""
    open_fn = opener or urllib.request.urlopen
    sleep_fn = sleep or time.sleep
    url = f"{host.rstrip('/')}/v1/chat/completions"
    payload = json.dumps({
        "model": model,
        "messages": [
            {"role": "system", "content": system},
            {"role": "user", "content": user},
        ],
        "temperature": 0,
        "stream": False,
    }).encode("utf-8")

    for attempt in range(max_retries + 1):
        req = urllib.request.Request(
            url, data=payload, headers=_auth_headers(api_key, content_type=True), method="POST"
        )
        try:
            with open_fn(req, timeout=timeout) as resp:
                data = json.loads(resp.read())
            return data["choices"][0]["message"]["content"].strip()
        except urllib.error.HTTPError as e:
            if e.code == 503 and attempt < max_retries:
                raw_ra = e.headers.get("Retry-After") if e.headers else None
                try:
                    delay = min(max(int(raw_ra), 1), MAX_RETRY_AFTER_S) if raw_ra else 15
                except ValueError:
                    delay = 15
                sleep_fn(delay)
                continue
            raise
    raise RuntimeError("unreachable")


def list_running(host: str, api_key: str = "", timeout: int = 30, opener=None) -> list[str]:
    """Return currently running model IDs from GET /running, excluding placeholders."""
    open_fn = opener or urllib.request.urlopen
    url = f"{host.rstrip('/')}/running"
    req = urllib.request.Request(url, headers=_auth_headers(api_key), method="GET")
    with open_fn(req, timeout=timeout) as resp:
        data = json.loads(resp.read())
    models = []
    for item in data.get("running") or []:
        mid = item.get("model") if isinstance(item, dict) else None
        if mid and mid != PLACEHOLDER_MODEL:
            models.append(mid)
    return models


def matching_running_models(model: str, running: list[str]) -> list[str]:
    """Match exact model ID or card-prefixed IDs (e.g. c0.<model>, c2.<model>)."""
    suffix = "." + model
    return [m for m in running if m == model or m.endswith(suffix)]


def unload_model(
    model: str,
    host: str,
    api_key: str = "",
    timeout: int = 60,
    opener=None,
) -> list[str]:
    """Unload only running instances matching `model`. Never calls global /api/models/unload."""
    open_fn = opener or urllib.request.urlopen
    targets = matching_running_models(model, list_running(host, api_key=api_key, timeout=timeout, opener=open_fn))
    unloaded = []
    base = host.rstrip("/")
    for mid in targets:
        quoted = urllib.parse.quote(mid, safe="")
        req = urllib.request.Request(
            f"{base}/api/models/unload/{quoted}",
            data=b"",
            headers=_auth_headers(api_key),
            method="POST",
        )
        with open_fn(req, timeout=timeout):
            pass
        unloaded.append(mid)
    return unloaded


def _default_runner(cmd: list[str]) -> tuple[int, str, str]:
    try:
        proc = subprocess.run(cmd, capture_output=True, text=True, check=False)
        return proc.returncode, proc.stdout, proc.stderr
    except FileNotFoundError as e:
        return 127, "", str(e)


class GpuLease:
    """Context manager for a gq llm=<model> lease.

    If GQ_MODEL is already set (e.g. invoked under `gq run`), reuses that model ID
    without taking or releasing a nested lease. Fails open with a stderr warning if
    the gq broker or binary is unavailable.
    """

    def __init__(
        self,
        model: str,
        estimate: str = "15m",
        note: str = "howtocook-i18n",
        gq_bin: str = "gq",
        enabled: bool = True,
        runner=None,
        environ: dict[str, str] | None = None,
    ):
        self.model = model
        self.estimate = estimate
        self.note = note
        self.gq_bin = gq_bin
        self.enabled = enabled
        self._runner = runner or _default_runner
        self._environ = os.environ if environ is None else environ
        self.lease_id: str | None = None
        self.granted_model: str = model

    def __enter__(self) -> str:
        if not self.enabled:
            self.granted_model = self.model
            return self.granted_model

        inherited = self._environ.get("GQ_MODEL", "").strip()
        if inherited:
            self.granted_model = inherited
            return self.granted_model

        rc, out, err = self._runner([
            self.gq_bin, "lease",
            "--claim", f"llm={self.model}",
            "--est", self.estimate,
            "--note", self.note,
            "--wait",
        ])
        if rc != 0 or not out.strip():
            print(
                f"warning: gq lease failed (rc={rc}): {err.strip() or 'no lease id'}; proceeding without lease",
                file=sys.stderr,
            )
            self.granted_model = self.model
            return self.granted_model

        self.lease_id = out.strip().splitlines()[-1].strip()
        rc_m, out_m, _ = self._runner([self.gq_bin, "model", self.lease_id])
        if rc_m == 0 and out_m.strip():
            self.granted_model = out_m.strip().splitlines()[0].strip()
        else:
            self.granted_model = self.model
        return self.granted_model

    def __exit__(self, exc_type, exc, tb) -> bool:
        if self.lease_id:
            rc, _, err = self._runner([self.gq_bin, "release", self.lease_id])
            if rc != 0:
                print(
                    f"warning: gq release {self.lease_id} failed (rc={rc}): {err.strip()}",
                    file=sys.stderr,
                )
            self.lease_id = None
        return False
