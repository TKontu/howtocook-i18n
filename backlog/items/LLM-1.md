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
  tests`: 30 tests OK). Live `llama-swap` + `gq` smoke run skipped: untracked `.env` with
  `LLAMASWAP_API_KEY` is absent in this checkout. Remains open (partial) until a 1-recipe live run
  against `llama-swap` under a `gq` lease is observed.
