import sampleBaseRaw from "../../../backend/examples/base.json";
import samplePlanBRaw from "../../../backend/examples/plan_b.json";
import replayBestRaw from "../../../backend/examples/replay_best.json";
import sampleVillageRaw from "../../../data/demo/village_state.json";
import type {
  AgentEvent,
  BaseMap,
  BasePreset,
  BattleResult,
  Plan,
  ReplayData,
  ScreenshotPreset,
  VillageResult,
  VillageState,
} from "../types";

const demoModules = import.meta.glob("../../../data/demo/*.json", { eager: true }) as Record<
  string,
  { default?: unknown } & Record<string, unknown>
>;

const screenshotModules = import.meta.glob("../../../data/demo/screenshots/*.{png,jpg,jpeg}", {
  eager: true,
  import: "default",
}) as Record<string, string>;

export const BUILDING_TYPES = [
  "town_hall",
  "cannon",
  "archer_tower",
  "wizard_tower",
  "mortar",
  "air_defense",
  "inferno_tower",
  "scattershot",
  "x_bow",
  "air_sweeper",
  "bomb_tower",
  "eagle_artillery",
  "clan_castle",
  "gold_storage",
  "elixir_storage",
  "barracks",
  "laboratory",
  "army_camp",
] as const;

export function getScreenshotPresets(): ScreenshotPreset[] {
  return Object.entries(screenshotModules)
    .map(([filePath, url]) => {
      const name = filePath.split("/").pop() || "base.png";
      return { id: name, label: name, url };
    })
    .sort((a, b) => a.id.localeCompare(b.id));
}

export const SAMPLE_BASE: BaseMap = sampleBaseRaw as unknown as BaseMap;
export const SAMPLE_PLAN_B: Plan = samplePlanBRaw as unknown as Plan;
export const SAMPLE_REPLAY_BEST = replayBestRaw as unknown as {
  base: BaseMap;
  plan: string;
  replay: ReplayData;
};
export const SAMPLE_VILLAGE_STATE: VillageState = sampleVillageRaw as unknown as VillageState;

export function getBasePresets(): BasePreset[] {
  const presets: BasePreset[] = [
    {
      id: "examples/base.json",
      label: SAMPLE_BASE.name || "Sample war base",
      source: "backend/examples/base.json",
      base: SAMPLE_BASE,
    },
  ];

  for (const [filePath, mod] of Object.entries(demoModules)) {
    const candidate = (mod.default ?? mod) as Partial<BaseMap> | null;
    if (candidate && Array.isArray(candidate.buildings)) {
      const fileName = filePath.split("/").pop() || "demo-base.json";
      presets.push({
        id: `data/demo/${fileName}`,
        label: candidate.name || fileName.replace(".json", ""),
        source: `data/demo/${fileName}`,
        base: candidate as BaseMap,
      });
    }
  }

  return presets;
}

export const BUILDING_SIZES: Record<string, number> = {
  town_hall: 4,
  eagle_artillery: 4,
  army_camp: 4,
  cannon: 3,
  archer_tower: 3,
  wizard_tower: 3,
  mortar: 3,
  air_defense: 3,
  scattershot: 3,
  x_bow: 3,
  bomb_tower: 3,
  clan_castle: 3,
  inferno_tower: 2,
  air_sweeper: 2,
  gold_storage: 3,
  elixir_storage: 3,
  barracks: 3,
  laboratory: 3,
};

export const BUILDING_RANGE_META: Record<string, { label: string; range: number; hits: "both" | "air" | "ground" | "cc" }> = {
  inferno_tower: { label: "Inferno", range: 9, hits: "both" },
  scattershot: { label: "Scattershot", range: 10, hits: "both" },
  air_defense: { label: "Air Defense", range: 10, hits: "air" },
  clan_castle: { label: "Clan Castle", range: 12, hits: "cc" },
  wizard_tower: { label: "Wizard Tower", range: 7, hits: "both" },
  x_bow: { label: "X-Bow", range: 11, hits: "both" },
  eagle_artillery: { label: "Eagle", range: 15, hits: "both" },
  air_sweeper: { label: "Air Sweeper", range: 15, hits: "air" },
  archer_tower: { label: "Archer Tower", range: 10, hits: "both" },
  cannon: { label: "Cannon", range: 9, hits: "ground" },
  mortar: { label: "Mortar", range: 11, hits: "ground" },
  bomb_tower: { label: "Bomb Tower", range: 6, hits: "ground" },
};

