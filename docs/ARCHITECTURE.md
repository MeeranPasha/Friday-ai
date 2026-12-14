# FRIDAY AI Architecture

## Implemented stack

- Flask 3, Flask-SocketIO, Flask-Login, and Argon2
- SQLAlchemy and SQLite
- NetworkX-backed internal topology graph
- React 19, React Router, React Flow, and Vite
- Pandas, NumPy, scikit-learn, Isolation Forest, and joblib

## Runtime flow

```text
React dashboard and topology editor
        |
        v
Flask JSON and Socket.IO APIs
        |
        v
SQLAlchemy persistence
        |
        +--> NetworkEngine / NetworkX topology
        +--> Monitoring, incidents, and recovery verification
        +--> Imported traffic observations
        +--> CIC-IDS2017 preprocessing and Isolation Forest
        +--> Decisions and alerts
```

## Network workflow

1. Administrators create a network in the React Flow editor or import a neutral
   JSON topology.
2. Device and link mutations are validated by Flask and persisted through
   SQLAlchemy.
3. `NetworkEngine.refresh()` rebuilds the operational NetworkX graph.
4. Monitoring and failure injection update simulated component state.
5. The routing table combines connected networks with configured static and
   default routes. A router or layer-3 switch selects its own matching route
   by longest prefix and metric; NetworkX resolves only the layer-2 segment
   toward that route's next hop. Routers without a matching route fail
   forwarding rather than borrowing a global shortest path.
6. Recovery verification sends persisted ICMP simulation probes through the
   active route and succeeds only when the simulated packet is delivered.
7. Health, incidents, and alerts are recalculated and emitted through Socket.IO.

The application does not control physical devices or require an external
network simulator. A bounded ICMP reachability simulation uses the persisted
graph, endpoint IP syntax/family, component state, configured link latency and
loss, and TTL handling at supported router types. This is not a full IP
forwarding or protocol-stack implementation. Connected, static, and default
routes use longest-prefix and metric selection. When routers are configured,
each router makes a hop-by-hop forwarding decision from its own table, with a
bounded hop limit and explicit missing-route/loop failures. In topologies
without routers, NetworkX continues to resolve layer-2 paths for simple
demonstrations.

The latest 100 topology edit records are persisted as before/after
configurations.
Administrator-only undo and redo operations use the current topology version,
preserve operational health state, and discard the redo branch after a new
configuration edit. The additive `topology_history_entries` table is created
by the application's existing `db.create_all()` startup step; existing
topology and simulation rows are not rewritten.

## Packet event execution

The UI starts asynchronous ICMP runs with `POST /api/simulation/packets` and
`execution_mode: "live"`. `PacketSimulationManager` advances the existing
packet decision logic one event at a time; it does not accept a client-selected
route or client-supplied result. Packet lifecycle states are persisted as
`CREATED`, `QUEUED`, `IN_PROGRESS`, `HOP_ARRIVED`, `PROCESSING`, `FORWARDED`,
then one of the terminal states `DELIVERED`, `FAILED`, `DROPPED`, or
`CANCELLED`. State transitions are checked by the worker.

Each event is committed to SQLAlchemy before it is emitted on the
simulation-specific Socket.IO room. The run-wide sequence is monotonic, and
`GET /api/simulation/runs/<id>/events?after_sequence=N` replays missed events
in bounded pages. Rooms and REST endpoints are restricted to the run owner or
an administrator. The browser de-duplicates sequence numbers, buffers gaps,
and replays missing events after reconnecting.
Changing a user's role or active status revokes that user's existing simulation
room memberships; disconnected socket identities are removed from the
connection registry.

Pause, resume, single-event step, stop, and speed controls operate on the
server-side worker, not just CSS. Link traversal playback uses a bounded
100–2000 ms visualization interval scaled by speed; packet latency metrics
remain the sum of configured link latency, not wall-clock animation time.
Live run execution controls and scheduling are held in memory by one
`PacketSimulationManager` per application process. Event history and current
packet/run state are persisted. A process restart marks queued/running runs
failed with `SERVER_RESTARTED`; active runs are not resumed. There is no
automatic event-retention/cleanup job yet.

## AI/ML workflow

```text
CIC-IDS2017 CSV files or persisted traffic observations
        |
        v
schema validation, preprocessing, and duplicate handling
        |
        v
13-feature numeric frame
        |
        v
median imputation + standard scaling
        |
        v
Isolation Forest training and held-out label evaluation
        |
        v
persisted model, evaluation, prediction, decision, and alert
```

Benchmark dataset records, submitted application observations, and any future
simulation-derived flows must retain distinct provenance. Simulated packet
flows are not currently generated by FRIDAY's network graph; persisted ICMP
simulation outcomes are not submitted to the anomaly model.

## Authoritative state

- SQLAlchemy is the persistence source.
- `calculate_network_health()` is the shared network-health source.
- `NetworkEngine` is rebuilt from persisted device and link state.
- React components refresh from Flask and reconcile on Socket.IO events.
- ML status and evaluation pages read persisted model metadata and evaluation
  rows.

## Simulation boundary

The current engine represents topology connectivity and component state in a
NetworkX graph. The packet simulation API records bounded ICMP reachability
results and engine-generated event timelines against that graph. It does not
capture live packets, implement ARP, TCP/UDP, interface-level forwarding,
queueing, or bandwidth constraints, and it does not configure physical
routers and switches. The live UI animates only along the engine's selected
route and uses the event stream for hop progression. Recovery verification
uses actual simulated ICMP packets, not live network probes. Live multi-packet
requests are bounded and events are interleaved by one worker; link
transmissions are not modeled as independent concurrent bandwidth-sharing
flows.
