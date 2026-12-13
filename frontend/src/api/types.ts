/** Mirrors the backend response models (app/schemas). */

export type ServerStatus = "pending" | "healthy" | "warning" | "critical" | "offline";
export type Environment = "production" | "staging" | "development";
export type LogLevel = "warning" | "error" | "critical";
export type LogSource = "journald" | "file" | "agent";
export type TimeRange = "1h" | "6h" | "24h" | "7d";
export type SeriesMetric = "cpu" | "memory" | "disk" | "network";

export interface AgentSummary {
  id: string;
  token_prefix: string;
  hostname: string | null;
  agent_version: string | null;
  platform: string | null;
  platform_release: string | null;
  last_seen_at: string | null;
}

export interface GroupSummary {
  id: string;
  name: string;
}

export interface Server {
  id: string;
  name: string;
  description: string | null;
  group: GroupSummary | null;
  environment: Environment;
  labels: Record<string, string>;
  status: ServerStatus;
  recovery_enabled: boolean;
  agent: AgentSummary | null;
  created_at: string;
  updated_at: string;
}

export interface Page<T> {
  items: T[];
  total: number;
  limit: number;
  offset: number;
}

export interface ServerGroup {
  id: string;
  name: string;
  description: string | null;
  min_healthy_servers: number | null;
  server_count: number;
}

export interface StatusCounts {
  total: number;
  pending: number;
  healthy: number;
  warning: number;
  critical: number;
  offline: number;
}

export interface GroupHealth {
  id: string;
  name: string;
  min_healthy_servers: number | null;
  servers: StatusCounts;
  degraded: boolean;
}

export interface FleetSummary {
  servers: StatusCounts;
  active_alerts: number;
  pending_incidents: number;
  groups: GroupHealth[];
}

export interface ServerVitals {
  server_id: string;
  collected_at: string;
  cpu_percent: number | null;
  memory_percent: number | null;
  disk_max_percent: number | null;
}

export interface Cpu {
  percent: number;
  per_core: number[];
  core_count: number;
  load_1m: number | null;
  load_5m: number | null;
  load_15m: number | null;
}

export interface Memory {
  total_bytes: number;
  used_bytes: number;
  available_bytes: number;
  percent: number;
  swap_total_bytes: number | null;
  swap_used_bytes: number | null;
  swap_percent: number | null;
}

export interface Disk {
  mountpoint: string;
  device: string;
  fstype: string;
  total_bytes: number;
  used_bytes: number;
  free_bytes: number;
  percent: number;
}

export interface NetworkInterface {
  interface: string;
  bytes_sent_per_sec: number;
  bytes_recv_per_sec: number;
}

export interface ProcessInfo {
  name: string;
  running: boolean;
  instance_count: number;
  cpu_percent: number;
  memory_rss_bytes: number;
}

export interface ServiceInfo {
  name: string;
  load_state: string;
  active_state: string;
  sub_state: string;
}

export interface LatestState {
  collected_at: string | null;
  uptime_seconds: number | null;
  cpu: Cpu | null;
  memory: Memory | null;
  disks: Disk[];
  network: NetworkInterface[];
  processes: ProcessInfo[];
  services: ServiceInfo[];
  top_processes: TopProcess[];
  collector_errors: string[];
}

export interface Point {
  t: string;
  v: number;
}

export interface TimeSeries {
  metric: SeriesMetric;
  range: TimeRange;
  bucket_seconds: number;
  unit: "percent" | "bytes_per_second";
  series: { name: string; points: Point[] }[];
}

export interface LogEntry {
  id: number;
  source: LogSource;
  source_name: string;
  level: LogLevel;
  message: string;
  logged_at: string;
}

export interface LogPage {
  items: LogEntry[];
  next_cursor: string | null;
}

export interface AgentToken {
  token: string;
  token_prefix: string;
  install_command: string;
}

export interface ApiErrorBody {
  error?: { code: string; message: string; details?: unknown };
}

// ---- alerts (Phase 7) ----

