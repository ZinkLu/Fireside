import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import test from "node:test";
import { Vector3 } from "three";
import { restingRotation } from "./diceScene.ts";

const directory = new URL("../assets/dice/", import.meta.url);
const glb = readFileSync(new URL("fireside-dice.glb", directory));
const jsonEnd = 20 + glb.readUInt32LE(12);
const asset = JSON.parse(glb.toString("utf8", 20, jsonEnd));
const binary = glb.subarray(jsonEnd + 8);

function bytes(index) {
  const { byteOffset, byteLength } = asset.bufferViews[index];

  return binary.subarray(byteOffset, byteOffset + byteLength);
}

function floats(accessor) {
  const data = bytes(asset.accessors[accessor].bufferView);

  return new Float32Array(data.buffer, data.byteOffset, data.byteLength / 4);
}

const dot = (a, b) => a.reduce((sum, x, i) => sum + x * b[i], 0);

const MESHES = [
  { name: "D4", sides: 4, symmetric: false },
  { name: "D6", sides: 6, symmetric: true },
  { name: "D8", sides: 8, symmetric: true },
  { name: "D10", sides: 10, symmetric: true },
  { name: "D10T", sides: 10, symmetric: true },
  { name: "D10U", sides: 10, symmetric: true },
  { name: "D12", sides: 12, symmetric: true },
  { name: "D20", sides: 20, symmetric: true },
];

test("every settled result faces the camera with its numeral upright", () => {
  const towardCamera = new Vector3(0, 0, 1);
  const screenUp = new Vector3(0, 1, 0);

  for (const { name } of MESHES) {
    const die = asset.nodes.find(node => node.name === name);
    assert.ok(die, `Missing ${name} node`);

    for (const [index, frame] of die.extras.faces.entries()) {
      const rotation = restingRotation(frame);
      const normal = new Vector3(...frame.normal).applyQuaternion(rotation);
      const up = new Vector3(...frame.up).applyQuaternion(rotation);
      const face = die.name + " face " + (index + 1);
      assert.ok(normal.distanceTo(towardCamera) < 1e-6, face + " should face the camera");
      assert.ok(up.distanceTo(screenUp) < 1e-6, face + " should read upright");
    }
  }
});

test("the portable dice model embeds all three editable texture maps", () => {
  const { pbrMetallicRoughness, normalTexture } = asset.materials[0];

  for (const [map, file] of [
    [pbrMetallicRoughness.baseColorTexture, "enamel.jpg"],
    [pbrMetallicRoughness.metallicRoughnessTexture, "metallic-roughness.png"],
    [normalTexture, "engraving-normal.png"],
  ]) {
    const image = asset.images[asset.textures[map.index].source];
    assert.deepEqual(bytes(image.bufferView), readFileSync(new URL(file, directory)));
  }
});

test("each recorded face points at its upright numbered UV island", () => {
  let firstCell = 0;

  for (const { name, sides, symmetric } of MESHES) {
    const node = asset.nodes.find(entry => entry.name === name);
    const poses = node.extras.faces;
    assert.equal(poses.length, sides);
    const { attributes } = asset.meshes[node.mesh].primitives[0];
    const normals = floats(attributes.NORMAL);
    const tangents = floats(attributes.TANGENT);
    const uv = floats(attributes.TEXCOORD_0);
    const faces = new Set();

    for (let i = 0; i < uv.length / 2; i++) {
      const column = Math.floor(uv[i * 2] * 1024 / 112);
      const row = Math.floor(uv[i * 2 + 1] * 1024 / 112);
      const face = row * 9 + column - firstCell;
      faces.add(face);
      const { normal, up } = poses[face];
      assert.ok(dot(normal, normals.subarray(i * 3, i * 3 + 3)) > 0.99999);
      const [x, y, z] = normal;
      const [a, b, c] = tangents.subarray(i * 4, i * 4 + 3);
      assert.ok(dot(up, [y*c-z*b, z*a-x*c, x*b-y*a]) > 0.99999);
    }

    assert.equal(faces.size, sides);

    if (symmetric) {
      for (let i = 0; i < sides; i++) {
        assert.ok(dot(poses[i].normal, poses[sides - 1 - i].normal) < -0.99999);
      }
    }

    firstCell += sides;
  }
});
