export type Severity = "info" | "warning" | "critical";

export type Role = "admin" | "viewer";

export interface User {
  username: string;
  role: Role;
  created_at: string;
}

export interface AlertEnrichment {
  summary: string;
  severity_reasoning: string;
  recommended_action: string;
}

export interface Alert {
  id: string;
  timestamp: string;
  src_ip: string;
  dst_ip: string | null;
  src_port: number | null;
  dst_port: number | null;
  proto: string | null;
  signature: string | null;
  signature_id: number | null;
  category: string | null;
  severity: Severity;
  enrichment_json: AlertEnrichment | null;
  raw_json: Record<string, unknown> | null;
}

export type WsStatus = "connecting" | "connected" | "disconnected";

export interface HourlyCount {
  hour: string;
  info: number;
  warning: number;
  critical: number;
}

export interface TopItem {
  name: string;
  count: number;
}

export interface Stats {
  total_alerts_24h: number;
  alerts_per_hour: HourlyCount[];
  top_src_ips: TopItem[];
  top_signatures: TopItem[];
}

export interface RuleCategory {
  id: string;
  name: string;
  description: string;
  enabled: boolean;
}

export interface HaSettings {
  enabled: boolean;
  configured: boolean;
  health_alerts_enabled: boolean;
}

export interface GotifySettings {
  enabled: boolean;
  configured: boolean;
  health_alerts_enabled: boolean;
  url: string;
  /** Tokens are never returned — only whether one is stored. */
  app_token_set: boolean;
  health_app_token_set: boolean;
}

export interface LlmSettings {
  url: string;
  model: string;
  timeout: number;
  max_tokens: number;
  temperature: number;
}

export interface LlmStatus {
  available: boolean;
  model: string | null;
}

export type RiskLevel = "low" | "medium" | "high" | "critical";

export interface Incident {
  id: string;
  created_at: string;
  period_start: string;
  period_end: string;
  alert_ids: string[];
  narrative: string | null;
  risk_level: RiskLevel;
  name: string | null;
}

export interface IncidentDetail extends Incident {
  alerts: Alert[];
}

export interface Digest {
  id: string;
  created_at: string;
  period_start: string;
  period_end: string;
  risk_level: string | null;
  content: string; // JSON: {overall_risk, summary, notable_incidents, emerging_trends, recommended_actions}
}

export interface DigestContent {
  overall_risk: string;
  summary: string;
  notable_incidents: string[];
  emerging_trends: string[];
  recommended_actions: string[];
}

export interface PiholeSettings {
  url: string;
  enabled: boolean;
  configured: boolean;
}

export interface BlockedDomain {
  domain: string;
  comment: string | null;
  added_at: number | null; // Unix timestamp from Pi-hole
  enabled: boolean;
}

export interface FritzStatus {
  configured: boolean;
  connected: boolean;
  host_filter_available: boolean;
  model: string;
  firmware: string;
}

export interface FritzBlockedDevice {
  id: string;
  blocked_at: string;
  ip: string;
  hostname: string | null;
  comment: string | null;
}

export interface CaptureAgentStatus {
  ok: boolean;
  reachable: boolean;
  capture_state?: string;
  reconnect_count?: number;
  message?: string;
  /** Seconds since the last packet was written to the FIFO; null before the first one. */
  last_data_age_seconds?: number | null;
  /** State says "streaming" but no packets have arrived for too long. */
  data_stale?: boolean;
}

export interface DetectionStatus {
  ok: boolean;
  /** not_applicable | eve_json_unreadable | eve_json_stale | eve_json_quiet | db_unavailable | no_alert_history */
  reason?: string;
  last_alert_hours_ago?: number;
  stall_threshold_hours?: number;
  eve_json_minutes_ago?: number;
  eve_json_stall_threshold_minutes?: number;
}

export interface SuricataStatus {
  ok: boolean;
  running?: boolean;
  /** running | stopped | not_found (container couldn't be located) | error (Docker API failure) */
  state?: "running" | "stopped" | "not_found" | "error";
  health?: string;
  container?: string;
  message?: string;
}

export interface SystemStatus {
  db: { ok: boolean };
  redis: { ok: boolean };
  ingestor: { ok: boolean };
  enricher: { ok: boolean };
  capture_agent: CaptureAgentStatus;
  suricata: SuricataStatus;
  /** Optional so an older backend without the probe doesn't break the page. */
  detection?: DetectionStatus;
}

export type TuningAction = "suppress" | "threshold-adjust" | "keep";
export type TuningStatus = "pending" | "confirmed" | "dismissed";

export interface TuningSuggestion {
  id: string;
  created_at: string;
  signature: string;
  signature_id: number | null;
  hit_count: number;
  assessment: string;
  action: TuningAction;
  status: TuningStatus;
  confirmed_at: string | null;
  threshold_count: number | null;
  threshold_seconds: number | null;
  threshold_track: string | null;
  threshold_type: string | null;
}

// ── Pro edition ───────────────────────────────────────────────────────────────

export type Edition = "basic" | "pro";

export interface HopGeo {
  lat: number;
  lon: number;
  city: string | null;
  region: string | null;
  country: string | null;
  country_code: string | null;
}

export interface HopAsn {
  number: number;
  org: string | null;
}

export interface TraceHop {
  hop: number;
  ip: string | null;
  hostname: string | null;
  rtt_ms: number | null;
  private: boolean;
  geo: HopGeo | null;
  asn: HopAsn | null;
}

export interface TracerouteResult {
  target: string;
  reached: boolean;
  hops: TraceHop[];
  trailing_timeouts: number;
  geo_available: boolean;
  duration_ms: number;
}

export interface GeoIpStatus {
  available: boolean;
  city_db_updated: string | null;
  asn_db_updated: string | null;
  updating: boolean;
  last_error: string | null;
}

export interface WhoisResult {
  target: string;
  network: string | null;
  name: string | null;
  org: string | null;
  country: string | null;
  abuse: string | null;
  raw: string;
}
