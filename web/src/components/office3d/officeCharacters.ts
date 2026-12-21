import * as THREE from "three";
import type { CyberWorkstation } from "../../types";

export type CharacterPose = "sleeping" | "monitoring" | "working" | "waiting" | "idle" | "walking" | "boss";

export type CharacterRig = {
  root: THREE.Group;
  bodyPivot: THREE.Group;
  headGroup: THREE.Group;
  leftArmPivot: THREE.Group;
  rightArmPivot: THREE.Group;
  leftLegPivot: THREE.Group;
  rightLegPivot: THREE.Group;
  uniformMeshes: THREE.Mesh[];
  uniformMat: THREE.MeshStandardMaterial;
  haloRing: THREE.Mesh;
  haloMat: THREE.MeshBasicMaterial;
  runnerGroup: THREE.Group;
  runnerCore: THREE.Mesh;
  runnerOrbitRing: THREE.Mesh;
  phaseOffset: number;
};

const SKIN_TONES = [0xfadcc6, 0xf5d1b7, 0xfbe2ce, 0xf0c9ae];
// Rich varied warm hair tones so heads never collapse into uniform black dots from top-down
const HAIR_TONES = [0x4a372d, 0x6b4c3b, 0x363b47, 0x82583d, 0x4f3d4f, 0x5c4234];

function hashString(input: string): number {
  let h = 2166136261;
  for (let i = 0; i < input.length; i++) {
    h ^= input.charCodeAt(i);
    h = Math.imul(h, 16777619);
  }
  return Math.abs(h);
}

/**
 * Builds a charming, chunky architectural miniature figurine ("小人") scaled 1.18x
 * so faces, role headgear, typing hands, and vibrant project-colored work uniforms
 * ("工服颜色") read effortlessly from top-down 2.5D angles!
 */
