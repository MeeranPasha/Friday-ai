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
- Recovery metrics and CSV export
- Security response headers
- Disabled real-network adapter boundary
- Persisted traffic and application-generated simulation observations
- Reusable preprocessing and feature schema for network-flow records
- CIC-IDS2017/UNSW-style CSV aliases and chunked dataset loading
- Isolation Forest training, persisted model artifacts, predictions, and evaluations
- Persisted ML decisions and deduplicated anomaly alerts
- ML and network-performance dashboard sections
- Premium JARVIS-inspired login and command-center interface
- Structured Cisco Packet Tracer topology import and operator-assisted launch
- Packet Tracer status/event adapter with the shared NetworkX recovery pipeline

Not implemented:

- Physical SNMP, NETCONF, RESTCONF, or SSH operations
- Authorized live packet capture or flow-export integration
- Direct Cisco Packet Tracer `.pkt` binary parsing
- Undocumented or unverified Cisco Packet Tracer REST/Python control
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

## Cisco Packet Tracer integration

The application does not claim direct control of Cisco Packet Tracer without a
verified supported interface. The current adapter provides:

- Detection and launch assistance for a Windows Packet Tracer executable.
- Operator-assisted opening of an optional local `.pkt` file.
- Administrator import of a structured `.json` topology exchange containing
  `devices`/`nodes` and `links`/`connections`.
- Normalization of imported devices and links into the existing SQLAlchemy
  topology and NetworkX graph.
- Manual disconnect, restore, and status-update observations from the operator.
- Shared incident, route-calculation, and connectivity-verification services.

The Packet Tracer adapter is honest about unsupported operations:

- It does not parse proprietary `.pkt` binary files.
- It does not invent or depend on an undocumented general-purpose Packet
  Tracer REST/Python API.
- It does not claim that a launch or route calculation reconfigured a real
  Packet Tracer device.
- Direct failure injection requires a future verified Packet Tracer bridge or
  an operator-assisted workflow. Manual observations are processed through the
  same backend incident and recovery engine.

Set `FRIDAY_PACKET_TRACER_EXECUTABLE` to an explicit executable path when
auto-detection cannot find Packet Tracer. No executable path or credential is
stored in the database or frontend.

### Detected installation on this laptop

The inspected Windows environment currently reports:

- OS: Windows 11 64-bit
- Application: Cisco Packet Tracer 9.0.1
- Installed version: `9.0.1.858`
- Executable:
  `C:\Program Files\Cisco Packet Tracer 9.0.1\bin\PacketTracer.exe`
- Launch mechanism verified: executable plus optional `.pkt` argument
- Bundled `.pkt` project examples: 293
- Current running state: detected, not running
- Direct proprietary `.pkt` parsing: unavailable and intentionally not attempted
- Verified external API: none found in the installed help or executable inventory

The dashboard reports `PACKET_TRACER_DETECTED` when this executable is found and
not running. It reports `PACKET_TRACER_RUNNING` after launch, `TOPOLOGY_LOADED`
after a `.pkt` selection or launch, and `INTEGRATION_READY` after a structured
JSON topology manifest has been imported. Direct Packet Tracer control remains
separate from NetworkX simulation.

## Traffic and ML workflow

The system accepts structured traffic observations through
`POST /api/traffic/observations` with the `CSV_DATASET` or `APPLICATION_LOG`
source label. The label is supplied by the caller and is not independent proof
of provenance. Simulated traffic and `LIVE_CAPTURE` records are rejected:
neither represents an available packet source. The monitoring worker records
NetworkX component health only; it does not manufacture packet or traffic
records. Live packet capture and Cisco Packet Tracer import are not implemented.
Packet/traffic records should appear only when actual records are imported or
submitted by a supported source, with their source label visible.

The current topology is the NetworkX simulation and remains separate from any
future Packet Tracer importer. No Packet Tracer devices or events are seeded or
created automatically.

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
- `GET /api/integrations/packet-tracer/status`
- `POST /api/integrations/packet_tracer/launch`
- `POST /api/integrations/packet-tracer/import`
- `POST /api/integrations/packet_tracer/events`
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
