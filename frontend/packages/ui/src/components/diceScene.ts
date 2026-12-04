import {
  Box3, Color, DirectionalLight, Euler, HemisphereLight, Matrix4,
  Mesh, MeshStandardMaterial, PerspectiveCamera, Quaternion, Scene, Vector3, WebGLRenderer,
  type Object3D,
} from "three";
import { GLTFLoader } from "three/addons/loaders/GLTFLoader.js";
import type { DieModelKey, DieSides } from "./DieCanvas";

export const DICE_MODEL_URL = new URL("../assets/dice/fireside-dice.glb", import.meta.url).href;

export const ALL_DIE_MODEL_KEYS: readonly DieModelKey[] = ["D4", "D6", "D8", "D10", "D10T", "D10U", "D12", "D20"];

const MODEL_KEY_BY_SIDES: Record<DieSides, DieModelKey> = {
  4: "D4",
  6: "D6",
  8: "D8",
  10: "D10",
  12: "D12",
  20: "D20",
};

export interface FaceFrame {
  normal: [number, number, number];
  up: [number, number, number];
}

export interface DiceAssetTemplate {
  readonly mesh: Object3D;
  readonly poses: readonly Quaternion[];
  readonly diameter: number;
}

export type DiceAssetMap = ReadonlyMap<DieModelKey, DiceAssetTemplate>;

export function restingRotation(frame: FaceFrame) {
  const normal = new Vector3(...frame.normal);
  const up = new Vector3(...frame.up);
  const right = new Vector3().crossVectors(up, normal);

  // The camera is on +Z with +Y up. Invert the face basis to align both the face and its numeral.
  return new Quaternion().setFromRotationMatrix(new Matrix4().makeBasis(right, up, normal)).normalize().invert();
}

let cachedAssets: Promise<DiceAssetMap> | undefined;

/** Load and parse fireside-dice.glb once per tab, shared by both inline DieCanvas and the full-screen tray. */
export function loadDiceAssets(): Promise<DiceAssetMap> {
  cachedAssets ??= new GLTFLoader().loadAsync(DICE_MODEL_URL).then(({ scene: asset }) => {
    const entries = ALL_DIE_MODEL_KEYS.map((key) => {
      const mesh = asset.getObjectByName(key);

      if (!mesh) throw new Error(`Missing ${key} in dice model`);
      mesh.position.set(0, 0, 0);
      mesh.rotation.set(0, 0, 0);
      mesh.scale.set(1, 1, 1);
      mesh.updateMatrixWorld(true);

      const box = new Box3().setFromObject(mesh);
      const size = new Vector3();
      box.getSize(size);
      const diameter = Math.max(size.x, size.y, size.z, 1);

      // SAFETY: The bundled fireside-dice.glb stores each die's face bases in glTF node extras, which three.js surfaces as userData.faces; diceModel.test.mjs asserts one { normal, up } frame per face for all D4/D6/D8/D10/D10T/D10U/D12/D20 meshes.
      const faces = mesh.userData.faces as FaceFrame[];

      return [key, { mesh, poses: faces.map(restingRotation), diameter }] as const;
    });

    return new Map<DieModelKey, DiceAssetTemplate>(entries);
  }).catch((cause: unknown) => {
    cachedAssets = undefined;
    throw cause;
  });

  return cachedAssets;
}

export interface DieView {
  sides: DieSides;
  modelKey?: DieModelKey;
  /** 1-based face value for standard dice, or 0..9 digit for D10T / D10U. */
  value: number;
  pitch: number;
  yaw: number;
  twist: number;
  lift: number;
  accent: string;
}

let studio: ReturnType<typeof createStudio> | undefined;

async function createStudio() {
  const surface = document.createElement("canvas");
  const context = surface.getContext("webgl2", { alpha: true, antialias: true, powerPreference: "low-power" });

  if (!context) return undefined;
  const renderer = new WebGLRenderer({ canvas: surface, context });

  surface.addEventListener("webglcontextlost", () => {
    studio = undefined;
  }, { once: true });

  try {
    const assets = await loadDiceAssets();
    const scene = new Scene();
    const camera = new PerspectiveCamera(36, 1, 0.1, 10);
    camera.position.z = 3.4;
    scene.add(new HemisphereLight(0xfff3e5, 0x595765, 1.55));
    const key = new DirectionalLight(0xfff4e5, 2.65);
    key.position.set(-3, 4, 5);
    const rim = new DirectionalLight(0xffe2bf, 2.35);
    rim.position.set(3, 2, -1);
    const fill = new DirectionalLight(0xe3edff, 0.72);
    fill.position.set(2, -2, 3);
    scene.add(key, rim, fill);

    let enamel: MeshStandardMaterial | undefined;
    let brass: MeshStandardMaterial | undefined;

    const models = new Map(ALL_DIE_MODEL_KEYS.map((modelKey) => {
      const template = assets.get(modelKey);

      if (!template) throw new Error(`Missing ${modelKey} in dice model`);
      const clone = template.mesh.clone(true);
      clone.position.set(0, 0, 0);
      clone.visible = false;

      clone.traverse((child) => {
        if (child instanceof Mesh && child.material instanceof MeshStandardMaterial) {
          if (child.material.map) {
            enamel ??= child.material.clone();
            child.material = enamel;
          } else {
            brass ??= child.material.clone();
            child.material = brass;
          }
        }
      });

      scene.add(clone);

      return [modelKey, { mesh: clone, poses: template.poses }] as const;
    }));

    const white = new Color(0xffffff);
    const spin = new Euler();
    renderer.setScissorTest(true);

    // All mounted dice share the same GPU context and textures. Each destination
    // keeps its last frame, so long transcripts require no idle redraw loop.
    return (ctx: CanvasRenderingContext2D, view: DieView) => {
      if (renderer.getContext().isContextLost()) {
        studio = undefined;

        return false;
      }

      const modelKey: DieModelKey = view.modelKey ?? MODEL_KEY_BY_SIDES[view.sides];
      const model = models.get(modelKey);
      const poseIndex = modelKey === "D10T" || modelKey === "D10U" ? view.value : view.value - 1;
      const pose = model?.poses[poseIndex];

      if (!model || !pose) return false;
      const size = ctx.canvas.width;

      if (surface.width < size || surface.height < size) renderer.setSize(size, size, false);
      renderer.setViewport(0, 0, size, size);
      renderer.setScissor(0, 0, size, size);
      enamel?.color.setStyle(view.accent).lerp(white, 0.5);
      model.mesh.visible = true;
      model.mesh.position.y = view.lift;
      model.mesh.quaternion.setFromEuler(spin.set(view.pitch, view.yaw, view.twist)).multiply(pose);
      renderer.render(scene, camera);
      model.mesh.visible = false;
      ctx.clearRect(0, 0, size, size);
      ctx.drawImage(surface, 0, surface.height - size, size, size, 0, 0, size, size);

      return true;
    };
  } catch (error) {
    renderer.dispose();
    renderer.forceContextLoss();
    throw error;
  }
}

export function getDiceStudio() {
  studio ??= createStudio().catch((cause: unknown) => {
    studio = undefined;
    throw cause;
  });

  return studio;
}
