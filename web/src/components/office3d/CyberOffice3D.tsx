import {formatWake,runtimeLabel} from "../../presence";
import { english, tr } from "../../locale";
import {
  useCallback,
  useEffect,
  useMemo,
  useRef,
  useState,
  type CSSProperties,
} from "react";
import * as THREE from "three";
import {
  BellRing, Moon, Timer, CircleHelp,
  Compass,
  Cpu,
  Maximize2,
  Minus,
  Plus,
  RotateCcw,
} from "lucide-react";
import {
  formatWorkstationCardLines,
  lightBadgeText,
  workstationSpotlightProject,
  workstationStableKey,
  type DepartingGhost,
} from "../../cyberWorkspace";
import type { CyberWorkspaceSnapshot, CyberWorkstation } from "../../types";
import {
  animateCharacterRig,
  createCharacterRig,
  createMonitorScreenTexture,
  createWhiteTileTexture,
  createWoodFloorTexture,
  type CharacterPose,
  type CharacterRig,
} from "./officeCharacters";
import { computeOfficeLayout, type DeskSlotLayout } from "./officeLayout";

export type OfficeStudioLighting = "white" | "evening";
export type OfficeCameraView = "elevated" | "iso";

type ProjectedTag = {
  id: string;
  kind: "room" | "agent" | "departing";
  x: number;
  y: number;
  visible: boolean;
  label: string;
  sublabel?: string;
  light?: CyberWorkstation["light"];
  projectColor?: string;
  explicitWait?: boolean;
  arriving?: boolean;
  hasActiveJob?: boolean;
  staleJob?: boolean;
  dimmed?: boolean;
  spotlight?: boolean;
  selected?: boolean;
  residentIdle?: boolean;
  activeTaskCount?: number;
  desk?: CyberWorkstation;
};

type ActiveActor = {
  actorKey: string;
  threadId: string;
  desk: CyberWorkstation;
  slotKey: string;
  rig: CharacterRig;
  targetPos: THREE.Vector3;
  targetYaw: number;
  entryPath: [number, number][];
  walkIndex: number;
  state: "walking_in" | "seated";
  rippleAge: number | null;
  rippleMesh: THREE.Mesh;
};

type DepartingActor = {
  threadId: string;
  name: string;
  projectColor: string;
  reason: string;
  rig: CharacterRig;
  exitPath: [number, number][];
  walkIndex: number;
  age: number;
};

type DeskVisualRef = {
  slotKey: string;
  screens: THREE.MeshStandardMaterial[];
  lampMat: THREE.MeshStandardMaterial;
  lampHaloMat?: THREE.MeshBasicMaterial;
  chairGroup: THREE.Group;
  chairBasePos: THREE.Vector3;
  laptopGroup?: THREE.Group;
  hitTarget: THREE.Object3D;
};

function canCreateWebGL(): boolean {
  if (typeof window === "undefined" || typeof document === "undefined") return false;
  if (navigator.userAgent.toLowerCase().includes("jsdom")) return false;
  try {
    const canvas = document.createElement("canvas");
    const gl = canvas.getContext("webgl2") || canvas.getContext("webgl");
    if (!gl) return false;
    // Immediately release probe context so reloads never hit browser WebGL context caps
    const ext = gl.getExtension("WEBGL_lose_context");
    if (ext) ext.loseContext();
    return true;
  } catch {
    return false;
  }
}

function buildPottedPlant(scale = 1): THREE.Group {
  const g = new THREE.Group();
  const potMat = new THREE.MeshStandardMaterial({ color: 0xf8fafc, roughness: 0.42, metalness: 0.04 });
  const soilMat = new THREE.MeshStandardMaterial({ color: 0x52453b, roughness: 0.9 });
  const leafMat1 = new THREE.MeshStandardMaterial({ color: 0x4ca66b, roughness: 0.6 });
  const leafMat2 = new THREE.MeshStandardMaterial({ color: 0x368052, roughness: 0.65 });
  const stemMat = new THREE.MeshStandardMaterial({ color: 0x624d3d, roughness: 0.8 });

  const pot = new THREE.Mesh(new THREE.CylinderGeometry(0.28, 0.21, 0.42, 16), potMat);
  pot.position.y = 0.21;
  pot.castShadow = true;
  pot.receiveShadow = true;
  g.add(pot);

  const soil = new THREE.Mesh(new THREE.CylinderGeometry(0.24, 0.24, 0.04, 12), soilMat);
  soil.position.y = 0.41;
  g.add(soil);

  const stem = new THREE.Mesh(new THREE.CylinderGeometry(0.032, 0.046, 0.52, 8), stemMat);
  stem.position.y = 0.62;
  stem.castShadow = true;
  g.add(stem);

  const foliageOffsets: [number, number, number, number, boolean][] = [
    [0, 1.0, 0, 0.3, true],
    [-0.19, 0.84, 0.14, 0.22, false],
    [0.2, 0.87, -0.12, 0.23, true],
    [0.15, 0.8, 0.18, 0.19, false],
    [-0.15, 0.9, -0.16, 0.19, false],
  ];
  for (const [x, y, z, r, bright] of foliageOffsets) {
    const puff = new THREE.Mesh(new THREE.DodecahedronGeometry(r, 1), bright ? leafMat1 : leafMat2);
    puff.position.set(x, y, z);
    puff.castShadow = true;
    g.add(puff);
  }
  g.scale.setScalar(scale);
  return g;
}

function buildLoungeSofa(night: boolean): THREE.Group {
  const g = new THREE.Group();
  const fabricMat = new THREE.MeshStandardMaterial({
    color: night ? 0x5c6d84 : 0xf4f6f9,
    roughness: 0.82,
  });
  const cushionMat = new THREE.MeshStandardMaterial({
    color: night ? 0x6b7f98 : 0xe4ebf3,
    roughness: 0.78,
  });
  const accentMat = new THREE.MeshStandardMaterial({ color: 0x3b82f6, roughness: 0.7 });
  const oakMat = new THREE.MeshStandardMaterial({ color: night ? 0x8b7355 : 0xdcc098, roughness: 0.55 });

  // Sofa base & legs
  const base = new THREE.Mesh(new THREE.BoxGeometry(2.15, 0.26, 0.84), fabricMat);
  base.position.set(0, 0.28, 0);
  base.castShadow = true;
  base.receiveShadow = true;
  g.add(base);

  const back = new THREE.Mesh(new THREE.BoxGeometry(2.15, 0.52, 0.2), fabricMat);
  back.position.set(0, 0.56, 0.32);
  back.castShadow = true;
  g.add(back);

  for (const ax of [-0.99, 0.99]) {
    const arm = new THREE.Mesh(new THREE.BoxGeometry(0.18, 0.34, 0.84), fabricMat);
    arm.position.set(ax, 0.48, 0);
    arm.castShadow = true;
    g.add(arm);
  }

  for (const cx of [-0.46, 0.46]) {
    const cushion = new THREE.Mesh(new THREE.BoxGeometry(0.88, 0.14, 0.62), cushionMat);
    cushion.position.set(cx, 0.45, -0.04);
    cushion.castShadow = true;
    g.add(cushion);
  }

  // Cute accent throw pillow
  const pillow = new THREE.Mesh(new THREE.BoxGeometry(0.32, 0.26, 0.12), accentMat);
  pillow.position.set(0.68, 0.6, 0.14);
  pillow.rotation.z = -0.18;
  pillow.rotation.x = -0.22;
  g.add(pillow);

  // Tapered oak legs
  const legGeo = new THREE.CylinderGeometry(0.03, 0.022, 0.16, 8);
  for (const lx of [-0.94, 0.94]) {
    for (const lz of [-0.32, 0.32]) {
      const leg = new THREE.Mesh(legGeo, oakMat);
      leg.position.set(lx, 0.08, lz);
      g.add(leg);
    }
  }

  // Low modern oak coffee table in front of sofa
  const tableTop = new THREE.Mesh(new THREE.CylinderGeometry(0.46, 0.46, 0.045, 22), oakMat);
  tableTop.position.set(0, 0.34, -1.05);
  tableTop.castShadow = true;
  tableTop.receiveShadow = true;
  g.add(tableTop);
  const tablePed = new THREE.Mesh(new THREE.CylinderGeometry(0.06, 0.1, 0.32, 12), fabricMat);
  tablePed.position.set(0, 0.16, -1.05);
  g.add(tablePed);

  return g;
}

function buildModernChair(options: {
  tall?: boolean;
  executive?: boolean;
  night?: boolean;
}): THREE.Group {
  const g = new THREE.Group();
  const frameMat = new THREE.MeshStandardMaterial({
    color: options.night ? 0x94a3b8 : 0xdce3ec,
    roughness: 0.35,
    metalness: 0.42,
  });
  const seatMat = new THREE.MeshStandardMaterial({
    color: options.executive ? 0xc89564 : options.night ? 0x5c6d84 : 0xffffff,
    roughness: 0.62,
    metalness: 0.04,
  });
  const shellMat = new THREE.MeshStandardMaterial({
    color: options.executive ? 0xb68150 : options.night ? 0xdbe4ef : 0xffffff,
    roughness: 0.4,
    metalness: 0.05,
  });

  const base = new THREE.Mesh(new THREE.CylinderGeometry(0.25, 0.27, 0.04, 12), frameMat);
  base.position.y = 0.03;
  base.castShadow = true;
  g.add(base);

  const stem = new THREE.Mesh(new THREE.CylinderGeometry(0.04, 0.046, 0.34, 8), frameMat);
  stem.position.y = 0.21;
  g.add(stem);

  const seat = new THREE.Mesh(new THREE.BoxGeometry(0.54, 0.085, 0.52), seatMat);
  seat.position.y = 0.4;
  seat.castShadow = true;
  seat.receiveShadow = true;
  g.add(seat);

  const backH = options.executive ? 0.68 : options.tall ? 0.58 : 0.48;
  const back = new THREE.Mesh(new THREE.BoxGeometry(0.52, backH, 0.078), shellMat);
  back.position.set(0, 0.42 + backH / 2, -0.23);
  back.rotation.x = -0.08;
  back.castShadow = true;
  g.add(back);

  return g;
}

