export type Screen = "war_room" | "replay" | "village";

export type AgentName = "scout" | "tactician" | "critic" | "chief" | "economy" | "system";
export type EventKind = "thinking" | "proposal" | "simulation" | "verdict" | "final" | "error";

export interface AgentDebugInfo {
  provider: string;
  model: string;
  prompt_summary: string;
  raw_output: Record<string, unknown>;
}

export interface CriticPath {
  id: string;
  troop: string;
  points: [number, number][];
}

export interface PathingTrapMarker {
  x: number;
  y: number;
  troop?: string;
  deviation?: number;
  label: string;
}

export interface CriticTrapZone {
  x: number;
  y: number;
  likelihood: number;
  trap_type?: string;
  label: string;
}

export interface CriticFindings {
  plan: string;
  paths: CriticPath[];
  pathing_traps: PathingTrapMarker[];
  trap_zones: CriticTrapZone[];
}

export interface AgentEvent {
  t: number;
  agent: AgentName;
  to?: string;
  round?: number;
  kind: EventKind;
  text: string;
  data?: Record<string, unknown> & {
    debug?: AgentDebugInfo;
    findings?: CriticFindings;
    is_experiment?: boolean;
    is_experiment_summary?: boolean;
    experiment_index?: number;
    experiment_max?: number;
    before_p_3star?: number;
    after_p_3star?: number;
    delta_pct?: number;
  };
}

export interface BaseBuilding {
  id: string;
  type: string;
  x: number;
  y: number;
  size?: number;
  range?: number;
  hits?: string;
  confidence?: number;
  uncertain?: boolean;
  level?: number;
}

export interface TransformData {
  grid: number;
  corners?: {
    top: [number, number];
    right: [number, number];
    bottom: [number, number];
    left: [number, number];
  };
  matrix?: number[][];
  inverse_matrix?: number[][];
  image_size?: { width: number; height: number };
}

export interface ScoutResponse {
  needs_corners?: boolean;
  message?: string;
  image_size?: { width: number; height: number };
  auto_corners?: boolean;
  base?: BaseMap;
  confidence?: number;
  source?: string;
  uncertain_ids?: string[];
  transform?: TransformData;
}

export interface ScreenshotPreset {
  id: string;
  label: string;
  url: string;
}

export interface TrapCandidate {
  x: number;
  y: number;
  w: number;
}

export interface BaseMap {
  name?: string;
  camp_capacity?: number;
  spell_capacity?: number;
  buildings: BaseBuilding[];
  walls?: [number, number][];
  trap_counts?: Record<string, number>;
  trap_candidates?: Record<string, TrapCandidate[]>;
  known_traps?: Array<{ type: string; x: number; y: number }>;
}

export interface Deployment {
  troop: string;
  count: number;
  x: number;
  y: number;
  at?: number;
  spread?: number;
}

export interface SpellCast {
  spell: string;
  x: number;
  y: number;
  at: number;
  radius?: number;
  duration?: number;
}

export interface Plan {
  name: string;
  rationale?: string;
  deployments: Deployment[];
  spells: SpellCast[];
}

export interface TrapZone {
  x: number;
  y: number;
  likelihood: number;
}

export interface ScoutBriefing {
  key_threats: Array<{ id: string; why: string }>;
  air_threats: string[];
  ground_threats: string[];
  cc_coverage_note: string;
  trap_zones: TrapZone[];
  uncertain: string[];
}

export interface ReplayFrame {
  t: number;
  troops: [string, string, number, number, number][];
  defenders?: [string, string, number, number, number][];
  shots?: [string, string][];
  attacks?: [string, string][];
  paths?: Record<string, [number, number][]>;
  buildings: Record<string, number>;
  destroyed: string[];
  walls_down: number;
}

export interface ReplayEvent {
  t: number;
  type: string;
  troop?: string;
  spell?: string;
  trap?: string;
  building?: string;
  x?: number;
  y?: number;
  radius?: number;
  duration?: number;
  troops_hit?: number;
}

export interface ReplayData {
  plan: string;
  stars: number;
  destruction: number;
  town_hall_destroyed: boolean;
  duration: number;
  troops_deployed: number;
  troops_alive: number;
  traps: Array<{ id: string; type: string; x: number; y: number; triggered_at: number | null }>;
  destroyed_at?: Record<string, number>;
  frames: ReplayFrame[];
  paths?: Record<string, [number, number][]>;
  events: ReplayEvent[];
}

export interface PlanSummary {
  plan: string;
  valid: boolean;
  errors?: string[];
  p_3star?: number;
  avg_destruction?: number;
  p_town_hall?: number;
  avg_troops_alive?: number;
  score?: number;
  replay?: ReplayData;
}

export interface ChiefVerdict {
  verdict: "approve" | "veto";
  failed_rules: string[];
  player_plan: string;
  callout_script: string[];
  clan_castle_request: string;
  memory_note: string;
}

export interface CritiqueRecord {
  plan: string;
  verdict: "accept" | "reject";
  reason: string;
  message_to_tactician?: string;
  p_3star?: number;
  score?: number;
  tweaked?: boolean;
  round?: number;
}

export interface BattleResult {
  plans: Plan[];
  summaries: PlanSummary[];
  critiques?: CritiqueRecord[];
  critic_findings?: CriticFindings | null;
  replays: ReplayData[];
  replay?: ReplayData | null;
  final_plan?: Plan | null;
  best?: { plan: Plan; summary: PlanSummary } | null;
  verdict?: ChiefVerdict | null;
  briefing?: ScoutBriefing | null;
  round?: number;
}

export interface BuilderInfo {
  id: number;
  busy_until_hours: number;
}

export interface WarWindow {
  start_hours: number;
  end_hours: number;
}

export interface VillageState {
  town_hall: number;
  builders: BuilderInfo[];
  laboratory_busy_until_hours: number;
  resources: Record<string, number>;
  storage_caps: Record<string, number>;
  war_windows: WarWindow[];
  wish_list: string[];
}

export interface UpgradePriority {
  upgrade: string;
  weight: number;
  reason: string;
  hero_war_conflict: boolean;
}

export interface ScheduledUpgrade {
  upgrade: string;
  kind: "building" | "hero" | "lab";
  is_key_hero?: boolean;
  worker: string;
  builder_id: number | null;
  start_hours: number;
  end_hours: number;
  duration_hours: number;
  cost: number;
  resource: string;
  weight: number;
}

export interface VillageSchedule {
  status: string;
  makespan_hours: number;
  idle_builder_hours: number;
  scheduled: ScheduledUpgrade[];
}

export interface BlockedUpgrade {
  upgrade: string;
  rule: string;
  attempted_window?: [number, number];
  war_window?: [number, number];
  deferred_to_hours?: number | null;
  deferred_end_hours?: number | null;
}

export interface VillageResult {
  schedule?: VillageSchedule | null;
  priorities: UpgradePriority[];
  blocked_upgrades?: BlockedUpgrade[];
  verdict?: ChiefVerdict | null;
}

export interface BasePreset {
  id: string;
  label: string;
  source: string;
  base: BaseMap;
}
