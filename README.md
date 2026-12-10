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

Not implemented:

- Physical SNMP, NETCONF, RESTCONF, or SSH operations
- Authorized live packet capture or flow-export integration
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

## Traffic and ML workflow

The system persists network observations through `POST /api/traffic/observations`.
Supported source types are `SIMULATED`, `CSV_DATASET`, `LIVE_CAPTURE`, and
`APPLICATION_LOG`. The current application does not start live packet capture;
`LIVE_CAPTURE` is a documented future source, and simulation observations are
always labelled `SIMULATED`.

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