function buildDevDeskUnit(
  slot: DeskSlotLayout,
  night: boolean,
  screenTex: THREE.CanvasTexture,
): { group: THREE.Group; visual: DeskVisualRef } {
  const group = new THREE.Group();
  const [dx, , dz] = slot.deskPos;

  const whiteTopMat = new THREE.MeshStandardMaterial({
    color: night ? 0x4b5b70 : 0xffffff,
    roughness: 0.38,
    metalness: 0.04,
  });
  const oakLegMat = new THREE.MeshStandardMaterial({
    color: night ? 0x9b8060 : 0xd5d5d6,
    roughness: 0.58,
    metalness: 0.04,
  });
  const matPadMat = new THREE.MeshStandardMaterial({
    color: night ? 0x334155 : 0xedf2f7,
    roughness: 0.85,
  });
  const bezelMat = new THREE.MeshStandardMaterial({ color: 0x242e3d, roughness: 0.32, metalness: 0.32 });
  const standMat = new THREE.MeshStandardMaterial({ color: 0xcbd5e1, roughness: 0.28, metalness: 0.62 });

  const deskGroup = new THREE.Group();
  deskGroup.position.set(dx, 0, dz);
  group.add(deskGroup);

  // Sleek white modern desk tabletop (developer sits on West -X looking East +X)
  const top = new THREE.Mesh(new THREE.BoxGeometry(0.96, 0.068, 1.72), whiteTopMat);
  top.position.y = 0.73;
  top.castShadow = true;
  top.receiveShadow = true;
  deskGroup.add(top);

  // Subtle architectural felt desk mat
  const deskMat = new THREE.Mesh(new THREE.BoxGeometry(0.42, 0.008, 0.86), matPadMat);
  deskMat.position.set(-0.18, 0.768, 0.05);
  deskGroup.add(deskMat);

  // 4 tapered light-oak wooden legs
  const legGeo = new THREE.CylinderGeometry(0.034, 0.025, 0.72, 8);
  for (const lx of [-0.4, 0.4]) {
    for (const lz of [-0.76, 0.76]) {
      const leg = new THREE.Mesh(legGeo, oakLegMat);
      leg.position.set(lx, 0.36, lz);
      leg.castShadow = true;
      deskGroup.add(leg);
    }
  }

  // Dual sleek angled monitors positioned on East side (+0.22), facing West (-X) toward developer
  // with crisp silver aluminum backs, glowing top status edge strip, & visible glowing UI screens!
  const screens: THREE.MeshStandardMaterial[] = [];
  const monitorConfigs: [number, number, number][] = [
    [0.2, -0.28, -0.44],
    [0.18, 0.3, 0.18],
  ];
  for (const [mx, mz, yaw] of monitorConfigs) {
    const mon = new THREE.Group();
    mon.position.set(mx, 0.76, mz);
    mon.rotation.y = yaw;

    const foot = new THREE.Mesh(new THREE.BoxGeometry(0.14, 0.015, 0.18), standMat);
    foot.position.y = 0.01;
    mon.add(foot);

    const neck = new THREE.Mesh(new THREE.BoxGeometry(0.032, 0.16, 0.048), standMat);
    neck.position.set(0.02, 0.09, 0);
    mon.add(neck);

    const backPlate = new THREE.Mesh(new THREE.BoxGeometry(0.032, 0.35, 0.52), standMat);
    backPlate.position.set(0.0, 0.28, 0);
    backPlate.castShadow = true;
    mon.add(backPlate);

    const frame = new THREE.Mesh(new THREE.BoxGeometry(0.018, 0.35, 0.52), bezelMat);
    frame.position.set(-0.02, 0.28, 0);
    mon.add(frame);

    const screenMat = new THREE.MeshStandardMaterial({
      color: 0x1e293b,
      map: screenTex,
      emissive: 0x000000,
      emissiveMap: screenTex,
      emissiveIntensity: 0,
      roughness: 0.22,
    });
    screens.push(screenMat);
    const screen = new THREE.Mesh(new THREE.PlaneGeometry(0.47, 0.3), screenMat);
    screen.rotation.y = -Math.PI / 2;
    screen.position.set(-0.031, 0.28, 0);
    mon.add(screen);

    // Subtle sleek LED edge bar on top of monitor bezel so activity is visible even from behind
    const topLed = new THREE.Mesh(new THREE.BoxGeometry(0.036, 0.022, 0.44), screenMat);
    topLed.position.set(0, 0.462, 0);
    mon.add(topLed);

    deskGroup.add(mon);
  }

  // Sleek white keyboard, mouse & miniature coffee mug
  const kb = new THREE.Mesh(
    new THREE.BoxGeometry(0.16, 0.018, 0.42),
    new THREE.MeshStandardMaterial({ color: night ? 0x64748b : 0xf8fafc, roughness: 0.38 }),
  );
  kb.position.set(-0.18, 0.778, 0.02);
  deskGroup.add(kb);

  const mouse = new THREE.Mesh(
    new THREE.BoxGeometry(0.08, 0.02, 0.055),
    new THREE.MeshStandardMaterial({ color: 0xe2e8f0, roughness: 0.35 }),
  );
  mouse.position.set(-0.18, 0.778, 0.34);
  deskGroup.add(mouse);

  const mug = new THREE.Mesh(
    new THREE.CylinderGeometry(0.048, 0.044, 0.1, 10),
    new THREE.MeshStandardMaterial({ color: 0xffffff, roughness: 0.35 }),
  );
  mug.position.set(-0.22, 0.81, 0.62);
  deskGroup.add(mug);

  // Larger unmistakable physical 3D Status Lamp Beacon on desk north corner
  const lampBase = new THREE.Mesh(new THREE.CylinderGeometry(0.095, 0.11, 0.045, 14), standMat);
  lampBase.position.set(0.13, 0.785, -0.66);
  deskGroup.add(lampBase);

  const lampMat = new THREE.MeshStandardMaterial({
    color: 0xcbd5e1,
    emissive: 0x000000,
    emissiveIntensity: 0,
    roughness: 0.18,
  });
  const lampOrb = new THREE.Mesh(new THREE.SphereGeometry(0.125, 16, 14), lampMat);
  lampOrb.position.set(0.13, 0.92, -0.66);
  deskGroup.add(lampOrb);

  const lampHaloMat = new THREE.MeshBasicMaterial({
    color: 0xef4444,
    transparent: true,
    opacity: 0,
    side: THREE.DoubleSide,
  });
  const lampHalo = new THREE.Mesh(new THREE.RingGeometry(0.12, 0.22, 18), lampHaloMat);
  lampHalo.rotation.x = -Math.PI / 2;
  lampHalo.position.set(0.13, 0.772, -0.66);
  deskGroup.add(lampHalo);

  // Swivel chair cleanly aligned at seatPos
  const chairGroup = buildModernChair({ night });
  const chairBasePos = new THREE.Vector3(slot.seatPos[0], 0, slot.seatPos[2]);
  chairGroup.position.copy(chairBasePos);
  chairGroup.rotation.y = slot.seatYaw;
  group.add(chairGroup);

  const hitBox = new THREE.Mesh(
    new THREE.BoxGeometry(2.15, 1.9, 1.85),
    new THREE.MeshBasicMaterial({ visible: false }),
  );
  hitBox.position.set((slot.deskPos[0] + slot.seatPos[0]) / 2, 0.92, dz);
  hitBox.userData.slotKey = slot.slotKey;
  group.add(hitBox);

  return {
    group,
    visual: {
      slotKey: slot.slotKey,
      screens,
      lampMat,
      lampHaloMat,
      chairGroup,
      chairBasePos,
      hitTarget: hitBox,
    },
  };
}

function buildConferenceSeatUnit(
  slot: DeskSlotLayout,
  night: boolean,
  screenTex: THREE.CanvasTexture,
): { group: THREE.Group; visual: DeskVisualRef } {
  const group = new THREE.Group();
  const chairGroup = buildModernChair({ tall: slot.isHead, executive: slot.isHead, night });
  const chairBasePos = new THREE.Vector3(slot.seatPos[0], 0, slot.seatPos[2]);
  chairGroup.position.copy(chairBasePos);
  chairGroup.rotation.y = slot.seatYaw;
  group.add(chairGroup);

  const laptopGroup = new THREE.Group();
  laptopGroup.position.set(slot.deskPos[0], 0.76, slot.deskPos[2]);
  laptopGroup.rotation.y = slot.seatYaw + Math.PI;

  const silverMat = new THREE.MeshStandardMaterial({ color: 0xe2e8f0, roughness: 0.28, metalness: 0.58 });
  const base = new THREE.Mesh(new THREE.BoxGeometry(0.36, 0.018, 0.25), silverMat);
  base.castShadow = true;
  laptopGroup.add(base);

  const lid = new THREE.Mesh(new THREE.BoxGeometry(0.36, 0.24, 0.016), silverMat);
  lid.position.set(0, 0.12, -0.12);
  lid.rotation.x = -0.22;
  lid.castShadow = true;
  laptopGroup.add(lid);

  const screenMat = new THREE.MeshStandardMaterial({
    color: 0x1e293b,
    map: screenTex,
    emissive: 0x000000,
    emissiveMap: screenTex,
    emissiveIntensity: 0,
    roughness: 0.22,
  });
  const scr = new THREE.Mesh(new THREE.PlaneGeometry(0.31, 0.2), screenMat);
  scr.position.set(0, 0.12, -0.109);
  scr.rotation.x = -0.22;
  laptopGroup.add(scr);
  laptopGroup.visible = false;
  group.add(laptopGroup);

  const lampMat = new THREE.MeshStandardMaterial({
    color: 0xcbd5e1,
    emissive: 0x000000,
    emissiveIntensity: 0,
    roughness: 0.18,
  });
  const orb = new THREE.Mesh(new THREE.SphereGeometry(0.095, 14, 12), lampMat);
  orb.position.set(slot.lampPos[0], slot.lampPos[1] + 0.08, slot.lampPos[2]);
  group.add(orb);

  const hitBox = new THREE.Mesh(
    new THREE.BoxGeometry(1.25, 1.8, 1.4),
    new THREE.MeshBasicMaterial({ visible: false }),
  );
  hitBox.position.set(slot.seatPos[0], 0.9, slot.seatPos[2]);
  hitBox.userData.slotKey = slot.slotKey;
  group.add(hitBox);

  return {
    group,
    visual: {
      slotKey: slot.slotKey,
      screens: [screenMat],
      lampMat,
      chairGroup,
      chairBasePos,
      laptopGroup,
      hitTarget: hitBox,
    },
  };
}