export const SPELL_DEFAULTS: Record<string, { radius: number; duration: number }> = {
  heal: { radius: 4.5, duration: 10 },
  rage: { radius: 3.5, duration: 10 },
  freeze: { radius: 3.5, duration: 5 },
};

export const SAMPLE_BATTLE_EVENTS: AgentEvent[] = [
  { t: 0.02, agent: "scout", to: "scout", round: 0, kind: "thinking", text: "Scout is analyzing 13 buildings and 7 defenses..." },
  {
    t: 0.85,
    agent: "scout",
    to: "tactician",
    round: 0,
    kind: "proposal",
    text: "Tactician, watch the central Wizard Tower and Mortar flanked by Giant Bomb corridors on the west edge.",
  },
  {
    t: 1.0,
    agent: "tactician",
    to: "tactician",
    round: 1,
    kind: "thinking",
    text: "Tactician is drafting round 1 plans for 80 camp space...",
  },
  {
    t: 1.5,
    agent: "tactician",
    to: "critic",
    round: 1,
    kind: "proposal",
    text: "Critic, I drafted A: hog riders only (west push) and B: hog riders + heal + freeze for simulation.",
    data: { plans: ["A: hog riders only", "B: hog riders + heal + freeze"], count: 2 },
  },
  {
    t: 1.7,
    agent: "critic",
    to: "critic",
    round: 1,
    kind: "thinking",
    text: "Critic is simulating A: hog riders only (100 runs)...",
  },
  {
    t: 2.1,
    agent: "critic",
    to: "critic",
    round: 1,
    kind: "simulation",
    text: "A: hog riders only: 7% 3-star, 31.9% avg destruction.",
    data: {
      plan: "A: hog riders only",
      valid: true,
      p_3star: 0.07,
      avg_destruction: 31.9,
      findings: {
        plan: "A: hog riders only",
        paths: [
          { id: "hog_1", troop: "hog_rider", points: [[3, 21], [9, 20], [13, 21], [15, 16], [19, 13]] },
          { id: "hog_2", troop: "hog_rider", points: [[3, 22], [9, 23], [14, 24], [18, 29], [22, 32]] },
          { id: "hog_3", troop: "hog_rider", points: [[3, 21], [10, 21], [16, 21], [20, 21]] },
        ],
        pathing_traps: [
          { x: 19, y: 13, troop: "hog_rider", deviation: 7.4, label: "pathing trap" },
          { x: 22, y: 32, troop: "hog_rider", deviation: 6.8, label: "pathing trap" },
        ],
        trap_zones: [
          { x: 14, y: 21, likelihood: 0.4, trap_type: "giant_bomb", label: "trap zone" },
          { x: 17, y: 25, likelihood: 0.35, trap_type: "giant_bomb", label: "trap zone" },
        ],
      },
    },
  },
  {
    t: 2.35,
    agent: "critic",
    to: "critic",
    round: 1,
    kind: "simulation",
    text: "Experiment 1/5: heal early over cannon -> 3-star 7% -> 34%",
    data: {
      plan: "A: hog riders only",
      is_experiment: true,
      experiment_index: 1,
      experiment_max: 5,
      before_p_3star: 0.07,
      after_p_3star: 0.34,
    },
  },
  {
    t: 2.5,
    agent: "critic",
    to: "critic",
    round: 1,
    kind: "simulation",
    text: "Experiment summary for A: hog riders only: 3-star 7% -> 34% (+27%)",
    data: {
      plan: "A: hog riders only",
      is_experiment_summary: true,
      before_p_3star: 0.07,
      after_p_3star: 0.34,
      delta_pct: 27,
    },
  },
  {
    t: 2.75,
    agent: "critic",
    to: "tactician",
    round: 1,
    kind: "verdict",
    text: "Tactician, A: hog riders only fell short at 34% 3-star; Wizard Tower and Mortar did 77% of the damage. Add spell support over the core.",
    data: { plan: "A: hog riders only", verdict: "reject", p_3star: 0.34 },
  },
  {
    t: 2.95,
    agent: "critic",
    to: "critic",
    round: 1,
    kind: "thinking",
    text: "Critic is simulating B: hog riders + heal + freeze (100 runs)...",
  },
  {
    t: 3.3,
    agent: "critic",
    to: "critic",
    round: 1,
    kind: "simulation",
    text: "B: hog riders + heal + freeze: 52% 3-star, 74.8% avg destruction.",
    data: { plan: "B: hog riders + heal + freeze", valid: true, p_3star: 0.52, avg_destruction: 74.8 },
  },
  {
    t: 3.55,
    agent: "critic",
    to: "critic",
    round: 1,
    kind: "simulation",
    text: "Experiment 2/5: freeze at 9s over core -> 3-star 52% -> 70%",
    data: {
      plan: "B: hog riders + heal + freeze",
      is_experiment: true,
      experiment_index: 2,
      experiment_max: 5,
      before_p_3star: 0.52,
      after_p_3star: 0.7,
    },
  },
  {
    t: 3.7,
    agent: "critic",
    to: "critic",
    round: 1,
    kind: "simulation",
    text: "Experiment summary for B: hog riders + heal + freeze: 3-star 52% -> 70% (+18%)",
    data: {
      plan: "B: hog riders + heal + freeze",
      is_experiment_summary: true,
      before_p_3star: 0.52,
      after_p_3star: 0.7,
      delta_pct: 18,
    },
  },
  {
    t: 3.95,
    agent: "critic",
    to: "chief",
    round: 1,
    kind: "verdict",
    text: "Tactician, B: hog riders + heal + freeze clears 70% 3-star (81.2% avg destruction) after tuning the 9s core freeze.",
    data: { plan: "B: hog riders + heal + freeze", verdict: "accept", p_3star: 0.7 },
  },
  {
    t: 4.15,
    agent: "chief",
    to: "chief",
    round: 1,
    kind: "thinking",
    text: "Chief is checking army limits and building final raid briefing...",
  },
  {
    t: 4.5,
    agent: "chief",
    to: "all",
    round: 1,
    kind: "verdict",
    text: "All units and spells match player capacity. Plan B approved for raid execution.",
    data: { verdict: "approve", failed_rules: [] },
  },
  {
    t: 4.65,
    agent: "chief",
    to: "all",
    round: 1,
    kind: "final",
    text: "Deploy 16 hog riders on the west edge at 0s, heal near the cannon at 5s, and freeze the core Wizard Tower at 9s.",
    data: { callout_script: ["0s: Deploy 16 hog riders on the west flank.", "5s: Drop Heal spell.", "9s: Drop Freeze spell."] },
  },
];

