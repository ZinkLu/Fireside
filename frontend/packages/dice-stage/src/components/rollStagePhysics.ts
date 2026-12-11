/** Pure deterministic full-viewport 3D dice-tray physics, wrist-fling sampling, and FLIP collapse math. */

export const ROLL_STAGE_THROW_MS = 1280;
export const ROLL_STAGE_LOCK_MS = 760;
export const ROLL_STAGE_SETTLE_MS = 460;

export type TrayImpactEdge = "left" | "right" | "top" | "bottom" | "floor";

export interface TrayWallImpact {
  readonly id: string;
  readonly dieIndex: number;
  readonly timeMs: number;
  readonly edge: TrayImpactEdge;
  /** Viewport-centered coordinates in CSS pixels. */
  readonly x: number;
  readonly y: number;
  /** Normalized 0.25..1 impact intensity. */
  readonly strength: number;
}

export interface PointerSample {
  readonly x: number;
  readonly y: number;
  readonly t: number;
}

export interface RollThrowVector {
  /** Release viewport coordinates in CSS pixels (top-left origin). */
  readonly clientX: number;
  readonly clientY: number;
  /** Linear release velocity in CSS px/s. */
  readonly vx: number;
  readonly vy: number;
  /** Normalized 0..1 wrist shake energy prior to release. */
  readonly shakeEnergy: number;
}

export interface DiePhysicsSample {
  readonly x: number;
  readonly y: number;
  readonly z: number;
  readonly rx: number;
  readonly ry: number;
  readonly rz: number;
}

export interface SimulatedDieTrack {
  readonly index: number;
  readonly value: number;
  readonly sides: number;
  readonly finalX: number;
  readonly finalY: number;
  readonly lockSample: DiePhysicsSample;
  readonly samples: readonly DiePhysicsSample[];
  readonly settleAxisX: number;
  readonly settleAxisY: number;
}

export interface RollTraySimulation {
  readonly viewportWidth: number;
  readonly viewportHeight: number;
  readonly dieSize: number;
  readonly halfBoundX: number;
  readonly halfBoundY: number;
  readonly stepMs: number;
  readonly lockMs: number;
  readonly throwMs: number;
  readonly tracks: readonly SimulatedDieTrack[];
  readonly impacts: readonly TrayWallImpact[];
}

export interface SampledDiePose {
  readonly index: number;
  readonly value: number;
  readonly sides: number;
  /** Center-origin viewport coordinates in CSS pixels. */
  readonly x: number;
  readonly y: number;
  /** Elevation above tray floor in CSS pixels (>= 0). */
  readonly z: number;
  /** Free-flight Euler tumble angles before lock. */
  readonly rx: number;
  readonly ry: number;
  readonly rz: number;
  /** Lock-point Euler tumble angles for smooth quaternion slerp into upright target face. */
  readonly lockRx: number;
  readonly lockRy: number;
  readonly lockRz: number;
  /** 0 during free flight, smoothly progresses 0..1 during guided face settle. */
  readonly lockBlend: number;
  /** Subtle damped rock angle (radians) as the die settles onto its final face. */
  readonly settleRock: number;
  readonly settleAxisX: number;
  readonly settleAxisY: number;
  /** True once elapsedMs >= throwMs. */
  readonly settled: boolean;
}

export interface ViewportRect {
  readonly left: number;
  readonly top: number;
  readonly width: number;
  readonly height: number;
}

export interface RevealAnchor {
  /** Viewport coordinates in CSS pixels for the center of the hero result cluster. */
  readonly x: number;
  readonly y: number;
}

export interface CollapseDelta {
  /** Translation from the card's final top-left to its expanded start position. */
  readonly fromX: number;
  readonly fromY: number;
  readonly fromScaleX: number;
  readonly fromScaleY: number;
}

function clamp(value: number, min: number, max: number): number {
  return Math.min(max, Math.max(min, value));
}

function hashSeed(input: string): number {
  let h = 2166136261 >>> 0;

  for (let i = 0; i < input.length; i++) {
    h ^= input.charCodeAt(i);
    h = Math.imul(h, 16777619) >>> 0;
  }

  return h || 0x9e3779b9;
}

