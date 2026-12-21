import { english, tr } from "../../locale";
import type { CyberRosterSeat, CyberWorkstation } from "../../types";

export type Vec3 = [number, number, number];

export type DeskSlotLayout = {
  slotKey: string;
  group: "codex" | "antigravity" | "claude" | "residents" | "independent";
  kind: "dev_desk" | "conference_seat" | "round_pod";
  label: string;
  role?: string;
  isHead?: boolean;
  /** Desk / table anchor world position (y = 0 floor) */
  deskPos: Vec3;
  /** Seat / character anchor world position (y = 0 floor) */
  seatPos: Vec3;
  /** Character facing yaw in radians (0 = +Z, PI/2 = +X, -PI/2 = -X, PI = -Z) */
  seatYaw: number;
  /** Monitor/status lamp world position */
  lampPos: Vec3;
  /** Ordered 2D walking waypoints [(x,z), ...] from entrance doorway to seat */
  entryPath: [number, number][];
  /** Assigned active/standby occupant if seated */
  desk?: CyberWorkstation;
};

export type OfficeSceneLayout = {
  floorWidth: number;
  floorDepth: number;
  floorCenterZ: number;
  northWallZ: number;
  southEdgeZ: number;
  westWallX: number;
  eastWallX: number;
  dividerX: number;
  devBayCount: number;
  teamTableCenterX: number;
  teamTableLength: number;
  codexSlots: DeskSlotLayout[];
  agSlots: DeskSlotLayout[];
  claudeSlots: DeskSlotLayout[];
  teamSlots: DeskSlotLayout[];
  indepSlots: DeskSlotLayout[];
  allSlots: DeskSlotLayout[];
  roomPlaques: { id: string; title: string; subtitle: string; pos: Vec3 }[];
};

const WEST_X = -10.8;
const EAST_X = 10.8;
const DIVIDER_X = 0.55;
const NORTH_Z = -7.2;

/** Stable desk assignment ordering so seated characters never jump desks when new colleagues arrive */
function stableDeskOrder(list: CyberWorkstation[]): CyberWorkstation[] {
  return [...list].sort((a, b) => a.name.localeCompare(b.name, tr("zh-CN", "en-US"), { numeric: true }) || a.thread_id.localeCompare(b.thread_id));
}

/**
 * Assigns developers to deterministic desk indices so that if e.g. Antigravity 01 checks out,
 * Antigravity 02 & 03 remain calmly seated at desks #2 & #3 while desk #1 becomes open for the
 * walk-out animation and future arrivals — preventing musical-chairs jumping and label collisions.
 */
function assignDevColumnSlots(desks: CyberWorkstation[]): { count: number; byIndex: Map<number, CyberWorkstation> } {
  const ordered = stableDeskOrder(desks);
  const byIndex = new Map<number, CyberWorkstation>();
  const unplaced: CyberWorkstation[] = [];
  const maxHint = Math.max(4, ordered.length + 2);

  for (const desk of ordered) {
    const m = desk.name.match(/(\d+)\s*$/);
    const num = m ? Number.parseInt(m[1], 10) : NaN;
    if (Number.isFinite(num) && num >= 1 && num <= maxHint && !byIndex.has(num - 1)) {
      byIndex.set(num - 1, desk);
    } else {
      unplaced.push(desk);
    }
  }

  let cursor = 0;
  for (const desk of unplaced) {
    while (byIndex.has(cursor)) cursor += 1;
    byIndex.set(cursor, desk);
    cursor += 1;
  }

  const maxIdx = byIndex.size ? Math.max(...Array.from(byIndex.keys())) : -1;
  return { count: Math.max(3, maxIdx + 1), byIndex };
}

/**
 * Computes exact deterministic 3D world positions for every room, desk, chair,
 * conference seat, circular pod, and collision-free aisle walking path.
 * Dynamically extends southern depth whenever a development group scales > 4 seats.
 */
