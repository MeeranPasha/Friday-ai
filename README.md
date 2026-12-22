# FRIDAY AI

FRIDAY AI (Fault Recovery and Intelligent Defense Assistant) is a Flask,
SQLAlchemy, NetworkX, and React application for simulated network monitoring,
failure detection, route failover, recovery verification, alerts, incidents,
auditing, and analytics.

## Current implementation status

Implemented:

- Secure username/password login with Argon2
- Flask-Login sessions and account lockout
- CSRF-protected mutations
- Administrator and Security Analyst roles
- Admin and SOC React dashboards
- Database-backed topology and NetworkX route calculation
- Device/link management, link restoration, and loadable topology snapshots
- Validated subnet, gateway, VLAN, interface, and duplicate-IP configuration
- Per-device connected/static/default route tables with longest-prefix selection
- Topology version checks to reject stale editor writes
- Startup-initialized NetworkX engine and persisted dashboard metrics
- A shared backend network-health calculation exposed at `GET /api/network/health`
- Live dashboard reconciliation after Socket.IO reconnects and state changes
- Bounded monitoring thread and persisted observations
- Confirmed-failure incidents with duplicate suppression
- Simulated backup-route activation
- Consecutive recovery verification
- Persisted alerts and incident audit events
- Audited manual incident resolution with a required note
- Administrator-configurable automatic incident resolution after verified recovery
- Socket.IO real-time event delivery
- Owner-scoped, persisted per-hop ICMP events with live playback controls
- Recovery metrics and CSV export
- Security response headers
- Disabled real-network adapter boundary
- Persisted imported traffic observations
- Reusable preprocessing and feature schema for network-flow records
- CIC-IDS2017/UNSW-style CSV aliases and chunked dataset loading
- Isolation Forest training, persisted model artifacts, predictions, and evaluations
- Persisted ML decisions and deduplicated anomaly alerts
- ML and network-performance dashboard sections
- Native React Flow topology editor with device/link configuration and JSON import
- FRIDAY-owned NetworkX topology and failure simulation
- Bounded packet reachability simulation with bandwidth, link queues, congestion events, and persisted timelines
- Educational ARP, UDP, TCP, DNS, and DHCP workflows backed by real topology routes and persisted results
- Recovery verification using delivered simulated ICMP packets
- Professional light-theme login and command-centre interface

Not implemented:

- Physical SNMP, NETCONF, RESTCONF, or SSH operations
- Authorized live packet capture or flow-export integration
- Full OS protocol-stack fidelity, live interface forwarding, and live packet capture
- Email-based password reset delivery
- Browser notification permission integration
- A production reverse-proxy deployment configuration

NetworkX graph changes represent simulation state only. They do not configure
physical network devices.

Command Centre health comes from one backend calculation. A verified failover
with the failed component still down is `DEGRADED`; health becomes `HEALTHY`
only when all components are operational, connectivity is verified, and
monitoring data is current. Missing or stopped monitoring is reported as
`UNKNOWN`. Automatic incident resolution is disabled by default and can be
enabled by an administrator under Settings. Manual resolution requires a note
and does not restore a failed device or link.

## Test-fixture topology (not created in the application)

- Hosts: `h1`, `h2`
- Switches: `s1`, `s2`, `s3`, `s4`
- Primary: `h1 -> s1 -> s2 -> s4 -> h2`
- Backup: `h1 -> s1 -> s3 -> s4 -> h2`

## Windows PowerShell setup

From the project root:

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt

$env:FRIDAY_SECRET_KEY = [Convert]::ToBase64String((1..32 | ForEach-Object { Get-Random -Minimum 0 -Maximum 256 }))
$env:FRIDAY_DATABASE_URL = "sqlite:///../instance/friday.db"
$env:FRIDAY_COOKIE_SECURE = "false"

python -m flask --app app init-roles
python -m flask --app app create-admin
python -m flask --app app run --host 127.0.0.1 --port 5000
```

In a second PowerShell:

```powershell
cd "C:\Users\Meeran pasha\Desktop\FRIDAY-AI\dashboard\frontend"
npm install
npm run dev -- --host 127.0.0.1 --port 5173
```

Open `http://127.0.0.1:5174/login`. Monitoring starts automatically by default;
set `FRIDAY_MONITORING_AUTOSTART=false` to start it manually from the Monitoring
controls instead. Confirmed failures generate alerts and use NetworkX to select
and verify an available failover route automatically. Failure injection, route
failover, and recovery verification change simulated application state only;
they do not control physical network devices.

Set `FRIDAY_COOKIE_SECURE=true` only when serving the application through HTTPS.

## Create or reset a demonstration account

Use the existing CLI; do not edit the SQLite database manually:

```powershell
python -m flask --app app init-roles
python -m flask --app app create-admin
```

The CLI prompts for a username, email and password. This is the account used to
demonstrate administrator topology, monitoring, ML training and settings.