function mulberry32(seed: number): () => number {
  let state = seed >>> 0;

  return () => {
    state = (state + 0x6d2b79f5) >>> 0;
    let t = Math.imul(state ^ (state >>> 15), 1 | state);
    t ^= t + Math.imul(t ^ (t >>> 7), 61 | t);

    return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
  };
}

/** Cap full-viewport WebGL DPR by viewport area to avoid excessive 4K/Retina MSAA fill-rate bandwidth. */
export function computeTrayDpr(viewportWidth: number, viewportHeight: number, devicePixelRatio: number): number {
  const maxDpr = viewportWidth * viewportHeight > 1920 * 1080 ? 1.25 : 1.5;

  return Math.min(Math.max(1, devicePixelRatio || 1), maxDpr);
}

/** Pick visually balanced hero die diameter in CSS pixels for the full-screen tray. */
export function computeTrayDieSize(viewportWidth: number, viewportHeight: number, count: number): number {
  const minDim = Math.max(320, Math.min(viewportWidth, viewportHeight));

  if (count <= 1) return Math.round(clamp(minDim * 0.165, 96, 138));

  if (count === 2) return Math.round(clamp(minDim * 0.138, 82, 116));

  if (count === 3) return Math.round(clamp(minDim * 0.118, 72, 98));

  return Math.round(clamp(minDim * 0.096, 60, 84));
}

/** Convert recent pointer drag samples into a clamped velocity + wrist-acceleration throw vector. */
export function computeThrowVector(
  samples: readonly PointerSample[],
  releaseX: number,
  releaseY: number,
  releaseTime: number,
): RollThrowVector {
  const recent = samples.filter((sample) => releaseTime - sample.t <= 120);

  if (recent.length < 2) {
    return { clientX: releaseX, clientY: releaseY, vx: 0, vy: 0, shakeEnergy: 0 };
  }

  const tail = recent[recent.length - 1];
  const anchor = recent.find((sample) => tail.t - sample.t <= 75) ?? recent[0];
  const dtSec = Math.max(0.012, (tail.t - anchor.t) / 1000);
  let vx = (tail.x - anchor.x) / dtSec;
  let vy = (tail.y - anchor.y) / dtSec;

  // Measure late wrist acceleration across the final ~35ms to reward crisp flicks.
  const mid = recent[Math.floor(recent.length / 2)];
  const lateDt = Math.max(0.012, (tail.t - mid.t) / 1000);
  const lateVx = (tail.x - mid.x) / lateDt;
  const lateVy = (tail.y - mid.y) / lateDt;
  const lateSpeed = Math.hypot(lateVx, lateVy);
  const avgSpeed = Math.hypot(vx, vy);

  if (lateSpeed > avgSpeed * 1.05 && lateSpeed > 220) {
    vx = vx * 0.45 + lateVx * 0.72;
    vy = vy * 0.45 + lateVy * 0.72;
  }

  // Compute total path length in the recent window to gauge palm shaking energy.
  let pathLen = 0;

  for (let i = 1; i < recent.length; i += 1) {
    pathLen += Math.hypot(recent[i].x - recent[i - 1].x, recent[i].y - recent[i - 1].y);
  }

  const shakeEnergy = clamp(pathLen / 260, 0, 1);

  // Clamp peak linear velocity so even violent flicks stay lively without wall tunneling.
  const maxSpeed = 3600;
  const speed = Math.hypot(vx, vy);

  if (speed > maxSpeed) {
    const scale = maxSpeed / speed;
    vx *= scale;
    vy *= scale;
  }

  return {
    clientX: releaseX,
    clientY: releaseY,
    vx,
    vy,
    shakeEnergy,
  };
}

