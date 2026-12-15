# execute-task

Read project AGENTS.md and `.agent/config.toml`; follow [the protocol](../../SPEC.md).

Input: complete packet and its expected SHA-256, delivered by the planner.

Verify the packet digest, assigned base and branch in a separate clean checkout. Read AGENTS.md,
configuration, full item detail and cited architecture. Resolve missing artifacts or service access
before dependent work; return scope/target conflicts to the planner. Routine authorized implementation
choices do not require repeated approval. Run every premise check in the packet before writing code;
if one is false, return a blocked result naming it instead of building on it.

For behavior changes demonstrate the intended failing test, implement the smallest sufficient fix,
and run targeted checks. Use the project's own TDD, debugging and verification procedures where its
AGENTS.md names them. Documentation uses relevant structural checks. Inspect production callers
and data boundaries when applicable; state the connection claim from the packet as checked, or as a
residual. Gitignored data and configuration are absent from a fresh checkout: a check that skipped
for lack of them is reported as skipped, never as passed. Run the assigned verification in its safe environment; record
skips/failures honestly. Update only records explicitly assigned to you.

Wait on a background run by its process ID: keep `$!`, then `wait PID` in the same shell, or
`while kill -0 PID 2>/dev/null; do sleep N; done`. Never wait with `pgrep -f` or `pkill -f` on a
pattern: the waiting shell's own command line contains the pattern, so the wait never ends. When the
run ends, read its exit status and log before assuming its output exists.

Review the diff for defects, secrets and private material, and for runtime files a run left in the
tree (pid, lock or socket files, local server state): do not commit them, and add them to the
ignore file. Commit/push/open a PR when the assignment
or user authorizes publication. Open the PR ready for review, not as a draft, unless the assignment
asks for a draft: undrafting is a separate step the merge path may not be permitted to take. Return [result metadata](../../templates/result.json), including the
actual head, packet digest, PR and command evidence. Required acceptance evidence stays in the PR or
tracked reports as well as the local result. The coordinator imports it with:

```sh
python3 scripts/round.py record ROUND --result /path/to/result.json
```

If execution cannot proceed, submit a result through the same command with only `assignment`,
`base_sha`, `packet_sha256`, `status: "blocked"` and a nonempty `reason` describing the missing
requirement and available evidence. No PR, head or completed checks are needed. This leaves the
assignment blocked until a later candidate result or explicit cancellation; it cannot close the round.

A revised head needs another result and review; old results remain available. Stop at the PR and
required executor checks. Never self-merge or claim unrun checks passed.