## Standalone topology workflow

### Recorded Alerts and packet tool

The Command Centre **Recorded Alerts** section provides separate `ALL`,
`CRITICAL`, `WARNING`, `INFORMATIONAL`, `RECOVERY`, and `RESOLVED` tabs. Tabs
filter the real persisted alert records and display accurate counts; resolved
alerts are identified by record status, and warning alerts include warning,
high, medium, and low network/incident severities where applicable.

The Network Topology toolbar includes a draggable `Create Packet` tool. Select
the tool, click a source device, click a different destination device, and
start the ICMP simulation. FRIDAY submits the source and destination IDs to
`POST /api/simulation/packets`, subscribes to the existing persisted simulation
room, and moves the packet marker only from `simulation:event` data emitted by
the backend engine. Link highlights and destination delivery use the same
backend events and persisted packet status.

The packet marker is a transparent envelope-style SVG inspired by Cisco
Packet Tracer. It has motion effects, but its position and state are not
time-based success predictions: movement begins at the backend-selected route
and delivery is recorded only when the packet engine emits `PACKET_DELIVERED`.

The first packet tool is intentionally limited to implemented ICMP
simulations. UDP/TCP protocol workflows remain available in the existing
Packet Simulation view; ARP, DNS, and DHCP are simplified educational protocol
workflows rather than OS protocol stacks.

FRIDAY AI builds its own persisted network topology in the React Flow editor.
Administrators can add, connect, configure, move, remove, snapshot, and import
neutral JSON topologies. The latest 100 edits can be undone and redone; history
is persisted and branches are discarded after a new edit following an undo.
IP/subnet, gateway, interface addresses, VLANs, and link parameters are
validated; edits can include the topology version to prevent stale overwrites.
Imported device and link health remains unobserved; configuration data is not
treated as proof of live connectivity. No external network simulator is
required or controlled.

Topology JSON imports use `POST /api/topology/import` and replace the current
topology after validation. The importer accepts `devices`/`nodes` and
`links`/`connections`/`edges` arrays, validates identifiers, device/link types,
addresses, endpoint references, and supported link properties, and returns
warnings for disconnected or unobserved components.

Five persisted demonstration topologies are available in the topology editor:
`Basic Office Network`, `Redundant Network`, `Enterprise Office Network`,
`College Campus Network`, and `Advanced Data Center Network`. Administrators
can list them with `GET /api/topology/demos` and load one with
`POST /api/topology/demos/<demo-id>/load`. Loading replaces the current
topology data but does not create or alter packet history or incident records.
After loading or editing, `GET /api/topology/readiness` reports missing IP
addresses, duplicate IPs, disconnected segments, and endpoint routes that the
simulation cannot validate.
The Redundant Network includes a primary router path and a backup router path
for controlled link-failure and recovery verification exercises.
The Basic Office Network also includes a primary switch path and an independent
backup switch path, so a primary office-link failure can activate the backup
path and verify destination delivery.

The Redundant Network uses:

- Host A `192.168.1.10/24`
- Router A LAN `192.168.1.1/24`
- Router A → Router B point-to-point `10.0.12.0/30`
- Router A → Router C point-to-point `10.0.13.0/30`
- Router C → Router B point-to-point `10.0.23.0/30`
- Router B LAN `192.168.2.1/24`
- Host B `192.168.2.10/24`

The primary route is `Host A -> Switch A -> Router A -> Router B -> Switch B -> Host B`.
The backup route is `Host A -> Switch A -> Router A -> Router C -> Router B -> Switch B -> Host B`.

NetworkX graph changes represent FRIDAY's simulation state only. Failure
injection, route selection, packet reachability simulation, and recovery
verification do not configure physical network devices. ICMP simulation is a
bounded graph-based model, not a complete IP or protocol-stack simulator.
Connected routes and configured static/default routes use longest-prefix and
metric selection. When routers or layer-3 switches are present, forwarding is
hop by hop: each forwarding device must select a matching route from its own
routing table, and the topology graph is used only to resolve the layer-2
segment to that route's next hop. A topology containing no router retains the
simple NetworkX path behavior for layer-2 demonstrations.

Topology history is available through the administrator-only
`POST /api/topology/undo` and `POST /api/topology/redo` endpoints. Requests from
the editor include `If-Match` with the loaded topology version; stale history
operations are rejected rather than overwriting newer edits. Runtime health
state is not rolled back by configuration undo/redo.

## Traffic and ML workflow

The system accepts structured traffic observations through
`POST /api/traffic/observations` with the `CSV_DATASET` or `APPLICATION_LOG`
source label. The label is supplied by the caller and is not independent proof
of provenance. Simulated traffic and `LIVE_CAPTURE` records are rejected:
neither represents an available packet source. The monitoring worker records
NetworkX component health only; it does not manufacture packet or traffic
records. Live packet capture is not implemented.
Packet/traffic records should appear only when actual records are imported or
submitted by a supported source, with their source label visible.