export function createCharacterRig(options: {
  id: string;
  source: CyberWorkstation["source"] | "boss";
  name: string;
  projectColor: string;
  seatId?: string | null;
}): CharacterRig {
  const hash = hashString(options.id + options.name);
  const skinColor = SKIN_TONES[hash % SKIN_TONES.length];
  const hairColor = HAIR_TONES[(hash >> 3) % HAIR_TONES.length];

  const root = new THREE.Group();
  root.userData.characterId = options.id;

  const bodyPivot = new THREE.Group();
  bodyPivot.scale.setScalar(1.18);
  root.add(bodyPivot);

  const uniformMat = new THREE.MeshStandardMaterial({
    color: new THREE.Color(options.projectColor || "#2979C5"),
    roughness: 0.48,
    metalness: 0.04,
  });
  const whiteMat = new THREE.MeshStandardMaterial({
    color: 0xffffff,
    roughness: 0.42,
    metalness: 0.03,
  });
  const pantsMat = new THREE.MeshStandardMaterial({
    color: options.source === "boss" ? 0x2a364a : 0x3b4656,
    roughness: 0.7,
    metalness: 0.04,
  });
  const skinMat = new THREE.MeshStandardMaterial({
    color: skinColor,
    roughness: 0.58,
    metalness: 0.02,
  });
  const cheekMat = new THREE.MeshStandardMaterial({
    color: 0xf4a3a3,
    roughness: 0.7,
  });
  const hairMat = new THREE.MeshStandardMaterial({
    color: hairColor,
    roughness: 0.62,
    metalness: 0.05,
  });
  const darkMat = new THREE.MeshStandardMaterial({
    color: 0x1d2430,
    roughness: 0.3,
    metalness: 0.14,
  });

  const uniformMeshes: THREE.Mesh[] = [];

  // 1. Legs & Crisp White Sneakers
  const buildLeg = (side: -1 | 1) => {
    const pivot = new THREE.Group();
    pivot.position.set(side * 0.115, 0.44, 0);

    const legMesh = new THREE.Mesh(new THREE.CapsuleGeometry(0.08, 0.22, 6, 10), pantsMat);
    legMesh.position.set(0, -0.18, 0);
    legMesh.castShadow = true;
    pivot.add(legMesh);

    const shoe = new THREE.Mesh(new THREE.BoxGeometry(0.145, 0.082, 0.23), whiteMat);
    shoe.position.set(0, -0.37, 0.045);
    shoe.castShadow = true;
    pivot.add(shoe);

    bodyPivot.add(pivot);
    return pivot;
  };
  const leftLegPivot = buildLeg(-1);
  const rightLegPivot = buildLeg(1);

  // 2. Torso — Project-Colored Work Uniform (工服)
  const torso = new THREE.Mesh(new THREE.CylinderGeometry(0.2, 0.23, 0.45, 18), uniformMat);
  torso.position.set(0, 0.66, 0);
  torso.castShadow = true;
  torso.receiveShadow = true;
  bodyPivot.add(torso);
  uniformMeshes.push(torso);

  // Rounded broad shoulders so project uniform color reads vividly from overhead!
  const shoulders = new THREE.Mesh(new THREE.CapsuleGeometry(0.18, 0.17, 8, 16), uniformMat);
  shoulders.rotation.z = Math.PI / 2;
  shoulders.position.set(0, 0.83, 0);
  shoulders.castShadow = true;
  bodyPivot.add(shoulders);
  uniformMeshes.push(shoulders);

  // Crisp white shirt collar + subtle V-placket + chest staff badge
  const collar = new THREE.Mesh(new THREE.TorusGeometry(0.125, 0.036, 8, 18), whiteMat);
  collar.rotation.x = Math.PI / 2;
  collar.position.set(0, 0.895, 0.01);
  bodyPivot.add(collar);

  const placket = new THREE.Mesh(new THREE.BoxGeometry(0.06, 0.22, 0.035), whiteMat);
  placket.position.set(0, 0.77, 0.195);
  bodyPivot.add(placket);

  const badge = new THREE.Mesh(new THREE.BoxGeometry(0.075, 0.09, 0.025), whiteMat);
  badge.position.set(0.11, 0.72, 0.195);
  bodyPivot.add(badge);

  const hem = new THREE.Mesh(new THREE.CylinderGeometry(0.232, 0.232, 0.045, 18), darkMat);
  hem.position.set(0, 0.45, 0);
  bodyPivot.add(hem);

  // 3. Articulated Uniform Sleeves & Warm Hands
  const buildArm = (side: -1 | 1) => {
    const pivot = new THREE.Group();
    pivot.position.set(side * 0.27, 0.83, 0);

    const sleeve = new THREE.Mesh(new THREE.CapsuleGeometry(0.07, 0.24, 6, 10), uniformMat);
    sleeve.position.set(0, -0.15, 0);
    sleeve.castShadow = true;
    pivot.add(sleeve);
    uniformMeshes.push(sleeve);

    const cuff = new THREE.Mesh(new THREE.CylinderGeometry(0.072, 0.072, 0.032, 10), whiteMat);
    cuff.position.set(0, -0.265, 0);
    pivot.add(cuff);

    const hand = new THREE.Mesh(new THREE.SphereGeometry(0.066, 10, 10), skinMat);
    hand.position.set(0, -0.32, 0.02);
    hand.castShadow = true;
    pivot.add(hand);

    bodyPivot.add(pivot);
    return pivot;
  };
  const leftArmPivot = buildArm(-1);
  const rightArmPivot = buildArm(1);

  // 4. Expressive Head + Rosy Cheeks + Role Accessories
  const headGroup = new THREE.Group();
  headGroup.position.set(0, 1.15, 0);
  bodyPivot.add(headGroup);

  const head = new THREE.Mesh(new THREE.SphereGeometry(0.26, 20, 18), skinMat);
  head.castShadow = true;
  head.receiveShadow = true;
  headGroup.add(head);

  // Glossy expressive bead eyes & soft blush cheeks facing +Z
  const eyeGeo = new THREE.SphereGeometry(0.03, 10, 10);
  const leftEye = new THREE.Mesh(eyeGeo, darkMat);
  leftEye.position.set(-0.085, 0.015, 0.236);
  const rightEye = new THREE.Mesh(eyeGeo, darkMat);
  rightEye.position.set(0.085, 0.015, 0.236);
  headGroup.add(leftEye, rightEye);

  const cheekGeo = new THREE.SphereGeometry(0.032, 8, 8);
  const lCheek = new THREE.Mesh(cheekGeo, cheekMat);
  lCheek.scale.set(1.2, 0.7, 0.5);
  lCheek.position.set(-0.145, -0.04, 0.21);
  const rCheek = lCheek.clone();
  rCheek.position.x = 0.145;
  headGroup.add(lCheek, rCheek);

  // Stylized warm hair dome + side hair + front bangs
  const hairDome = new THREE.Mesh(
    new THREE.SphereGeometry(0.275, 18, 14, 0, Math.PI * 2, 0, Math.PI * 0.55),
    hairMat,
  );
  hairDome.position.set(0, 0.025, -0.012);
  hairDome.castShadow = true;
  headGroup.add(hairDome);

  const bangs = new THREE.Mesh(new THREE.BoxGeometry(0.35, 0.082, 0.13), hairMat);
  bangs.position.set(0, 0.155, 0.185);
  bangs.rotation.x = 0.22;
  headGroup.add(bangs);

  // Role-specific miniature signature headgear/props
  if (options.source === "claude") {
    const trim = new THREE.MeshStandardMaterial({ color: 0xd87552, roughness: 0.65 });
    const band = new THREE.Mesh(new THREE.TorusGeometry(0.235, 0.036, 8, 24), trim);
    band.rotation.x = Math.PI / 2;
    band.position.y = 0.08;
    headGroup.add(band);
  } else if (options.source === "codex" || options.seatId === "team.builder") {
    // Sleek studio white-and-cyan coding headphones
    const band = new THREE.Mesh(new THREE.TorusGeometry(0.285, 0.028, 8, 22, Math.PI), whiteMat);
    band.position.set(0, 0.035, 0);
    headGroup.add(band);

    const earCupMat = new THREE.MeshStandardMaterial({ color: 0x0ea5e9, roughness: 0.3, metalness: 0.2 });
    const cupGeo = new THREE.CylinderGeometry(0.082, 0.082, 0.058, 14);
    const lCup = new THREE.Mesh(cupGeo, darkMat);
    lCup.rotation.z = Math.PI / 2;
    lCup.position.set(-0.285, 0.01, 0);
    const rCup = lCup.clone();
    rCup.position.x = 0.285;
    const lTrim = new THREE.Mesh(new THREE.CylinderGeometry(0.052, 0.052, 0.066, 12), earCupMat);
    lTrim.rotation.z = Math.PI / 2;
    lTrim.position.set(-0.288, 0.01, 0);
    const rTrim = lTrim.clone();
    rTrim.position.x = 0.288;
    headGroup.add(lCup, rCup, lTrim, rTrim);
  } else if (options.source === "antigravity" || options.source === "boss" || options.seatId === "team.tester") {
    const frameMat = new THREE.MeshStandardMaterial({
      color: options.source === "antigravity" ? 0x0284c7 : 0x1e293b,
      roughness: 0.25,
      metalness: 0.55,
    });
    const lensGeo = new THREE.TorusGeometry(0.058, 0.013, 6, 16);
    const lGlass = new THREE.Mesh(lensGeo, frameMat);
    lGlass.position.set(-0.085, 0.015, 0.256);
    const rGlass = new THREE.Mesh(lensGeo, frameMat);
    rGlass.position.set(0.085, 0.015, 0.256);
    const bridge = new THREE.Mesh(new THREE.BoxGeometry(0.06, 0.016, 0.015), frameMat);
    bridge.position.set(0, 0.018, 0.256);
    headGroup.add(lGlass, rGlass, bridge);
  } else if (options.seatId === "team.lead") {
    // Captain 协调员: crisp golden tie & sleek top hair
    const goldMat = new THREE.MeshStandardMaterial({ color: 0xf59e0b, roughness: 0.28, metalness: 0.55 });
    const tie = new THREE.Mesh(new THREE.ConeGeometry(0.048, 0.2, 4), goldMat);
    tie.rotation.z = Math.PI;
    tie.position.set(0, 0.78, 0.21);
    bodyPivot.add(tie);
  } else if (options.source === "dot" || options.seatId === "team.analyst" || options.seatId === "team.writer") {
    // Neat top hair bun + subtle pastel hair clip
    const bun = new THREE.Mesh(new THREE.SphereGeometry(0.105, 14, 12), hairMat);
    bun.position.set(0, 0.255, -0.14);
    headGroup.add(bun);
    const clip = new THREE.Mesh(
      new THREE.TorusGeometry(0.075, 0.018, 6, 14),
      new THREE.MeshStandardMaterial({ color: 0xffffff, roughness: 0.3 }),
    );
    clip.position.set(0, 0.23, -0.13);
    clip.rotation.x = Math.PI / 3;
    headGroup.add(clip);
  } else if (options.source === "work" || options.seatId === "team.scout") {
    // Crisp studio cap (Night Agent / flexible worker)
    const capMat = new THREE.MeshStandardMaterial({ color: 0x334155, roughness: 0.5 });
    const capCrown = new THREE.Mesh(new THREE.SphereGeometry(0.282, 16, 10, 0, Math.PI * 2, 0, Math.PI * 0.45), capMat);
    capCrown.position.set(0, 0.065, 0);
    const brim = new THREE.Mesh(new THREE.CylinderGeometry(0.25, 0.27, 0.032, 14, 1, false, -0.7, 1.4), capMat);
    brim.position.set(0, 0.115, 0.15);
    headGroup.add(capCrown, brim);
  }

  // 5. Project Floor Spotlight Halo
  const haloMat = new THREE.MeshBasicMaterial({
    color: new THREE.Color(options.projectColor || "#2979C5"),
    transparent: true,
    opacity: 0.0,
    side: THREE.DoubleSide,
  });
  const haloRing = new THREE.Mesh(new THREE.RingGeometry(0.52, 0.7, 30), haloMat);
  haloRing.rotation.x = -Math.PI / 2;
  haloRing.position.y = 0.028;
  root.add(haloRing);

  // 6. 3D Hovering Remote Runner Satellite Drone
  const runnerGroup = new THREE.Group();
  runnerGroup.position.set(0, 2.08, 0.25);
  runnerGroup.visible = false;
  const runnerCore = new THREE.Mesh(
    new THREE.OctahedronGeometry(0.125, 0),
    new THREE.MeshStandardMaterial({
      color: 0x14b8a6,
      emissive: 0x0d9488,
      emissiveIntensity: 0.85,
      roughness: 0.22,
      metalness: 0.35,
    }),
  );
  const runnerOrbitRing = new THREE.Mesh(
    new THREE.TorusGeometry(0.22, 0.02, 6, 22),
    new THREE.MeshBasicMaterial({ color: 0x38bdf8, transparent: true, opacity: 0.85 }),
  );
  runnerOrbitRing.rotation.x = Math.PI / 2.6;
  runnerGroup.add(runnerCore, runnerOrbitRing);
  root.add(runnerGroup);

  return {
    root,
    bodyPivot,
    headGroup,
    leftArmPivot,
    rightArmPivot,
    leftLegPivot,
    rightLegPivot,
    uniformMeshes,
    uniformMat,
    haloRing,
    haloMat,
    runnerGroup,
    runnerCore,
    runnerOrbitRing,
    phaseOffset: (hash % 100) * 0.0628,
  };
}