export const SAMPLE_BATTLE_RESULT: BattleResult = {
  plans: [SAMPLE_PLAN_B],
  summaries: [
    {
      plan: SAMPLE_PLAN_B.name,
      valid: true,
      p_3star: 0.7,
      avg_destruction: 81.2,
      p_town_hall: 0.7,
      avg_troops_alive: 6.1,
      score: 0.742,
      replay: SAMPLE_REPLAY_BEST.replay,
    },
  ],
  critiques: [
    {
      plan: "A: hog riders only",
      verdict: "reject",
      reason: "34% 3-star is below threshold; Wizard Tower and Mortar did 77% of the damage.",
      p_3star: 0.34,
      score: 0.31,
      tweaked: true,
      round: 1,
    },
    {
      plan: SAMPLE_PLAN_B.name,
      verdict: "accept",
      reason: "70% 3-star, 81.2% avg destruction after 9s core freeze tweak.",
      p_3star: 0.7,
      score: 0.742,
      tweaked: true,
      round: 1,
    },
  ],
  replays: [SAMPLE_REPLAY_BEST.replay],
  critic_findings: {
    plan: SAMPLE_PLAN_B.name,
    paths: [
      { id: "hog_1", troop: "hog_rider", points: [[3, 21], [9, 21], [14, 21], [19, 21], [23, 21]] },
      { id: "hog_2", troop: "hog_rider", points: [[3, 22], [10, 22], [15, 24], [20, 22], [24, 19]] },
    ],
    pathing_traps: [{ x: 19, y: 13, troop: "hog_rider", deviation: 7.4, label: "pathing trap" }],
    trap_zones: [{ x: 14, y: 21, likelihood: 0.4, trap_type: "giant_bomb", label: "trap zone" }],
  },
  replay: SAMPLE_REPLAY_BEST.replay,
  final_plan: SAMPLE_PLAN_B,
  best: {
    plan: SAMPLE_PLAN_B,
    summary: {
      plan: SAMPLE_PLAN_B.name,
      valid: true,
      p_3star: 0.7,
      avg_destruction: 81.2,
      p_town_hall: 0.7,
      avg_troops_alive: 6.1,
      score: 0.742,
      replay: SAMPLE_REPLAY_BEST.replay,
    },
  },
  briefing: {
    key_threats: [
      { id: "wizard_tower", why: "Splash defense guarding the west core." },
      { id: "mortar", why: "Long-range ground splash behind walls." },
    ],
    air_threats: ["air_defense", "wizard_tower", "archer_tower_a", "archer_tower_b"],
    ground_threats: ["wizard_tower", "mortar", "cannon_a", "cannon_b"],
    cc_coverage_note: "Central bastion guarded by walls; check west trap corridor.",
    trap_zones: (SAMPLE_BASE.trap_candidates?.giant_bomb || []).map((t) => ({
      x: t.x,
      y: t.y,
      likelihood: t.w,
    })),
    uncertain: [],
  },
  verdict: {
    verdict: "approve",
    failed_rules: [],
    player_plan:
      "Send 16 hog riders from the west edge (x=3, y=21) at 0s, drop a Heal spell (x=14, y=21) at 5s over the cannon push, and drop a Freeze spell (x=19, y=21) at 9s on the Wizard Tower and Mortar.",
    callout_script: [
      "0s: Deploy 16 hog riders on the west flank at tile 3, 21.",
      "5s: Drop Heal spell at tile 14, 21 to sustain the pack through giant bomb risk.",
      "9s: Drop Freeze spell at tile 19, 21 over the Wizard Tower and Mortar.",
    ],
    clan_castle_request: "Hog Riders + Heal Spell",
    memory_note: "West hog push with early heal and core freeze reliably clears the citadel.",
  },
  round: 1,
};

