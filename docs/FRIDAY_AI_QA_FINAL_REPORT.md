# FRIDAY AI QA Engineering Report

**Run date:** 2026-12-16
**Repository base:** `9842116f03763a8cbaad495fe364eb89f6d1875e` (`main` / `origin/main` at start)
**QA branch:** `codex/friday-ai-qa`

## Executive result

The full backend regression suite, frontend tests, production build, Python compilation, and dependency consistency check passed. QA found and fixed one reproducible ML model schema issue: an entirely missing input column could be dropped by the median imputer, so the trained model no longer accepted the documented feature schema. The regression test now confirms that the feature is retained and inference succeeds.

The isolated browser workflow verified login, dashboard startup, topology creation and linking, device/IP configuration, ICMP packet delivery through router and switch hops, persisted route events, and settings persistence. A PowerShell manual testing guide is included for the broader repeatable workflow.

## Required status summary

| Status | Result |
| --- | --- |
| **COMPLETED AND VERIFIED** | Backend and frontend automated suites; production build; Python compilation; Python dependency check; isolated browser integration flow; change review and temporary test artifact cleanup. |
| **IMPLEMENTED BUT NOT FULLY VERIFIED** | Browser-level coverage of every documented workflow, including all failure/recovery combinations and all user/role permutations. Automated coverage exists for these areas, but not every path was repeated manually in the browser during this run. |
| **BLOCKED** | None for local QA. Remote push remains pending until the final remote-head check and commit. |
| **NOT IMPLEMENTED** | Physical network configuration/operations, live packet capture, full operating-system protocol-stack fidelity, email password reset, browser notification permissions, and production reverse-proxy deployment. Protocol simulations are intentionally simplified. |

## Repository and architecture audit

- Confirmed the requested desktop checkout was clean on `main`, at the same commit as `origin/main`, before work began.
- The desktop checkout is outside the writable workspace. Work was performed in the attached isolated Git worktree at `C:\Users\Meeran pasha\.codex\worktrees\friday-ai\FRIDAY-AI`, branched from that verified commit. The original checkout was not edited.
- Reviewed the Flask application, auth/security/API layers, SQLAlchemy persistence, network engine/topology/routing/monitoring/simulation modules, ML services, React/Vite frontend, and their tests and docs.
- The application uses a Flask API and SQLAlchemy-backed persistence alongside a React frontend with a Vite development proxy. Browser E2E ran against an isolated SQLite DB and dedicated ports.

## Changes made

### ML feature schema preservation

Changed the training pipeline to use `SimpleImputer(strategy="median", keep_empty_features=True)`. This keeps an entirely empty input feature in the transformed model matrix, preserving the fixed model schema for later prediction. Added a regression test that trains on a dataset whose `source_port` feature is entirely empty and checks the output width and prediction count.

### Documentation

- Added [Windows PowerShell manual testing guide](FRIDAY_AI_MANUAL_TESTING_GUIDE.md), covering setup, authentication, topology, switches, routers, links, IPs, routes, packet/envelope animation, ICMP, monitoring, analytics, alerts, failures, automatic/manual recovery, ML, settings, persistence, security checks, restart/recovery and troubleshooting.
- Added this final engineering report.

## Verification evidence

| Check | Result |
| --- | --- |
| Full backend suite, real local CIC-IDS2017 dataset available read-only during run | **101 passed**, 137.63s |
| Frontend unit/component suite | **11 passed**, 3 test files |
| Frontend production build | **Passed**, 102 modules transformed |
| Python compileall (`src`, `app.py`) | **Passed** |
| Python `pip check` | **Passed** — no broken requirements |
| `git diff --check` | **Passed** |
| Manual browser integration | **Passed** for the scope below |

The production build reports a Vite advisory that the main JavaScript chunk is 689.48 kB (222.04 kB gzip), above the 500 kB warning threshold. The build succeeds; code splitting or chunk tuning was not part of this defect fix.

### Browser integration scope