/** Position held dice directly beneath the cursor with organic cluster offsets, velocity tilt, and wrist shake. */
export function sampleGrabbedPoses(options: {
  readonly count: number;
  readonly sides: readonly number[];
  readonly viewportWidth: number;
  readonly viewportHeight: number;
  readonly dieSize: number;
  readonly pointerX: number;
  readonly pointerY: number;
  readonly vx: number;
  readonly vy: number;
  readonly elapsedSec: number;
  readonly shakeEnergy: number;
}): readonly SampledDiePose[] {
  const cx = options.pointerX - options.viewportWidth / 2;
  const cy = options.pointerY - options.viewportHeight / 2;
  const tiltX = clamp(options.vy / 2400, -0.55, 0.55);
  const tiltY = clamp(-options.vx / 2400, -0.55, 0.55);
  const clusterRadius = options.count <= 1 ? 0 : options.dieSize * (options.count === 2 ? 0.52 : 0.64);
  const rattle = 0.22 + options.shakeEnergy * 0.95;

  const poses: SampledDiePose[] = [];

  for (let i = 0; i < options.count; i += 1) {
    const angle = (i / Math.max(1, options.count)) * Math.PI * 2 + options.elapsedSec * 0.65;
    const jitterX = Math.sin(options.elapsedSec * 22 + i * 2.1) * options.shakeEnergy * 6;
    const jitterY = Math.cos(options.elapsedSec * 25 + i * 1.7) * options.shakeEnergy * 6;
    const x = cx + Math.cos(angle) * clusterRadius + jitterX;
    const y = cy + Math.sin(angle) * clusterRadius + jitterY;
    const z = 112 + Math.sin(options.elapsedSec * 6.5 + i) * 7 + options.shakeEnergy * 18;

    poses.push({
      index: i,
      value: 1,
      sides: options.sides[i] ?? 20,
      x,
      y,
      z,
      rx: tiltX + Math.sin(options.elapsedSec * (5.2 + rattle * 5) + i * 1.4) * (0.28 + options.shakeEnergy * 0.85),
      ry: tiltY + Math.cos(options.elapsedSec * (4.6 + rattle * 5.4) + i * 1.9) * (0.32 + options.shakeEnergy * 0.95),
      rz: Math.sin(options.elapsedSec * (3.8 + rattle * 4.2) + i * 2.5) * (0.18 + options.shakeEnergy * 0.6),
      lockRx: 0,
      lockRy: 0,
      lockRz: 0,
      lockBlend: 0,
      settleRock: 0,
      settleAxisX: 1,
      settleAxisY: 0,
      settled: false,
    });
  }

  return poses;
}

interface MutableBody {
  index: number;
  value: number;
  sides: number;
  x: number;
  y: number;
  z: number;
  vx: number;
  vy: number;
  vz: number;
  rx: number;
  ry: number;
  rz: number;
  wx: number;
  wy: number;
  wz: number;
  lastImpactMs: number;
  samples: DiePhysicsSample[];
}

