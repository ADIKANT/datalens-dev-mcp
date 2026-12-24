# AGENTS.md

This repository owns the local `datalens-dev-mcp` Python stdio server.

## Ordinary dashboard work

- Work from the exact dashboard project or subproject root. Use its local context; do not substitute the server repository.
- Use the installed DataLens domain skills and typed public tools. Do not read server source or run server tests for an ordinary dashboard request.
- For each change define the observable result and an independent comparison. Check the affected controls through selection and reset, waiting for all consumers. Report behavior and evidence gaps. See [checks by change](skills/datalens-dashboard/references/decision-quality.md#checks-by-change).
- Use scoped API reads, save/readback, publish-from-saved, and published readback. When rendered evidence is required, use Browser read-only after API and applicable data checks.
- An explicit request authorizes its clear target, scope, and delivery steps. Show a compact plan for substantial changes and continue without repeated plan/save/publish questions. Read-only means no writes; save-only means no publish. Stop for an unresolved target, conflicting constraints, expanded scope, or a real access boundary.
- Scoped cleanup retains fresh dependency preview, exact machine `confirmed_delete`, preserve checks, and readback. A clear request for those deletions is authorization; the machine scope is not proof of a new human reply. Reconcile preview drift and ask only if it creates a real scope conflict.
- Preserve an existing object's technology. Use Wizard for new standard charts, Editor/JavaScript only by direct request or a documented gap, and QL only by direct request.
- Never guess IDs or expose secrets. Work on user-authorized DataLens objects within current technical rights, including working dashboards. A dashboard request does not authorize ACL changes, upstream production database writes, or changes to unowned objects.
- Distinguish a model question, native permission event, and automatic reviewer result. `outcome=allow` is not a pending human prompt. Respect real host restrictions; do not change global approval settings or external skills to bypass them.

## Server maintenance

- Read only the owners and documentation causally required for the defect. Preserve useful dirty work and keep raw corpora, sessions, runtime receipts, caches, credentials, and private object data out of Git.
- Keep one typed backend and the direct authoring/read/write services. Do not add a task compiler, journal/workflow, generic executor, or parallel runtime framework.
- Follow [behavior checks](docs/testing/behavior-checks.md). Reproduce the actual failure, establish an independent expected result, fix the owner and run focused then affected tests. Capture the relevant negative or preservation case. Run examples from the guide, exercise interactions and measure repeated work where relevant.
- Keep a test when it can catch a distinct failure or required contract gap. Consolidate equivalent cases. Test counts, keyword matches and arbitrary timing thresholds are poor release criteria. Avoid repeated full suites or builds during diagnosis.
- Treat commits, pull requests, issues, and release notes as public. Use generic behavior and synthetic evidence; never publish private names, IDs, prompts, local paths, or credential material.

## Release and final delivery

- Verify affected offline behavior and autonomous decisions. Once behavior is frozen run the final full suite with `--verify-domain-coverage` and the relevant browser checks. A live claim requires a controlled run-owned canary and cleanup.
- Deliver through a feature branch and Pull Request; never direct-push or force-push `main`.
- After merge, build and install from clean exact `origin/main`, install the plugin skills, verify import from `site-packages` without `PYTHONPATH=src`, the closed tool surface, auth/read probes, and an ordinary task from an exact dashboard subproject.
