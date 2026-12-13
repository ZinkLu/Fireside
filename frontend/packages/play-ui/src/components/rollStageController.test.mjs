import assert from "node:assert/strict";
import test from "node:test";
import { RollStageController } from "./rollStageController.ts";

const viewport = { width: 800, height: 600 };
const entry = { id: "roll-1", roll: { formula: "2d6", dice: [4, 6], value: 10 } };

test("auto throws replay the same trajectory and skip to the recorded result", () => {
  const props = { entry, onComplete() {} };
  const first = new RollStageController(props, false, viewport);
  const second = new RollStageController(props, false, viewport);
  first.tick(123);
  second.tick(123);
  assert.deepEqual(first.getSnapshot().poses, second.getSnapshot().poses);
  assert.equal(first.getSnapshot().phase, "rolling");
  let transitions = 0;
  const unsubscribe = first.subscribe(() => { transitions++; });
  first.advance(200);
  assert.equal(first.getSnapshot().phase, "revealed");
  assert.deepEqual(first.initialSpecs.map(die => die.value), entry.roll.dice);
  unsubscribe();
  first.advance(201);
  assert.equal(first.getSnapshot().phase, "settling");
  assert.equal(first.getSnapshot().flightPlan.targetRect, null);
  assert.equal(transitions, 1);
});

test("a wrist release submits once and waits for its authoritative roll", () => {
  let commits = 0;
  const grab = { id: "manual", formula: "2d6", startX: 30, startY: 50 };
  const props = { grab, entry: null, onCommitGrab: () => { commits++; }, onComplete() {} };
  const stage = new RollStageController(props, true, viewport);
  assert.equal(stage.getSnapshot().phase, "grabbed");
  stage.move(70, 60, 10);
  stage.tick(10);
  stage.release(140, 90, 50);
  stage.release(150, 100, 60);
  assert.equal(commits, 1);
  stage.tick(5000);
  stage.advance(5001);
  assert.equal(stage.getSnapshot().phase, "rolling");
  stage.update({ ...props, entry }, true);
  stage.advance(200);
  assert.equal(stage.getSnapshot().phase, "rolling");
  stage.tick(5010);
  assert.equal(stage.getSnapshot().phase, "revealed");
});

test("mount owns keyboard focus, animation frames and exactly one completion", async t => {
  class Element {
    isConnected = true;
    focus() { document.activeElement = this; }
    closest() { return null; }
  }

  const previous = new Element();
  const win = Object.assign(new EventTarget(), { clearTimeout, setTimeout });
  const frames = new Map();
  let nextFrame = 0;

  const globals = {
    window: win, document: { activeElement: previous }, HTMLElement: Element,
    requestAnimationFrame(callback) { frames.set(++nextFrame, callback);

 return nextFrame; },
    cancelAnimationFrame(id) { frames.delete(id); },
  };

  for (const [name, value] of Object.entries(globals)) {
    const descriptor = Object.getOwnPropertyDescriptor(globalThis, name);
    Object.defineProperty(globalThis, name, { value, configurable: true });
    t.after(() => { if (descriptor) Object.defineProperty(globalThis, name, descriptor); else delete globalThis[name]; });
  }

  let completions = 0;
  const stage = new RollStageController({ entry, onComplete: () => { completions++; } }, true, viewport);
  assert.equal(stage.getSnapshot().phase, "revealed");
  const surface = new Element();
  const dispose = stage.mount(surface, new Element());
  assert.equal(document.activeElement, surface);
  stage.advance();
  assert.equal(stage.getSnapshot().phase, "settling");
  const escape = Object.assign(new Event("keydown", { cancelable: true }), { key: "Escape" });
  win.dispatchEvent(escape);
  win.dispatchEvent(escape);
  dispose();
  assert.equal(completions, 1);
  assert.equal(frames.size, 0);
  assert.equal(document.activeElement, previous);
  await new Promise(resolve => setImmediate(resolve));
});
