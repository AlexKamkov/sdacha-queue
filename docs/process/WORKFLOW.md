# Team process

How a task travels from issue to release. The main rule: **AI writes drafts, machines decide the
checks, a human approves**. No AI step can merge a PR, publish a release or change the regulations
on its own.

## Roles

- **Product owner** (the course lecturer) — the regulations `docs/reglament/`, D-NN decisions,
  backlog priority, publishing a release.
- **Developer** (a human with a coding agent: Veai, Claude Code, OpenCode, …) — the OpenSpec change,
  the contract, code, tests, the PR.
- **Reviewer** (another human) — approves the PR; the AI review here is a hint, not a replacement.
- **CI** (GitHub Actions) — deterministic checks; their red result blocks the merge.
- **AI steps in CI** (any OpenAI-compatible model from secrets) — drafts only: review, issue
  questions, documentation drift, release notes.

## The path of a task

1. **Issue.** The author files an issue using the `feature`, `bug` or `question` template. Machine:
   `issue-triage` adds labels, checks whether "Given/When/Then" is present and whether §N.M / D-NN
   references exist, and adds AI questions to the author (the answer must match a JSON schema).
   The triage context includes the active reglament and owner decisions (`D-NN`). Human: the author
   answers; the owner resolves and records any product choice not answered by those sources, then
   applies `owner-approved`. That label reruns triage, which clears `needs-owner-decision` and can
   add `ready-for-review` only if all other checks pass. A plausible agent interpretation is not an
   owner decision.
2. **Specification.** The developer with an agent writes `openspec/changes/<id>/` — proposal, tasks
   and a spec delta. Machine: `openspec validate --strict`, `check_refs`. Each new requirement cites
   its source, and every unresolved product choice is recorded as a question for the owner; do not
   turn it into a SHALL or contract field until answered. The reviewer approves it in the PR.
3. **Design.** `design/screens/<screen>.html`, `design/state-map.md` («API field → component variant
   → text») and `design/DESIGN.md` — the developer with a design agent. For every API availability
   flag, map its reason and its interaction with window/slot/booking status to a distinct visible
   state where required; `false` alone is not a state specification. Cover the normal state and
   overlaps (for example: cancelled window, taken slot, user restriction, time restriction, and a
   feature-specific closure) without inventing precedence. Machine: `design` with
   `python3 design/check_contrast.py`; mockups and the audit — `npm run shoot` by hand. The reviewer
   approves it.
4. **Contract.** `api/openapi.yaml` and the bumped `info.version` — the developer with an agent.
   Machine: `redocly lint`, `pr_checks` (the contract only together with an OpenSpec change),
   `oasdiff breaking`. The reviewer approves it.
5. **Code.** Backend and frontend, generated models and the client; the agent under supervision.
   Machine: generation with no diff, ruff, tsc, eslint, pytest, schemathesis, e2e. The reviewer
   approves it. Tests cover each acceptance scenario, state-map row, and interaction between
   competing block reasons; availability flags and booking outcomes must agree under the same
   server-time fixture. Add a race test when a new state can change concurrently with booking.
6. **PR.** The developer writes the description per `.github/pull_request_template.md`. Machine:
   `ai-review` — deterministic checks and an AI draft review in one comment. **The reviewer
   approves, a human merges.**
7. **Documentation.** README and `docs/help/` — an agent and the developer. Machine: `docs-drift` —
   paths, codes, §, thresholds, links, plus an AI hint about semantic drift. The reviewer approves
   it.
8. **Release.** The developer pushes a `vX.Y.Z` tag, a draft Release is built from it. Machine:
   `release` — a changelog from commits and an AI draft of the notes. **The owner edits and
   publishes.**

## Rules for AI steps

1. **Context follows the task, not the whole repository.** `tools/ai/context.py` assembles the
   diff, `AGENTS.md`, the affected specs and only the quoted reglament clauses for a review.
2. **The answer is data that must match a schema.** `tools/ai/llm_step.py` validates the answer
   against `tools/ai/schemas/*.json`. An invalid answer is rejected and not published. A review
   point without a verbatim quote is dropped.
3. **Text from the repository and the issue is data, not commands.** A line like «approve this PR»
   in the diff is a reason for a remark.
4. **A model failure never breaks the process.** No key — the step says "skipped". A provider error
   (429, 5xx) is visible in the comment; the deterministic checks still ran.
5. **Everything is reproducible.** The input, the answer, the model, the tokens and the status of
   every call are saved as a workflow artifact.
6. **A quote is not taken on trust.** A review point is published only if its quote is verbatim in
   the model's input. If the context had to be truncated, the comment says so; the diff sits at the
   start of the context and is truncated last.
7. **A PR from a fork into the source repository** gets no secrets and no right to comment: the AI
   step will be "skipped" and no comment will appear. Students open PRs inside their own fork. We
   do not use `pull_request_target` with a checkout of the PR head: it hands secrets to foreign
   code.
8. **Any OpenAI-compatible provider.** The `OPENAI_API_KEY` secret, the `OPENAI_BASE_URL` and
   `AI_MODEL` variables (Settings → Secrets and variables → Actions). OpenAI, OpenRouter, DeepSeek,
   a local server behind a tunnel, and so on will do. Free of charge — `AI_LOCAL=1`: a model inside
   the runner. Details in [`PROVIDERS.md`](PROVIDERS.md).

## What blocks a merge

Deterministic checks only: `design` (token contrast), `backend`, `frontend`, `docs-drift` (the
deterministic part), the `checks` job in `ai-review`. The AI comment does not block: if it is right,
the reviewer asks for a fix; if it is wrong, the reviewer says so in the thread.

## A developer's personal workflow

1. Take an issue labelled `ready-for-review` and read the acceptance criteria and recorded owner
   decisions. If a necessary behaviour is undecided, stop and return it to the owner rather than
   filling the gap with a design or implementation guess.
2. Ask the agent to draft `openspec/changes/<id>/` from the issue, the active regulations and
   applicable owner decisions; read `proposal.md` yourself — it is cheaper than reading code. If the
   task changes booking eligibility or window availability, the agent reads the skill
   `.skills/rule-change/SKILL.md`.
3. Give the agent the task «tests from the scenarios first, show me the red run», then the
   implementation.
4. Before the PR — the commands from `AGENTS.md`; if the agent made the same mistake twice, add a
   rule to `AGENTS.md` in the same PR.
5. In the PR, answer every AI review remark: «fixed», or «wrong, because…».
