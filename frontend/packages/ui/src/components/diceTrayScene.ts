/** Persistent full-viewport Three.js 3D dice-tray renderer supporting D4–D20, D100 percentile pairs, and 3D obsidian fate tokens for exotic dice. */
import {
  CanvasTexture,
  CircleGeometry,
  Color,
  CylinderGeometry,
  DirectionalLight,
  Euler,
  Group,
  HemisphereLight,
  Mesh,
  MeshBasicMaterial,
  MeshStandardMaterial,
  PerspectiveCamera,
  PlaneGeometry,
  Quaternion,
  Scene,
  SRGBColorSpace,
  Vector3,
  WebGLRenderer,
  type Object3D,
} from "three";
import { loadDiceAssets, type DiceAssetMap } from "./diceScene";
import type { TrayDieSpec } from "./rollCheckModel";
import { computeTrayDpr, type SampledDiePose } from "./rollStagePhysics";

const DEFAULT_RIM_COLOR = 0xffe2bf;
const CAMERA_Z = 22;
const CAMERA_FOV_DEG = 30;
const VISIBLE_HEIGHT = 2 * CAMERA_Z * Math.tan((CAMERA_FOV_DEG * Math.PI) / 360);

function createContactShadowTexture(): CanvasTexture | null {
  const size = 128;
  const surface = document.createElement("canvas");
  surface.width = size;
  surface.height = size;
  const ctx = surface.getContext("2d");

  if (!ctx) return null;
  const grad = ctx.createRadialGradient(size / 2, size / 2, size * 0.06, size / 2, size / 2, size * 0.5);
  grad.addColorStop(0, "rgba(0, 0, 0, 0.72)");
  grad.addColorStop(0.52, "rgba(0, 0, 0, 0.34)");
  grad.addColorStop(1, "rgba(0, 0, 0, 0)");
  ctx.fillStyle = grad;
  ctx.fillRect(0, 0, size, size);

  return new CanvasTexture(surface);
}

function paintTokenFace(
  canvas: HTMLCanvasElement,
  sides: number,
  value: number | null,
  accent: string,
) {
  const size = canvas.width;
  const ctx = canvas.getContext("2d");

  if (!ctx) return;
  const cx = size / 2;
  const cy = size / 2;

  ctx.clearRect(0, 0, size, size);

  // Dark obsidian enamel radial base tinted subtly by table accent.
  const bg = ctx.createRadialGradient(cx * 0.78, cy * 0.72, size * 0.06, cx, cy, size * 0.54);
  bg.addColorStop(0, "#3b3736");
  bg.addColorStop(0.58, "#1e1d21");
  bg.addColorStop(1, "#121216");
  ctx.fillStyle = bg;
  ctx.fillRect(0, 0, size, size);

  // Warm gold-veined shimmer wash.
  ctx.save();
  ctx.globalAlpha = 0.16;
  ctx.fillStyle = accent;
  ctx.fillRect(0, 0, size, size);
  ctx.restore();

  // Octagonal inlaid brass border matching fireside-dice.glb aesthetic.
  const radius = size * 0.43;
  ctx.beginPath();

  for (let i = 0; i < 8; i += 1) {
    const angle = (i * Math.PI) / 4 + Math.PI / 8;
    const px = cx + Math.cos(angle) * radius;
    const py = cy + Math.sin(angle) * radius;

    if (i === 0) ctx.moveTo(px, py);
    else ctx.lineTo(px, py);
  }

  ctx.closePath();
  ctx.strokeStyle = "#d9a966";
  ctx.lineWidth = 4;
  ctx.stroke();

  // Subtle top face-count inscription (e.g. D7 / D24).
  ctx.textAlign = "center";
  ctx.textBaseline = "middle";

  if (sides > 0) {
    ctx.fillStyle = "#d4b07b";
    ctx.font = `700 ${String(Math.round(size * 0.105))}px "Maple Mono", monospace`;
    ctx.fillText(`D${String(sides)}`, cx, cy - size * 0.22);
  }

  // Engraved ivory serif numeral (intentionally matches the engraved GLB die faces in build_dice.py).
  const display = value !== null ? String(value) : "?";
  const fontScale = display.length >= 3 ? 0.25 : display.length === 2 ? 0.31 : 0.37;
  ctx.fillStyle = "#fff3d6";
  ctx.shadowColor = "rgba(0, 0, 0, 0.55)";
  ctx.shadowBlur = 8;
  ctx.shadowOffsetY = 2;
  ctx.font = `700 ${String(Math.round(size * fontScale))}px Georgia, "Liberation Serif", serif`;
  ctx.fillText(display, cx, cy + (sides > 0 ? size * 0.05 : 0));
}

