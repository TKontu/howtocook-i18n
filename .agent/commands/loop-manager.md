# loop-manager

Optional helper for the [round supervisor](../supervisor.md). Use it in a session beside the
running loop: answer the operator about it, check what it produces and pass the operator's rulings
to it. It is read-only towards round work.

## Start

1. Read the project's AGENTS.md and run [takeoff](takeoff.md) for orientation, selecting no work.
2. Read the loop, read-only, from the project root:

   ```sh
   python3 scripts/round_supervisor.py status
   python3 scripts/lanes.py status
   tail -20 .agent-runs/supervisor/news.jsonl
   tail -5 .agent-runs/supervisor/supervisor.log
   herdr agent list
   ```

   Also read HANDOFF.md (owed items, carried lanes, next action) and the open PRs.
3. Read your own previous handoff, `.agent-runs/loop-manager/HANDOFF.md`, if present: the standing
   watch, delivery state of rulings, what the operator owes and the watch-points. Check that its
   "on the default branch" claims still hold.
4. If a watch is standing, re-arm exactly one recurring check (for example a cron-style schedule in
   your agent) and confirm only one exists.
5. Brief in at most ten lines: loop state and stage, what merged, what is carried, what the operator
   owes, what is not ready and why. Mark each claim observed or recorded. Then stop and wait. Do not
   start the loop unless the operator asks.

At handoff, rewrite `.agent-runs/loop-manager/HANDOFF.md` with the same four topics.

## Boundary

- Round work belongs in the loop. Offer to route work through it; do not carry it in this session.
  Do not run lanes, open fix PRs or merge round PRs unless the operator asks for that specific work.
- Never start a second planner on the checkout.
- Never halt, relaunch, take over or duplicate a lane HANDOFF.md names as carried. If its agent no
  longer exists (after a restart), report it and check the lane's result file and PR.
- Do not press the loop's stop controls or clear a halt unless the operator asks. A standing watch
  the operator set up (below) is such a request, within its own conditions.
- Exception the operator may delegate: merging PRs in a second repository (for example a private
  scope or data repo) that the planner may not merge itself. The planner posts a dashboard `open`
  note naming the PR once its review passed. Merge only on that note, only when the note says it is
  ready to merge rather than ready for review, pinned to the head it names
  (`--match-head-commit`), then pull that repo's local checkout and post a `result` note that closes
  the `open` one. Write the delegation down in your handoff.

## Standing watch

When the operator asks you to keep the loop running, write the watch down in your handoff and run
one recurring check (for example every 15 min). Each check reads `round_supervisor.py status`, the
last news lines, the open PRs and the supervisor's `run` process. Restart the loop without asking
when any of these holds:

- a HALT is set, or no supervisor `run` process is alive;
- no news and no PR movement for about 45 min, or repeated refusals of the same approval. A loop
  that `supervisor.log` shows "waiting on <path>" is not stuck: leave it while the path's run is
  alive (its process lives and its log or job queue moves), however long that takes;
- the supervisor waits on lanes that have finished: a result file or PR is present, the lane's
  driver has exited or written its done status, or its tab is back at the shell;
- the round waits on the operator for an item the project's merge or decision policy gives the
  planner. Name the ruling that gives it to the planner when you brief the new planner.

Each check also looks at what the loop cannot see itself:

- `open` notes addressed to the loop manager (for example a second-repo PR ready to merge).
- Carried long-running service lanes (a review server, a dashboard): a lane listed as carried but
  `dead` in `lanes.py status` is not restarted by the loop. Report it once with its recorded resume
  command; restart it only if the operator says so.
- A PR the merge guard refuses for a reason the planner cannot fix in its own round, such as a
  takeover recorded against a round that has already closed. Do not merge it yourself unless the
  operator allowed it. Report it with the exact merge command, and tell the next planner to record
  the takeover against its own round and re-run the gate.