export function computeOfficeLayout(
  workstations: CyberWorkstation[],
  teamRoster: CyberRosterSeat[],
  indepRoster: CyberRosterSeat[],
): OfficeSceneLayout {
  const codexDesks = stableDeskOrder(workstations.filter(w => w.group === "codex"));
  const agDesks = stableDeskOrder(workstations.filter(w => w.group === "antigravity"));
  const claudeDesks = stableDeskOrder(workstations.filter(w => w.group === "claude"));
  const teamDesks = workstations.filter(w => w.group === "residents");
  const indepDesks = workstations.filter(w => w.group === "independent");

  // Minimum 3 desks per dev column (matches sketch + unlimited dynamic growth, zero jumping on checkout)
  const codexAssigned = assignDevColumnSlots(codexDesks);
  const agAssigned = assignDevColumnSlots(agDesks);
  const codexCount = codexAssigned.count;
  const agCount = agAssigned.count;
  const claudeAssigned = assignDevColumnSlots(claudeDesks);
  const devBayCount = Math.max(codexCount, agCount, claudeAssigned.count);

  const firstDevZ = -1.35;
  const devPitchZ = 2.42;
  const lastDevZ = firstDevZ + (devBayCount - 1) * devPitchZ;
  const indepExtraCount = Math.max(0, indepDesks.length - indepRoster.length);
  const totalIndepPods = Math.max(3, indepRoster.length + indepExtraCount + 1);
  const indepRows = Math.ceil(totalIndepPods / 2);
  const lastIndepZ = 2.15 + (indepRows - 1) * 3.1;

  const southEdgeZ = Math.max(7.6, lastDevZ + 2.25, lastIndepZ + 2.05);
  const floorDepth = southEdgeZ - NORTH_Z;
  const floorCenterZ = (NORTH_Z + southEdgeZ) / 2;
  const entranceZ = southEdgeZ - 0.65;

  // Space three deterministic developer columns between the wall and corridor.
  const columns = [
    { key: "codex", group: "codex", label: "Codex", seatX: -9.70, assigned: codexAssigned },
    { key: "ag", group: "antigravity", label: tr("反重力", "Antigravity"), seatX: -6.32, assigned: agAssigned },
    { key: "claude", group: "claude", label: "Claude Code", seatX: -2.94, assigned: claudeAssigned },
  ] as const;
  const [codexSlots, agSlots, claudeSlots] = columns.map(({ key, group, label, seatX, assigned }) =>
    Array.from({ length: assigned.count }, (_, i): DeskSlotLayout => {
      const z = firstDevZ + i * devPitchZ;
      const aisle = seatX + 2.28;
      return {
        slotKey: `${key}-${i}`, group, kind: "dev_desk", label: `${label} #${i + 1}`,
        deskPos: [seatX + 1.2, 0, z], seatPos: [seatX, 0, z], seatYaw: Math.PI / 2 - 0.16,
        lampPos: [seatX + 1.33, 0.78, z - 0.64],
        entryPath: [[-0.55,entranceZ],[aisle,entranceZ-0.35],[aisle,z+0.95],[seatX,z+0.95],[seatX,z]],
        desk: assigned.byIndex.get(i),
      };
    }),
  );

  // 3. Secretary Group (常驻助手) — Top-Right Fixed Long Conference Table (CW/1 2.4: 9+ seats, never reshuffles!)
  const teamDeskByRole = new Map<string, CyberWorkstation>();
  const teamDeskBySeat = new Map<string, CyberWorkstation>();
  const teamOverflow: CyberWorkstation[] = [];
  for (const d of teamDesks) {
    if (d.role_id && !teamDeskByRole.has(d.role_id)) teamDeskByRole.set(d.role_id, d);
    if (d.seat_id && !teamDeskBySeat.has(d.seat_id)) teamDeskBySeat.set(d.seat_id, d);
    else if (!d.role_id) teamOverflow.push(d);
  }

  const effectiveTeamRoster = teamRoster;
  let maxPairCount = 4;
  for (const seat of effectiveTeamRoster) {
    const m = seat.position.match(/^(?:top|bottom)-(\d+)$/);
    if (m) maxPairCount = Math.max(maxPairCount, Number(m[1]));
  }

  const tableCenterZ = -3.7;
  const colPitch = 1.62;
  const colXs = Array.from({ length: maxPairCount }, (_, idx) => Number((4.1 + idx * colPitch).toFixed(2)));
  const lastColX = colXs[colXs.length - 1] ?? 8.6;
  const teamTableLeftX = 3.0;
  const teamTableRightX = Math.max(9.4, lastColX + 0.8);
  const teamTableLength = Number((teamTableRightX - teamTableLeftX).toFixed(2));
  const teamTableCenterX = Number(((teamTableLeftX + teamTableRightX) / 2).toFixed(2));
  const eastWallX = Math.max(EAST_X, teamTableRightX + 1.4);
  const teamSlots: DeskSlotLayout[] = [];

  for (const seat of effectiveTeamRoster) {
    const occupant = (seat.role_id ? teamDeskByRole.get(seat.role_id) : undefined) || teamDeskBySeat.get(seat.seat_id);
    if (seat.position === "head") {
      teamSlots.push({
        slotKey: seat.role_id ? `role:${seat.role_id}` : seat.seat_id,
        group: "residents",
        kind: "conference_seat",
        label: seat.name,
        role: seat.role,
        isHead: true,
        deskPos: [3.22, 0, tableCenterZ],
        seatPos: [2.28, 0, tableCenterZ],
        seatYaw: Math.PI / 2 - 0.12,
        lampPos: [3.08, 0.77, tableCenterZ - 0.36],
        entryPath: [
          [-0.55, entranceZ],
          [-0.55, -3.5],
          [1.45, -3.5],
          [2.28, tableCenterZ],
        ],
        desk: occupant,
      });
    } else if (seat.position.startsWith("top-")) {
      const idx = Math.max(0, Number(seat.position.split("-")[1]) - 1);
      const x = colXs[idx] ?? (4.1 + idx * colPitch);
      teamSlots.push({
        slotKey: seat.role_id ? `role:${seat.role_id}` : seat.seat_id,
        group: "residents",
        kind: "conference_seat",
        label: seat.name,
        role: seat.role,
        deskPos: [x, 0, tableCenterZ - 0.62],
        seatPos: [x, 0, tableCenterZ - 1.5],
        seatYaw: 0,
        lampPos: [x + 0.36, 0.77, tableCenterZ - 0.72],
        entryPath: [
          [-0.55, entranceZ],
          [-0.55, -3.5],
          [1.55, -3.5],
          [1.55, tableCenterZ - 1.92],
          [x, tableCenterZ - 1.92],
          [x, tableCenterZ - 1.5],
        ],
        desk: occupant,
      });
    } else if (seat.position.startsWith("bottom-")) {
      const idx = Math.max(0, Number(seat.position.split("-")[1]) - 1);
      const x = colXs[idx] ?? (4.1 + idx * colPitch);
      teamSlots.push({
        slotKey: seat.role_id ? `role:${seat.role_id}` : seat.seat_id,
        group: "residents",
        kind: "conference_seat",
        label: seat.name,
        role: seat.role,
        deskPos: [x, 0, tableCenterZ + 0.62],
        seatPos: [x, 0, tableCenterZ + 1.5],
        seatYaw: Math.PI - 0.28,
        lampPos: [x + 0.36, 0.77, tableCenterZ + 0.72],
        entryPath: [
          [-0.55, entranceZ],
          [-0.55, -3.5],
          [1.55, -3.5],
          [1.55, tableCenterZ + 1.92],
          [x, tableCenterZ + 1.92],
          [x, tableCenterZ + 1.5],
        ],
        desk: occupant,
      });
    }
  }

  teamOverflow.forEach((d, idx) => {
    const x = 9.85;
    const z = tableCenterZ - 0.9 + idx * 1.4;
    teamSlots.push({
      slotKey: `team-extra-${idx}`,
      group: "residents",
      kind: "conference_seat",
      label: d.name,
      deskPos: [9.15, 0, z],
      seatPos: [x, 0, z],
      seatYaw: -Math.PI / 2,
      lampPos: [9.2, 0.77, z - 0.3],
      entryPath: [
        [-0.55, entranceZ],
        [-0.55, -3.5],
        [1.55, -3.5],
        [1.55, tableCenterZ + 1.92],
        [9.85, tableCenterZ + 1.92],
        [x, z],
      ],
      desk: d,
    });
  });

  // 4. Independent Secretary / Flexible Gig Studio (Bottom-Right Round Pods)
  const effectiveIndepRoster = indepRoster;
  const indepDeskMap = new Map<string, CyberWorkstation>();
  const indepExtras: CyberWorkstation[] = [];
  for (const d of indepDesks) {
    if (d.seat_id && effectiveIndepRoster.some(r => r.seat_id === d.seat_id) && !indepDeskMap.has(d.seat_id)) {
      indepDeskMap.set(d.seat_id, d);
    } else {
      indepExtras.push(d);
    }
  }

  const podCols = [3.55, 7.65];
  const indepSlots: DeskSlotLayout[] = [];
  const podEntries: { key: string; name: string; role: string; desk?: CyberWorkstation }[] = [
    ...effectiveIndepRoster.map(r => ({ key: r.seat_id, name: r.name, role: r.role, desk: indepDeskMap.get(r.seat_id) })),
    ...indepExtras.map((d, i) => ({ key: `flex-${i}-${d.thread_id}`, name: d.name, role: tr("扩展代理", "Agent"), desk: d })),
    { key: "indep-reserved", name: tr("扩展预留位", "Reserved"), role: tr("其他接入端", "Other clients"), desk: undefined },
  ];

  podEntries.forEach((entry, idx) => {
    const col = idx % 2;
    const row = Math.floor(idx / 2);
    const x = podCols[col];
    const z = 2.25 + row * 3.1;
    indepSlots.push({
      slotKey: entry.key,
      group: "independent",
      kind: "round_pod",
      label: entry.name,
      role: entry.role,
      deskPos: [x, 0, z],
      seatPos: [x, 0, z - 0.98],
      seatYaw: 0.12,
      lampPos: [x - 0.52, 0.77, z - 0.12],
      entryPath: [
        [-0.55, entranceZ],
        [-0.55, 3.15],
        [1.55, 3.15],
        [x, z - 1.5],
        [x, z - 0.98],
      ],
      desk: entry.desk,
    });
  });

  const allSlots = [...codexSlots, ...agSlots, ...claudeSlots, ...teamSlots, ...indepSlots];

  // Guaranteed-unobstructed architectural zone plaque anchors (zero collision in both Elevated & Iso views)
  const teamBusyCount = teamDesks.filter(d => d.status === "working").length;
  const roomPlaques = [
    { id: "boss", title: tr("主控室", "Studio"), subtitle: tr("总控主视角", "Overview"), pos: [-2.35, 0.08, -5.85] as Vec3 },
    ...columns.map(c => ({
      id: c.key,
      title: c.label,
      subtitle: (english ? `${c.assigned.byIndex.size} active` : `${c.assigned.byIndex.size} 在岗`),
      pos: [c.seatX + 0.62, 0.08, southEdgeZ - 0.52] as Vec3,
    })),
    { id: "team", title: tr("协作会议室", "Team room"), subtitle: (english ? `${effectiveTeamRoster.length} seats · ${teamBusyCount} busy` : `${effectiveTeamRoster.length} 常驻 · ${teamBusyCount} 忙碌`), pos: [teamTableCenterX + 0.55, 2.88, -6.95] as Vec3 },
    { id: "indep", title: tr("扩展工位", "Agents"), subtitle: (english ? `${indepDesks.length} seated` : `${indepDesks.length} 在座`), pos: [4.65, 0.08, southEdgeZ - 0.48] as Vec3 },
  ];

  return {
    floorWidth: eastWallX - WEST_X,
    floorDepth,
    floorCenterZ,
    northWallZ: NORTH_Z,
    southEdgeZ,
    westWallX: WEST_X,
    eastWallX,
    dividerX: DIVIDER_X,
    devBayCount,
    teamTableCenterX,
    teamTableLength,
    codexSlots,
    agSlots,
    claudeSlots,
    teamSlots,
    indepSlots,
    allSlots,
    roomPlaques,
  };
}