export const SAMPLE_VILLAGE_EVENTS: AgentEvent[] = [
  { t: 0.02, agent: "economy", to: "system", round: 1, kind: "thinking", text: "Economy is ranking 5 wish-list upgrades for TH16." },
  {
    t: 0.85,
    agent: "economy",
    to: "system",
    round: 1,
    kind: "proposal",
    text: "heal (10): Prioritised Heal Spell lab research used by approved Hog+Heal war plan. | archer_queen (9): 168h Queen upgrade flagged hero_war_conflict for 48h-72h war. | inferno_tower (8): Core single/multi defense. | scattershot (7): Core splash defense. | x_bow (6): Steady DPS upgrade.",
  },
  {
    t: 1.25,
    agent: "system",
    to: "chief",
    round: 1,
    kind: "simulation",
    text: "Scheduled 5 upgrades (makespan=240h, idle=11h). Heal runs in Laboratory 0h-48h; Archer Queen shifted to 72h-240h after war.",
  },
  {
    t: 1.55,
    agent: "chief",
    to: "economy",
    round: 1,
    kind: "verdict",
    text: "hero_war_conflict: archer_queen immediate start [0h, 168h) overlaps war window [48h, 72h)",
    data: {
      verdict: "block",
      failed_rules: ["hero_war_conflict: archer_queen immediate start [0h, 168h) overlaps war window [48h, 72h)"],
    },
  },
  {
    t: 1.85,
    agent: "chief",
    to: "all",
    round: 1,
    kind: "verdict",
    text: "Deferred Archer Queen past 48h-72h war window. Immediate builders + Laboratory schedule passes all rule checks.",
    data: { verdict: "approve", failed_rules: [] },
  },
  {
    t: 2.0,
    agent: "chief",
    to: "all",
    round: 1,
    kind: "final",
    text: "Start Heal in Laboratory at 0h and Scattershot on Builder 2 at 0h; queue X-Bow (14h) and Inferno Tower (62h) on Builder 1; begin Archer Queen at 72h right after war ends.",
  },
];