/** Pre-simulate a lively multi-bounce 3D dice throw that comes to rest naturally anywhere inside the tray. */
export function simulateRollTray(options: {
  readonly viewportWidth: number;
  readonly viewportHeight: number;
  readonly faces: readonly number[];
  readonly sides: number;
  readonly seedKey: string;
  readonly throwVector?: RollThrowVector;
}): RollTraySimulation {
  const width = Math.max(320, options.viewportWidth);
  const height = Math.max(360, options.viewportHeight);
  const faces = options.faces.length > 0 ? options.faces : [1];
  const dieSize = computeTrayDieSize(width, height, faces.length);
  const minDim = Math.min(width, height);
  const trayInset = clamp(minDim * 0.04, 18, 36);
  const halfBoundX = Math.max(dieSize * 0.7, width / 2 - trayInset - dieSize * 0.54);
  const halfBoundY = Math.max(dieSize * 0.7, height / 2 - trayInset - dieSize * 0.54);
  const rand = mulberry32(hashSeed(`${options.seedKey}:${String(options.sides)}:${faces.join(",")}`));

  const tv = options.throwVector;
  const inputSpeed = tv ? Math.hypot(tv.vx, tv.vy) : 0;

  // Dynamic duration when player manually flings: gentle drop settles briskly, hard fling bounces longer.
  const throwMs = tv
    ? Math.round(clamp(920 + inputSpeed * 0.22 + tv.shakeEnergy * 110, 940, 1580))
    : ROLL_STAGE_THROW_MS;

  const lockMs = Math.round(throwMs * (ROLL_STAGE_LOCK_MS / ROLL_STAGE_THROW_MS));
  const totalSteps = Math.ceil(throwMs / (1000 / 120));
  const stepMs = throwMs / totalSteps;
  const dt = stepMs / 1000;
  const lockStep = Math.min(totalSteps, Math.round(lockMs / stepMs));
  const gravity = 3200;
  const wallRestitution = 0.8;
  const sideSign = rand() >= 0.5 ? 1 : -1;

  const bodies: MutableBody[] = faces.map((value, index) => {
    const spread = faces.length > 1 ? (index / (faces.length - 1) - 0.5) : 0;
    let x: number;
    let y: number;
    let z: number;
    let vx: number;
    let vy: number;
    let vz: number;

    if (tv) {
      const originX = tv.clientX - width / 2;
      const originY = tv.clientY - height / 2;
      const angle = (index / Math.max(1, faces.length)) * Math.PI * 2;
      const offsetR = faces.length <= 1 ? 0 : dieSize * 0.54;
      x = clamp(originX + Math.cos(angle) * offsetR, -halfBoundX, halfBoundX);
      y = clamp(originY + Math.sin(angle) * offsetR, -halfBoundY, halfBoundY);
      z = 108 + index * 12 + tv.shakeEnergy * 24;

      if (inputSpeed >= 130) {
        const perpX = -tv.vy / inputSpeed;
        const perpY = tv.vx / inputSpeed;
        vx = tv.vx * (0.94 + rand() * 0.14) + perpX * spread * 165;
        vy = tv.vy * (0.94 + rand() * 0.14) + perpY * spread * 165;
        vz = clamp(240 + inputSpeed * 0.18 + tv.shakeEnergy * 180, 240, 760);
      } else {
        // Gentle drop with slight natural roll-out so releasing stationary still feels physical.
        const driftAngle = rand() * Math.PI * 2;
        const gentleSpeed = 240 + rand() * 190 + tv.shakeEnergy * 260;
        vx = Math.cos(driftAngle) * gentleSpeed;
        vy = Math.sin(driftAngle) * gentleSpeed;
        vz = 140 + tv.shakeEnergy * 180;
      }
    } else {
      x = clamp(sideSign * halfBoundX * (0.64 + rand() * 0.18) - spread * dieSize * 0.75, -halfBoundX, halfBoundX);
      y = clamp(halfBoundY * (0.64 + rand() * 0.18) + spread * dieSize * 0.45, -halfBoundY, halfBoundY);
      z = 100 + rand() * 54 + index * 14;

      const speedX = (halfBoundX * (3.9 + rand() * 1.25)) * -sideSign;
      const speedY = -(halfBoundY * (3.55 + rand() * 1.15));
      vx = speedX + spread * halfBoundX * 0.7;
      vy = speedY + (rand() - 0.5) * halfBoundY * 0.85;
      vz = 520 + rand() * 210;
    }

    const launchSpeed = Math.hypot(vx, vy);
    const spinBoost = clamp(launchSpeed / 1400, 0.55, 1.85);

    return {
      index,
      value,
      sides: options.sides,
      x,
      y,
      z,
      vx,
      vy,
      vz,
      rx: (rand() - 0.5) * Math.PI * 2,
      ry: (rand() - 0.5) * Math.PI * 2,
      rz: (rand() - 0.5) * Math.PI * 2,
      wx: (vy >= 0 ? 1 : -1) * (8.5 + rand() * 5.2) * spinBoost,
      wy: (vx >= 0 ? -1 : 1) * (9.2 + rand() * 5.5) * spinBoost,
      wz: (rand() - 0.5) * 9.5 * spinBoost,
      lastImpactMs: -200,
      samples: [],
    };
  });

  const impacts: TrayWallImpact[] = [];
  let impactCounter = 0;

  const pushImpact = (body: MutableBody, timeMs: number, edge: TrayImpactEdge, speed: number) => {
    if (edge !== "floor" && timeMs - body.lastImpactMs < 70) return;

    if (edge !== "floor") body.lastImpactMs = timeMs;
    const refSpeed = Math.max(480, Math.hypot(halfBoundX, halfBoundY) * 2.4);
    const strength = clamp(speed / refSpeed, 0.25, 1);

    impacts.push({
      id: `imp-${String(++impactCounter)}`,
      dieIndex: body.index,
      timeMs,
      edge,
      x: body.x,
      y: body.y,
      strength,
    });
  };

  const brakeStartMs = throwMs * 0.44;
  const floorRestStartMs = throwMs * 0.56;

  for (let step = 0; step <= totalSteps; step++) {
    const timeMs = step * stepMs;

    for (const body of bodies) {
      body.samples.push({
        x: body.x,
        y: body.y,
        z: step === totalSteps ? 0 : body.z,
        rx: body.rx,
        ry: body.ry,
        rz: body.rz,
      });
    }

    if (step === totalSteps) break;

    // Progressive rolling friction in the second half brings dice to a natural stop wherever they land.
    const brakeRatio = clamp((timeMs - brakeStartMs) / Math.max(1, throwMs - brakeStartMs), 0, 1);
    const floorRestitution = 0.54 * Math.max(0, 1 - clamp((timeMs - floorRestStartMs) / (throwMs * 0.28), 0, 1));
    const groundDrag = Math.exp(-(0.9 + 6.4 * brakeRatio * brakeRatio) * dt);
    const airDrag = Math.exp(-(0.32 + 1.8 * brakeRatio) * dt);

    for (const body of bodies) {
      body.x += body.vx * dt;
      body.y += body.vy * dt;
      body.vz -= gravity * dt;
      body.z += body.vz * dt;
      body.rx += body.wx * dt;
      body.ry += body.wy * dt;
      body.rz += body.wz * dt;

      const drag = body.z <= 2 ? groundDrag : airDrag;
      body.vx *= drag;
      body.vy *= drag;
      body.wx *= groundDrag;
      body.wy *= groundDrag;
      body.wz *= groundDrag;

      if (body.z <= 0) {
        body.z = 0;

        if (body.vz < -95 && floorRestitution > 0.05) {
          const hitSpeed = Math.abs(body.vz);
          body.vz = hitSpeed * floorRestitution;
          body.wx += -body.vy * 0.008;
          body.wy += body.vx * 0.008;
          pushImpact(body, timeMs, "floor", hitSpeed * 1.4);
        } else {
          body.vz = 0;
        }
      }

      if (body.x <= -halfBoundX) {
        body.x = -halfBoundX;
        const speed = Math.abs(body.vx);
        body.vx = speed * wallRestitution;
        body.vy += (rand() - 0.5) * 160 * (1 - brakeRatio * 0.7);
        body.wy = -body.wy * 0.7 + (rand() - 0.5) * 8;
        body.wz += (body.vy >= 0 ? 1 : -1) * 4.5;

        if (speed > 110) pushImpact(body, timeMs, "left", speed);
      } else if (body.x >= halfBoundX) {
        body.x = halfBoundX;
        const speed = Math.abs(body.vx);
        body.vx = -speed * wallRestitution;
        body.vy += (rand() - 0.5) * 160 * (1 - brakeRatio * 0.7);
        body.wy = -body.wy * 0.7 + (rand() - 0.5) * 8;
        body.wz -= (body.vy >= 0 ? 1 : -1) * 4.5;

        if (speed > 110) pushImpact(body, timeMs, "right", speed);
      }

      if (body.y <= -halfBoundY) {
        body.y = -halfBoundY;
        const speed = Math.abs(body.vy);
        body.vy = speed * wallRestitution;
        body.vx += (rand() - 0.5) * 160 * (1 - brakeRatio * 0.7);
        body.wx = -body.wx * 0.7 + (rand() - 0.5) * 8;
        body.wz += (body.vx >= 0 ? -1 : 1) * 4.5;

        if (speed > 110) pushImpact(body, timeMs, "top", speed);
      } else if (body.y >= halfBoundY) {
        body.y = halfBoundY;
        const speed = Math.abs(body.vy);
        body.vy = -speed * wallRestitution;
        body.vx += (rand() - 0.5) * 160 * (1 - brakeRatio * 0.7);
        body.wx = -body.wx * 0.7 + (rand() - 0.5) * 8;
        body.wz -= (body.vx >= 0 ? -1 : 1) * 4.5;

        if (speed > 110) pushImpact(body, timeMs, "bottom", speed);
      }
    }

    // Elastic die-to-die clack collision keeps multi-dice pools cleanly separated through rest.
    const minDist = dieSize * 1.08;

    for (let i = 0; i < bodies.length; i++) {
      for (let j = i + 1; j < bodies.length; j++) {
        const a = bodies[i];
        const b = bodies[j];
        const dx = b.x - a.x;
        const dy = b.y - a.y;
        const dz = Math.abs(b.z - a.z);
        const dist = Math.hypot(dx, dy);

        if (dist > 0.001 && dist < minDist && dz < dieSize * 0.85) {
          const nx = dx / dist;
          const ny = dy / dist;
          const overlap = (minDist - dist) * 0.5;
          a.x = clamp(a.x - nx * overlap, -halfBoundX, halfBoundX);
          a.y = clamp(a.y - ny * overlap, -halfBoundY, halfBoundY);
          b.x = clamp(b.x + nx * overlap, -halfBoundX, halfBoundX);
          b.y = clamp(b.y + ny * overlap, -halfBoundY, halfBoundY);

          const relVel = (b.vx - a.vx) * nx + (b.vy - a.vy) * ny;

          if (relVel < 0) {
            const impulse = -relVel * 0.85;
            a.vx -= impulse * nx;
            a.vy -= impulse * ny;
            b.vx += impulse * nx;
            b.vy += impulse * ny;
            a.wz += 3.2;
            b.wz -= 3.2;
          }
        }
      }
    }
  }

  const tracks: SimulatedDieTrack[] = bodies.map((body) => {
    const lockSample = body.samples[lockStep] ?? body.samples[body.samples.length - 1];
    const finalSample = body.samples[body.samples.length - 1];
    const travelX = finalSample.x - lockSample.x;
    const travelY = finalSample.y - lockSample.y;
    const travelLen = Math.hypot(travelX, travelY) || 1;

    return {
      index: body.index,
      value: body.value,
      sides: body.sides,
      finalX: finalSample.x,
      finalY: finalSample.y,
      lockSample,
      samples: body.samples,
      settleAxisX: -travelY / travelLen,
      settleAxisY: travelX / travelLen,
    };
  });

  return {
    viewportWidth: width,
    viewportHeight: height,
    dieSize,
    halfBoundX,
    halfBoundY,
    stepMs,
    lockMs,
    throwMs,
    tracks,
    impacts,
  };
}