export function animateCharacterRig(
  rig: CharacterRig,
  pose: CharacterPose,
  elapsed: number,
  motionEnabled: boolean,
): void {
  const t = elapsed + rig.phaseOffset;

  if (pose === "walking") {
    rig.bodyPivot.position.y = motionEnabled ? Math.abs(Math.sin(t * 9.5)) * 0.065 : 0;
    rig.bodyPivot.rotation.x = motionEnabled ? 0.07 : 0;
    const stride = motionEnabled ? Math.sin(t * 9.5) * 0.58 : 0;
    rig.leftLegPivot.rotation.x = stride;
    rig.rightLegPivot.rotation.x = -stride;
    rig.leftArmPivot.rotation.x = -stride * 0.82;
    rig.rightArmPivot.rotation.x = stride * 0.82;
    rig.leftArmPivot.rotation.z = 0.09;
    rig.rightArmPivot.rotation.z = -0.09;
    rig.headGroup.rotation.y = 0;
    rig.headGroup.rotation.x = 0;
    return;
  }

  // Seated posture cleanly anchored on chair cushion
  rig.bodyPivot.position.y = -0.15;
  rig.leftLegPivot.rotation.x = -Math.PI / 2.1;
  rig.rightLegPivot.rotation.x = -Math.PI / 2.1;

  if (pose === "working") {
    const breath = motionEnabled ? Math.sin(t * 2.5) * 0.015 : 0;
    rig.bodyPivot.position.y = -0.15 + breath;
    rig.bodyPivot.rotation.x = 0.11;
    const typeL = motionEnabled ? Math.sin(t * 14.5) * 0.18 : 0;
    const typeR = motionEnabled ? Math.sin(t * 14.5 + Math.PI) * 0.18 : 0;
    rig.leftArmPivot.rotation.x = -1.14 + typeL;
    rig.rightArmPivot.rotation.x = -1.14 + typeR;
    rig.leftArmPivot.rotation.z = -0.14;
    rig.rightArmPivot.rotation.z = 0.14;
    rig.headGroup.rotation.x = 0.1;
    rig.headGroup.rotation.y = motionEnabled ? Math.sin(t * 0.9) * 0.18 : 0;
  } else if (pose === "sleeping" || pose === "monitoring") {
    const asleep=pose==="sleeping";
    const breath=motionEnabled?Math.sin(t*1.6):0;
    rig.bodyPivot.position.y=-0.15+(asleep?-0.04:0)+breath*0.009;
    rig.bodyPivot.rotation.x=asleep?0.42+breath*0.018:-0.07;
    rig.headGroup.rotation.x=asleep?0.46:0.12;
    rig.headGroup.rotation.y=asleep?0.19:breath*0.19;
    rig.leftArmPivot.rotation.x=asleep?-1.32:-0.88;
    rig.rightArmPivot.rotation.x=asleep?-1.32:-0.82;
    rig.leftArmPivot.rotation.z=asleep?-0.27:-0.08;
    rig.rightArmPivot.rotation.z=asleep?0.27:0.08;
  } else if (pose === "waiting") {
    // Explicit wait ("等你确认"): leans slightly back & waves right arm cheerfully
    rig.bodyPivot.rotation.x = -0.05;
    rig.leftArmPivot.rotation.x = -0.78;
    rig.leftArmPivot.rotation.z = -0.1;
    rig.rightArmPivot.rotation.x = -2.62;
    rig.rightArmPivot.rotation.z = motionEnabled ? -0.3 + Math.sin(t * 6.8) * 0.32 : -0.25;
    rig.headGroup.rotation.x = -0.05;
    rig.headGroup.rotation.y = motionEnabled ? Math.sin(t * 2.4) * 0.16 : 0;
  } else if (pose === "boss") {
    rig.bodyPivot.rotation.x = 0.02;
    rig.leftArmPivot.rotation.x = -0.82;
    rig.rightArmPivot.rotation.x = motionEnabled ? -0.92 + Math.sin(t * 0.7) * 0.09 : -0.88;
    rig.leftArmPivot.rotation.z = -0.1;
    rig.rightArmPivot.rotation.z = 0.1;
    rig.headGroup.rotation.y = motionEnabled ? Math.sin(t * 0.45) * 0.24 : 0;
    rig.headGroup.rotation.x = 0.03;
  } else {
    rig.bodyPivot.rotation.x = 0.01;
    rig.leftArmPivot.rotation.x = -0.68;
    rig.rightArmPivot.rotation.x = -0.68;
    rig.leftArmPivot.rotation.z = -0.08;
    rig.rightArmPivot.rotation.z = 0.08;
    rig.headGroup.rotation.y = motionEnabled ? Math.sin(t * 0.4) * 0.08 : 0;
    rig.headGroup.rotation.x = 0.02;
  }

  if (rig.runnerGroup.visible && motionEnabled) {
    rig.runnerGroup.position.y = 2.08 + Math.sin(t * 3.2) * 0.08;
    rig.runnerCore.rotation.y = t * 1.9;
    rig.runnerOrbitRing.rotation.z = t * 2.4;
  }
}

