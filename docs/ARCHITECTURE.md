# FRIDAY AI Architecture

## Implemented stack

- Flask 3 and Flask-SocketIO
- Flask-Login and Argon2
- SQLAlchemy and SQLite
- NetworkX
- React 19, React Router, React Flow and Vite
- Pandas, NumPy, scikit-learn, Isolation Forest and joblib

## Runtime flow

```text
React Dashboard
      |
      v
Flask JSON and Socket.IO APIs
      |
      v
SQLAlchemy persistence
      |
      +--> NetworkEngine / NetworkX topology
      +--> MonitoringService
      +--> Recovery and incident services
      +--> Traffic observation models
      +--> Preprocessing and Isolation Forest
      +--> Decision records and alerts
          +--> Packet Tracer integration adapter
```

## Network workflow

1. Administrator creates or loads a persisted topology.
2. React Flow sends validated device/link mutations to Flask.
3. SQLAlchemy updates the device/link records.
4. `NetworkEngine.refresh()` rebuilds the operational NetworkX graph.
5. Failure injection or monitoring marks a component failed.
6. Monitoring creates an incident and optional alert.
7. NetworkX ranks available routes.
8. Recovery verification checks every node and edge.
9. The incident resolves only after approved successful verification.
10. Health and dashboard state are recalculated and emitted over Socket.IO.

## AI/ML workflow

```text
CIC-IDS2017 CSV files
        |
        v
schema validation and duplicate removal
        |
        v
13-feature preprocessing
        |
        v
median imputation + standard scaling
        |
        v
Isolation Forest training
        |
        v
held-out label evaluation
        |
        v
persisted model and MLEvaluation
        |
        v
prediction + DecisionRecord + Alert
```

## Authoritative state

- SQLAlchemy is the persistence source.
- `calculate_network_health()` is the shared network-health source.
- `NetworkEngine` is rebuilt from persisted device/link state.
- React components refresh from Flask and reconcile on Socket.IO events.
- `ML status` and evaluation pages read persisted model metadata and evaluation rows.

## Cisco Packet Tracer integration boundary

Cisco Packet Tracer may provide topology and operator-confirmed simulation
observations. FRIDAY AI uses a modular adapter that:

1. Launches a discovered/local Packet Tracer executable where permitted.
2. Accepts only a structured FRIDAY JSON topology exchange.
3. Normalizes devices and links into SQLAlchemy records.
4. Rebuilds the internal NetworkX graph from that same persisted topology.
5. Processes disconnect/restore/status observations through the shared incident
   and recovery services.

The adapter intentionally does not parse `.pkt` binary files or claim an
undocumented REST/Python API. Physical configuration and direct Packet Tracer
control are not implemented.

## Simulation boundary

The application changes NetworkX graph and database state only. It does not
capture live packets or configure physical routers and switches.
