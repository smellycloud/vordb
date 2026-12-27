# vordb agent guide

Read `../AGENTS.md`, `../CONTEXT.md`, and `CONTEXT.md` before package work.

**Documentation:** Before writing, updating or reviewing package docs, README files,
docstrings, examples or diagrams, follow the
[VORDB documentation guide](docs/WRITING.md). Use its template and review checks.
Publish examples as Markdown code snippets; `.ipynb` files are local-only and
ignored by git.
Start from the [documentation map](docs/CONTEXT.md), the
[package overview](docs/overview.md) and the [architecture notes](docs/architecture.md).

## Skill routing

- SuperMatt selects the engineering flow, including TDD, QA, review, and shipping.
- ICM selects the nearest package contract and prevents unrelated workspace context.
- Caveman applies to Markdown, README content, agent context files, and Python docstrings. Remove filler while preserving every technical fact.
- Ponytail is mandatory for all code: use the smallest complete change, reuse existing interfaces, avoid speculative abstraction, and add focused tests for non-trivial logic.

## Non-negotiable implementation gate

Apply before writing, changing, or reviewing any code, SQL, schema, configuration or feature.

- Identify every external technology and its exact declared/pinned version from the manifests, lockfiles and Compose file: Python interpreter and standard library, every Python package, Spark, Sedona, Iceberg, ArcadeDB, RustFS, PostgreSQL, and every tool, method, class, function, SQL overload, type, design pattern or database feature touched.
- Read that exact version's official documentation and upstream examples for the API, signature, overload, configuration, integration pattern, error model, limitations and best practice.
- Check every tool, method, class, function, SQL overload, type and design pattern is supported by the pinned version and chosen tool. Check the current approach is the best supported way to do the task, not merely a working substitute: compare documented alternatives for correctness, edge cases (antimeridian, poles, CRS, nulls, precision) and cost. Do not keep or introduce a fallback or substitute known to work worse.
- Python code is not exempt. Check every standard-library and third-party class, method, function and pattern against the documentation for the pinned runtime and package versions.
- Design patterns and architecture choices must be checked against the official documentation of the tools and libraries they apply to.
- Do not implement from memory, prior versions, registry metadata, search snippets, copied examples, snapshots or assumptions.
- If the official documentation, pinned version or required behavior cannot be established, or the tool does not support the feature, stop and report the blocker. No feature exception exists.
- All code MUST go through the `ponytail` skill before any write or edit. Its principles are mandatory: smallest complete change, reuse existing interfaces, no speculative abstraction, focused tests for non-trivial logic.

## Package rules

- Use the source layout under `src/vordb/`.
- Put tests under `tests/`.
- Add a runtime dependency only after `/dependency-vetting` verifies its upstream project and install instructions.
- Implement from an accepted plan, spec, or ticket; do not invent public APIs during scaffolding or repair work.
- Keep network clients, storage adapters, and Spark execution behind explicit package interfaces.
- Run `python _tools/check.py` before every commit. Do not weaken Ruff, mypy, jscpd, or hook settings to make a failing change pass.
- Use Google-style docstrings and full type annotations on production code.
