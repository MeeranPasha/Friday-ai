# FRIDAY AI Manual Testing Guide (Windows PowerShell)

This guide exercises the local Flask + React application. FRIDAY AI simulates a network graph; it does not configure physical devices, capture live traffic, or provide full OS protocol-stack fidelity. Use a separate SQLite file for failure injection and other state-changing tests.

## A. Environment preparation

**Test ID / feature:** A-01, Windows environment.
**Purpose:** Prepare repeatable local tools and protect existing project data.
**Prerequisites:** Windows 10/11, PowerShell, Python, Node.js/npm, Git, and the FRIDAY-AI checkout.
**Actions:**

```powershell
Set-Location "C:\Users\Meeran pasha\Desktop\FRIDAY-AI"
Get-Command python, npm, git
python --version
npm --version
```

Use the existing `.venv` or `friday_env` if present; otherwise create a virtual environment and install the pinned project requirements:

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
```

**Expected result:** Commands resolve, Python is 3.11+ (the project has been exercised with 3.14), and dependencies install.
**Verify:** `Test-Path .\.venv\Scripts\python.exe` and `Test-Path .\dashboard\frontend\package-lock.json`.
**If it fails:** Use an installed supported Python and Node.js version, activate the intended environment, and retry. Keep setup output; do not copy credentials or `.env` files into Git.

## B. Start the Flask backend

**Test ID / feature:** B-01, backend startup.
**Purpose:** Start the API and database against a QA-only SQLite file.
**Prerequisites:** A-01 complete; this separate file avoids the existing `instance\friday.db`.
**Actions:** In PowerShell window 1:

```powershell
Set-Location "C:\Users\Meeran pasha\Desktop\FRIDAY-AI"
$python = ".\.venv\Scripts\python.exe"
$bytes = New-Object byte[] 32
$rng = [System.Security.Cryptography.RandomNumberGenerator]::Create()
$rng.GetBytes($bytes)
$env:FRIDAY_SECRET_KEY = [Convert]::ToBase64String($bytes)
$rng.Dispose()
$env:FRIDAY_DATABASE_URL = "sqlite:///../instance/friday_qa.db"
$env:FRIDAY_COOKIE_SECURE = "false"
$env:FRIDAY_MONITORING_AUTOSTART = "false"
& $python -m flask --app app init-roles
& $python -m flask --app app create-admin
& $python -m flask --app app run --host 127.0.0.1 --port 5000
```

At the `create-admin` prompts, enter a local test username, email, and password interactively. Do not put the password in a script or committed file. Leave this window running.
**Expected result:** Flask listens on `127.0.0.1:5000`; the CLI reports roles initialized and administrator created.
**Verify:** In another window run `(Invoke-RestMethod http://127.0.0.1:5000/api/health).status`; it should return `ok`.
**If it fails:** See the troubleshooting section for ports, packages, database paths, and HTTP 500 errors. Do not point failure tests at `instance\friday.db`.

## C. Start the frontend

**Test ID / feature:** C-01, Vite frontend.
**Purpose:** Serve the React application and its `/api` and Socket.IO proxies.
**Prerequisites:** B-01 backend is running; Node.js/npm are installed.
**Actions:** In PowerShell window 2:

```powershell
Set-Location "C:\Users\Meeran pasha\Desktop\FRIDAY-AI\dashboard\frontend"
npm ci
npm run dev -- --host 127.0.0.1 --port 5174
```

Open `http://127.0.0.1:5174/login`. If port 5174 is busy, leave the other service alone and use `npm run dev -- --host 127.0.0.1 --port 5175`.
**Expected result:** The FRIDAY AI sign-in page loads.
**Verify:** `(Invoke-WebRequest -UseBasicParsing http://127.0.0.1:5174/login).StatusCode` returns 200 (substitute 5175 if used).
**If it fails:** Check `npm ci` output, the selected port, and that the backend is still running.

## D. Database configuration and verification

**Test ID / feature:** D-01, SQLite initialization and isolation.
**Purpose:** Confirm the API is using the intended QA database and that schema creation succeeds.
**Prerequisites:** B-01 and C-01 running.
**Actions:** Check the health endpoint and QA database file:

```powershell
Invoke-RestMethod http://127.0.0.1:5000/api/health | ConvertTo-Json -Depth 4
Get-Item .\instance\friday_qa.db | Select-Object FullName, Length, LastWriteTime
```

The application default is `sqlite:///../instance/friday.db`; the backend command in B-01 deliberately overrides it with `friday_qa.db`.
**Expected result:** Health is `ok`, database is `connected`, and the QA database file exists.
**Verify:** The filename is `friday_qa.db`, not `friday.db`.
**If it fails:** Recheck `FRIDAY_DATABASE_URL`, restart Flask from the repository root, and inspect the backend traceback. Preserve existing database files.

## E. Administrator login

**Test ID / feature:** E-01, authentication.
**Purpose:** Verify a valid administrator session and CSRF token setup.
**Prerequisites:** D-01 passes and an administrator was created with the supported CLI.
**Actions:** On `/login`, enter the CLI-created username/email and password, then choose **Sign in**.
**Expected result:** The app opens `/admin`; the user role is Administrator.
**Verify:** The Command Centre loads and the **Log out** control is visible.
**If it fails:** Confirm you used the QA database, check the CLI account and backend logs, and do not add credentials to source or reports.

## F. Dashboard verification

**Test ID / feature:** F-01, Command Centre.
**Purpose:** Check backend-derived health, device/link counts, packet metrics, incidents, and alerts.
**Prerequisites:** E-01; an empty QA database is acceptable.
**Actions:** Select **COMMAND CENTRE**, wait for persisted data to load, and select **Run health check**.
**Expected result:** Empty-state text appears for records that do not exist; health is `UNKNOWN` or appropriately reflects the topology/monitoring state. Metrics are not fabricated.
**Verify:** Health and counters reconcile with the topology and records created in later steps.
**If it fails:** Check `/api/network/health`, `/api/analytics/metrics`, and backend errors; refresh only after the API is healthy.

## G. Create a device

**Test ID / feature:** G-01, topology device CRUD.
**Purpose:** Verify host/router/switch creation and persistence.
**Prerequisites:** E-01; administrator role.
**Actions:** Select **NETWORK TOPOLOGY**. In **Device library**, select **Desktop PC**; select the created node, enter a distinct name and IP in **Device properties**, then **Save device**. Repeat with **Router** and **Layer 2 Switch**.
**Expected result:** Each device appears on the canvas with its type and status.
**Verify:** Device count increases; refresh the topology and confirm the devices remain.
**If it fails:** Read the inline validation error; verify the identifier/name is unique and the IP is valid for the selected subnet.

## H. Switch configuration

**Test ID / feature:** H-01, Layer 2 switch.
**Purpose:** Verify management/interface/VLAN fields and the distinction between Layer 2 and Layer 3.
**Prerequisites:** G-01 created a switch.
**Actions:** Select the switch. Set a management IP/prefix, VLAN ID `10`, and an interface such as `eth0, 192.0.2.2/24`; choose **Save device**.
**Expected result:** Valid settings persist; the Layer 2 switch does not claim to route between VLANs.
**Verify:** Re-select the switch after reload and check the fields and routing table.
**If it fails:** Check duplicate addresses and prefix syntax; use a **Layer 3 Switch** when testing routed VLAN interfaces.

## I. Router configuration

**Test ID / feature:** I-01, router and static routes.
**Purpose:** Verify interface IPs, gateways, and per-router forwarding configuration.
**Prerequisites:** G-01 created a router and at least one destination network/device.
**Actions:** Select the router. Add interface entries using `name, address/prefix`, set a reachable default gateway, and add a static route in the displayed format `destination CIDR, next-hop device ID, metric, interface`. Choose **Save device**.
**Expected result:** The device routing table shows connected/static/default routes.
**Verify:** Open the routing view/API and confirm the route has the expected next hop and metric.
**If it fails:** Confirm the next-hop device exists, addresses are in valid subnets, and route fields follow the shown format.

## J. Link creation and configuration

**Test ID / feature:** J-01, link CRUD and capacity parameters.
**Purpose:** Verify link creation, endpoint validation, and bandwidth/latency/loss persistence.
**Prerequisites:** At least two devices on the canvas.
**Actions:** Drag from one device connection handle to another; select the resulting link. Set bandwidth (for example `10 Mbps`), latency `20`, packet loss `0`, and a supported queue capacity; choose **Save connection**.
**Expected result:** The link is visible and its properties are retained.
**Verify:** Reload and re-select it; ensure a duplicate link is rejected or not silently added.
**If it fails:** Check both endpoints are connected, use supported numeric values, and inspect the inline error.

## K. IP, subnet, and gateway validation

**Test ID / feature:** K-01, address validation.
**Purpose:** Verify valid CIDR/gateway acceptance and invalid/duplicate address rejection.
**Prerequisites:** G-01 and H-01.
**Actions:** Save a valid pair such as `192.0.2.10/24` and gateway `192.0.2.1`; then try an invalid address and a duplicate address on another device.
**Expected result:** Valid values save; invalid or conflicting values produce a clear validation error and do not overwrite valid state.
**Verify:** Reopen the device after each attempt and confirm persisted values.
**If it fails:** Restore known-valid values and inspect the API response; do not work around backend validation in the browser.

## L. Routing verification

**Test ID / feature:** L-01, connected/static/default routing.
**Purpose:** Confirm longest-prefix selection and router-by-router forwarding.
**Prerequisites:** I-01 route configuration and connected links between next hops.
**Actions:** Open **Network Topology** routing tables. Add a specific host route and a broader network route through different next hops; run a packet test to that host.
**Expected result:** The more-specific prefix wins (then the lower metric for equal prefixes); each router uses its own table.
**Verify:** The route and selected path in packet events match the routing table.
**If it fails:** Check next-hop reachability, prefixes, metrics, interface bindings, and that an ordinary Layer 2 switch is not expected to route.

## M. Packet tool selection

**Test ID / feature:** M-01, topology envelope tool.
**Purpose:** Verify selection, source/destination prompts, and cancellation.
**Prerequisites:** A connected topology with two different endpoints.
**Actions:** Choose **Create Packet**, click a source node, then a different destination; choose **Cancel** once and repeat.
**Expected result:** The packet panel shows source and destination; selecting the same device is rejected; cancel returns to idle.
**Verify:** No packet record is created on cancellation; a fresh selection can start.
**If it fails:** Confirm **Create Packet** is selected and use distinct nodes.

## N. Envelope transmission

**Test ID / feature:** N-01, packet send and animation.
**Purpose:** Confirm a real backend run drives the envelope marker.
**Prerequisites:** M-01 selected valid endpoints, both configured, with a reachable route.
**Actions:** Select **Start packet**. Observe the envelope, status, and route.
**Expected result:** A persisted run starts; the envelope follows the chosen route and reports delivery only after a backend delivery event.
**Verify:** Final status is delivered/success and the packet appears in history.
**If it fails:** Inspect the run and event endpoints; a frontend animation alone is not proof of delivery.

## O. Intermediate hop traversal

**Test ID / feature:** O-01, route animation.
**Purpose:** Verify intermediate routers/switches and active links match the backend path.
**Prerequisites:** N-01; route includes at least one intermediate device.
**Actions:** Replay or step the event timeline; note each `LINK_TRANSMISSION_STARTED` hop.
**Expected result:** The marker visits only nodes and edges in the selected route, in order.
**Verify:** Compare the visible hops with the persisted route/event sequence.
**If it fails:** Capture the simulation ID and event sequence and check for a stale run or topology change.

## P. ICMP simulation

**Test ID / feature:** P-01, ICMP reachability.
**Purpose:** Check valid delivery, invalid endpoints, unreachable routes, TTL, and configured loss.
**Prerequisites:** Configured endpoints, IPs, and links.
**Actions:** In **PACKET SIMULATION**, send a valid ICMP packet; then test a disconnected destination and an invalid packet limit; optionally set a router TTL low or link loss above zero.
**Expected result:** Reachable packets deliver; invalid/missing routes and TTL expiry report failure; configured loss reports a drop. Success is never shown before backend confirmation.
**Verify:** Inspect final packet status, path, and terminal event in history.
**If it fails:** Check IP configuration, router routes, link state, and the actual drop/failure reason.

## Q. Multiple packet simulation

**Test ID / feature:** Q-01, multi-packet run.
**Purpose:** Verify unique packets and independent histories.
**Prerequisites:** P-01 has a valid source/destination path.
**Actions:** Set packet count to `3` in the topology packet panel or packet simulation form; start the run.
**Expected result:** Three distinct packet IDs appear with independent states and ordered events.
**Verify:** Compare sent/delivered/dropped counts with packet history.
**If it fails:** Check the supported count limit (1–20 in the topology tool) and reject any duplicate event or ID in the report.

## R. Pause, resume, step, stop

**Test ID / feature:** R-01, simulation controls.
**Purpose:** Ensure controls change the backend worker state.
**Prerequisites:** A multi-hop simulation in progress.
**Actions:** Choose **Pause**, **Step**, **Resume**, then **Stop**; also test **Reset** after terminal state.
**Expected result:** Run status changes to paused/stepping/running/stopping/terminal as appropriate; no false delivery is introduced.
**Verify:** The event sequence advances only when expected, and the API run state agrees with the UI.
**If it fails:** Check the run is still active and inspect `GET /api/simulation/runs/<simulation-id>`.

## S. Bandwidth, queue, and congestion

**Test ID / feature:** S-01, traffic model.
**Purpose:** Check configured bandwidth, latency, queue capacity, and packet loss effects.
**Prerequisites:** J-01 configured a narrow-bandwidth link; multiple packets can be sent.
**Actions:** Send competing packets; repeat with a lower queue capacity, then with a higher latency/loss value.
**Expected result:** Queue/capacity outcomes and latency/drop metrics follow configured simulation inputs.
**Verify:** Compare event details and persisted metrics; do not infer throughput from animation duration.
**If it fails:** Check link values and distinguish modelled latency from UI playback speed.

## T. Packet failure scenarios

**Test ID / feature:** T-01, failures.
**Purpose:** Verify missing route, disabled component, and 100% packet-loss outcomes.
**Prerequisites:** Use the QA database and a known working route.
**Actions:** In the topology Packet tool choose **Failure test link**, select a link, choose **Test 100% packet loss**, send a packet, then choose **Restore packet loss**. Also test a disconnected path.
**Expected result:** Packets fail/drop with a real reason; no failed packet is shown as delivered. Restoring loss returns the link setting.
**Verify:** Check packet status and link properties after reload.
**If it fails:** Restore link loss to zero and use **Reset**; retain the run ID and error.

## U. Automatic network failure simulation

**Test ID / feature:** U-01, automatic detection/recovery.
**Purpose:** Exercise monitoring, detection, diagnosis, recovery, and verification together.
**Prerequisites:** QA database, a topology with a working primary route and alternate route, and monitoring running.
**Actions:** Choose **MONITORING** and start monitoring if stopped. In **NETWORK TOPOLOGY**, select a primary link and use the failure simulation control; wait at least the configured consecutive-check threshold.
**Expected result:** One confirmed incident is recorded; automatic failover is attempted and verified by simulated ICMP before recovery is marked successful.
**Verify:** Incident, route, verification packets, alerts, and health all agree.
**If it fails:** Check monitoring status and alternate-path reachability; a calculated route alone is not proof of recovery.

## V. Manual network failure simulation

**Test ID / feature:** V-01, manual incident.
**Purpose:** Verify manual link/device failure and recovery handling.
**Prerequisites:** QA topology with an alternate path.
**Actions:** Use the failure control to fail one link or device. Open **Recovery Management**. For a failed link, choose **Restore failed link**; for a route that has already failed over, choose **Verify recovery**. Resolve an incident only after reviewing the result and entering a note.
**Expected result:** Link restoration returns the selected failed link to service and records verification; manual route verification succeeds only after connectivity probes are delivered. Incident resolution is a separate audited action.
**Verify:** The same incident shows status and verification records; the failed component state and health report agree.
**If it fails:** Restore the link/device after recording evidence and inspect the incident details.

## W. Alternate-route recovery

**Test ID / feature:** W-01, backup route.
**Purpose:** Confirm recovery switches to an operational alternate route.
**Prerequisites:** U-01 or V-01 with two distinct paths and the alternate path healthy.
**Actions:** Fail a primary-path link; inspect incident route details and packet probes.
**Expected result:** The backend chooses the alternate route and verifies it; the network may remain `DEGRADED` while a failed component remains down.
**Verify:** Packet path uses the alternate links, and status is not marked healthy prematurely.
**If it fails:** Ensure the alternate links are up and the router tables permit the route.

## X. Connectivity verification

**Test ID / feature:** X-01, recovery invariant.
**Purpose:** Ensure recovery status requires actual delivered ICMP verification packets.
**Prerequisites:** An active incident with recovery available.
**Actions:** Run recovery verification; inspect its packet/event records and health response.
**Expected result:** Success appears only after the required consecutive probes reach the destination; a failed probe keeps recovery unverified.
**Verify:** `GET /api/incidents/<id>` and `GET /api/network/health` agree with the UI.
**If it fails:** Save the incident ID and probe failures; do not manually mark a route successful.

## Y. Recorded Alerts

**Test ID / feature:** Y-01, alert filters/actions.
**Purpose:** Check critical, warning, informational, recovery, and resolved categories.
**Prerequisites:** Alerts from U-01/V-01; an empty state is valid before that.
**Actions:** Open **ALERTS**; select **ALL**, **CRITICAL**, **WARNING**, **INFORMATIONAL**, **RECOVERY**, and **RESOLVED**; search and sort; acknowledge/resolve an eligible alert.
**Expected result:** Counts and rows reflect persisted records; filters and actions do not invent events.
**Verify:** Reload and confirm the new alert status persists.
**If it fails:** Compare `GET /api/alerts` with the selected category and inspect browser/API errors.

## Z. Monitoring and analytics

**Test ID / feature:** Z-01, observation and analytics.
**Purpose:** Verify monitoring state, measurements, packet metrics, and date filters.
**Prerequisites:** E-01 and at least one simulated packet/incident for non-empty metrics.
**Actions:** In **MONITORING**, start/stop monitoring and run **Run health check**; open **REPORTS/Analytics** and apply available time filters.
**Expected result:** Monitoring status changes; trends/counters derive from stored records; monitoring does not manufacture traffic.
**Verify:** Compare dashboard values with `/api/analytics/metrics`, `/api/analytics/trends`, and monitoring observations.
**If it fails:** Confirm the selected time range includes the test records and check the backend response.

## AA. AI/ML integration

**Test ID / feature:** AA-01, CIC-IDS2017/model prediction.
**Purpose:** Verify benchmark discovery, loading, training, persistence, and prediction.
**Prerequisites:** Admin login and local CSVs under `MachineLearningCSV`. The dataset is not downloaded by FRIDAY AI.
**Actions:** Check `Test-Path .\MachineLearningCSV` and `(Get-ChildItem .\MachineLearningCSV -Recurse -Filter *.csv).Count`; open the ML area and train using the CIC-IDS2017 option. Submit a supported traffic observation and request prediction.
**Expected result:** Inventory lists CSV files; training returns held-out evaluation; model status persists; prediction is stored and may create a deduplicated anomaly alert. CIC-IDS2017 is benchmark data, not live traffic.
**Verify:** Refresh and inspect model status, evaluation, prediction, and source label.
**If it fails:** Confirm both normal and attack labels exist, check dataset schema/path, and preserve the full error. Do not fabricate training metrics.

## AB. Settings persistence

**Test ID / feature:** AB-01, incident auto-resolution setting.
**Purpose:** Verify the implemented setting changes backend behavior and persists.
**Prerequisites:** Admin login. In this build the supported persisted dashboard setting is **Auto Resolve Incidents**. Browser push, email reset, and arbitrary theme settings are not implemented.
**Actions:** Open **Settings**; record the current value; toggle **Auto Resolve Incidents**, reload the page, and revisit Settings.
**Expected result:** The selected value remains and automatic incident resolution occurs only after verified recovery when enabled.
**Verify:** Compare `GET /api/settings/auto-resolve`; test an incident on the QA database.
**If it fails:** Restore the prior value and check CSRF/admin authorization and API response.

## AC. History persistence after reload

**Test ID / feature:** AC-01, topology/simulation persistence.
**Purpose:** Confirm topology, snapshots, packets, incidents, alerts, and settings survive browser refresh.
**Prerequisites:** Create at least one of each applicable record in the QA database.
**Actions:** Save a topology snapshot; create a packet run and incident; reload the page and revisit Topology, Packet Simulation, Alerts, and Settings.
**Expected result:** Persisted records reload; only transient UI selections reset.
**Verify:** Compare visible records and their API list endpoints.
**If it fails:** Check that Flask still uses `friday_qa.db` and not a different working-directory-relative SQLite file.

## AD. Logout and session security

**Test ID / feature:** AD-01, session and CSRF.
**Purpose:** Verify logout, protected API access, and cookie/session behavior.
**Prerequisites:** E-01 active admin session.
**Actions:** Choose **Log out**; revisit `/admin`; call `Invoke-RestMethod http://127.0.0.1:5000/api/auth/me`; then log in again and try a mutation without its CSRF header in a test request.
**Expected result:** Logout returns to login; `/api/auth/me` is unauthorized; protected pages redirect; mutation without CSRF is rejected.
**Verify:** A fresh login works and the cookie is HttpOnly/SameSite; use `Secure=false` only for local HTTP.
**If it fails:** Clear only the test browser session, check cookie/CSRF response headers, and inspect auth logs without printing credentials.

## AE. Cross-user access checks

**Test ID / feature:** AE-01, roles and ownership.
**Purpose:** Confirm analysts cannot administer topology/users and cannot read another user's private simulation stream.
**Prerequisites:** Admin account plus a security analyst account created in the QA database.
**Actions:** Log in as analyst; attempt a topology edit and admin-user action; open another user's simulation ID using its API/Socket.IO subscription.
**Expected result:** Admin-only changes are forbidden; private run data is not returned; role changes/deactivation revoke active event access.
**Verify:** Expect HTTP 403/404 or `{ok:false}` without leaked event data.
**If it fails:** Stop, save sanitized request IDs, and treat it as a security defect; do not repeat against the original database.

## AF. Restart and recovery testing

**Test ID / feature:** AF-01, restart safety.
**Purpose:** Check saved state survives a clean restart and an interrupted run is not falsely resumed.
**Prerequisites:** QA database with saved topology, alerts, and at least one completed run.
**Actions:** Stop Flask with Ctrl+C, start it again using the same environment variables, then reload the UI. If testing an interrupted run, use only the QA database.
**Expected result:** Persistent records remain; interrupted runs are marked failed with a restart reason and are not resumed.
**Verify:** Health is `ok`; run/history endpoints agree with the UI.
**If it fails:** Preserve the QA database and traceback; do not delete or recreate the original `friday.db`.

## AG. Complete demonstration workflow

**Test ID / feature:** AG-01, full demonstration.
**Purpose:** Validate the main operator journey end to end.
**Prerequisites:** Isolated QA database, admin and analyst accounts, a connected topology with configured addresses/routes and a backup path.
**Actions:** Sign in; verify dashboard; create/configure devices and links; run routing and ICMP; animate an envelope through intermediate hops; pause/step/resume; inject a primary-link failure; confirm detection, alerting, alternate-route delivery, and recovery verification; review analytics and ML status; toggle auto-resolution; refresh; logout.
**Expected result:** Each screen reflects persisted backend state, packet delivery follows the confirmed route, and recovery is reported only after delivered probes.
**Verify:** Capture sanitized run/incident IDs and compare final metrics, alerts, and topology with the API.
**If it fails:** Record the failing ID, steps, expected/actual status, and logs with secrets removed; reset only the QA database if you need to repeat.

## Troubleshooting

- **Port already in use:** Find the service with `Get-NetTCPConnection -LocalPort 5000 -State Listen` or the relevant port. Do not terminate an unknown process. Use another backend port only after updating the frontend proxy; for Vite, pass `--port 5175`.
- **Missing Python packages:** Activate the intended venv and run `python -m pip install -r requirements.txt`; keep dependency output.
- **Missing npm packages:** From `dashboard\frontend`, run `npm ci` using the committed lockfile.
- **Wrong database path:** Print `$env:FRIDAY_DATABASE_URL`, inspect `Get-Item .\instance\friday_qa.db`, and restart Flask from the repository root.
- **Database initialization failure:** Check the Flask traceback and ensure the instance directory is writable; do not delete SQLite files.
- **HTTP 401:** Re-authenticate; check the account exists in the selected QA DB and that cookies are enabled for localhost.
- **HTTP 403:** Check role permissions and include the session CSRF token for a mutation.
- **HTTP 404:** Confirm the route/method exists in the current app and the Vite `/api` proxy targets Flask.
- **HTTP 500:** Read the Flask traceback, database health, and request body schema; do not hide the exception.
- **Frontend/backend connection error:** Check both processes, use the exact configured ports, and verify `/api/health` before retrying.
- **Missing admin account:** Run `python -m flask --app app create-admin` against the QA database; use its interactive prompts.
- **Incorrect credentials:** Confirm the user/database and account lockout state; wait for the lockout period or use the supported admin workflow. Never print the password.
- **CORS/API errors:** Use the Vite proxy URL (`/api/...`) and same-origin frontend; do not broaden CORS to `*` as a workaround.
- **Socket.IO issues:** Check the `/socket.io` Vite WebSocket proxy, authenticated session, run owner, browser console, and Flask logs.

## Supported scope and limitations

Network behavior is a bounded NetworkX educational simulation. Physical SNMP/NETCONF/SSH operations, live packet capture, full OS protocol fidelity, email password reset, browser notification permissions, and production reverse-proxy deployment are not implemented. ARP, DNS, DHCP, UDP, and TCP workflows are simplified application simulations. CIC-IDS2017 is benchmark data; import it only from a separately obtained dataset with its license checked.
