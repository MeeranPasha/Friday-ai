# FRIDAY AI — Phase 2 Final Project Report

## 1. Project overview

FRIDAY AI is a 5th-semester Computer Networks mini-project implementing a
NetworkX-based simulated network, backup-route recovery, monitoring, incidents,
alerts, an Isolation Forest anomaly detector, and an integrated React command
centre.

## 2. Implemented modules

- Flask authentication, role authorization, CSRF protection and audit logging
- SQLAlchemy/SQLite topology, incidents, alerts, observations and ML records
- React Flow topology creation, editing, persistence and snapshots
- NetworkX graph building, alternate-route ranking and recovery verification
- Device/link monitoring and simulated failure injection
- Manual and verified automatic incident resolution
- CIC-IDS2017 discovery, preprocessing, training and evaluation
- Isolation Forest persistence and prediction
- Decision records and deduplicated ML anomaly alerts
- Command Centre, ML Analytics and network/recovery dashboards
- Empty topology and operational counters are loaded from backend queries; no
  topology is seeded on application startup
- Monitoring records simulated NetworkX component health and does not create
  packet or traffic records

## 3. Architecture

```text
React + React Flow
        |
        v
Flask APIs + Socket.IO
        |
        v
SQLAlchemy + SQLite
        |
        +--> NetworkX simulation/recovery
        +--> Monitoring observations
        +--> Isolation Forest/ML evaluation
        +--> Alerts, incidents and decisions
```

## 4. CIC-IDS2017 methodology

The dataset is discovered recursively under `MachineLearningCSV/`.
The implementation reads all eight CSV files, validates schemas, removes
duplicate feature rows, removes non-finite and negative invalid values,
handles missing values with median imputation and uses 13 documented features.

The actual 300,000-record demonstration run used:

- Random seed: 42
- Normal records: 165,777
- Attack records: 134,223
- Invalid/rejected rows: 108
- Training split: normal rows in a stratified 75 percent training split
- Evaluation split: held-out stratified 25 percent test split
- Isolation Forest contamination: 0.05
- Estimators: 200

Actual held-out metrics:

| Metric | Value |
|---|---:|
| Accuracy | 0.576293 |
| Precision | 0.646894 |
| Recall/detection rate | 0.116671 |
| F1-score | 0.197687 |
| False-positive rate | 0.051564 |
| Detection rate | 0.116671 |

Confusion matrix:

```text
[[3915, 29641],
 [2137, 39307]]
```

Isolation Forest is an unsupervised anomaly detector, not a calibrated
supervised attack classifier. The anomaly score is not a probability.

## 5. Network recovery methodology

The network engine removes failed devices and links from the operational graph.
Alternate routes are calculated with NetworkX and ranked by hop count and weight.
Recovery is verified only when every selected route node and edge is available.
The failed component remains down until restored; incident closure and
component restoration are separate operations.

## 6. Demonstration script

1. Start Flask and Vite.
2. Create an administrator account using the CLI if no account exists.
3. Log in and open the Command Centre.
4. Open Network Topology and create a host, switches and a server.
5. Connect a primary link and a backup route.
6. Save the topology.
7. Inject a simulated link failure.
8. Show the incident and backup route.
9. Verify recovery or restore the link.
10. Open ML Analytics.
11. Train or load the CIC-IDS2017 model.
12. Show the real evaluation metrics and confusion matrix.
13. Generate a prediction and show its alert, prediction and decision record.
14. Show final network health and incident status.

## 7. Verification

- Backend pytest suite: 63 tests passed.
- Frontend Vitest suite: 2 tests passed.
- Frontend production build: passed.
- npm audit: 0 vulnerabilities.
- `git diff --check`: passed.
- Browser login page: loaded with backend and database status connected.
- Browser-level authenticated dashboard verification remains dependent on the
  actual local account password being known; no database password was changed.

## 8. Limitations

- Live packet capture is not implemented.
- Physical SNMP/NETCONF/RESTCONF/SSH control is disabled.
- CIC-IDS2017 uses 13 derived numerical features.
- The demonstration model uses a bounded deterministic dataset sample.
- The evaluated model is moderate and should not be described as production-grade.
- No complete Playwright/Cypress browser suite is installed.
- Cisco Packet Tracer supports structured topology JSON import and launch/status
  assistance. Direct `.pkt` parsing and an undocumented direct API are not
  implemented.