The current topology is FRIDAY's native NetworkX simulation. The application
does not scan for, launch, or depend on an external network simulator.

Administrators and security analysts can run bounded ICMP reachability checks
through `POST /api/simulation/packets`. The dashboard uses
`execution_mode: "live"` for a backend-driven run; omit that field for the
legacy synchronous response. Results and engine-generated event timelines are
persisted. `GET /api/simulation/packets` lists recent packets,
`GET /api/simulation/runs/<id>` returns current run state, and
`GET /api/simulation/runs/<id>/events?after_sequence=N` replays ordered events.
Pause, resume, step, stop, and speed controls are available at
`POST /api/simulation/runs/<id>/<action>`.

The model uses endpoint IP syntax/family, the selected connected/static route
and NetworkX path, component state, configured link latency/loss, and TTL at
supported router types. Recovery verification is successful only when its
simulated ICMP verification packets are delivered. The frontend animates
packets only over the backend-selected route. The
live event worker and playback controls are in-memory per application process;
events and packet/run states are persisted. Unfinished runs are marked failed
after a server restart and are not resumed. Automatic event retention is not
configured. Protocol workflows are simplified educational simulations, not
complete OS protocol stacks. Completed packet flows can be converted into a
persisted `SIMULATED_FLOW` observation and sent through the existing
Isolation Forest pipeline via
`POST /api/simulation/packets/<packet_id>/flow/predict`.

An administrator can train an Isolation Forest model from at least 20 persisted
traffic observations:

```powershell
# Log in to obtain a CSRF token, then use the authenticated API or dashboard.
POST /api/ml/train
```

Training can also accept a local CIC-IDS2017-style or UNSW-NB15-style CSV:

```powershell
POST /api/ml/train
Content-Type: multipart/form-data

dataset=@C:\path\to\dataset.csv
```

The loader validates the CSV, processes it in chunks, maps common CIC/UNSW
column names and labels, rejects incompatible numeric values, and preserves
missing values for scikit-learn median imputation. Models are stored in the
protected Flask instance directory. Dataset files are not downloaded by the
application. The user must obtain them separately and verify their license.

The Isolation Forest decision direction is documented in prediction evidence:
higher decision-function scores are more normal, while `predict=-1` is mapped
to `ANOMALOUS`. The score is not a calibrated probability.

## Test

```powershell
Set-Location "C:\Users\Meeran pasha\Desktop\FRIDAY-AI"
.\friday_env\Scripts\python.exe -m pytest -q

cd "C:\Users\Meeran pasha\Desktop\FRIDAY-AI\dashboard\frontend"
npm run build
```

Frontend tests:

```powershell
cd "C:\Users\Meeran pasha\Desktop\FRIDAY-AI\dashboard\frontend"
npm test
npm audit
```

## API overview

- `POST /api/auth/login`
- `POST /api/auth/logout`
- `GET /api/auth/me`
- `GET/POST /api/admin/users`
- `PATCH /api/admin/users/<id>`
- `GET /api/topology`
- `POST/PATCH/DELETE /api/topology/devices`
- `POST/DELETE /api/topology/links`
- `POST /api/topology/links/<id>/restore`
- `GET/POST /api/topology/snapshots`
- `POST /api/topology/snapshots/<id>/load`
- `POST /api/simulation/failure`
- `POST /api/incidents/<id>/verify`
- `GET /api/incidents`
- `GET /api/alerts`
- `POST /api/alerts/<id>/acknowledge`
- `POST /api/alerts/<id>/resolve`
- `GET /api/recovery/metrics`
- `GET /api/recovery/history`
- `GET /api/analytics/trends`
- `GET /api/reports/incidents.csv`
- `GET/POST /api/monitoring/status|start|stop|check`
- `GET /api/monitoring/observations`
- `POST /api/topology/import`
- `POST /api/simulation/protocol`
- `POST /api/simulation/packets`
- `POST /api/simulation/reset`
- `POST /api/simulation/packets/<packet_id>/flow/predict`
- `GET /api/analytics/trends`
- `GET /api/analytics/metrics`
- `GET /api/ml/datasets/cic-ids2017`
- `POST /api/ml/train/cic-ids2017`

## Roles

Administrator:

- Full dashboard and topology management
- User role/status management
- Monitoring control
- Failure simulation
- Audit review
- Network-mode configuration

Security Analyst:

- Dashboard and topology visibility
- Incident and alert investigation
- Alert acknowledgement/resolution
- Authorized monitoring checks and recovery verification
- No user or topology mutation permission

## Security

Passwords are hashed with Argon2id. Secrets are provided through environment
variables and are never stored in frontend code. Mutating API operations require
a session CSRF token. Backend role checks are independent of React visibility.
