# FRIDAY AI Architecture Plan

## Current state

FRIDAY AI is currently a NetworkX console prototype. It contains five standalone
network modules under `src/network/`, but no Flask application, database,
authentication system, React frontend, test suite, or repository README.

The existing scripts implement overlapping global NetworkX graphs. They provide
a useful demonstration topology, but they are not yet a persistent or
request-safe application engine.

## Preserved demonstration topology

The default topology remains:

- Hosts: `h1`, `h2`
- Switches: `s1`, `s2`, `s3`, `s4`
- Primary route: `h1 -> s1 -> s2 -> s4 -> h2`
- Backup route: `h1 -> s1 -> s3 -> s4 -> h2`
- Links: `h1-s1`, `s1-s2`, `s2-s4`, `s1-s3`, `s3-s4`, `s4-h2`

NetworkX graph changes in this project represent simulation state only. They do
not configure physical network forwarding.

## Target architecture

```text
FRIDAY-AI/
  src/
    app/
      __init__.py
      auth/
      api/
      models/
      services/
      network/
      realtime/
    network/
      topology.py
      network_engine.py
      failure_simulation.py
      network_monitor.py
      route_manager.py
  dashboard/
    frontend/
      src/
        app/
        components/
        features/
        styles/
    static/
    templates/
  tests/
    backend/
    frontend/
  docs/
  migrations/
  instance/
```

The Flask application will own authentication, persistence, authorization, and
API contracts. A single `NetworkEngine` service will own topology and simulation
state and will replace the overlapping globals in the standalone scripts.
Existing scripts remain available until their behavior is covered and migrated
into the service; they must not be deleted silently.

## Runtime flow

1. The browser loads the React application.
2. Protected routes request the Flask current-user endpoint.
3. Flask validates secure session state and role permissions.
4. The React dashboard calls versioned JSON APIs.
5. Network operations execute in the simulation engine.
6. Flask persists incidents, alerts, monitoring history, and recovery events.
7. Socket.IO emits real application events to authorized clients.
8. SQLAlchemy-backed analytics aggregate completed, persisted records only.

## Core boundaries

- **Authentication:** Flask session or secure token service
- **Authorization:** server-side role decorators and policy checks
- **Network simulation:** NetworkX graph and link/device state
- **Monitoring:** one bounded background service with configurable intervals
- **Recovery:** detection, route calculation, activation, and verification stages
- **Persistence:** SQLAlchemy and SQLite for initial development
- **Real-time delivery:** Flask-SocketIO where compatible
- **Physical-network mode:** future adapter interface; no active implementation

## Database foundation

Initial entities include users, roles, devices, links, topologies, incidents,
alerts, recovery events, monitoring checks, audit logs, notifications,
application settings, and login activity.

Foreign keys, timestamps, indexes, and unique constraints must be explicit.
Passwords are never stored in plaintext.

## Milestone sequence

1. Project audit - completed
2. Architecture and UI design system - current
3. Secure authentication backend
4. Futuristic login frontend
5. Role-based authorization
6. Administrator dashboard
7. Security analyst dashboard
8. Dynamic topology management
9. Device and link monitoring
10. Failure detection
11. Automatic simulated failover
12. Recovery verification
13. Accurate timing
14. Alerts and incidents
15. Real-time integration
16. Analytics
17. Audit and hardening
18. Real-network adapters
19. Testing
20. Documentation and deployment preparation