/**
 * Generates a crisp procedural IDE/dashboard screen texture so lit monitors look alive!
 */
export function createMonitorScreenTexture(accentHex = "#38bdf8"): THREE.CanvasTexture {
  const canvas = document.createElement("canvas");
  canvas.width = 256;
  canvas.height = 160;
  const ctx = canvas.getContext("2d");
  if (ctx) {
    ctx.fillStyle = "#111c2d";
    ctx.fillRect(0, 0, 256, 160);
    // Window top chrome
    ctx.fillStyle = "#1e2e45";
    ctx.fillRect(0, 0, 256, 20);
    ctx.fillStyle = "#ef4444"; ctx.beginPath(); ctx.arc(12, 10, 4, 0, Math.PI * 2); ctx.fill();
    ctx.fillStyle = "#f59e0b"; ctx.beginPath(); ctx.arc(24, 10, 4, 0, Math.PI * 2); ctx.fill();
    ctx.fillStyle = "#22c55e"; ctx.beginPath(); ctx.arc(36, 10, 4, 0, Math.PI * 2); ctx.fill();
    // Sidebar
    ctx.fillStyle = "#17253a";
    ctx.fillRect(0, 20, 48, 140);
    // Code lines
    const widths = [110, 148, 86, 164, 128, 92, 152, 74];
    widths.forEach((w, i) => {
      ctx.fillStyle = i % 3 === 0 ? accentHex : i % 2 === 0 ? "#cbd5e1" : "#64748b";
      ctx.fillRect(60, 32 + i * 14, w, 6);
    });
    // Mini spark chart on bottom right
    ctx.strokeStyle = "#38bdf8";
    ctx.lineWidth = 3;
    ctx.beginPath();
    ctx.moveTo(155, 142);
    ctx.lineTo(175, 128);
    ctx.lineTo(195, 134);
    ctx.lineTo(220, 112);
    ctx.lineTo(244, 118);
    ctx.stroke();
  }
  const tex = new THREE.CanvasTexture(canvas);
  tex.colorSpace = THREE.SRGBColorSpace;
  return tex;
}

