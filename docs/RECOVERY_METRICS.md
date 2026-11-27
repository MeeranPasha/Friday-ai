# FRIDAY AI Recovery Timing and Metrics

## Timing source

FRIDAY AI uses `time.perf_counter_ns()` for elapsed operation intervals. UTC
timestamps are stored separately for human-readable event chronology.

The first failed observation is not necessarily the exact physical failure time.
It is the time the application first observes or confirms the simulated failure
state.

## Stored timing stages

- `failure_first_observed_at` / nanoseconds
- `failure_confirmed_at` / nanoseconds
- `alert_created_at` / nanoseconds
- `recovery_started_ns`
- `backup_route_calculated_ns`
- `failover_activated_ns`
- `recovery_verification_started_ns`
- `recovery_verified_ns`
- `incident_closed_at`

## Formulas

Failure Detection Time:

`(failure_confirmed_ns - failure_first_observed_ns) / 1_000_000`

Alert Generation Time:

`(alert_created_ns - failure_confirmed_ns) / 1_000_000`

Route Calculation Time:

`(backup_route_calculated_ns - route_calculation_started_ns) / 1_000_000`

Failover Activation Time:

`(failover_activated_ns - activation_started_ns) / 1_000_000`

Recovery Verification Time:

`(recovery_verified_ns - recovery_verification_started_ns) / 1_000_000`

Total Recovery Time:

`(recovery_verified_ns - failure_first_observed_ns) / 1_000_000`

All displayed timing values are milliseconds.

## Reliability metrics

MTTD:

- Mean of valid incident `detection_ms` values.

MTTR:

- Mean of valid `total_recovery_ms` values from incidents in `RECOVERY_VERIFIED`.
- Failed and unfinished incidents are excluded.

Average route, failover, detection, and verification values use the arithmetic
mean of valid stored records.

Recovery success rate:

`verified recoveries / (verified recoveries + recovery failures) * 100`

Failover success rate:

`activated failovers that reach RECOVERING or RECOVERY_VERIFIED / all activated failovers * 100`

MTTF:

- Only calculated when at least two valid first-observation timestamps exist.
- It is the mean interval between consecutive incident first-observation
  timestamps.
- It is `null` when insufficient valid data exists.
