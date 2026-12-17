---
name: team-onboarding
description: Generate a paste-ready Markdown guide from recent project sessions, commands, integration usage and repository instructions. Use when helping a teammate set up a checkout and complete a first task. Not for provisioning accounts or evaluating individual performance.
when_to_use: team onboarding, onboard a teammate, generate a ramp-up guide, 新人入职指南, 团队上手指南
dispatch_intent: Build a project-specific onboarding guide from authorized activity and current repository evidence.
---

# Team onboarding

Give a new teammate a short path from a fresh checkout to one observable success. Write in the requested language and tailor the first task to the teammate's role when known.

## Establish scope

- Use the requested project and time range. Default to the current repository and the last 30 days. Resolve the repository root even when starting in a subdirectory. Respect narrower access boundaries.
- Use only authorized project records. Match sessions by repository identity or working directory within the root. Include nested directories, exclude unrelated repositories and skip records whose attribution is unclear. Filter by event time where available.
- Review current contribution instructions, setup docs, manifests, task definitions and CI workflows. Identify which instructions apply to the target directory.
- Report the date range, sources used, session count where known and reasons for gaps to the requester separately. If history is unavailable, label the result as repository-based. If neither source supports a concrete first step, request the missing setup document or a sanitized successful session and stop.

## Reconstruct working practices

1. Group activity by goal, such as starting a service or checking a change. For each goal, trace the working directory, prerequisites, command sequence, tool calls and observed outcome. Collapse retries within one session. Prefer workflows that succeeded across distinct sessions.
2. Check commands against current scripts and CI. Follow current project rules when history conflicts. Distinguish documented steps from observed successes. Omit obsolete commands and unconfirmed fixes.
3. For each relevant integration, including MCP servers, explain which task needs it, the minimum access documented and a safe way to confirm readiness. Separate optional conveniences from required dependencies. Include reusable project tasks, agents or hooks only when they affect the workflow.
4. Choose a small, reversible first task with a clear success signal. Describe how to check the result. Do not run setup, change permissions or publish anything as part of writing the guide.

## Return one standalone Markdown guide

Start with a first message the teammate can paste into a new session. Name the actual project, first task, relevant files and expected result. Ask the receiving agent to check prerequisites and report missing access before making changes.

Then include the following sections, omitting irrelevant ones.

- **Setup** — List prerequisites in dependency order, where to obtain access and how to check each requirement. Use variable names only for secrets.
- **First task** — Give the starting directory, exact project commands in fenced blocks, expected output and a recovery step for a documented failure.
- **Daily work** — Map recurring goals to entry points, commands, integrations and review requirements. Link to repository-relative sources for details.
- **Troubleshooting** — Pair observed symptoms with verified remedies and a way to confirm recovery. Flag unresolved blockers explicitly.

Before returning the guide, walk through it from a clean checkout on paper. Check paths, command names and ordering. Remove personal paths, identifiers, raw transcripts, private endpoints, credentials and sensitive arguments. Return the guide in the conversation unless the requester specifies a destination.