interface TokenMeshBundle {
  readonly root: Group;
  readonly updateFace: (sides: number, value: number | null) => void;
  readonly dispose: () => void;
}

/** Build a 3D beveled octagonal obsidian-and-brass fate stone for exotic non-standard dice (d3, d7, d24, etc.). */
function createObsidianFateToken(sides: number, value: number | null, accent: string): TokenMeshBundle {
  const root = new Group();
  const faceCanvas = document.createElement("canvas");
  faceCanvas.width = 256;
  faceCanvas.height = 256;
  paintTokenFace(faceCanvas, sides, value, accent);

  const faceTexture = new CanvasTexture(faceCanvas);
  faceTexture.colorSpace = SRGBColorSpace;

  const brassMat = new MeshStandardMaterial({
    color: new Color(0xa86b32),
    metalness: 0.72,
    roughness: 0.28,
  });

  const faceMat = new MeshStandardMaterial({
    map: faceTexture,
    metalness: 0.22,
    roughness: 0.38,
  });

  // Main octagonal metallic rim + chamfered brass shoulder.
  const rimGeom = new CylinderGeometry(0.94, 0.94, 0.26, 8, 1);
  rimGeom.rotateX(Math.PI / 2);
  rimGeom.rotateZ(Math.PI / 8);

  const bevelGeom = new CylinderGeometry(0.84, 0.94, 0.055, 8, 1);
  bevelGeom.rotateX(Math.PI / 2);
  bevelGeom.rotateZ(Math.PI / 8);

  const frontBevel = new Mesh(bevelGeom, brassMat);
  frontBevel.position.z = 0.155;

  const backBevel = new Mesh(bevelGeom, brassMat);
  backBevel.rotation.y = Math.PI;
  backBevel.position.z = -0.155;

  // Octagonal inlaid enamel face plates in XY plane (+X right, +Y up) so numerals always read 100% upright.
  const faceGeom = new CircleGeometry(0.84, 8, Math.PI / 8);
  const frontFace = new Mesh(faceGeom, faceMat);
  frontFace.position.z = 0.184;

  const backFace = new Mesh(faceGeom, faceMat);
  backFace.rotation.y = Math.PI;
  backFace.position.z = -0.184;

  const rimMesh = new Mesh(rimGeom, brassMat);
  root.add(rimMesh, frontBevel, backBevel, frontFace, backFace);

  return {
    root,
    updateFace: (nextSides, nextValue) => {
      paintTokenFace(faceCanvas, nextSides, nextValue, accent);
      faceTexture.needsUpdate = true;
    },
    dispose: () => {
      rimGeom.dispose();
      bevelGeom.dispose();
      faceGeom.dispose();
      brassMat.dispose();
      faceMat.dispose();
      faceTexture.dispose();
    },
  };
}

interface SharedDieMaterials {
  readonly primaryEnamel: MeshStandardMaterial;
  readonly secondaryEnamel: MeshStandardMaterial;
  readonly brass: MeshStandardMaterial;
}

interface PersistentTrayRuntime {
  readonly canvas: HTMLCanvasElement;
  readonly renderer: WebGLRenderer;
  readonly scene: Scene;
  readonly camera: PerspectiveCamera;
  readonly rim: DirectionalLight;
  readonly diceGroup: Group;
  readonly shadowTexture: CanvasTexture | null;
  readonly shadowGeometry: PlaneGeometry;
  readonly shadowPool: Mesh<PlaneGeometry, MeshBasicMaterial>[];
  readonly white: Color;
  readonly goldTint: Color;
  readonly euler: Euler;
  readonly qTumble: Quaternion;
  readonly qLock: Quaternion;
  readonly qRock: Quaternion;
  readonly rockAxis: Vector3;
  sharedMaterials?: SharedDieMaterials;
  lastWidth: number;
  lastHeight: number;
  lastDpr: number;
  activeToken: number;
}

let persistentTray: PersistentTrayRuntime | undefined;