function easeOutCubic(t: number): number {
  return 1 - (1 - t) ** 3;
}

/** Sample every die's smooth 3D pose at any elapsed timestamp during the throw. */
export function sampleRollTray(sim: RollTraySimulation, elapsedMs: number): readonly SampledDiePose[] {
  const clampedMs = clamp(elapsedMs, 0, sim.throwMs);
  const settleSpanMs = Math.max(1, sim.throwMs - sim.lockMs);
  const settled = clampedMs >= sim.throwMs;

  return sim.tracks.map((track) => {
    const exactStep = clampedMs / sim.stepMs;
    const i0 = Math.min(track.samples.length - 1, Math.floor(exactStep));
    const i1 = Math.min(track.samples.length - 1, i0 + 1);
    const frac = exactStep - i0;
    const a = track.samples[i0];
    const b = track.samples[i1];

    const x = a.x + (b.x - a.x) * frac;
    const y = a.y + (b.y - a.y) * frac;
    const z = settled ? 0 : a.z + (b.z - a.z) * frac;

    if (clampedMs <= sim.lockMs) {
      return {
        index: track.index,
        value: track.value,
        sides: track.sides,
        x,
        y,
        z,
        rx: a.rx + (b.rx - a.rx) * frac,
        ry: a.ry + (b.ry - a.ry) * frac,
        rz: a.rz + (b.rz - a.rz) * frac,
        lockRx: track.lockSample.rx,
        lockRy: track.lockSample.ry,
        lockRz: track.lockSample.rz,
        lockBlend: 0,
        settleRock: 0,
        settleAxisX: track.settleAxisX,
        settleAxisY: track.settleAxisY,
        settled: false,
      };
    }

    const u = clamp((clampedMs - sim.lockMs) / settleSpanMs, 0, 1);
    const lockBlend = easeOutCubic(u);
    const settleRock = settled ? 0 : Math.sin(u * Math.PI * 2.1) * (1 - u) ** 2.3 * 0.15;

    return {
      index: track.index,
      value: track.value,
      sides: track.sides,
      x,
      y,
      z,
      rx: track.lockSample.rx * (1 - lockBlend),
      ry: track.lockSample.ry * (1 - lockBlend),
      rz: track.lockSample.rz * (1 - lockBlend),
      lockRx: track.lockSample.rx,
      lockRy: track.lockSample.ry,
      lockRz: track.lockSample.rz,
      lockBlend,
      settleRock,
      settleAxisX: track.settleAxisX,
      settleAxisY: track.settleAxisY,
      settled,
    };
  });
}

