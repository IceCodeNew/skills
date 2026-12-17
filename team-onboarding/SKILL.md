---
name: team-onboarding
description: Generate a paste-ready Markdown guide from recent project sessions, commands, integration usage and repository instructions. Use when helping a teammate set up a checkout and complete a first task. Not for provisioning accounts or evaluating individual performance.
when_to_use: team onboarding, onboard a teammate, generate a ramp-up guide, 新人入职指南, 团队上手指南
dispatch_intent: Build a project-specific onboarding guide from authorized activity and current repository evidence.
---

# Team onboarding

Produce one standalone Markdown guide from fresh checkout to one observable success, in the requested language and role-tailored when known.

## Scope & practices

- Default to repo root (even from subdirs) and last 30 days; respect narrower bounds. Use only authorized sessions matching this repo (include nested dirs, drop unrelated/ambiguous records, filter by event time).
- Read setup/contributing docs, manifests, task defs, and CI for the target dir. Report date range, sources, session count, and gaps separately; label repository-based if history is absent; stop and request docs or a sanitized session if neither supports a first step.
- Group activity by goal (dir, prerequisites, commands, tool calls, outcomes); collapse retries and prefer multi-session successes. Check commands against scripts/CI (current rules win); separate documented vs. observed steps; drop obsolete commands and unconfirmed fixes.
- For integrations (incl. MCP), note purpose, minimum access, readiness check, and required vs. optional; include tasks/agents/hooks only when workflow-relevant. Choose one small reversible first task with a clear success signal; never run setup, alter permissions, or publish.

## Deliverable

Return in chat (unless a path is specified): start with a paste-ready first message naming project, first task, files, and expected result (asking the agent to check prerequisites/access before editing), then relevant sections only:
- **Setup**: prerequisites in dependency order, access sources, readiness checks (env var names only for secrets).
- **First task**: working dir, fenced commands, expected output, documented failure recovery.
- **Daily work**: recurring goals → entry points, commands, integrations, review rules, repo-relative links.
- **Troubleshooting**: observed symptoms → verified remedies, recovery checks, unresolved blockers.

Paper-walk from a clean checkout to verify paths, commands, and order; strip personal paths, IDs, transcripts, private endpoints, credentials, and sensitive args.