Using an isolated Flask server/database and a separate Vite proxy, the browser flow authenticated, created two hosts, a router and a Layer 2 switch, configured IPs/gateways and a VLAN, linked the devices, and sent ICMP from one host to another. The UI reported delivery. Persisted API events showed the route `host → router → switch → host`, the hop events, routing decisions and `PACKET_DELIVERED`. The Auto Resolve Incidents setting was toggled and confirmed to persist after reload.

The first browser attempt encountered a pre-existing service on the default local port. Only a login request was made before the endpoint/database mismatch was recognized. No topology, settings, packet or recovery mutation was made against that service. All write-oriented browser E2E checks were then rerun against the isolated test database. No destructive action was taken against the original project database.

## Feature coverage map

| Feature | Evidence / result |
| --- | --- |
| Authentication, roles, CSRF, sessions, lockout | Automated auth/security tests passed; browser administrator sign-in passed. |
| Topology, switches, routers, links, IP/subnet/gateway configuration | Topology and configuration API tests passed; browser-created and configured representative topology passed. |
| Routing and route choice | Static route, longest-prefix, router forwarding, and invalid route tests passed; browser event history confirmed the expected multi-hop route. |
| ICMP, packet simulation, envelope animation, pause/step/replay | Packet simulation tests passed; browser envelope ICMP reached the destination and persisted hop events. |
| Monitoring, health, alerts, analytics | Monitoring, measured incident, alert, recovery metrics, analytics and CSV tests passed. |
| Failure detection and automatic/manual recovery | Failure, verification, failover, manual resolution, auto-resolution and incident tests passed. Full browser coverage of every recovery path remains unverified. |
| ML integration | Dataset loading, training/evaluation persistence, prediction, authorization and traffic metrics tests passed. New all-empty-feature regression passed as part of the full suite. |
| Settings | Browser Auto Resolve setting persisted across reload; broader settings are limited to implemented options. |
| Frontend/backend/database integration | Isolated browser E2E created persisted state and retrieved packet route events via the frontend proxy. Backend readiness includes a DB-readiness check. |

## Security and data handling review

- Reviewed the final change set and scanned changed implementation/test/docs files for credentials and secret-like strings. The guide adds no fixed credentials; it instructs operators to enter local test credentials interactively. Password strings found in the ML test file are existing test fixtures, not newly introduced secrets.
- The test browser backend used a dedicated SQLite database and a test-only secret. The temporary database, temporary Vite QA proxy file, and temporary dataset junction were removed after verification. The junction was verified to target the original CIC dataset before it was removed; dataset contents were not changed.
- No `.env`, local database, model artifact, dataset, or generated build output is included in the intended commit.
- This is a source-level QA review and test run, not an external penetration test or production deployment security certification.

## Remaining limitations and release evidence

- Frontend test scripts include tests for the dashboard, packet view and topology workspace; no separate lint or typecheck script/configuration was present.
- Full human-operated manual guide workflows were documented but not all executed in the browser. The backend automated suite covers their principal API and domain behavior.
- Before the commit, `origin/main` was verified to remain at `9842116f03763a8cbaad495fe364eb89f6d1875e`; the commit and push results are recorded below.

## Commit and push

The reviewed changes were committed with subject `test: complete FRIDAY AI QA and fix ML schema` and pushed to `origin/main` as a fast-forward from the verified base. After push, `refs/heads/main` and local `HEAD` matched at `d81d61b48c026cdf86465a24ad0c5005b8809453`; the QA worktree was clean. This report update is included in a follow-up documentation commit on the same fast-forwarded branch.

## Recovery Management UI follow-up

The Recovery Management page now exposes automatic recovery monitoring/status, an administrator control for automatic incident closure after successful verification, and manual incident actions to restore a failed link, verify recovery, or resolve the incident with a note. Link restoration now also returns an administratively shut-down link to `UP` before refreshing the network engine. The manual testing guide's recovery section reflects these controls.

Follow-up verification: frontend suite **12 passed** across 3 files; production build **passed** (102 modules); focused backend restoration tests **2 passed**, including the administrative-state regression. The full backend suite was not rerun for this UI follow-up; the earlier 101-test full-suite result remains from the preceding QA commit.
