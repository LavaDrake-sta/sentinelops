# Database

PostgreSQL 16, 19 tables, one Alembic migration (`backend/alembic/versions/0001_initial_schema.py`).

## Entity-relationship diagram

```mermaid
erDiagram
    SERVER_GROUPS ||--o{ SERVERS : contains
    SERVERS ||--o{ AGENTS : "reported by (1 active)"
    SERVER_GROUPS ||--o{ ENROLLMENT_TOKENS : "join into"
    SERVERS ||--o{ METRIC_SNAPSHOTS : has
    METRIC_SNAPSHOTS ||--|| CPU_METRICS : ""
    METRIC_SNAPSHOTS ||--|| MEMORY_METRICS : ""
    METRIC_SNAPSHOTS ||--o{ DISK_METRICS : ""
    METRIC_SNAPSHOTS ||--o{ NETWORK_METRICS : ""
    METRIC_SNAPSHOTS ||--o{ PROCESS_METRICS : ""
    METRIC_SNAPSHOTS ||--o{ SERVICE_STATUSES : ""
    SERVERS ||--o{ LOG_ENTRIES : has
    SERVERS ||--o{ ALERT_RULES : "scoped to"
    SERVER_GROUPS ||--o{ ALERT_RULES : "scoped to"
    ALERT_RULES ||--o{ ALERTS : raises
    SERVERS ||--o{ ALERTS : about
    SERVERS ||--o{ SERVER_RECOVERY_TARGETS : allows
    RECOVERY_ACTION_TYPES ||--o{ SERVER_RECOVERY_TARGETS : ""
    RECOVERY_ACTION_TYPES ||--o{ RECOVERY_ACTIONS : ""
    SERVERS ||--o{ RECOVERY_ACTIONS : runs
    USERS ||--o{ RECOVERY_ACTIONS : requests
    USERS ||--o{ AUDIT_LOGS : performs

    SERVER_GROUPS {
        uuid id PK
        string name UK
        int min_healthy_servers
    }
    SERVERS {
        uuid id PK
        string name UK
        uuid group_id FK
        string environment
        jsonb labels "GIN index"
        string status
        bool recovery_enabled "default false"
    }
    AGENTS {
        uuid id PK
        uuid server_id FK "unique while active"
        string token_hash UK "SHA-256, never the token"
        string machine_id "unique while active"
        timestamptz last_seen_at
        timestamptz revoked_at
    }
    ENROLLMENT_TOKENS {
        uuid id PK
        string token_hash UK
        uuid group_id FK
        timestamptz expires_at
        int max_uses
        int use_count
    }
    METRIC_SNAPSHOTS {
        bigint id PK
        uuid server_id FK
        timestamptz collected_at "unique per server"
        bigint uptime_seconds
        text_array collector_errors
    }
    CPU_METRICS {
        bigint snapshot_id PK
        float percent "0-100"
        real_array per_core
        float load_1m
    }
    LOG_ENTRIES {
        bigint id PK
        uuid server_id FK
        string source "journald / file / agent"
        string level "warning / error / critical"
        text message "full-text index"
        string dedup_key "unique per server"
    }
    ALERT_RULES {
        uuid id PK
        string metric
        string detection "threshold / anomaly"
        float threshold
        float sensitivity
        int duration_seconds
        uuid server_id FK "or"
        uuid group_id FK "or neither = all"
    }
    ALERTS {
        uuid id PK
        string kind "rule / system"
        string dedup_key "unique while unresolved"
        string status "open / acknowledged / resolved"
        string severity
    }
    RECOVERY_ACTIONS {
        uuid id PK
        string action_type FK
        string target
        string status
        timestamptz expires_at
    }
    AUDIT_LOGS {
        bigint id PK
        string action
        string actor_type
        jsonb details
        timestamptz occurred_at "append-only trigger"
    }
    USERS {
        uuid id PK
        string email "unique, case-insensitive"
        string role "viewer / operator / admin"
    }
```

Memory, disk, network, process and service tables follow the same pattern as
`cpu_metrics`: each row carries `snapshot_id`, `server_id` and `collected_at`.

## Rules the database enforces

These rules hold even if application code has a bug or two requests race each other.

| Rule | How |
|---|---|
| One active agent per server | partial unique index `agents(server_id) WHERE revoked_at IS NULL` |
| One machine cannot report as two servers | partial unique index `agents(machine_id) WHERE revoked_at IS NULL` |
| A re-sent metrics batch is not stored twice | `UNIQUE (server_id, collected_at)` + `ON CONFLICT DO NOTHING` |
| A re-sent log line is not stored twice | `UNIQUE (server_id, dedup_key)` |
| At most one unresolved alert per problem | partial unique index `alerts(dedup_key) WHERE status <> 'resolved'` |
| An alert rule targets a server **or** a group (or all) | `CHECK NOT (server_id IS NOT NULL AND group_id IS NOT NULL)` |
| A threshold rule is complete | `CHECK` on threshold + comparison |
| Percentages are 0–100 | `CHECK` on every percent column |
| A join token cannot be over-used | `CHECK use_count <= max_uses` |
| The audit log cannot be rewritten | trigger rejects `UPDATE` / `DELETE` |
| Deleting a server removes its data | `ON DELETE CASCADE` from metrics, logs, agents, alerts |
| Deleting a group keeps its servers | `ON DELETE SET NULL` on `servers.group_id` |

All of these are covered by `backend/tests/integration/test_schema_constraints.py`.

## Design choices

- **UUID vs BIGINT keys.** Entities that appear in URLs (servers, groups, alerts,
  users) use UUIDs, so ids cannot be guessed or enumerated. High-volume rows (metrics,
  logs, audit) use `BIGINT IDENTITY`: half the index size, and they are never
  addressed one by one.
- **Denormalized time-series rows.** Every metric row repeats `server_id` and
  `collected_at`. "CPU of server X in the last 24 h" is then a single range scan on
  the `(server_id, collected_at DESC)` index, with no join.
- **Enums as VARCHAR + CHECK.** Native PostgreSQL `ENUM` types cannot drop a value and
  are awkward to extend in migrations. A CHECK constraint is plain, reversible DDL.
- **Labels as JSONB.** Free-form `{"role": "web", "region": "il"}` with a GIN index,
  queried by containment (`labels @> '{"role":"web"}'`). This is the same model as
  Kubernetes labels.
- **Secrets are hashed.** Only SHA-256 hashes of agent and join tokens are stored. A
  database leak does not leak working credentials.
- **`alembic check` in CI.** The build fails if a model change has no migration.

## Volume and growth

At one snapshot per 15 s, about 6 rows each (CPU, memory, a few disks and interfaces):

| Servers | Rows per day | With 7-day retention |
|---|---|---|
| 3 | ~100 K | ~0.7 M |
| 100 | ~3.5 M | ~24 M |

PostgreSQL handles this with the indexes above and a retention job (Phase 5). The next
step at larger scale is declarative partitioning by day, or TimescaleDB, so that
retention becomes `DROP PARTITION` instead of a large `DELETE`.