/**
 * Generates a warm pale Scandinavian birch wood plank texture (Day) or rich warm walnut (Evening).
 */
export function createWoodFloorTexture(night: boolean): THREE.CanvasTexture {
  const canvas = document.createElement("canvas");
  canvas.width = 512;
  canvas.height = 512;
  const ctx = canvas.getContext("2d");
  if (ctx) {
    ctx.fillStyle = night ? "#4a4038" : "#f8f8f8";
    ctx.fillRect(0, 0, 512, 512);
    const plankH = 32;
    for (let y = 0; y < 512; y += plankH) {
      const shade = ((y / plankH) % 3) * (night ? 4 : 4);
      ctx.fillStyle = night
        ? `rgb(${76 + shade}, ${66 + shade}, ${58 + shade})`
        : `rgb(${248 - shade}, ${248 - shade}, ${247 - shade})`;
      ctx.fillRect(0, y, 512, plankH - 1);
      ctx.fillStyle = night ? "rgba(25,20,16,0.3)" : "rgba(178,178,182,0.16)";
      ctx.fillRect(0, y + plankH - 1, 512, 1);
      const seamX = ((y * 7) % 380) + 64;
      ctx.fillRect(seamX, y, 1, plankH);
    }
  }
  const tex = new THREE.CanvasTexture(canvas);
  tex.wrapS = THREE.RepeatWrapping;
  tex.wrapT = THREE.RepeatWrapping;
  tex.repeat.set(4, 4);
  tex.colorSpace = THREE.SRGBColorSpace;
  return tex;
}

/**
 * Generates a subtle modern white terrazzo tile texture (Day) or warm architectural slate (Evening).
 */
export function createWhiteTileTexture(night: boolean): THREE.CanvasTexture {
  const canvas = document.createElement("canvas");
  canvas.width = 256;
  canvas.height = 256;
  const ctx = canvas.getContext("2d");
  if (ctx) {
    ctx.fillStyle = night ? "#384659" : "#f9f9fa";
    ctx.fillRect(0, 0, 256, 256);
    ctx.strokeStyle = night ? "rgba(255,255,255,0.08)" : "rgba(167,167,172,0.16)";
    ctx.lineWidth = 2;
    ctx.strokeRect(0, 0, 128, 128);
    ctx.strokeRect(128, 0, 128, 128);
    ctx.strokeRect(0, 128, 128, 128);
    ctx.strokeRect(128, 128, 128, 128);
  }
  const tex = new THREE.CanvasTexture(canvas);
  tex.wrapS = THREE.RepeatWrapping;
  tex.wrapT = THREE.RepeatWrapping;
  tex.repeat.set(6, 6);
  tex.colorSpace = THREE.SRGBColorSpace;
  return tex;
}