function disposePersistentTray(runtime: PersistentTrayRuntime) {
  runtime.diceGroup.clear();
  runtime.shadowTexture?.dispose();
  runtime.shadowGeometry.dispose();

  for (const shadow of runtime.shadowPool) {
    shadow.material.dispose();
  }

  runtime.sharedMaterials?.primaryEnamel.dispose();
  runtime.sharedMaterials?.secondaryEnamel.dispose();
  runtime.sharedMaterials?.brass.dispose();
  runtime.renderer.dispose();
}

function getOrCreatePersistentTray(): PersistentTrayRuntime | undefined {
  if (persistentTray) {
    if (!persistentTray.renderer.getContext().isContextLost()) {
      return persistentTray;
    }

    disposePersistentTray(persistentTray);
    persistentTray = undefined;
  }

  const canvas = document.createElement("canvas");
  canvas.className = "fs-roll-stage__webgl";

  // Keep default powerPreference so dual-GPU laptops avoid dGPU switching hitches for a few hundred triangles.
  const context = canvas.getContext("webgl2", {
    alpha: true,
    antialias: true,
  });

  if (!context) return undefined;

  const renderer = new WebGLRenderer({ canvas, context, alpha: true, antialias: true });
  renderer.setClearColor(0x000000, 0);

  canvas.addEventListener("webglcontextlost", () => {
    if (persistentTray?.canvas === canvas) {
      persistentTray = undefined;
    }
  }, { once: true });

  const scene = new Scene();
  const camera = new PerspectiveCamera(CAMERA_FOV_DEG, 1, 0.5, 80);
  camera.position.set(0, 0, CAMERA_Z);
  camera.lookAt(0, 0, 0);

  const hemi = new HemisphereLight(0xfff4e6, 0x43414e, 1.65);
  const key = new DirectionalLight(0xfff5e8, 2.75);
  key.position.set(-7, 9, 18);
  const rim = new DirectionalLight(DEFAULT_RIM_COLOR, 2.2);
  rim.position.set(8, 5, 6);
  const fill = new DirectionalLight(0xdce8ff, 0.78);
  fill.position.set(4, -7, 14);
  const diceGroup = new Group();
  scene.add(hemi, key, rim, fill, diceGroup);

  persistentTray = {
    canvas,
    renderer,
    scene,
    camera,
    rim,
    diceGroup,
    shadowTexture: createContactShadowTexture(),
    shadowGeometry: new PlaneGeometry(1, 1),
    shadowPool: [],
    white: new Color(0xffffff),
    goldTint: new Color(0xd8a85b),
    euler: new Euler(),
    qTumble: new Quaternion(),
    qLock: new Quaternion(),
    qRock: new Quaternion(),
    rockAxis: new Vector3(),
    lastWidth: 0,
    lastHeight: 0,
    lastDpr: 0,
    activeToken: 0,
  };

  return persistentTray;
}

function ensureSharedDieMaterials(runtime: PersistentTrayRuntime, assets: DiceAssetMap): SharedDieMaterials {
  if (runtime.sharedMaterials) return runtime.sharedMaterials;

  let enamelTemplate: MeshStandardMaterial | undefined;
  let brassTemplate: MeshStandardMaterial | undefined;

  for (const template of assets.values()) {
    template.mesh.traverse((child) => {
      if (child instanceof Mesh && child.material instanceof MeshStandardMaterial) {
        if (child.material.map) enamelTemplate ??= child.material;
        else brassTemplate ??= child.material;
      }
    });

    if (enamelTemplate && brassTemplate) break;
  }

  // Keep these persistent materials alive for the lifetime of the WebGLRenderer so PBR shaders stay compiled and textures stay warm in VRAM.
  const materials: SharedDieMaterials = {
    primaryEnamel: enamelTemplate ? enamelTemplate.clone() : new MeshStandardMaterial(),
    secondaryEnamel: enamelTemplate ? enamelTemplate.clone() : new MeshStandardMaterial(),
    brass: brassTemplate ? brassTemplate.clone() : new MeshStandardMaterial({ color: 0xa86b32, metalness: 0.65, roughness: 0.31 }),
  };

  runtime.sharedMaterials = materials;

  return materials;
}

function acquireShadowMesh(runtime: PersistentTrayRuntime, index: number): Mesh<PlaneGeometry, MeshBasicMaterial> {
  const existing = runtime.shadowPool.at(index);

  if (existing) return existing;

  const shadowMat = new MeshBasicMaterial({
    map: runtime.shadowTexture ?? undefined,
    color: 0x000000,
    transparent: true,
    opacity: 0.44,
    depthWrite: false,
  });

  const shadow = new Mesh(runtime.shadowGeometry, shadowMat);
  runtime.shadowPool.push(shadow);

  return shadow;
}