export type Severity = "warning" | "critical";
export type AlertStatus = "open" | "acknowledged" | "resolved";
export type AlertState = "active" | "open" | "acknowledged" | "resolved" | "all";
export type AlertMetric =
  | "cpu_percent"
  | "memory_percent"
  | "disk_percent"
  | "heartbeat"
  | "service_down"
  | "process_down"
  | "error_log_rate"
  | "failed_logins"
  | "new_listening_port"
  | "sensitive_file_changed";
export type Comparison = "gt" | "gte" | "lt" | "lte";
export type DetectionMethod = "threshold" | "anomaly";

export interface Alert {
  id: string;
  kind: "rule" | "system";
  rule_id: string | null;
  server_id: string | null;
  server_name: string | null;
  group_id: string | null;
  group_name: string | null;
  incident_id: string | null;
  resource_key: string;
  status: AlertStatus;
  severity: Severity;
  title: string;
  details: Record<string, unknown>;
  trigger_value: number | null;
  opened_at: string;
  acknowledged_at: string | null;
  resolved_at: string | null;
}

export interface AlertRule {
  id: string;
  name: string;
  description: string | null;
  metric: AlertMetric;
  detection: DetectionMethod;
  comparison: Comparison | null;
  threshold: number | null;
  sensitivity: number | null;
  duration_seconds: number;
  cooldown_seconds: number;
  severity: Severity;
  server_id: string | null;
  group_id: string | null;
  resource_filter: string | null;
  enabled: boolean;
  active_alerts: number;
}

export type AlertRuleInput = Omit<AlertRule, "id" | "active_alerts">;

// ---- incidents ----

export interface TopProcess {
  pid: number;
  name: string;
  username: string | null;
  status: string;
  cpu_percent: number;
  memory_rss_bytes: number;
  threads: number | null;
  started_at: number | null;
}

export type IncidentStatus = "pending_review" | "reviewed";

export interface IncidentSummary {
  id: string;
  alert_id: string | null;
  server_id: string | null;
  server_name: string;
  severity: Severity;
  title: string;
  rule_name: string | null;
  metric: string | null;
  trigger_value: number | null;
  threshold: number | null;
  occurred_at: string;
  status: IncidentStatus;
  reviewed_at: string | null;
}

export interface IncidentLogLine {
  logged_at: string;
  level: LogLevel;
  source: LogSource;
  source_name: string;
  message: string;
}

export interface Incident extends IncidentSummary {
  snapshot_at: string | null;
  context: Omit<LatestState, "collected_at"> & { security?: IncidentSecurity };
  logs: IncidentLogLine[];
  logs_complete: boolean;
  review_note: string | null;
}

// ---- host security (Phase 7b) ----

export type SecurityEventKind =
  | "login_failed"
  | "invalid_user"
  | "login_succeeded"
  | "sudo"
  | "sudo_failed"
  | "session_opened"
  | "session_closed"
  | "port_opened"
  | "port_closed"
  | "file_changed"
  | "file_created"
  | "file_removed";

export interface LoginSession {
  user: string;
  terminal: string | null;
  host: string | null;
  started_at: string;
  server_id?: string;
  server_name?: string;
}

export interface ListeningSocket {
  protocol: "tcp" | "tcp6";
  address: string;
  port: number;
  pid: number | null;
  process: string | null;
}

export interface WatchedFile {
  path: string;
  status: "ok" | "missing" | "unreadable";
  sha256: string | null;
  size_bytes: number | null;
  modified_at: string | null;
}

export interface SecurityEvent {
  id: number;
  server_id: string;
  server_name: string | null;
  occurred_at: string;
  kind: SecurityEventKind;
  user_name: string | null;
  source_ip: string | null;
  resource: string | null;
  message: string;
  detail: Record<string, unknown>;
}

export interface SecurityEventPage {
  items: SecurityEvent[];
  next_cursor: string | null;
}

export interface SourceAddress {
  source_ip: string;
  failures: number;
  servers: number;
  users_tried: string[];
  last_seen: string;
}

export interface ServerSecurity {
  collected_at: string | null;
  baseline_at: string | null;
  sessions: LoginSession[];
  listening: ListeningSocket[];
  files: WatchedFile[];
  recent_ports: string[];
  recent_files: string[];
  failed_logins_24h: number;
  top_sources: SourceAddress[];
}

