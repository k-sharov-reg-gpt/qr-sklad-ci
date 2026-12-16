# Public CI mirror provenance and validation

- Private source repository: `k-sharov-reg-gpt/Project-Systems` (private).
- Source branch: `integration/qr-sklad-operational-mvp-2026-12-13`.
- Exact source snapshot reviewed for this mirror update: `f84fda2b348933020a71cc1eb4330b19f6c255dc`.
- Public CI mirror base before this update: `1094fdc36e8a48ba1afdea49b214787d72b07b9c`.
- This repository is an allowlisted test mirror, not a full source-repository copy.

## What is included

The mirror contains the QR-Sklad runtime, all 35 SQL migrations, PostgreSQL and unit tests, web application and lockfiles, least-privilege grant template, deployment syntax fixtures, backup/restore drill scripts, and release-bundle builder. A mirror-specific `scripts/prepare_and_validate_candidate.sh` has been added. It requires a clean checkout of the public mirror's `main` at its exact remote HEAD and Docker or Podman; it runs dependency lock generation/verification, web production build, disposable PostgreSQL 16 migrations twice, role/grant setup, the complete Python/PostgreSQL test suite, and compileall. It does not use host PostgreSQL, install host dependencies, commit or push generated files, or access production.

## Deliberate exclusions

The private repository is not copied wholesale. Private-only material, unrelated project files, data exports/CSVs, secrets, credentials, environment files, keys, and production configuration are excluded. The private staging-verification workflow is not copied into the public repository because it is a schema-changing workflow that requires protected staging secrets and reviewer controls. The public CI workflow independently runs the test, web-build, deployment-config syntax, backup/restore and staging-candidate bundle gates against the mirror commit.

## Evidence boundary

A green run validates only the exact public mirror commit shown in that run. The source snapshot SHA above records the source revision used for the comparison; it does not make the public mirror commit SHA equal to the private source SHA. Before treating a mirror result as evidence for a later private source revision, repeat the allowlist/content comparison and record both SHAs. No production deployment, production migration, PR merge, or release publication is authorized by this file.