export interface DiceTrayRenderer {
  readonly render: (poses: readonly SampledDiePose[], rimBoost?: number) => void;
  readonly setTargetSpecs: (specs: readonly TrayDieSpec[]) => void;
  readonly setOutcomeTint: (tint?: string) => void;
  readonly resize: (viewportWidth: number, viewportHeight: number, dieSize: number) => void;
  readonly dispose: () => void;
}

export interface MountDiceTrayOptions {
  readonly specs: readonly TrayDieSpec[];
  readonly viewportWidth: number;
  readonly viewportHeight: number;
  readonly dieSize: number;
  readonly accent: string;
  readonly outcomeTint?: string;
}

/** Attach the persistent full-viewport WebGL 3D dice tray into the overlay host without recreating WebGL contexts between rolls. */
export async function mountDiceTray(
  host: HTMLElement,
  options: MountDiceTrayOptions,
): Promise<DiceTrayRenderer | undefined> {
  const runtime = getOrCreatePersistentTray();

  if (!runtime) return undefined;
  const sessionToken = ++runtime.activeToken;

  const needsGlb = options.specs.some((spec) => spec.kind !== "TOKEN");
  const assets = needsGlb ? await loadDiceAssets() : undefined;

  if (runtime.activeToken !== sessionToken || runtime.renderer.getContext().isContextLost()) {
    return undefined;
  }

  runtime.diceGroup.clear();

  if (runtime.canvas.parentElement !== host) {
    host.replaceChildren(runtime.canvas);
  }

  const sharedMaterials = assets ? ensureSharedDieMaterials(runtime, assets) : undefined;

  if (sharedMaterials) {
    sharedMaterials.primaryEnamel.color.setStyle(options.accent).lerp(runtime.white, 0.5);
    sharedMaterials.secondaryEnamel.color.setStyle(options.accent).lerp(runtime.goldTint, 0.62);
  }

  const setOutcomeTint = (tint?: string) => {
    if (runtime.activeToken !== sessionToken) return;

    if (tint) {
      runtime.rim.color.setStyle(tint);
    } else {
      runtime.rim.color.setHex(DEFAULT_RIM_COLOR);
    }
  };

  setOutcomeTint(options.outcomeTint);

  const ownedTokens: TokenMeshBundle[] = [];

  interface DieInstance {
    readonly object: Object3D;
    readonly diameter: number;
    readonly poses?: readonly Quaternion[];
    readonly token?: TokenMeshBundle;
    targetPose: Quaternion;
    readonly shadow: Mesh<PlaneGeometry, MeshBasicMaterial>;
  }

  const resolvePose = (spec: TrayDieSpec, poses?: readonly Quaternion[]): Quaternion => {
    if (!poses || poses.length === 0) return new Quaternion();

    if (spec.value === null) return poses[0].clone();
    const zeroIndexed = spec.kind === "D10T" || spec.kind === "D10U";
    const idx = zeroIndexed ? spec.value : spec.value - 1;

    return poses[Math.max(0, Math.min(poses.length - 1, idx))].clone();
  };

  const instances: DieInstance[] = options.specs.map((spec, index) => {
    const shadow = acquireShadowMesh(runtime, index);

    if (spec.kind !== "TOKEN" && assets && sharedMaterials) {
      const template = assets.get(spec.kind);

      if (template) {
        const clone = template.mesh.clone(true);
        const enamelMat = spec.secondaryTint ? sharedMaterials.secondaryEnamel : sharedMaterials.primaryEnamel;

        clone.traverse((child) => {
          if (child instanceof Mesh && child.material instanceof MeshStandardMaterial) {
            child.material = child.material.map ? enamelMat : sharedMaterials.brass;
          }
        });

        runtime.diceGroup.add(shadow, clone);

        return {
          object: clone,
          diameter: template.diameter,
          poses: template.poses,
          targetPose: resolvePose(spec, template.poses),
          shadow,
        };
      }
    }

    const token = createObsidianFateToken(spec.sides, spec.value, options.accent);
    ownedTokens.push(token);
    runtime.diceGroup.add(shadow, token.root);

    return {
      object: token.root,
      diameter: 1.84,
      token,
      targetPose: new Quaternion(),
      shadow,
    };
  });

  let currentHeight = Math.max(1, options.viewportHeight);
  let currentDieSize = options.dieSize;
  let pxToWorld = VISIBLE_HEIGHT / currentHeight;
  let dieWorldRadius = (currentDieSize * pxToWorld) * 0.5;

  const resize = (viewportWidth: number, viewportHeight: number, dieSize: number) => {
    if (runtime.activeToken !== sessionToken) return;
    const w = Math.max(1, viewportWidth);
    const h = Math.max(1, viewportHeight);
    currentHeight = h;
    currentDieSize = dieSize;
    pxToWorld = VISIBLE_HEIGHT / currentHeight;
    dieWorldRadius = (currentDieSize * pxToWorld) * 0.5;

    const dpr = computeTrayDpr(w, h, window.devicePixelRatio || 1);

    if (runtime.lastWidth !== w || runtime.lastHeight !== h || runtime.lastDpr !== dpr) {
      runtime.lastWidth = w;
      runtime.lastHeight = h;
      runtime.lastDpr = dpr;
      runtime.renderer.setPixelRatio(dpr);
      runtime.renderer.setSize(w, h, false);
      runtime.camera.aspect = w / h;
      runtime.camera.updateProjectionMatrix();
    }

    for (const item of instances) {
      const meshScale = (currentDieSize * pxToWorld) / item.diameter;
      item.object.scale.setScalar(meshScale);
    }
  };

  resize(options.viewportWidth, options.viewportHeight, options.dieSize);

  const setTargetSpecs = (nextSpecs: readonly TrayDieSpec[]) => {
    if (runtime.activeToken !== sessionToken) return;

    for (const [index, instance] of instances.entries()) {
      const next = nextSpecs.at(index);

      if (!next) continue;

      if (instance.poses) {
        instance.targetPose = resolvePose(next, instance.poses);
      } else if (instance.token) {
        instance.token.updateFace(next.sides, next.value);
      }
    }
  };

  const render = (poses: readonly SampledDiePose[], rimBoost = 0) => {
    if (runtime.activeToken !== sessionToken || runtime.renderer.getContext().isContextLost()) return;
    runtime.rim.intensity = 2.2 + rimBoost * 1.4;

    for (const [index, instance] of instances.entries()) {
      const pose = poses.at(index);

      if (!pose) continue;
      const wx = pose.x * pxToWorld;
      const wy = -pose.y * pxToWorld;
      const wz = pose.z * pxToWorld;

      instance.object.position.set(wx, wy, wz);

      if (pose.lockBlend <= 0) {
        runtime.qTumble.setFromEuler(runtime.euler.set(pose.rx, pose.ry, pose.rz));
        instance.object.quaternion.copy(runtime.qTumble).multiply(instance.targetPose);
      } else if (pose.settled) {
        instance.object.quaternion.copy(instance.targetPose);
      } else {
        runtime.qLock.setFromEuler(runtime.euler.set(pose.lockRx, pose.lockRy, pose.lockRz)).multiply(instance.targetPose);
        instance.object.quaternion.copy(runtime.qLock).slerp(instance.targetPose, pose.lockBlend);

        if (pose.settleRock !== 0) {
          runtime.rockAxis.set(pose.settleAxisX, -pose.settleAxisY, 0).normalize();
          runtime.qRock.setFromAxisAngle(runtime.rockAxis, pose.settleRock);
          instance.object.quaternion.premultiply(runtime.qRock);
        }
      }

      const shadowOffsetX = wz * 0.16;
      const shadowOffsetY = -wz * 0.22;
      const shadowScale = dieWorldRadius * 2.55 * (1 + pose.z / 260);
      instance.shadow.position.set(wx + shadowOffsetX, wy + shadowOffsetY, -dieWorldRadius * 0.88);
      instance.shadow.scale.set(shadowScale, shadowScale, 1);
      instance.shadow.material.opacity = 0.46 / (1 + pose.z / 165);
    }

    runtime.renderer.render(runtime.scene, runtime.camera);
  };

  const dispose = () => {
    for (const token of ownedTokens) token.dispose();

    if (runtime.activeToken === sessionToken) {
      runtime.diceGroup.clear();

      if (!runtime.renderer.getContext().isContextLost()) {
        runtime.renderer.clear();
      }

      if (runtime.canvas.parentElement === host) {
        runtime.canvas.remove();
      }
    }
  };

  return { render, setTargetSpecs, setOutcomeTint, resize, dispose };
}