export const SAMPLE_VILLAGE_RESULT: VillageResult = {
  priorities: [
    {
      upgrade: "heal",
      weight: 10,
      reason: "Prioritising Heal Spell research used in approved Hog + Heal + Freeze battle plan.",
      hero_war_conflict: false,
    },
    {
      upgrade: "archer_queen",
      weight: 9,
      reason: "Core hero offense; 168h upgrade overlaps 48h-72h war if started before 72h.",
      hero_war_conflict: true,
    },
    {
      upgrade: "inferno_tower",
      weight: 8,
      reason: "High-value single/multi defense upgrade with no war conflict.",
      hero_war_conflict: false,
    },
    {
      upgrade: "scattershot",
      weight: 7,
      reason: "Area splash defense; fits Builder 2 immediately at 0h.",
      hero_war_conflict: false,
    },
    {
      upgrade: "x_bow",
      weight: 6,
      reason: "Steady DPS upgrade queued once Gold income covers cost at 14h.",
      hero_war_conflict: false,
    },
  ],
  blocked_upgrades: [
    {
      upgrade: "archer_queen",
      rule: "hero_war_conflict: archer_queen immediate start [0h, 168h) overlaps war window [48h, 72h)",
      attempted_window: [0, 168],
      war_window: [48, 72],
      deferred_to_hours: 72,
      deferred_end_hours: 240,
    },
  ],
  schedule: {
    status: "OPTIMAL",
    makespan_hours: 240,
    idle_builder_hours: 11,
    scheduled: [
      {
        upgrade: "heal",
        kind: "lab",
        is_key_hero: false,
        worker: "laboratory",
        builder_id: null,
        start_hours: 0,
        end_hours: 48,
        duration_hours: 48,
        cost: 5000000,
        resource: "elixir",
        weight: 10,
      },
      {
        upgrade: "scattershot",
        kind: "building",
        is_key_hero: false,
        worker: "builder_2",
        builder_id: 2,
        start_hours: 0,
        end_hours: 72,
        duration_hours: 72,
        cost: 9000000,
        resource: "gold",
        weight: 7,
      },
      {
        upgrade: "x_bow",
        kind: "building",
        is_key_hero: false,
        worker: "builder_1",
        builder_id: 1,
        start_hours: 14,
        end_hours: 62,
        duration_hours: 48,
        cost: 5000000,
        resource: "gold",
        weight: 6,
      },
      {
        upgrade: "inferno_tower",
        kind: "building",
        is_key_hero: false,
        worker: "builder_1",
        builder_id: 1,
        start_hours: 62,
        end_hours: 122,
        duration_hours: 60,
        cost: 6000000,
        resource: "gold",
        weight: 8,
      },
      {
        upgrade: "archer_queen",
        kind: "hero",
        is_key_hero: true,
        worker: "builder_2",
        builder_id: 2,
        start_hours: 72,
        end_hours: 240,
        duration_hours: 168,
        cost: 180000,
        resource: "dark_elixir",
        weight: 9,
      },
    ],
  },
  verdict: {
    verdict: "approve",
    failed_rules: [],
    player_plan:
      "Start Heal in Laboratory at 0h (prioritised for approved battle plan) and Scattershot on Builder 2 at 0h. Hold Archer Queen until 72h right after war ends; queue X-Bow (14h) and Inferno Tower (62h) on Builder 1.",
    callout_script: [],
    clan_castle_request: "",
    memory_note: "Always defer key hero upgrades past active war windows.",
  },
};