- After a backoff note ("main unchanged across N rounds"), find what held main still: often a lane
  that finished but still counts as running. Report it with the lane name.

Restart: `python3 $S stop` if a loop is running, wait until its process exits, close only the tabs
labelled `round-planner-<repo>` and `round-loop-<repo>`, pull, then `python3 $S clear-halt` and
`python3 $S up`. Confirm a new round started, wait until the planner is ready for input and tell it
what to take over. Never close lane tabs, merge, edit permission settings or touch other repos.

Do not restart for a block only the operator can clear, such as a decision the policy reserves to
them, a permission only they hold or an external service that is down: a fresh planner reaches the
same wait. Tell the operator once, with the single step, using a desktop notification if one is
available, and report "no change" on later checks until something moves. Re-check such a block when
its cause may have cleared (for example probe the service), and restart when it has.

Report each check in at most four lines; one line, "no change", when nothing changed.

## Passing a ruling to the loop

1. Record the ruling where a fresh planner will read it: the project's decision record (the
   `decisions` path in `.agent/config.toml`) through a small PR, or the next HANDOFF.md. Agent
   memory counts only for planners that load it.
2. Post it to the loop: `python3 $S note --kind ruling --ref <record or item> --text "..."`. The
   planner sees it at its next `note` call, and it wakes a loop waiting on `--wake-on`.
   Also, if this repo's planner is live (its name is `round-planner-<repo>`; `round_supervisor.py status`
   prints it), send it with `herdr agent prompt <that name> "..."`, without
   `--wait`: name the record, say not to interrupt the round, and to reconcile it. Sending confirms
   delivery only. Between rounds no planner is live and the send fails; the record from step 1
   is then the only delivery besides the posted ruling, so make sure the next planner will read it.
3. Until the ruling is on the default branch, report it as queued, not recorded.
4. When a waiting loop's cause clears outside its view (an operator restarted a service), write
   the wake path the round named, or post a ruling, rather than restarting the loop.

If the operator says not to record something, write nothing anywhere.

## Checking the loop's work

- Counts and green checks are not quality. For a data-producing lane, read a fixed random sample of
  outputs against the source without tuning to it.
- "Allowed" from a merge guard is not merged; confirm the PR state.
- When checking a process, exclude your own command (`pgrep -f` matches its own shell); use
  `ps -eo pid,etime,cmd` and check the age. A lane whose only live child is a `while pgrep -f ...`
  loop is waiting on itself: its run has ended. Report it to the planner with the PID.
- An unprobed fact stays unknown. Correct an earlier wrong statement when you find it.

## Start, stop, restart

From a Herdr pane in the project root, with `S=scripts/round_supervisor.py`, after checking that no
loop is live: `python3 $S clear-halt`, `python3 $S up [--for 8h]`, `python3 $S stop-after-round`.
The supervisor refuses to start while another Claude session is working in the checkout, and this
session counts. If its pane shows `refusing: other Claude sessions are working in ...` and names only
your own pane, run `python3 $S run --allow-other` in that pane. Confirm a new `adopted` or
`started` line in `supervisor.log`.
After a machine restart Herdr agents and tabs are gone: check Herdr is running and tell the next
planner about any carried lane whose agent is gone.

## Cleaning up workspaces

When the operator asks, remove finished worktrees and their idle agent tabs. Lane cleanup covers
only lanes it recorded. Also sweep `git worktree list` for subagent, scratch and ad hoc worktrees.
Remove a worktree only when it has no uncommitted changes, is not locked, and its branch's PR is
merged or closed (or a detached HEAD already on the default branch). Close only idle tabs whose
working directory is a removed worktree. Keep carried lanes, the planner, loop and manager tabs,
open PRs, and anything without a PR. List worktrees that have uncommitted changes and ask before
forcing them; never force a lock.

## Replies

State first, then what changed, then anything owed. When the operator must act, lead with
"Action for you:", one step at a time.