export interface FleetSecurity {
  window_hours: number;
  counts: Partial<Record<SecurityEventKind, number>>;
  top_sources: SourceAddress[];
  sessions: LoginSession[];
}

export interface IncidentSecurity {
  sessions: LoginSession[];
  listening: ListeningSocket[];
  events: { occurred_at: string; kind: SecurityEventKind; user_name: string | null; source_ip: string | null; resource: string | null; message: string }[];
}

// ---- users and audit (Phase 8) ----

export type UserRole = "viewer" | "operator" | "admin";

export interface User {
  id: string;
  email: string;
  display_name: string;
  role: UserRole;
  is_active: boolean;
  last_login_at: string | null;
  created_at: string;
}

export interface AuditEntry {
  id: number;
  occurred_at: string;
  actor_type: string;
  actor_label: string | null;
  action: string;
  resource_type: string | null;
  resource_id: string | null;
  success: boolean;
  ip: string | null;
  details: Record<string, unknown>;
}

// ------------------------------------------------------------------ recovery (Phase 9)

export type RecoveryStatus = "queued" | "dispatched" | "succeeded" | "failed" | "expired" | "cancelled";

export interface RecoveryActionType {
  key: string;
  description: string;
  min_role: UserRole;
  requires_confirmation: boolean;
}

export interface RecoveryTarget {
  action_type: string;
  target: string;
}

export interface RecoveryAction {
  id: string;
  server_id: string;
  action_type: string;
  target: string;
  status: RecoveryStatus;
  requested_by_id: string | null;
  requested_by: string | null;
  alert_id: string | null;
  requested_at: string;
  expires_at: string;
  dispatched_at: string | null;
  completed_at: string | null;
  exit_code: number | null;
  output: string | null;
}

export interface RecoveryOverview {
  server_id: string;
  enabled: boolean;
  targets: RecoveryTarget[];
  agent_offers: { restart_service: string[]; health_check: string[] } | null;
  catalog: RecoveryActionType[];
  actions: RecoveryAction[];
}

// ------------------------------------------------------------------ agents page

export type IssueLevel = "critical" | "warning" | "info";

export interface AgentIssue {
  kind:
    | "no_agent"
    | "not_reporting"
    | "late_reports"
    | "data_lost"
    | "backlog"
    | "collector_errors"
    | "outdated"
    | "alerts"
    | "security"
    | "incidents";
  level: IssueLevel;
  text: string;
}

export interface AgentRow {
  server_id: string;
  server_name: string;
  group_name: string | null;
  environment: Environment;
  server_status: ServerStatus;
  health: "ok" | "warning" | "critical" | "none";
  agent_version: string | null;
  hostname: string | null;
  last_ip: string | null;
  last_seen_at: string | null;
  interval_seconds: number | null;
  reporting: { window_minutes: number; received: number; expected: number | null };
  delivery: { buffered_snapshots: number; dropped_snapshots: number; buffered_logs: number; dropped_logs: number } | null;
  watching: { services: number; processes: number; log_sources: number; watched_files: number } | null;
  issues: AgentIssue[];
}

export interface AgentPage {
  summary: {
    total: number;
    ok: number;
    needs_attention: number;
    not_reporting: number;
    no_agent: number;
    newest_version: string | null;
  };
  items: AgentRow[];
  total: number;
}

export type AgentView = "attention" | "all" | "not_reporting" | "outdated";

export interface AgentDetail {
  row: AgentRow;
  machine_id: string | null;
  platform: string | null;
  platform_release: string | null;
  boot_time: string | null;
  enrolled_at: string | null;
  last_report_at: string | null;
  journald: boolean;
  auth_events: boolean;
  security: boolean;
  log_files: string[];
  services: { name: string; state: string | null; ok: boolean }[];
  processes: { name: string; running: boolean | null; instances: number | null }[];
  watched_files: { path: string; status: string | null; last_change_at: string | null }[];
  restart_allowed: string[];
  collector_errors: string[];
  alerts: Alert[];
  security_events: SecurityEvent[];
  pending_incidents: IncidentSummary[];
}