function buildRoundPodUnit(
  slot: DeskSlotLayout,
  night: boolean,
  screenTex: THREE.CanvasTexture,
): { group: THREE.Group; visual: DeskVisualRef } {
  const group = new THREE.Group();
  const [dx, , dz] = slot.deskPos;
  const isReserved = slot.slotKey === "indep-reserved";

  const padMat = new THREE.MeshStandardMaterial({
    color: night ? 0x2e3c50 : 0xeaf1f7,
    roughness: 0.9,
  });
  const pad = new THREE.Mesh(new THREE.CylinderGeometry(1.32, 1.32, 0.02, 30), padMat);
  pad.position.set(dx, 0.012, dz - 0.2);
  pad.receiveShadow = true;
  group.add(pad);

  const screens: THREE.MeshStandardMaterial[] = [];
  const lampMat = new THREE.MeshStandardMaterial({
    color: 0xcbd5e1,
    emissive: 0x000000,
    emissiveIntensity: 0,
    roughness: 0.18,
  });

  const chairGroup = buildModernChair({ night });
  const chairBasePos = new THREE.Vector3(slot.seatPos[0], 0, slot.seatPos[2]);
  chairGroup.position.copy(chairBasePos);
  chairGroup.rotation.y = slot.seatYaw;

  if (isReserved) {
    const ring = new THREE.Mesh(
      new THREE.RingGeometry(0.74, 0.88, 30),
      new THREE.MeshBasicMaterial({ color: night ? 0x64748b : 0x94a3b8, transparent: true, opacity: 0.5, side: THREE.DoubleSide }),
    );
    ring.rotation.x = -Math.PI / 2;
    ring.position.set(dx, 0.03, dz - 0.15);
    group.add(ring);
    chairGroup.visible = false;
    group.add(chairGroup);
  } else {
    const topMat = new THREE.MeshStandardMaterial({ color: night ? 0x4b5b70 : 0xffffff, roughness: 0.38 });
    const legMat = new THREE.MeshStandardMaterial({ color: night ? 0x7c8ea4 : 0xd8e0e8, roughness: 0.32, metalness: 0.45 });

    const tabletop = new THREE.Mesh(new THREE.CylinderGeometry(0.78, 0.76, 0.065, 28), topMat);
    tabletop.position.set(dx, 0.72, dz);
    tabletop.castShadow = true;
    tabletop.receiveShadow = true;
    group.add(tabletop);

    const pedestal = new THREE.Mesh(new THREE.CylinderGeometry(0.085, 0.12, 0.7, 14), legMat);
    pedestal.position.set(dx, 0.35, dz);
    pedestal.castShadow = true;
    group.add(pedestal);

    const foot = new THREE.Mesh(new THREE.CylinderGeometry(0.38, 0.4, 0.04, 20), legMat);
    foot.position.set(dx, 0.02, dz);
    group.add(foot);

    // Angled sleek all-in-one studio monitor placed slightly to right-front so the character's face & uniform remain 100% clear!
    const bezelMat = new THREE.MeshStandardMaterial({ color: 0xf1f5f9, roughness: 0.3, metalness: 0.25 });
    const monGroup = new THREE.Group();
    monGroup.position.set(dx + 0.3, 0.94, dz + 0.15);
    monGroup.rotation.y = -0.42;
    const monitor = new THREE.Mesh(new THREE.BoxGeometry(0.46, 0.3, 0.03), bezelMat);
    monitor.castShadow = true;
    monGroup.add(monitor);

    const scrMat = new THREE.MeshStandardMaterial({
      color: 0x1e293b,
      map: screenTex,
      emissive: 0x000000,
      emissiveMap: screenTex,
      emissiveIntensity: 0,
      roughness: 0.22,
    });
    screens.push(scrMat);
    const scr = new THREE.Mesh(new THREE.PlaneGeometry(0.42, 0.25), scrMat);
    scr.rotation.y = Math.PI;
    scr.position.z = -0.017;
    monGroup.add(scr);
    group.add(monGroup);

    const orb = new THREE.Mesh(new THREE.SphereGeometry(0.11, 14, 12), lampMat);
    orb.position.set(slot.lampPos[0], slot.lampPos[1] + 0.08, slot.lampPos[2]);
    group.add(orb);

    group.add(chairGroup);
  }

  const hitBox = new THREE.Mesh(
    new THREE.CylinderGeometry(1.2, 1.2, 1.85, 16),
    new THREE.MeshBasicMaterial({ visible: false }),
  );
  hitBox.position.set(dx, 0.9, dz - 0.2);
  hitBox.userData.slotKey = slot.slotKey;
  group.add(hitBox);

  return {
    group,
    visual: {
      slotKey: slot.slotKey,
      screens,
      lampMat,
      chairGroup,
      chairBasePos,
      hitTarget: hitBox,
    },
  };
}

function FallbackArchitecturalOffice({
  snapshot,
  clientNowMs,
  spotlightProject,
  selectedId,
  onSelectDesk,
  onClearSpotlight,
}: {
  snapshot: CyberWorkspaceSnapshot;
  clientNowMs: number;
  spotlightProject: string | null;
  selectedId: string | null;
  onSelectDesk: (desk: CyberWorkstation) => void;
  onClearSpotlight: () => void;
}) {
  const layout = useMemo(
    () => computeOfficeLayout(snapshot.workstations, snapshot.roster.team, snapshot.roster.independent),
    [snapshot],
  );
  return (
    <div className="cw-3d-fallback" aria-label={tr("2.5D 办公室平面视图", "Office floor plan")}>
      <div className="cw-fallback-rooms">
        <button type="button" className="cw-fallback-boss" onClick={onClearSpotlight}>
          <strong>{tr("主控室", "Studio")}</strong>
          <small>{tr("在岗", "On duty")} {snapshot.stats.active_threads + snapshot.stats.standby_threads}</small>
        </button>
        <div className="cw-fallback-grid">
          {layout.allSlots.map(slot => {
            if (!slot.desk) {
              return (
                <div key={slot.slotKey} className="cw-fallback-seat empty">
                  <span className="cw-seat-label">{slot.label}</span>
                </div>
              );
            }
            const desk = slot.desk;
            const key = workstationStableKey(desk);
            const activeProj = workstationSpotlightProject(desk);
            const lines = formatWorkstationCardLines(desk, clientNowMs);
            return (
              <button
                key={key}
                type="button"
                className={`cw-fallback-seat occupied ${selectedId === key ? "selected" : ""} ${spotlightProject && activeProj !== spotlightProject ? "dimmed" : ""}`}
                style={{ "--proj-color": desk.project_color } as CSSProperties}
                onClick={() => onSelectDesk(desk)}
                title={lines.timeTooltip}
              >
                <span className="cw-fallback-uniform" />
                <strong>{desk.name}</strong>
                <span>{lines.primary}</span>
                <small>{lines.secondary}</small>
              </button>
            );
          })}
        </div>
      </div>
    </div>
  );
}

