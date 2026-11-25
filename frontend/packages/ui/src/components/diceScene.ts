import {
  Color, DirectionalLight, Euler, HemisphereLight, Matrix4,
  Mesh, MeshStandardMaterial, PerspectiveCamera, Quaternion, Scene, Vector3, WebGLRenderer,
} from "three";
import { GLTFLoader } from "three/addons/loaders/GLTFLoader.js";
import type { DieSides } from "./DieCanvas";

const modelUrl = new URL("../assets/dice/fireside-dice.glb", import.meta.url).href;

interface FaceFrame {
  normal: [number, number, number];
  up: [number, number, number];
}

export function restingRotation(frame: FaceFrame) {
  const normal = new Vector3(...frame.normal);
  const up = new Vector3(...frame.up);
  const right = new Vector3().crossVectors(up, normal);

  // The camera is on +Z with +Y up. Invert the face basis to align both the face and its numeral.
  return new Quaternion().setFromRotationMatrix(new Matrix4().makeBasis(right, up, normal)).normalize().invert();
}

export interface DieView {
  sides: DieSides;
  value: number;
  pitch: number;
  yaw: number;
  twist: number;
  lift: number;
  accent: string;
}

async function createStudio() {
  const surface = document.createElement("canvas");
  const context = surface.getContext("webgl2", { alpha: true, antialias: true, powerPreference: "low-power" });

  if (!context) return undefined;
  const renderer = new WebGLRenderer({ canvas: surface, context });

  try {
    const { scene: asset } = await new GLTFLoader().loadAsync(modelUrl);
    const scene = new Scene();
    const camera = new PerspectiveCamera(36, 1, 0.1, 10);
    camera.position.z = 3.4;
    scene.add(asset, new HemisphereLight(0xfff3e5, 0x595765, 1.55));
    const key = new DirectionalLight(0xfff4e5, 2.65);
    key.position.set(-3, 4, 5);
    const rim = new DirectionalLight(0xffe2bf, 2.35);
    rim.position.set(3, 2, -1);
    const fill = new DirectionalLight(0xe3edff, 0.72);
    fill.position.set(2, -2, 3);
    scene.add(key, rim, fill);

    const models = new Map(([6, 10, 20] as const).map(sides => {
      const mesh = asset.getObjectByName(`D${String(sides)}`);

      if (!mesh) throw new Error(`Missing D${String(sides)} in dice model`);
      mesh.position.set(0, 0, 0);
      mesh.visible = false;
      // SAFETY: The bundled fireside-dice.glb stores each die's face bases in glTF node extras, which three.js surfaces as userData.faces; diceModel.test.mjs asserts one { normal, up } frame per face for D6/D10/D20.
      const faces = mesh.userData.faces as FaceFrame[];

      return [sides, { mesh, poses: faces.map(restingRotation) }] as const;
    }));

    let enamel: MeshStandardMaterial | undefined;
    asset.traverse(child => {
      if (child instanceof Mesh && child.material instanceof MeshStandardMaterial && child.material.map) {
        enamel = child.material;
      }
    });
    const white = new Color(0xffffff);
    const spin = new Euler();
    renderer.setScissorTest(true);

    // All mounted dice share the same GPU context and textures. Each destination
    // keeps its last frame, so long transcripts require no idle redraw loop.
    return (ctx: CanvasRenderingContext2D, view: DieView) => {
      const model = models.get(view.sides);
      const pose = model?.poses[view.value - 1];

      if (!model || !pose || renderer.getContext().isContextLost()) return false;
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

let studio: ReturnType<typeof createStudio> | undefined;

export function getDiceStudio() {
  studio ??= createStudio().catch((cause: unknown) => {
    studio = undefined;
    throw cause;
  });

  return studio;
}
