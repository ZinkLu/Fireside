import assert from "node:assert/strict";
import test from "node:test";
import {
  computeCollapseDelta,
  computeRevealAnchor,
  computeThrowVector,
  computeTrayDpr,
  ROLL_STAGE_THROW_MS,
  sampleGrabbedPoses,
  sampleRollTray,
  simulateRollTray,
} from "./rollStagePhysics.ts";

test("simulateRollTray produces multiple wall bounces and keeps dice within viewport bounds", () => {
  const sim = simulateRollTray({
    viewportWidth: 1440,
    viewportHeight: 900,
    faces: [17],
    sides: 20,
    seedKey: "evt-bounce-1",
  });

  const wallImpacts = sim.impacts.filter((impact) => impact.edge !== "floor");
  assert.ok(wallImpacts.length >= 2, `expected >= 2 wall bounces, got ${String(wallImpacts.length)}`);

  for (let ms = 0; ms <= ROLL_STAGE_THROW_MS; ms += 30) {
    const [pose] = sampleRollTray(sim, ms);
    assert.ok(Math.abs(pose.x) <= sim.halfBoundX + 1e-3, `x out of bounds at ${String(ms)}ms`);
    assert.ok(Math.abs(pose.y) <= sim.halfBoundY + 1e-3, `y out of bounds at ${String(ms)}ms`);
    assert.ok(pose.z >= -1e-3, `z below floor at ${String(ms)}ms`);
  }
});

test("sampleRollTray settles naturally where physics lands without pulling back to screen center", () => {
  const restingXs = [];

  for (let i = 0; i < 6; i += 1) {
    const sim = simulateRollTray({
      viewportWidth: 1280,
      viewportHeight: 800,
      faces: [(i * 3) % 20 + 1],
      sides: 20,
      seedKey: `evt-natural-${String(i)}`,
    });

    const [finalPose] = sampleRollTray(sim, ROLL_STAGE_THROW_MS);
    assert.equal(finalPose.settled, true);
    assert.equal(finalPose.lockBlend, 1);
    assert.equal(finalPose.settleRock, 0);
    assert.equal(finalPose.z, 0);
    assert.ok(Math.abs(finalPose.x - sim.tracks[0].finalX) < 1e-6);
    assert.ok(Math.abs(finalPose.y - sim.tracks[0].finalY) < 1e-6);
    restingXs.push(finalPose.x);
  }

  // Distinct seeds settle at varied natural tabletop positions instead of a fixed center slot.
  const spread = Math.max(...restingXs) - Math.min(...restingXs);
  assert.ok(spread > 80, `expected varied natural rest positions, got spread ${String(spread)}`);
});

test("multi-dice pools remain separated at rest and computeRevealAnchor stays inside viewport", () => {
  const sim = simulateRollTray({
    viewportWidth: 1280,
    viewportHeight: 800,
    faces: [14, 19],
    sides: 20,
    seedKey: "evt-multi-2",
  });

  const finalPoses = sampleRollTray(sim, ROLL_STAGE_THROW_MS);
  assert.equal(finalPoses.length, 2);
  const dist = Math.hypot(finalPoses[1].x - finalPoses[0].x, finalPoses[1].y - finalPoses[0].y);
  assert.ok(dist >= sim.dieSize * 0.95, `dice overlapped at rest: dist=${String(dist)}`);

  const anchor = computeRevealAnchor(sim);
  assert.ok(anchor.x > 100 && anchor.x < sim.viewportWidth - 100);
  assert.ok(anchor.y > 100 && anchor.y < sim.viewportHeight - 100);
});

test("computeCollapseDelta maps reveal anchor onto the target feed card rect", () => {
  const delta = computeCollapseDelta(
    { left: 360, top: 620, width: 640, height: 76 },
    1440,
    900,
    { x: 720, y: 450 },
  );

  // Target center is (680, 658); origin is (720, 450).
  assert.equal(delta.fromX, 40);
  assert.equal(delta.fromY, -208);
  assert.ok(delta.fromScaleX > 1 && delta.fromScaleX <= 1.26);
  assert.equal(delta.fromScaleX, delta.fromScaleY);
});

test("computeThrowVector captures wrist acceleration and drives custom trajectory speed", () => {
  const vector = computeThrowVector(
    [
      { x: 500, y: 600, t: 100 },
      { x: 460, y: 550, t: 130 },
      { x: 370, y: 430, t: 160 },
    ],
    370,
    430,
    160,
  );

  assert.ok(vector.vx < -1500, `expected strong leftward velocity, got ${String(vector.vx)}`);
  assert.ok(vector.vy < -1800, `expected strong upward velocity, got ${String(vector.vy)}`);
  assert.ok(vector.shakeEnergy > 0.5);

  const hardSim = simulateRollTray({
    viewportWidth: 1440,
    viewportHeight: 900,
    faces: [15],
    sides: 20,
    seedKey: "manual-hard",
    throwVector: vector,
  });

  const softSim = simulateRollTray({
    viewportWidth: 1440,
    viewportHeight: 900,
    faces: [15],
    sides: 20,
    seedKey: "manual-soft",
    throwVector: { clientX: 700, clientY: 500, vx: 40, vy: -30, shakeEnergy: 0 },
  });

  assert.ok(hardSim.throwMs > softSim.throwMs, "harder wrist fling rolls longer than a gentle drop");

  const held = sampleGrabbedPoses({
    count: 2,
    sides: [100, 100],
    viewportWidth: 1440,
    viewportHeight: 900,
    dieSize: 100,
    pointerX: 600,
    pointerY: 420,
    vx: 800,
    vy: -400,
    elapsedSec: 0.4,
    shakeEnergy: 0.5,
  });

  assert.equal(held.length, 2);
  assert.ok(held[0].z > 80);
});

test("computeTrayDpr caps full-viewport WebGL DPR cleanly across standard and 4K viewports", () => {
  assert.equal(computeTrayDpr(1440, 900, 1), 1);
  assert.equal(computeTrayDpr(1440, 900, 2), 1.5);
  assert.equal(computeTrayDpr(2560, 1440, 2), 1.25);
  assert.equal(computeTrayDpr(1920, 1080, 3), 1.5);
});
