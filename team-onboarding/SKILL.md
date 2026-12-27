---
name: team-onboarding
description: "Generates a paste-ready Markdown onboarding guide from authorized recent project sessions, commands, integration usage, and current repository instructions. Use whenever helping a new teammate set up a checkout and complete a first verified task. Not for provisioning accounts or evaluating individual performance."
when_to_use: "team onboarding, onboard a teammate, ramp-up guide, 新人入职指南, 团队上手指南"
dispatch_intent: "Build a project onboarding guide from authorized activity and current repository evidence"
---

# Team onboarding

Give a new teammate the shortest verified path from a fresh checkout to one observable success, in the requested language and tailored to their role. Do not run setup, change permissions, or publish anything while authoring.

## Context and verification

- Resolve the repository root even when starting in a subdirectory, default to the last 30 days (respect narrower bounds, filter by event time where available), and use only authorized project records matched by repo identity or working dir (including nested dirs, excluding unclear records).
- Read current docs, contribution rules, manifests, task definitions, and CI, identifying which instructions apply to the target directory; current repo rules override history.
- Report date range, sources, session count, and gaps separately; label repo-only guides clearly, or stop and ask for setup docs / a sanitized session if no concrete first step is supported.
- Group activity by goal, collapse retries, prefer multi-session successes, verify commands against current scripts/CI, drop obsolete ones, distinguish documented steps from observed successes, include reusable project tasks/agents/hooks only when they affect the workflow, separate required vs optional integrations (MCPs, minimum access, readiness checks), and pick one small, reversible first task with a clear success signal.

## Deliverable format

Start with a paste-ready prompt for a new session naming project, first task, files, expected result, and a prerequisite/access check before edits. Include only applicable sections:
- **Setup**: prerequisites in dependency order, access source, check commands, secret var names only.
- **First task**: cwd, exact fenced commands, expected output, documented-failure recovery.
- **Daily work**: goals mapped to entry points, commands, integrations, review rules, and repo-relative links.
- **Troubleshooting**: observed symptoms, verified fixes (omit unconfirmed fixes), recovery checks, open blockers.

Dry-run on paper from a clean checkout, strip personal paths, identifiers, raw transcripts, private endpoints, credentials, and sensitive arguments, and return in chat unless a path is given.
