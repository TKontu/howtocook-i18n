# LLM-1: Use llama-swap, with lease and unload

Status and dependencies live in [TODO.md](../../TODO.md).

- Target references: [sync-pipeline-plan.md](../../docs/sync-pipeline-plan.md) (daily job step 3,
  safety rules), [AGENTS.md](../../AGENTS.md) (local hardware lease rules).
- Objective: `translate.py` calls the local `llama-swap` OpenAI-compatible endpoint using a key
  from this repo's untracked `.env`, acquires a `gq` lease (or honors an outer `gq run` lease via
  `$GQ_MODEL`), unloads only its own model in `finally` before releasing the lease, and uses no GPU
  when all files are already up to date or under `--dry-run`.
- Premise: `translate.py` currently hardcodes Ollama's `/api/chat` on `http://localhost:11434` with
  no auth, no `gq` lease, and no unload.
- Scope / non-goals: `llm.py`, `translate.py`, `.env.example`, `tests/test_llm.py`, `TODO.md`.
  No prompt changes, no glossary expansion, no JSON output yet (`OUT-1`).
- Acceptance: failing tests first covering `.env` loading, OpenAI chat request + bearer auth + 503
  retry, `gq` lease acquire/model/release and `$GQ_MODEL` reuse, targeted per-model unload (never
  bare `/api/models/unload`), and `translate.py` skipping lease/unload when nothing needs
  translation or on `--dry-run`. `python3 -m unittest discover -s tests` passes offline.
- Evidence / residuals: implemented on branch `feat/llm-1-llama-swap` (`llm.py`, `translate.py`,
  `.env.example`, `tests/test_llm.py`). Local offline gate passes (`python3 -m unittest discover -s
  tests`: 30 tests OK). Live smoke run seen (2026-12-22): `python3 translate.py --repo /tmp/howtocook-smoke --model qwen4-35b-a3b-iq4 --limit 1 --lease-est 5m` on `dishes/soup/西红柿鸡蛋汤.md` → `Tomato Egg Drop Soup` (`status: ok`, `problems: []`, `45.6s` incl. cold load, targeted unload `c0.qwen4-35b-a3b-iq4`, `gq` lease released cleanly, GPU 1 back to `0.0/24 GB`).
