- Tasks are GitHub issues, one at a time (issue #N = task N in `docs/tasks.md`; labels `phase-0` to `phase-5`)
- One orchestrator run (one session) handles one task, on its own git branch `task-N-<slug>` off `main`
- Read the issue's Goal and Description, and the shared conventions in `docs/tasks.md`, before starting and before closing
- Commit regularly

Roles

- PM - grooms a task before anyone implements it, follows docs/team/pm.md
- Engineer - implements one groomed task, follows docs/team/software-engineer.md
- QA - checks the result against the acceptance criteria and the shared conventions, follows docs/team/qa-engineer.md

Orchestrator

The main session is the orchestrator. It launches the PM, the engineer
and QA as subagents. It does not groom, implement or test itself.

Roles are defined as agents in `.claude/agents/` (`pm`, `software-engineer`,
`qa-engineer`). Each sets its own model, effort and tools and points to its
role file and the documents to read. Launch them with that `subagent_type`.

Subagents have no memory of this session. Every subagent prompt contains:

- the issue number and the branch name
- `docs/design-system.md` as a document to read, only if the task touches the UI

Model and effort (token economy without losing the quality gate):

- PM: sonnet, medium. Engineer: sonnet, medium. QA: sonnet, high
- Raise the engineer to opus for tasks with subtle correctness risk
  (look-ahead, walk-forward, splitting, metrics). Never lower QA below the engineer
- On QA FAIL, continue the same engineer with `SendMessage` instead of
  starting a new one. Always start QA fresh, it must stay independent

State lives in the issue comments, not in the orchestrator's context.

Lifecycle

1. Pick the next issue, never one labelled `blocked`:
   - first the lowest-numbered open issue labelled `mvp` whose dependencies
     (named in its Constraints or Description) are all closed
   - when no `mvp` issue is left, work the milestones in this order:
     A. Hygiene, B. Real data pipeline, C. Backtest on real data,
     D. API on real engine, E. Calibration, F. Frontend and deploy.
     Within a milestone take the lowest-numbered open issue whose
     dependencies are closed. Do not start a later milestone while an
     earlier one has open issues, unless the user reprioritizes
   - issues in the `Parked` milestone and issues without a milestone are
     picked only when no other open issue is left. The `follow-up` label
     no longer affects the order; the milestone does

   The label `mvp` marks the research MVP: the scanner on a real frozen
   snapshot and a reproducible baseline backtest (handoff Phase 1-2 exit).
   Only the user adds or removes it
2. PM grooms it. An already well-formed issue gets a comment
   "grooming: no changes", the step is still run
3. `git fetch`, check `main` equals `origin/main` (`git status -sb` shows no ahead/behind), then create the branch `task-N-<slug>` off `main`. If they differ, stop and ask the user
4. Engineer implements it on that branch
5. QA verifies the branch head on a fresh clone of it
6. On FAIL, back to step 4 with the QA comment as input. After 3 FAILs
   stop and ask the user
7. On PASS, push the branch, open a PR and squash-merge it on GitHub
   (`gh pr merge N --squash --delete-branch`). Never commit to local `main`.
   Then `git checkout main && git pull --ff-only` and check that `main` equals
   `origin/main`. The PR is always created with `Closes #N` as the first line of its body.
   After the merge check explicitly that the issue is closed (`gh issue view N --json state`) and
   close it with a comment if it is not. If the branch changed after the QA verdict, run QA again
   before merging
   Observations QA made outside the acceptance criteria are handled before
   the run ends: a `safe` one gets a `follow-up` issue (or a comment on an
   open issue that touches the same code), a `needs-decision` one is put to
   the user (see "QA observations")
8. The run ends. The next task starts in a new session

Blockers

A subagent that cannot continue writes the reason as a comment on the
issue and the orchestrator labels the issue `blocked`, stops and asks
the user. Typical cases:

- the task touches an open strategy question (spec section 18) that has
  no decision record yet
- the task needs a new dependency (see `AGENTS.md`)
- an acceptance criterion is wrong, impossible or contradicts another one

Subagents never guess and never ask the user directly.

Follow-ups

Work the PM moves out of scope becomes a new issue labelled `follow-up`.
Follow-ups never block the current task.

Rules

- Do not skip step 2
- The engineer does not close the issue
- QA does not fix the code, only outputs `QA: PASS` or `QA: FAIL`
- The orchestrator closes the issue only after QA outputs PASS for the
  commit that is merged

QA observations

QA labels every observation that is not a criterion failure as `safe` or
`needs-decision`:

- `safe`: a document that overstates the code, a vacuous test assertion,
  missing coverage, a style point. The orchestrator files a `follow-up`
  issue linking the QA comment and the PR, or comments on an open issue that
  touches the same code. No question to the user
- `needs-decision`: anything touching the OOS holdout, look-ahead, metrics,
  a strategy rule, a new dependency, or changing the priority or `mvp` label
  of an issue. The orchestrator summarises it for the user and waits.
  It may file the issue, but not set its priority