function minClearanceFromDice(
  cx: number,
  cy: number,
  panelHalfW: number,
  panelHalfH: number,
  sim: RollTraySimulation,
): number {
  const halfW = sim.viewportWidth / 2;
  const halfH = sim.viewportHeight / 2;
  const dieRadius = sim.dieSize * 0.56;
  let worst = Number.POSITIVE_INFINITY;

  for (const track of sim.tracks) {
    const dx = halfW + track.finalX;
    const dy = halfH + track.finalY;
    const nearestX = clamp(dx, cx - panelHalfW, cx + panelHalfW);
    const nearestY = clamp(dy, cy - panelHalfH, cy + panelHalfH);
    const clearance = Math.hypot(dx - nearestX, dy - nearestY) - dieRadius;

    if (clearance < worst) worst = clearance;
  }

  return worst;
}

/** Pick an unobstructed viewport anchor for the hero score & verdict near center without covering settled dice. */
export function computeRevealAnchor(sim: RollTraySimulation): RevealAnchor {
  const w = sim.viewportWidth;
  const h = sim.viewportHeight;
  const panelHalfW = Math.min(156, w * 0.36);
  const panelHalfH = 84;
  const minX = panelHalfW + 24;
  const maxX = Math.max(minX, w - panelHalfW - 24);
  const minY = Math.max(128, panelHalfH + 74);
  const maxY = Math.max(minY, h - panelHalfH - 68);
  const centerX = w / 2;
  const centerY = clamp(h * 0.5, minY, maxY);

  if (sim.tracks.length === 0) return { x: centerX, y: centerY };

  const halfH = h / 2;
  const dieHalf = sim.dieSize * 0.58;
  let minDieTop = Number.POSITIVE_INFINITY;
  let maxDieBottom = Number.NEGATIVE_INFINITY;

  for (const track of sim.tracks) {
    const dy = halfH + track.finalY;
    minDieTop = Math.min(minDieTop, dy - dieHalf);
    maxDieBottom = Math.max(maxDieBottom, dy + dieHalf);
  }

  const candidates: readonly RevealAnchor[] = [
    { x: centerX, y: centerY },
    { x: centerX, y: clamp(maxDieBottom + panelHalfH + 20, minY, maxY) },
    { x: centerX, y: clamp(minDieTop - panelHalfH - 20, minY, maxY) },
    { x: clamp(w * 0.32, minX, maxX), y: centerY },
    { x: clamp(w * 0.68, minX, maxX), y: centerY },
  ];

  let best = candidates[0];
  let bestClearance = Number.NEGATIVE_INFINITY;

  for (const candidate of candidates) {
    const clearance = minClearanceFromDice(candidate.x, candidate.y, panelHalfW, panelHalfH, sim);

    if (clearance >= 14) return candidate;

    if (clearance > bestClearance) {
      bestClearance = clearance;
      best = candidate;
    }
  }

  return best;
}

/** Compute the FLIP initial transform that starts the flight card expanded at the reveal anchor before contracting into the feed slot. */
export function computeCollapseDelta(
  targetRect: ViewportRect,
  viewportWidth: number,
  viewportHeight: number,
  origin?: RevealAnchor,
): CollapseDelta {
  const safeW = Math.max(120, targetRect.width);
  const safeH = Math.max(52, targetRect.height);
  const stageScale = clamp(Math.min((viewportWidth * 0.62) / safeW, 1.26), 1.06, 1.26);
  const stageCenterX = origin ? origin.x : viewportWidth / 2;
  const stageCenterY = origin ? origin.y : viewportHeight * 0.5;
  const targetCenterX = targetRect.left + safeW / 2;
  const targetCenterY = targetRect.top + safeH / 2;

  return {
    fromX: stageCenterX - targetCenterX,
    fromY: stageCenterY - targetCenterY,
    fromScaleX: stageScale,
    fromScaleY: stageScale,
  };
}
