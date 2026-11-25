const stack: HTMLElement[] = [];
const boundaries: HTMLElement[] = [];
const inertBefore = new Map<HTMLElement, boolean>();
let overflowBefore = "";

function syncBackground() {
  const top = boundaries.at(-1) ?? stack.at(-1);

  if (!top) {
    for (const [element, inert] of inertBefore) element.inert = inert;
    inertBefore.clear();
    document.body.style.overflow = overflowBefore;

    return;
  }

  document.body.style.overflow = "hidden";

  for (const element of document.body.children) {
    if (!(element instanceof HTMLElement) || element.tagName === "SCRIPT" || element.tagName === "STYLE") continue;

    if (!inertBefore.has(element)) inertBefore.set(element, element.inert);
    element.inert = !element.contains(top);
  }
}

/** A boundary suspends existing dialogs without removing their state or stack order. */
export function registerModalLayer(element: HTMLElement, boundary = false): () => void {
  if (!stack.length && !boundaries.length) overflowBefore = document.body.style.overflow;
  const layers = boundary ? boundaries : stack;
  layers.push(element);
  syncBackground();

  return () => {
    const index = layers.indexOf(element);

    if (index >= 0) layers.splice(index, 1);
    syncBackground();
  };
}

export function isTopModalLayer(element: HTMLElement | null): boolean {
  return element !== null && (boundaries.at(-1) ?? stack.at(-1)) === element;
}
