# QR-Sklad CI

This repository is a public, isolated CI mirror for validating selected QR-Sklad application components.

## Scope

- Contains only files intentionally reviewed and approved for public CI use.
- Runs automated checks against disposable test infrastructure.
- Is not the source of truth for the project.
- Is not a deployment source and must never be used to deploy to production.

## Safety

- Do not add credentials, tokens, private keys, database connection strings, customer data, inventory data, production configuration, internal documentation, backups, logs, or private repository history.
- CI must use least-privilege permissions and disposable test databases.
- Never connect CI jobs to production services or databases.
- Changes are published only after reviewing the exact files being added.

## Status

The repository has been created. The application source and CI workflows have not yet been published or validated. A README alone does not indicate that tests are configured or passing.
