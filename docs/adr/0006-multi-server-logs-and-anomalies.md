# ADR-0006: Server groups, one agent per server, log shipping and anomaly detection

**Status:** Accepted

## Context
The platform must monitor several servers that run the same application, show each
server's metrics and logs separately, guarantee that each server is reported by exactly
one agent, and detect unusual behaviour, not only fixed limits.

## Decisions

### Grouping
- `server_groups` hold servers of one application. A group can declare
  `min_healthy_servers`: "my-app is critical if fewer than 2 of its 3 nodes are healthy".
- `environment` (production / staging / development) and free-form JSONB `labels`
  cover every other way of slicing the fleet.
- Alert rules can target one server, one group, or all servers.

### Onboarding
- **Per-server token:** the dashboard registers a server and returns a token plus a
  one-line install command. The token is shown once.
- **Join token:** a group-level token with an expiry and a use limit. A new machine
  presenting it registers itself (auto-scaling, cloud-init). Each machine then receives
  its own permanent token.

### One agent per server
Enforced in the database, not only in code:
- at most one active agent per server (partial unique index)
- at most one active agent per machine, via the `machine_id` the agent reports
  (`/etc/machine-id`, Windows `MachineGuid`)
- if a token already bound to one machine is presented by another one (a cloned VM, a
  copied config), ingestion is refused and a `system` alert is raised
- on the host, the agent holds a lock file, so two copies cannot run side by side

### Logs
- **Sources:**
  - journald, all units
  - configured application log files (tailed, rotation-aware)
  - the agent's own log
- **Volume:** only `warning` and above are shipped. That is what operators search during
  an incident, and it keeps volume and storage two orders of magnitude lower than
  shipping everything.
- **Idempotency:** each line carries a `dedup_key` (journald cursor or file + offset), so
  a re-sent batch is not stored twice.
- **Search:** a full-text GIN index with the `simple` configuration, which works for
  Hebrew and English messages alike.

### Anomaly detection
Two layers:
1. **Fixed thresholds:** clear and predictable ("disk > 90%").
2. **Deviation from the server's own normal:**
   - per server and metric, keep a running baseline by hour of week (mean and standard
     deviation, exponentially weighted)
   - alert when the value is `sensitivity` standard deviations away for `duration_seconds`

   This catches "CPU at 40%, but this server is normally at 5% at 03:00", which no
   global threshold can express.

## Consequences
- More tables and API surface, but each rule is enforced where it cannot be bypassed.
- Shipping logs makes the agent more than a metrics collector. File tailing needs
  careful handling of rotation and truncation, and it has its own tests.
- Baselines need a warm-up period (about a week of data) before anomaly alerts are
  trustworthy. Until then only threshold rules fire.