export function CyberOffice3D({
  snapshot,
  clientNowMs,
  lighting,
  cameraView,
  motionEnabled,
  arrivedIds,
  departingGhosts,
  spotlightProject,
  selectedId,
  onSelectDesk,
  onClearSpotlight,
}: {
  snapshot: CyberWorkspaceSnapshot;
  clientNowMs: number;
  lighting: OfficeStudioLighting;
  cameraView: OfficeCameraView;
  motionEnabled: boolean;
  arrivedIds: Set<string>;
  departingGhosts: DepartingGhost[];
  spotlightProject: string | null;
  selectedId: string | null;
  onSelectDesk: (desk: CyberWorkstation) => void;
  onClearSpotlight: () => void;
}) {
  const webglReady = useMemo(() => canCreateWebGL(), []);
  const containerRef = useRef<HTMLDivElement>(null);
  const [zoom, setZoom] = useState(1.0);
  const [panOffset, setPanOffset] = useState<{ x: number; z: number }>({ x: 0, z: 0 });
  const [yawOffset, setYawOffset] = useState(0);
  const [projectedTags, setProjectedTags] = useState<ProjectedTag[]>([]);
  const [hoveredDesk, setHoveredDesk] = useState<{ desk: CyberWorkstation; x: number; y: number } | null>(null);
  const [showNames, setShowNames] = useState(true);

  const layout = useMemo(
    () => computeOfficeLayout(snapshot.workstations, snapshot.roster.team, snapshot.roster.independent),
    [snapshot.workstations, snapshot.roster.team, snapshot.roster.independent],
  );

  const stateRef = useRef({
    layout,
    snapshot,
    lighting,
    cameraView,
    motionEnabled,
    arrivedIds,
    departingGhosts,
    spotlightProject,
    selectedId,
    zoom,
    panOffset,
    yawOffset,
    showNames,
    onSelectDesk,
    onClearSpotlight,
  });
  stateRef.current = {
    layout,
    snapshot,
    lighting,
    cameraView,
    motionEnabled,
    arrivedIds,
    departingGhosts,
    spotlightProject,
    selectedId,
    zoom,
    panOffset,
    yawOffset,
    showNames,
    onSelectDesk,
    onClearSpotlight,
  };

  const sceneRef = useRef<{
    renderer: THREE.WebGLRenderer;
    scene: THREE.Scene;
    camera: THREE.OrthographicCamera;
    archGroup: THREE.Group;
    actorsGroup: THREE.Group;
    bossRig: CharacterRig;
    screenTex: THREE.CanvasTexture;
    deskVisuals: Map<string, DeskVisualRef>;
    activeActors: Map<string, ActiveActor>;
    departingActors: Map<string, DepartingActor>;
    hitObjects: THREE.Object3D[];
    lights: {
      hemi: THREE.HemisphereLight;
      sun: THREE.DirectionalLight;
      fill: THREE.DirectionalLight;
      bossLamp: THREE.PointLight;
      devLamp: THREE.PointLight;
      teamLamp: THREE.PointLight;
      indepLamp: THREE.PointLight;
    };
    archSignature: string;
    hoveredThreadId: string | null;
  } | null>(null);

  const rebuildArchitecture = useCallback(() => {
    const ctx = sceneRef.current;
    if (!ctx) return;
    const { layout: lay, lighting: mode } = stateRef.current;
    const night = mode === "evening";
    const sig = `${lay.devBayCount}:${lay.codexSlots.length}:${lay.agSlots.length}:${lay.claudeSlots.length}:${lay.teamSlots.length}:${lay.teamTableLength}:${lay.indepSlots.length}:${night ? "n" : "d"}`;
    if (ctx.archSignature === sig) return;
    ctx.archSignature = sig;

    while (ctx.archGroup.children.length > 0) {
      ctx.archGroup.remove(ctx.archGroup.children[0]);
    }
    ctx.deskVisuals.clear();
    ctx.hitObjects = [];

    // Refined studio mood: luminous white gallery by day, warm cozy architectural dusk by night!
    ctx.scene.background = new THREE.Color(night ? 0x192536 : 0xffffff);
    ctx.lights.hemi.color.setHex(night ? 0xa5c4e8 : 0xffffff);
    ctx.lights.hemi.groundColor.setHex(night ? 0x334155 : 0xeeeeef);
    ctx.lights.hemi.intensity = night ? 0.94 : 1.08;
    ctx.lights.sun.color.setHex(night ? 0xdbeafe : 0xffffff);
    ctx.lights.sun.intensity = night ? 0.78 : 1.2;
    ctx.lights.fill.intensity = night ? 0.36 : 0.44;
    ctx.lights.bossLamp.intensity = night ? 2.8 : 0.35;
    ctx.lights.devLamp.intensity = night ? 2.4 : 0.0;
    ctx.lights.teamLamp.intensity = night ? 2.6 : 0.15;
    ctx.lights.indepLamp.intensity = night ? 2.2 : 0.0;

    const wallMat = new THREE.MeshStandardMaterial({
      color: night ? 0x42526a : 0xfafcfd,
      roughness: 0.72,
      metalness: 0.02,
    });
    const wallTopMat = new THREE.MeshStandardMaterial({
      color: night ? 0x586b86 : 0xffffff,
      roughness: 0.45,
    });
    const plinthMat = new THREE.MeshStandardMaterial({
      color: night ? 0x263447 : 0xe6e6e8,
      roughness: 0.62,
    });
    const glassMat = new THREE.MeshPhysicalMaterial({
      color: night ? 0x7cc8eb : 0xf7f7fa,
      transparent: true,
      opacity: night ? 0.22 : 0.28,
      roughness: 0.1,
      metalness: 0.08,
    });
    const mullionMat = new THREE.MeshStandardMaterial({
      color: night ? 0x64748b : 0xc8c8cd,
      roughness: 0.35,
      metalness: 0.45,
    });

    // Subtle floating ground shadow plane directly beneath the architectural model
    const shadowPlate = new THREE.Mesh(
      new THREE.PlaneGeometry(lay.floorWidth + 1.8, lay.floorDepth + 1.8),
      new THREE.MeshBasicMaterial({
        color: night ? 0x090f18 : 0xb5b5bb,
        transparent: true,
        opacity: night ? 0.42 : 0.34,
      }),
    );
    shadowPlate.rotation.x = -Math.PI / 2;
    shadowPlate.position.set(0.35, -0.56, lay.floorCenterZ + 0.45);
    ctx.archGroup.add(shadowPlate);

    // 1. Floating White Architectural Plinth
    const plinth = new THREE.Mesh(
      new THREE.BoxGeometry(lay.floorWidth + 0.55, 0.52, lay.floorDepth + 0.55),
      plinthMat,
    );
    plinth.position.set(0, -0.27, lay.floorCenterZ);
    plinth.receiveShadow = true;
    ctx.archGroup.add(plinth);

    // 2. Zoned Flooring
    const woodTex = createWoodFloorTexture(night);
    const tileTex = createWhiteTileTexture(night);
    const leftW = lay.dividerX - lay.westWallX;
    const rightW = lay.eastWallX - lay.dividerX;

    const leftFloor = new THREE.Mesh(
      new THREE.PlaneGeometry(leftW, lay.floorDepth),
      new THREE.MeshStandardMaterial({ map: woodTex, roughness: 0.76, metalness: 0.02 }),
    );
    leftFloor.rotation.x = -Math.PI / 2;
    leftFloor.position.set(lay.westWallX + leftW / 2, 0.002, lay.floorCenterZ);
    leftFloor.receiveShadow = true;
    ctx.archGroup.add(leftFloor);

    const rightFloor = new THREE.Mesh(
      new THREE.PlaneGeometry(rightW, lay.floorDepth),
      new THREE.MeshStandardMaterial({ map: tileTex, roughness: 0.68, metalness: 0.04 }),
    );
    rightFloor.rotation.x = -Math.PI / 2;
    rightFloor.position.set(lay.dividerX + rightW / 2, 0.002, lay.floorCenterZ);
    rightFloor.receiveShadow = true;
    ctx.archGroup.add(rightFloor);

    // Soft golden daylight sunbeams slanting across the white studio floor in Day mode
    if (!night) {
      const sunBeamMat = new THREE.MeshBasicMaterial({
        color: 0xffffff,
        transparent: true,
        opacity: 0.24,
        depthWrite: false,
      });
      for (const sx of [-6.8, -3.0, 3.6, 7.6]) {
        const beam = new THREE.Mesh(new THREE.PlaneGeometry(2.5, 3.2), sunBeamMat);
        beam.rotation.x = -Math.PI / 2;
        beam.rotation.z = -0.18;
        beam.position.set(sx - 0.55, 0.01, lay.northWallZ + 2.1);
        ctx.archGroup.add(beam);
      }
    }

    // Front entry doorway mat
    const entryMat = new THREE.Mesh(
      new THREE.BoxGeometry(2.2, 0.016, 0.65),
      new THREE.MeshStandardMaterial({ color: night ? 0x475569 : 0xdce6f0, roughness: 0.9 }),
    );
    entryMat.position.set(-0.55, 0.008, lay.southEdgeZ - 0.35);
    entryMat.receiveShadow = true;
    ctx.archGroup.add(entryMat);

    // 3. Outer Cutaway Architectural Walls
    const wallH = 2.45;
    const northWall = new THREE.Mesh(
      new THREE.BoxGeometry(lay.floorWidth + 0.45, wallH, 0.24),
      [wallMat, wallMat, wallTopMat, wallMat, wallMat, wallMat],
    );
    northWall.position.set(0, wallH / 2, lay.northWallZ - 0.12);
    northWall.castShadow = true;
    northWall.receiveShadow = true;
    ctx.archGroup.add(northWall);

    // Panoramic Sunlit Windows along North Wall
    const winSkyMat = new THREE.MeshStandardMaterial({
      color: night ? 0x1e3558 : 0xdbf0fe,
      emissive: night ? 0x1d3b66 : 0xeaf6ff,
      emissiveIntensity: night ? 0.65 : 0.52,
      roughness: 0.14,
    });
    for (const wx of [-6.8, -3.0, 3.6, 7.6]) {
      const winFrame = new THREE.Mesh(new THREE.BoxGeometry(2.95, 1.5, 0.08), mullionMat);
      winFrame.position.set(wx, 1.42, lay.northWallZ + 0.01);
      ctx.archGroup.add(winFrame);

      const pane = new THREE.Mesh(new THREE.PlaneGeometry(2.78, 1.35), winSkyMat);
      pane.position.set(wx, 1.42, lay.northWallZ + 0.055);
      ctx.archGroup.add(pane);

      const bar = new THREE.Mesh(new THREE.BoxGeometry(0.05, 1.38, 0.09), mullionMat);
      bar.position.set(wx, 1.42, lay.northWallZ + 0.02);
      ctx.archGroup.add(bar);
    }

    const westBackLen = 5.0;
    const westBack = new THREE.Mesh(new THREE.BoxGeometry(0.24, wallH, westBackLen), wallMat);
    westBack.position.set(lay.westWallX - 0.12, wallH / 2, lay.northWallZ + westBackLen / 2);
    westBack.castShadow = true;
    westBack.receiveShadow = true;
    ctx.archGroup.add(westBack);

    const westFrontLen = lay.floorDepth - westBackLen;
    const westCurb = new THREE.Mesh(new THREE.BoxGeometry(0.22, 0.42, westFrontLen), wallMat);
    westCurb.position.set(lay.westWallX - 0.11, 0.21, lay.northWallZ + westBackLen + westFrontLen / 2);
    westCurb.castShadow = true;
    ctx.archGroup.add(westCurb);

    const eastCurb = new THREE.Mesh(new THREE.BoxGeometry(0.22, 0.42, lay.floorDepth), wallMat);
    eastCurb.position.set(lay.eastWallX + 0.11, 0.21, lay.floorCenterZ);
    eastCurb.castShadow = true;
    ctx.archGroup.add(eastCurb);

    // 4. Internal Glass Partitions + Two Architectural Doorways ("门")
    const addGlassWall = (x1: number, z1: number, x2: number, z2: number, height = 1.85) => {
      const dx = x2 - x1;
      const dz = z2 - z1;
      const len = Math.hypot(dx, dz);
      if (len < 0.1) return;
      const g = new THREE.Group();
      g.position.set((x1 + x2) / 2, 0, (z1 + z2) / 2);
      g.rotation.y = -Math.atan2(dz, dx);

      const baseTrim = new THREE.Mesh(new THREE.BoxGeometry(len, 0.09, 0.08), mullionMat);
      baseTrim.position.y = 0.045;
      g.add(baseTrim);

      const topTrim = new THREE.Mesh(new THREE.BoxGeometry(len, 0.06, 0.08), mullionMat);
      topTrim.position.y = height;
      g.add(topTrim);

      const pane = new THREE.Mesh(new THREE.BoxGeometry(len, height - 0.12, 0.03), glassMat);
      pane.position.y = height / 2;
      g.add(pane);

      for (const endX of [-len / 2, len / 2]) {
        const post = new THREE.Mesh(new THREE.BoxGeometry(0.065, height + 0.02, 0.085), mullionMat);
        post.position.set(endX, height / 2, 0);
        g.add(post);
      }
      ctx.archGroup.add(g);
    };

    addGlassWall(lay.westWallX, -3.05, -2.2, -3.05, 1.8);
    addGlassWall(lay.dividerX, lay.northWallZ, lay.dividerX, -4.45, 1.95);
    addGlassWall(lay.dividerX, -2.55, lay.dividerX, 2.05, 1.8);
    addGlassWall(lay.dividerX, 4.05, lay.dividerX, lay.southEdgeZ - 0.5, 1.35);
    addGlassWall(lay.dividerX + 0.15, -0.35, lay.eastWallX - 0.3, -0.35, 1.1);

    // 5. Boss Office Suite (Top-Left Fixed Corner)
    const bossRug = new THREE.Mesh(
      new THREE.BoxGeometry(6.6, 0.02, 3.0),
      new THREE.MeshStandardMaterial({ color: night ? 0x3b485b : 0xebe3d5, roughness: 0.94 }),
    );
    bossRug.position.set(-6.0, 0.012, -5.05);
    bossRug.receiveShadow = true;
    ctx.archGroup.add(bossRug);

    const bossTopMat = new THREE.MeshStandardMaterial({ color: night ? 0x735c46 : 0xe2e1df, roughness: 0.46 });
    const bossLegMat = new THREE.MeshStandardMaterial({ color: night ? 0x94a3b8 : 0xf8fafc, roughness: 0.35, metalness: 0.3 });
    const bossDeskMain = new THREE.Mesh(new THREE.BoxGeometry(2.6, 0.08, 1.05), bossTopMat);
    bossDeskMain.position.set(-5.7, 0.74, -4.65);
    bossDeskMain.castShadow = true;
    bossDeskMain.receiveShadow = true;
    ctx.archGroup.add(bossDeskMain);

    const bossDeskReturn = new THREE.Mesh(new THREE.BoxGeometry(0.9, 0.08, 1.45), bossTopMat);
    bossDeskReturn.position.set(-7.2, 0.74, -5.15);
    bossDeskReturn.castShadow = true;
    ctx.archGroup.add(bossDeskReturn);

    for (const [lx, lz] of [[-4.55, -4.2], [-4.55, -5.1], [-7.55, -4.5], [-7.55, -5.8]]) {
      const leg = new THREE.Mesh(new THREE.BoxGeometry(0.07, 0.72, 0.07), bossLegMat);
      leg.position.set(lx, 0.36, lz);
      leg.castShadow = true;
      ctx.archGroup.add(leg);
    }

    const bossScreenMat = new THREE.MeshStandardMaterial({
      color: 0xffffff,
      map: ctx.screenTex,
      emissive: 0x38bdf8,
      emissiveMap: ctx.screenTex,
      emissiveIntensity: night ? 0.9 : 0.45,
      roughness: 0.2,
    });
    for (const [mx, yaw] of [[-6.1, -0.18], [-5.35, 0.18]]) {
      const frame = new THREE.Mesh(new THREE.BoxGeometry(0.68, 0.38, 0.035), new THREE.MeshStandardMaterial({ color: 0x1e293b, roughness: 0.35 }));
      frame.position.set(mx, 1.02, -4.52);
      frame.rotation.y = yaw;
      frame.castShadow = true;
      ctx.archGroup.add(frame);
      const scr = new THREE.Mesh(new THREE.PlaneGeometry(0.62, 0.32), bossScreenMat);
      scr.position.set(mx, 1.02, -4.54);
      scr.rotation.y = Math.PI + yaw;
      ctx.archGroup.add(scr);
    }
    const lampShade = new THREE.Mesh(
      new THREE.ConeGeometry(0.2, 0.18, 14),
      new THREE.MeshStandardMaterial({ color: 0xf6c96c, emissive: 0xf59e0b, emissiveIntensity: night ? 1.15 : 0.4 }),
    );
    lampShade.position.set(-4.72, 1.14, -4.72);
    ctx.archGroup.add(lampShade);
    const lampStem = new THREE.Mesh(new THREE.CylinderGeometry(0.022, 0.022, 0.36, 8), bossLegMat);
    lampStem.position.set(-4.72, 0.94, -4.72);
    ctx.archGroup.add(lampStem);

    const bossChair = buildModernChair({ executive: true, night });
    bossChair.position.set(-5.7, 0, -5.55);
    ctx.archGroup.add(bossChair);

    const credenza = new THREE.Mesh(
      new THREE.BoxGeometry(2.5, 0.72, 0.55),
      new THREE.MeshStandardMaterial({ color: night ? 0x475569 : 0xf8fafc, roughness: 0.42 }),
    );
    credenza.position.set(-8.6, 0.36, -6.72);
    credenza.castShadow = true;
    ctx.archGroup.add(credenza);

    // Colorful architectural books stacked neatly on Boss credenza
    const bookColors = [0x2979c5, 0x0e9aa7, 0xe09f3e, 0x7c5cff];
    bookColors.forEach((c, idx) => {
      const book = new THREE.Mesh(new THREE.BoxGeometry(0.12, 0.24, 0.32), new THREE.MeshStandardMaterial({ color: c, roughness: 0.6 }));
      book.position.set(-9.4 + idx * 0.15, 0.84, -6.72);
      ctx.archGroup.add(book);
    });

    const bossHit = new THREE.Mesh(new THREE.BoxGeometry(7.2, 1.8, 3.4), new THREE.MeshBasicMaterial({ visible: false }));
    bossHit.position.set(-6.0, 0.9, -5.0);
    bossHit.userData.bossOffice = true;
    ctx.archGroup.add(bossHit);
    ctx.hitObjects.push(bossHit);

    // 6. 常驻助手 Long Conference Table (Top-Right Glass Room — dynamically extends for 10+ roster members!)
    const teamRugW = Math.max(8.2, lay.teamTableLength + 1.9);
    const teamRug = new THREE.Mesh(
      new THREE.BoxGeometry(teamRugW, 0.02, 4.4),
      new THREE.MeshStandardMaterial({ color: night ? 0x2d3c50 : 0xe8eff5, roughness: 0.94 }),
    );
    teamRug.position.set(lay.teamTableCenterX - 0.35, 0.012, -3.7);
    teamRug.receiveShadow = true;
    ctx.archGroup.add(teamRug);

    const confTopMat = new THREE.MeshStandardMaterial({ color: night ? 0x6a5b4e : 0xefeeed, roughness: 0.45 });
    const confTable = new THREE.Mesh(new THREE.BoxGeometry(lay.teamTableLength, 0.088, 1.84), confTopMat);
    confTable.position.set(lay.teamTableCenterX, 0.74, -3.7);
    confTable.castShadow = true;
    confTable.receiveShadow = true;
    ctx.archGroup.add(confTable);

    const tableInlay = new THREE.Mesh(
      new THREE.BoxGeometry(Math.max(4.6, lay.teamTableLength - 1.75), 0.015, 0.24),
      new THREE.MeshStandardMaterial({ color: night ? 0x38bdf8 : 0xf8fafc, emissive: night ? 0x0ea5e9 : 0x000000, emissiveIntensity: night ? 0.45 : 0, roughness: 0.3 }),
    );
    tableInlay.position.set(lay.teamTableCenterX, 0.79, -3.7);
    ctx.archGroup.add(tableInlay);

    const leftLegX = lay.teamTableCenterX - lay.teamTableLength / 2 + 0.65;
    const rightLegX = lay.teamTableCenterX + lay.teamTableLength / 2 - 0.65;
    for (const lx of [leftLegX, lay.teamTableCenterX, rightLegX]) {
      const legBar = new THREE.Mesh(new THREE.BoxGeometry(0.08, 0.72, 1.4), bossLegMat);
      legBar.position.set(lx, 0.36, -3.7);
      legBar.castShadow = true;
      ctx.archGroup.add(legBar);
    }

    const board = new THREE.Mesh(new THREE.BoxGeometry(3.2, 1.15, 0.05), new THREE.MeshStandardMaterial({ color: night ? 0x475569 : 0xffffff, roughness: 0.25 }));
    board.position.set(5.75, 1.44, lay.northWallZ + 0.05);
    ctx.archGroup.add(board);
    const noteColors = [0x2979c5, 0x0e9aa7, 0x7c5cff, 0xd98a2b];
    noteColors.forEach((col, i) => {
      const note = new THREE.Mesh(new THREE.BoxGeometry(0.28, 0.24, 0.02), new THREE.MeshStandardMaterial({ color: col, roughness: 0.55 }));
      note.position.set(4.65 + i * 0.68, 1.52 - (i % 2) * 0.28, lay.northWallZ + 0.085);
      ctx.archGroup.add(note);
    });

    // 7. Potted Plants, Cozy Lounge Sofa & Mini Espresso Bar
    const plantPositions: [number, number, number][] = [
      [-10.1, -6.45, 1.1],
      [9.95, -6.35, 1.08],
      [1.35, 0.45, 0.85],
      [-1.55, lay.southEdgeZ - 0.85, 0.92],
    ];
    for (const [px, pz, sc] of plantPositions) {
      const plant = buildPottedPlant(sc);
      plant.position.set(px, 0, pz);
      ctx.archGroup.add(plant);
    }

    // Minimalist white lounge sofa + low oak coffee table neatly tucked against East studio wall
    const loungeSofa = buildLoungeSofa(night);
    loungeSofa.position.set(9.85, 0, 5.15);
    loungeSofa.rotation.y = Math.PI / 2;
    ctx.archGroup.add(loungeSofa);

    // Mini Espresso Counter beside sofa
    const coffeeCounter = new THREE.Mesh(
      new THREE.BoxGeometry(1.15, 0.82, 0.58),
      new THREE.MeshStandardMaterial({ color: night ? 0x4b5b70 : 0xffffff, roughness: 0.4 }),
    );
    coffeeCounter.position.set(9.85, 0.41, 0.48);
    coffeeCounter.castShadow = true;
    coffeeCounter.receiveShadow = true;
    ctx.archGroup.add(coffeeCounter);
    const espresso = new THREE.Mesh(
      new THREE.BoxGeometry(0.32, 0.34, 0.28),
      new THREE.MeshStandardMaterial({ color: 0x334155, roughness: 0.32, metalness: 0.4 }),
    );
    espresso.position.set(9.75, 0.99, 0.48);
    espresso.castShadow = true;
    ctx.archGroup.add(espresso);

    // 8. Build Dynamic Desks, Conference Seats & Circular Pods
    for (const slot of lay.allSlots) {
      const built =
        slot.kind === "dev_desk"
          ? buildDevDeskUnit(slot, night, ctx.screenTex)
          : slot.kind === "conference_seat"
            ? buildConferenceSeatUnit(slot, night, ctx.screenTex)
            : buildRoundPodUnit(slot, night, ctx.screenTex);
      ctx.archGroup.add(built.group);
      ctx.deskVisuals.set(slot.slotKey, built.visual);
      ctx.hitObjects.push(built.visual.hitTarget);
    }
  }, []);

  const syncActors = useCallback(() => {
    const ctx = sceneRef.current;
    if (!ctx) return;
    const { layout: lay, arrivedIds: arrived, departingGhosts: ghosts, motionEnabled: motion } = stateRef.current;

    const currentKeyToSlot = new Map<string, DeskSlotLayout>();
    for (const slot of lay.allSlots) {
      if (slot.desk) currentKeyToSlot.set(workstationStableKey(slot.desk), slot);
    }

    for (const [actorKey, actor] of Array.from(ctx.activeActors.entries())) {
      if (!currentKeyToSlot.has(actorKey)) {
        const ghost = actor.desk.resident ? undefined : ghosts.find(g => g.thread_id === actor.threadId);
        if (motion && ghost) {
          const exitPath = [...actor.entryPath].reverse();
          ctx.departingActors.set(actorKey, {
            threadId: actor.threadId,
            name: actor.desk.name,
            projectColor: actor.desk.project_color,
            reason: ghost.reason,
            rig: actor.rig,
            exitPath,
            walkIndex: 1,
            age: 0,
          });
        } else {
          ctx.actorsGroup.remove(actor.rig.root);
        }
        ctx.actorsGroup.remove(actor.rippleMesh);
        ctx.activeActors.delete(actorKey);
      }
    }

    for (const [actorKey, slot] of currentKeyToSlot.entries()) {
      const desk = slot.desk!;
      const existing = ctx.activeActors.get(actorKey);
      const targetPos = new THREE.Vector3(slot.seatPos[0], 0, slot.seatPos[2]);

      if (!existing) {
        const lingering = ctx.departingActors.get(actorKey);
        if (lingering) {
          ctx.actorsGroup.remove(lingering.rig.root);
          ctx.departingActors.delete(actorKey);
        }

        const rig = createCharacterRig({
          id: actorKey,
          source: desk.source,
          name: desk.name,
          projectColor: desk.project_color,
          seatId: desk.seat_id,
        });
        rig.root.userData.actorKey = actorKey;
        rig.root.traverse(child => { child.userData.actorKey = actorKey; });

        const rippleMesh = new THREE.Mesh(
          new THREE.RingGeometry(0.48, 0.62, 30),
          new THREE.MeshBasicMaterial({
            color: new THREE.Color(desk.project_color),
            transparent: true,
            opacity: 0,
            side: THREE.DoubleSide,
          }),
        );
        rippleMesh.rotation.x = -Math.PI / 2;
        rippleMesh.position.set(slot.seatPos[0], 0.032, slot.seatPos[2]);
        ctx.actorsGroup.add(rippleMesh);

        // Fixed team members NEVER play walk-in animation (CW/1 2.4 Appendix A)
        const shouldWalkIn = !desk.resident && motion && arrived.has(desk.thread_id) && slot.entryPath.length >= 2;
        if (shouldWalkIn) {
          rig.root.position.set(slot.entryPath[0][0], 0, slot.entryPath[0][1]);
        } else {
          rig.root.position.copy(targetPos);
          rig.root.rotation.y = slot.seatYaw;
        }
        ctx.actorsGroup.add(rig.root);

        ctx.activeActors.set(actorKey, {
          actorKey,
          threadId: desk.thread_id,
          desk,
          slotKey: slot.slotKey,
          rig,
          targetPos,
          targetYaw: slot.seatYaw,
          entryPath: slot.entryPath,
          walkIndex: 1,
          state: shouldWalkIn ? "walking_in" : "seated",
          rippleAge: null,
          rippleMesh,
        });
      } else {
        existing.threadId = desk.thread_id;
        existing.desk = desk;
        existing.slotKey = slot.slotKey;
        existing.targetPos.copy(targetPos);
        existing.targetYaw = slot.seatYaw;
        existing.entryPath = slot.entryPath;
        existing.rig.uniformMat.color.set(desk.project_color);
        existing.rig.haloMat.color.set(desk.project_color);
        if (existing.state === "seated") {
          existing.rig.root.position.copy(targetPos);
          existing.rig.root.rotation.y = slot.seatYaw;
        }
      }

      const act = ctx.activeActors.get(actorKey)!;
      act.rig.runnerGroup.visible = desk.jobs.length > 0;
      const staleJob = desk.jobs.some(j => j.stale_progress);
      const coreMat = act.rig.runnerCore.material as THREE.MeshStandardMaterial;
      coreMat.color.setHex(staleJob ? 0xf59e0b : 0x14b8a6);
      coreMat.emissive.setHex(staleJob ? 0xd97706 : 0x0d9488);
    }

    for (const slot of lay.allSlots) {
      const visual = ctx.deskVisuals.get(slot.slotKey);
      if (!visual) continue;
      const desk = slot.desk;
      const actor = desk ? ctx.activeActors.get(workstationStableKey(desk)) : undefined;
      const seated = Boolean(desk && actor && actor.state === "seated");

      if (visual.laptopGroup) visual.laptopGroup.visible = seated;

      if (slot.kind === "conference_seat") {
        const tuckDir = new THREE.Vector3(Math.sin(slot.seatYaw), 0, Math.cos(slot.seatYaw));
        const offset = seated ? 0 : 0.24;
        visual.chairGroup.position.copy(visual.chairBasePos).addScaledVector(tuckDir, offset);
      } else {
        visual.chairGroup.position.copy(visual.chairBasePos);
      }

      if (!seated || !desk) {
        for (const sMat of visual.screens) {
          sMat.color.setHex(0x1e293b);
          sMat.emissive.setHex(0x000000);
          sMat.emissiveIntensity = 0;
        }
        visual.lampMat.color.setHex(0xcbd5e1);
        visual.lampMat.emissive.setHex(0x000000);
        visual.lampMat.emissiveIntensity = 0;
        if (visual.lampHaloMat) visual.lampHaloMat.opacity = 0;
      } else if (desk.light === "grey") {
        // Seated resident with unverified / unconnected / paused state: dark screen + calm grey orb
        for (const sMat of visual.screens) {
          sMat.color.setHex(0x334155);
          sMat.emissive.setHex(0x1e293b);
          sMat.emissiveIntensity = 0.08;
        }
        visual.lampMat.color.setHex(0x94a3b8);
        visual.lampMat.emissive.setHex(0x64748b);
        visual.lampMat.emissiveIntensity = 0.16;
        if (visual.lampHaloMat) visual.lampHaloMat.opacity = 0;
      } else {
        const isIdleResident = Boolean(desk.resident && !desk.current_task);
        const projCol = new THREE.Color(desk.project_color);
        for (const sMat of visual.screens) {
          sMat.color.setHex(isIdleResident ? 0xcbd5e1 : 0xffffff);
          sMat.emissive.copy(desk.light === "red" ? projCol : new THREE.Color(0x38bdf8));
          sMat.emissiveIntensity = desk.light === "red" ? 0.65 : (isIdleResident ? 0.16 : 0.38);
        }
        if (desk.light === "red") {
          visual.lampMat.color.setHex(0xff5a5f);
          visual.lampMat.emissive.setHex(0xef4444);
          visual.lampMat.emissiveIntensity = 1.05;
          if (visual.lampHaloMat) { visual.lampHaloMat.color.setHex(0xef4444); visual.lampHaloMat.opacity = 0.55; }
        } else {
          visual.lampMat.color.setHex(0x38bdf8);
          visual.lampMat.emissive.setHex(0x2563eb);
          visual.lampMat.emissiveIntensity = desk.explicit_wait ? 1.25 : (isIdleResident ? 0.36 : 0.65);
          if (visual.lampHaloMat) { visual.lampHaloMat.color.setHex(0x2589e6); visual.lampHaloMat.opacity = desk.explicit_wait ? 0.72 : (isIdleResident ? 0.16 : 0.35); }
        }
      }
    }
  }, []);

  useEffect(() => {
    if (!webglReady || !containerRef.current) return;
    const container = containerRef.current;

    const renderer = new THREE.WebGLRenderer({ antialias: true, alpha: false, powerPreference: "high-performance" });
    renderer.setPixelRatio(Math.min(window.devicePixelRatio || 1, 2));
    renderer.shadowMap.enabled = true;
    renderer.shadowMap.type = THREE.PCFShadowMap;
    renderer.toneMapping = THREE.ACESFilmicToneMapping;
    renderer.toneMappingExposure = 1.08;
    renderer.domElement.className = "cw-3d-canvas";
    container.appendChild(renderer.domElement);

    const scene = new THREE.Scene();
    scene.background = new THREE.Color(0xffffff);

    const camera = new THREE.OrthographicCamera(-14, 14, 10, -10, 0.1, 120);

    const hemi = new THREE.HemisphereLight(0xffffff, 0xeeeeef, 1.08);
    scene.add(hemi);

    const sun = new THREE.DirectionalLight(0xffffff, 1.2);
    sun.position.set(14, 26, 16);
    sun.castShadow = true;
    sun.shadow.mapSize.width = 2048;
    sun.shadow.mapSize.height = 2048;
    sun.shadow.camera.near = 4;
    sun.shadow.camera.far = 65;
    sun.shadow.camera.left = -16;
    sun.shadow.camera.right = 16;
    sun.shadow.camera.top = 16;
    sun.shadow.camera.bottom = -16;
    sun.shadow.bias = -0.0005;
    sun.shadow.radius = 2.6;
    scene.add(sun);

    const fill = new THREE.DirectionalLight(0xdbeafe, 0.44);
    fill.position.set(-14, 14, -8);
    scene.add(fill);

    // Warm local evening ceiling/desk light pools
    const bossLamp = new THREE.PointLight(0xffd28a, 0.35, 11, 1.4);
    bossLamp.position.set(-5.2, 2.2, -4.8);
    scene.add(bossLamp);

    const devLamp = new THREE.PointLight(0xffe0a6, 0.0, 16, 1.3);
    devLamp.position.set(-5.6, 3.2, 2.2);
    scene.add(devLamp);

    const teamLamp = new THREE.PointLight(0xbce0ff, 0.15, 14, 1.3);
    teamLamp.position.set(6.0, 3.0, -3.7);
    scene.add(teamLamp);

    const indepLamp = new THREE.PointLight(0xffdfa8, 0.0, 13, 1.3);
    indepLamp.position.set(5.6, 2.9, 3.2);
    scene.add(indepLamp);

    const archGroup = new THREE.Group();
    const actorsGroup = new THREE.Group();
    scene.add(archGroup, actorsGroup);

    const screenTex = createMonitorScreenTexture("#38bdf8");

    const bossRig = createCharacterRig({
      id: "boss.me",
      source: "boss",
      name: tr("我", "Me"),
      projectColor: "#334155",
    });
    bossRig.root.position.set(-5.7, 0, -5.55);
    scene.add(bossRig.root);

    sceneRef.current = {
      renderer,
      scene,
      camera,
      archGroup,
      actorsGroup,
      bossRig,
      screenTex,
      deskVisuals: new Map(),
      activeActors: new Map(),
      departingActors: new Map(),
      hitObjects: [],
      lights: { hemi, sun, fill, bossLamp, devLamp, teamLamp, indepLamp },
      archSignature: "",
      hoveredThreadId: null,
    };

    rebuildArchitecture();
    syncActors();

    const raycaster = new THREE.Raycaster();
    const pointerNdc = new THREE.Vector2();
    let dragging = false;
    let movedDist = 0;
    let lastClientX = 0;
    let lastClientY = 0;

    const findDeskUnderPointer = (clientX: number, clientY: number): { desk: CyberWorkstation | null; bossOffice: boolean } => {
      const rect = renderer.domElement.getBoundingClientRect();
      if (!rect.width || !rect.height) return { desk: null, bossOffice: false };
      pointerNdc.x = ((clientX - rect.left) / rect.width) * 2 - 1;
      pointerNdc.y = -((clientY - rect.top) / rect.height) * 2 + 1;
      raycaster.setFromCamera(pointerNdc, camera);
      const ctx = sceneRef.current;
      if (!ctx) return { desk: null, bossOffice: false };

      const targets: THREE.Object3D[] = [...ctx.hitObjects, ...Array.from(ctx.activeActors.values()).map(a => a.rig.root)];
      const hits = raycaster.intersectObjects(targets, true);
      for (const hit of hits) {
        let node: THREE.Object3D | null = hit.object;
        while (node) {
          if (node.userData.actorKey) {
            const actor = ctx.activeActors.get(node.userData.actorKey);
            if (actor) return { desk: actor.desk, bossOffice: false };
          }
          if (node.userData.slotKey) {
            const slot = stateRef.current.layout.allSlots.find(s => s.slotKey === node!.userData.slotKey);
            if (slot?.desk) return { desk: slot.desk, bossOffice: false };
          }
          if (node.userData.bossOffice) {
            return { desk: null, bossOffice: true };
          }
          node = node.parent;
        }
      }
      return { desk: null, bossOffice: false };
    };

    const onPointerDown = (e: PointerEvent) => {
      dragging = true;
      movedDist = 0;
      lastClientX = e.clientX;
      lastClientY = e.clientY;
    };

    const onPointerMove = (e: PointerEvent) => {
      const rect = renderer.domElement.getBoundingClientRect();
      if (dragging) {
        const dx = e.clientX - lastClientX;
        const dy = e.clientY - lastClientY;
        movedDist += Math.hypot(dx, dy);
        lastClientX = e.clientX;
        lastClientY = e.clientY;
        if (e.shiftKey || e.buttons === 2) {
          setYawOffset(prev => Math.max(-0.45, Math.min(0.45, prev - dx * 0.004)));
        } else {
          const factor = 0.022 / Math.max(0.7, stateRef.current.zoom);
          setPanOffset(prev => ({
            x: Math.max(-5.5, Math.min(5.5, prev.x - dx * factor)),
            z: Math.max(-5.5, Math.min(5.5, prev.z - dy * factor)),
          }));
        }
        return;
      }
      const { desk } = findDeskUnderPointer(e.clientX, e.clientY);
      if (sceneRef.current) sceneRef.current.hoveredThreadId = desk ? workstationStableKey(desk) : null;
      renderer.domElement.style.cursor = desk ? "pointer" : "grab";
      if (desk) {
        setHoveredDesk({ desk, x: e.clientX - rect.left, y: e.clientY - rect.top });
      } else {
        setHoveredDesk(null);
      }
    };

    const onPointerUp = (e: PointerEvent) => {
      if (!dragging) return;
      dragging = false;
      if (movedDist < 6) {
        const { desk, bossOffice } = findDeskUnderPointer(e.clientX, e.clientY);
        if (desk) {
          stateRef.current.onSelectDesk(desk);
        } else if (bossOffice) {
          stateRef.current.onClearSpotlight();
        }
      }
    };

    const onPointerLeave = () => {
      dragging = false;
      if (sceneRef.current) sceneRef.current.hoveredThreadId = null;
      setHoveredDesk(null);
    };

    renderer.domElement.addEventListener("pointerdown", onPointerDown);
    window.addEventListener("pointermove", onPointerMove);
    window.addEventListener("pointerup", onPointerUp);
    renderer.domElement.addEventListener("pointerleave", onPointerLeave);

    const updateSize = () => {
      const w = Math.max(320, container.clientWidth);
      const h = Math.max(360, container.clientHeight);
      renderer.setSize(w, h, false);
    };
    updateSize();
    const ro = new ResizeObserver(updateSize);
    ro.observe(container);

    const clock = new THREE.Timer();
    clock.connect(document);
    const projVec = new THREE.Vector3();
    let rafId = 0;
    let frameCount = 0;

    const animate = () => {
      rafId = window.requestAnimationFrame(animate);
      clock.update();
      const dt = Math.min(clock.getDelta(), 0.08);
      const elapsed = clock.getElapsed();
      const st = stateRef.current;
      const ctx = sceneRef.current;
      if (!ctx) return;

      const w = Math.max(320, container.clientWidth);
      const h = Math.max(360, container.clientHeight);
      const aspect = w / h;

      // Fit the projected floor and north wall at the current azimuth, including wide displays.
      const azimuth = (st.cameraView === "iso" ? 0.64 : 0.2) + st.yawOffset;
      const elev = st.cameraView === "iso" ? 0.72 : 0.84;
      const c = Math.abs(Math.cos(azimuth)), s = Math.abs(Math.sin(azimuth));
      const width = st.layout.floorWidth + 1.2, depth = st.layout.floorDepth + 1.2;
      const frameW = (c * width + s * depth) / 2 + 0.5;
      const frameH = ((c * depth + s * width) * Math.sin(elev) + 3.1 * Math.cos(elev)) / 2 + 0.55;
      const frustumHalfW = Math.max(frameW, frameH * aspect) / st.zoom;
      const frustumHalfH = frustumHalfW / aspect;
      camera.left = -frustumHalfW;
      camera.right = frustumHalfW;
      camera.top = frustumHalfH;
      camera.bottom = -frustumHalfH;
      camera.updateProjectionMatrix();

      const lookX = (st.layout.westWallX + st.layout.eastWallX) / 2 + st.panOffset.x;
      const lookZ = st.layout.floorCenterZ - 0.48 + st.panOffset.z;
      const dist = 30;
      const horiz = dist * Math.cos(elev);
      camera.position.set(
        lookX + Math.sin(azimuth) * horiz,
        dist * Math.sin(elev),
        lookZ + Math.cos(azimuth) * horiz,
      );
      camera.lookAt(lookX, 0.35, lookZ);

      animateCharacterRig(ctx.bossRig, "boss", elapsed, st.motionEnabled);

      let anyJustSeated = false;
      for (const actor of ctx.activeActors.values()) {
        if (actor.state === "walking_in") {
          const wp = actor.entryPath[actor.walkIndex];
          if (!wp || !st.motionEnabled) {
            actor.rig.root.position.copy(actor.targetPos);
            actor.rig.root.rotation.y = actor.targetYaw;
            actor.state = "seated";
            actor.rippleAge = 0;
            anyJustSeated = true;
          } else {
            const dx = wp[0] - actor.rig.root.position.x;
            const dz = wp[1] - actor.rig.root.position.z;
            const distToWp = Math.hypot(dx, dz);
            const speed = 5.6;
            if (distToWp <= speed * dt + 0.04) {
              actor.rig.root.position.set(wp[0], 0, wp[1]);
              actor.walkIndex += 1;
              if (actor.walkIndex >= actor.entryPath.length) {
                actor.rig.root.position.copy(actor.targetPos);
                actor.rig.root.rotation.y = actor.targetYaw;
                actor.state = "seated";
                actor.rippleAge = 0;
                anyJustSeated = true;
              }
            } else {
              actor.rig.root.position.x += (dx / distToWp) * speed * dt;
              actor.rig.root.position.z += (dz / distToWp) * speed * dt;
              actor.rig.root.rotation.y = Math.atan2(dx, dz);
            }
          }
          animateCharacterRig(actor.rig, "walking", elapsed, st.motionEnabled);
        } else {
          const pose: CharacterPose =
            actor.desk.reason==="scheduled_sleep"?"sleeping":
            actor.desk.reason==="confirmed_running"?"monitoring":
            actor.desk.light === "red"
              ? "working"
              : actor.desk.explicit_wait
                ? "waiting"
                : "idle";
          animateCharacterRig(actor.rig, pose, elapsed, st.motionEnabled);
        }

        if (actor.rippleAge !== null) {
          actor.rippleAge += dt;
          const progress = Math.min(1, actor.rippleAge / 1.15);
          const mat = actor.rippleMesh.material as THREE.MeshBasicMaterial;
          if (progress >= 1 || !st.motionEnabled) {
            mat.opacity = 0;
            actor.rippleAge = null;
          } else {
            const sc = 1 + progress * 1.5;
            actor.rippleMesh.scale.set(sc, sc, 1);
            mat.opacity = (1 - progress) * 0.75;
          }
        }

        const activeProjKey = workstationSpotlightProject(actor.desk);
        const isDimmed = Boolean(st.spotlightProject && activeProjKey !== st.spotlightProject);
        const isSpotlit = Boolean(st.spotlightProject && activeProjKey === st.spotlightProject);
        const isHovered = ctx.hoveredThreadId === actor.actorKey;
        const isSelected = st.selectedId === actor.actorKey;

        actor.rig.uniformMat.opacity = isDimmed ? 0.28 : 1;
        actor.rig.uniformMat.transparent = isDimmed;

        if (isSpotlit || isSelected || isHovered) {
          actor.rig.haloMat.color.set(actor.desk.project_color);
          actor.rig.haloMat.opacity = isSelected ? 0.9 : isSpotlit ? 0.72 + Math.sin(elapsed * 4) * 0.16 : 0.52;
          const haloScale = isSpotlit ? 1.15 + Math.sin(elapsed * 4) * 0.08 : 1.06;
          actor.rig.haloRing.scale.set(haloScale, haloScale, 1);
        } else if (actor.desk.explicit_wait) {
          actor.rig.haloMat.color.setHex(0x38bdf8);
          actor.rig.haloMat.opacity = 0.25 + Math.abs(Math.sin(elapsed * 3.4)) * 0.5;
          const s = 1 + Math.abs(Math.sin(elapsed * 3.4)) * 0.3;
          actor.rig.haloRing.scale.set(s, s, 1);
        } else {
          actor.rig.haloMat.opacity = 0;
        }
      }

      if (anyJustSeated) {
        syncActors();
      }

      for (const [tid, dep] of Array.from(ctx.departingActors.entries())) {
        dep.age += dt;
        const wp = dep.exitPath[dep.walkIndex];
        if (!wp || dep.age > 3.6) {
          ctx.actorsGroup.remove(dep.rig.root);
          ctx.departingActors.delete(tid);
          continue;
        }
        const dx = wp[0] - dep.rig.root.position.x;
        const dz = wp[1] - dep.rig.root.position.z;
        const d = Math.hypot(dx, dz);
        const speed = 5.6;
        if (d <= speed * dt + 0.05) {
          dep.rig.root.position.set(wp[0], 0, wp[1]);
          dep.walkIndex += 1;
        } else {
          dep.rig.root.position.x += (dx / d) * speed * dt;
          dep.rig.root.position.z += (dz / d) * speed * dt;
          dep.rig.root.rotation.y = Math.atan2(dx, dz);
        }
        animateCharacterRig(dep.rig, "walking", elapsed, st.motionEnabled);
      }

      if (st.motionEnabled) {
        for (const slot of st.layout.allSlots) {
          const desk = slot.desk;
          if (!desk) continue;
          const visual = ctx.deskVisuals.get(slot.slotKey);
          if (!visual) continue;
          if (desk.light === "red") {
            visual.lampMat.emissiveIntensity = 0.85 + Math.sin(elapsed * 3.2) * 0.25;
          } else if (desk.explicit_wait) {
            visual.lampMat.emissiveIntensity = 0.72 + Math.abs(Math.sin(elapsed * 5.2)) * 0.8;
          }
        }
      }

      renderer.render(scene, camera);

      frameCount += 1;
      if (frameCount % 3 === 0) {
        const nextTags: ProjectedTag[] = [];
        const projectPoint = (x: number, y: number, z: number) => {
          projVec.set(x, y, z).project(camera);
          return {
            x: (projVec.x * 0.5 + 0.5) * w,
            y: (-projVec.y * 0.5 + 0.5) * h,
            visible: projVec.z < 1 && projVec.x > -1.04 && projVec.x < 1.04 && projVec.y > -1.04 && projVec.y < 1.04,
          };
        };

        for (const plaque of st.layout.roomPlaques) {
          const p = projectPoint(plaque.pos[0], plaque.pos[1], plaque.pos[2]);
          nextTags.push({
            id: `room:${plaque.id}`,
            kind: "room",
            x: p.x,
            y: p.y,
            visible: p.visible,
            label: plaque.title,
            sublabel: plaque.subtitle,
          });
        }

        for (const actor of ctx.activeActors.values()) {
          const pos = actor.rig.root.position;
          const p = projectPoint(pos.x, 1.88, pos.z);
          const activeProjKey = workstationSpotlightProject(actor.desk);
          const isDimmed = Boolean(st.spotlightProject && activeProjKey !== st.spotlightProject);
          const isSpotlit = Boolean(st.spotlightProject && activeProjKey === st.spotlightProject);
          const isResidentIdle = Boolean(actor.desk.resident && actor.desk.status !== "working" && !actor.desk.explicit_wait);
          nextTags.push({
            id: `agent:${actor.actorKey}`,
            kind: "agent",
            x: p.x,
            y: p.y,
            visible: p.visible,
            label: actor.desk.name,
            sublabel: actor.desk.project_name,
            light: actor.desk.light,
            projectColor: actor.desk.project_color,
            explicitWait: actor.desk.explicit_wait,
            arriving: actor.state === "walking_in" || actor.rippleAge !== null,
            hasActiveJob: actor.desk.has_active_job,
            staleJob: actor.desk.jobs.some(j => j.stale_progress),
            dimmed: isDimmed,
            spotlight: isSpotlit,
            selected: st.selectedId === actor.actorKey,
            residentIdle: isResidentIdle,
            activeTaskCount: actor.desk.active_task_count || 0,
            desk: actor.desk,
          });
        }

        for (const dep of ctx.departingActors.values()) {
          const pos = dep.rig.root.position;
          const p = projectPoint(pos.x, 1.88, pos.z);
          nextTags.push({
            id: `dep:${dep.threadId}`,
            kind: "departing",
            x: p.x,
            y: p.y,
            visible: p.visible,
            label: dep.name,
            sublabel: dep.reason === "timeout" ? tr("超时离座", "Timed out") : dep.reason === "task_result" ? tr("完工签退 ✓", "Done ✓") : tr("已签退", "Signed out"),
            projectColor: dep.projectColor,
          });
        }

        setProjectedTags(nextTags);
      }
    };

    rafId = window.requestAnimationFrame(animate);

    return () => {
      window.cancelAnimationFrame(rafId);
      clock.dispose();
      ro.disconnect();
      renderer.domElement.removeEventListener("pointerdown", onPointerDown);
      window.removeEventListener("pointermove", onPointerMove);
      window.removeEventListener("pointerup", onPointerUp);
      renderer.domElement.removeEventListener("pointerleave", onPointerLeave);
      screenTex.dispose();
      renderer.forceContextLoss();
      renderer.dispose();
      if (renderer.domElement.parentNode === container) {
        container.removeChild(renderer.domElement);
      }
      sceneRef.current = null;
    };
  }, [webglReady, rebuildArchitecture, syncActors]);

  useEffect(() => {
    if (!webglReady) return;
    rebuildArchitecture();
    syncActors();
  }, [webglReady, layout, lighting, arrivedIds, departingGhosts, motionEnabled, rebuildArchitecture, syncActors]);

  if (!webglReady) {
    return (
      <FallbackArchitecturalOffice
        snapshot={snapshot}
        clientNowMs={clientNowMs}
        spotlightProject={spotlightProject}
        selectedId={selectedId}
        onSelectDesk={onSelectDesk}
        onClearSpotlight={onClearSpotlight}
      />
    );
  }

  const resetCamera = () => {
    setZoom(1.0);
    setPanOffset({ x: 0, z: 0 });
    setYawOffset(0);
  };

  return (
    <div
      className={`cw-3d-viewport ${lighting === "evening" ? "evening" : "white"}`}
      ref={containerRef}
      aria-label={tr("2.5D 现代白色办公室 3D 实时视图", "Live 3D workspace")}
    >
      <div className="cw-3d-overlay" aria-hidden="false">
        {projectedTags.map(tag => {
          if (!tag.visible) return null;
          if (tag.kind === "room") {
            return (
              <div
                key={tag.id}
                className="cw-3d-room-tag" data-room={tag.id}
                style={{ left: `${tag.x}px`, top: `${tag.y}px` }}
              >
                <strong>{tag.label}</strong>
                {tag.sublabel && <span>{tag.sublabel}</span>}
              </div>
            );
          }
          if (tag.kind === "departing") {
            return (
              <div
                key={tag.id}
                className="cw-3d-depart-tag"
                style={{ left: `${tag.x}px`, top: `${tag.y}px`, "--proj-color": tag.projectColor } as CSSProperties}
              >
                <strong>{tag.label}</strong>
                <span>{tag.sublabel}</span>
              </div>
            );
          }
          const desk = tag.desk!;
          const showBadge = !!desk.wake_at || showNames || tag.explicitWait || tag.arriving || tag.spotlight || tag.selected;
          if (!showBadge) return null;
          const cardLines = formatWorkstationCardLines(desk, clientNowMs);
          return (
            <button
              key={tag.id}
              type="button"
              className={[
                "cw-3d-agent-tag",
                `light-${tag.light}`,
                tag.explicitWait ? "waiting" : "",
                tag.arriving ? "arriving" : "",
                tag.residentIdle ? "resident-idle" : "",
                tag.dimmed ? "dimmed" : "",
                tag.spotlight ? "spotlight" : "",
                tag.selected ? "selected" : "",
              ].filter(Boolean).join(" ")}
              style={{
                left: `${tag.x}px`,
                top: `${tag.y}px`,
                "--proj-color": tag.projectColor,
              } as CSSProperties}
              onClick={() => onSelectDesk(desk)}
              title={`${desk.name} · ${cardLines.primary}\n${cardLines.secondary}\n${cardLines.timeTooltip}`}
              aria-label={`${desk.name}，${cardLines.primary}，${cardLines.secondary}`}
            >
              <span className="cw-3d-agent-pill">
                <i className="cw-3d-uniform-swatch" />
                <span className="cw-3d-agent-name">{tag.label}</span>
                <em className={`cw-3d-beacon ${tag.light}`} />
                {(tag.activeTaskCount || 0) > 1 && (
                  <span className="cw-3d-inline-flag multi">×{tag.activeTaskCount}</span>
                )}
                {desk.reason==="scheduled_sleep"&&<span className="cw-3d-inline-flag sleeping"><Moon size={10}/>{formatWake(desk.wake_at,clientNowMs)}</span>}
                {desk.reason==="confirmed_running"&&<span className="cw-3d-inline-flag monitoring"><Timer size={10}/>{tr("运行中","Running")}</span>}
                {["progress_unverified","wake_unverified","wake_pending","idle_10m"].includes(desk.reason)&&<span className="cw-3d-inline-flag uncertain" title={runtimeLabel(desk.reason)}><CircleHelp size={11}/>{desk.reason==="wake_unverified"?tr("唤醒待核实","Check wake"):null}</span>}
                {tag.explicitWait && (
                  <span className="cw-3d-inline-flag wait"><BellRing size={9} />{tr("等你", "Waiting")}</span>
                )}
                {tag.arriving && !tag.explicitWait && !desk.wake_at && !runtimeLabel(desk.reason) && (
                  <span className="cw-3d-inline-flag arrive">{tr("上工", "Joined")}</span>
                )}
                {(tag.hasActiveJob || tag.staleJob) && (
                  <Cpu size={10} className={`cw-3d-job-ico ${tag.staleJob ? "stale" : ""}`} />
                )}
              </span>
            </button>
          );
        })}

        {hoveredDesk && (() => {
          const lines = formatWorkstationCardLines(hoveredDesk.desk, clientNowMs);
          return (
            <div
              className="cw-3d-hover-card"
              style={{
                left: `${Math.min(Math.max(hoveredDesk.x + 16, 12), Math.max(12, (containerRef.current?.clientWidth || 600) - 290))}px`,
                top: `${Math.max(14, hoveredDesk.y - 18)}px`,
                "--proj-color": hoveredDesk.desk.project_color,
              } as CSSProperties}
            >
              <div className="cw-3d-hover-top">
                <strong>
                  {hoveredDesk.desk.name}
                  {hoveredDesk.desk.resident && <em className="cw-resident-badge">{tr("常驻", "Resident")}</em>}
                  {(hoveredDesk.desk.active_task_count || 0) > 1 && (
                    <em className="cw-multi-badge">{tr("并行", "Active")} {hoveredDesk.desk.active_task_count}</em>
                  )}
                </strong>
                <span className={`cw-status-pill cw-pill-${hoveredDesk.desk.light}`}>
                  {lightBadgeText(hoveredDesk.desk)}
                </span>
              </div>
              <p className="cw-3d-hover-primary">{lines.primary}</p>
              {hoveredDesk.desk.has_active_job&&<span className="cw-hover-running">{tr("后台作业仍在运行","Background job running")}</span>}
              <div className="cw-3d-hover-proj" title={lines.timeTooltip}>
                <i />
                <span>{lines.secondary}</span>
              </div>
              <small className="cw-3d-hover-cta">{tr("点击小人查看完整工位与上次任务", "Select a character for details")}</small>
            </div>
          );
        })()}
      </div>

      <div className="cw-3d-hud-controls" role="group" aria-label={tr("3D 视角控制", "Camera controls")}>
        <button
          type="button"
          className={showNames ? "active" : ""}
          onClick={() => setShowNames(v => !v)}
          title={tr("显示或隐藏人物姓名牌", "Show or hide name tags")}
        >
          <Compass size={13} />
          <span>{showNames ? tr("姓名牌 开", "Names on") : tr("姓名牌 关", "Names off")}</span>
        </button>
        <button type="button" onClick={() => setZoom(z => Math.min(1.65, Number((z + 0.15).toFixed(2))))} aria-label={tr("放大视角", "Zoom in")} title={tr("放大", "Zoom in")}>
          <Plus size={13} />
        </button>
        <button type="button" onClick={() => setZoom(z => Math.max(0.75, Number((z - 0.15).toFixed(2))))} aria-label={tr("缩小视角", "Zoom out")} title={tr("缩小", "Zoom out")}>
          <Minus size={13} />
        </button>
        <button type="button" onClick={resetCamera} aria-label={tr("重置视角", "Reset view")} title={tr("重置平移与缩放", "Reset camera")}>
          <RotateCcw size={13} />
        </button>
      </div>

      <div className="cw-3d-hud-hint" aria-hidden="true">
        <Maximize2 size={11} />
        <span>{tr("拖拽平移 · Shift+拖拽微调角度 · 点击小人看任务", "Drag to pan · Shift-drag to rotate · Select a character for details")}</span>
      </div>
    </div>
  );
}
