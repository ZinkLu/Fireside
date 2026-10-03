import type { EventGraphEdge, EventGraphNode } from "@fireside/api-client";

export interface GraphPoint { x: number; y: number }
/** A null focus means overview; null event_id values on entity nodes are never a match. */
export function graphFocusId(nodes: EventGraphNode[], focus: string | null): string | null {
  return focus ? nodes.find((node) => node.id === focus || node.event_id === focus)?.id ?? null : null;
}

export interface ConnectedNode { id: string }
export interface ConnectedEdge { source: string; target: string }

/** Stable, cycle-safe BFS. Edges with missing endpoints never expand the graph. */
export function exploreGraph<N extends ConnectedNode, E extends ConnectedEdge>(
  nodes: N[], edges: E[], focus: string | null, hops: number, limit = 40,
): { nodes: N[]; edges: E[]; truncated: boolean } {
  const byId = new Map(nodes.map((node) => [node.id, node]));
  const validEdges = edges.filter((edge) => byId.has(edge.source) && byId.has(edge.target));
  const capacity = Math.max(1, Math.floor(limit));
  if (focus && !byId.has(focus)) return { nodes: [], edges: [], truncated: false };
  const distances = new Map<string, number>();
  if (focus) {
    const neighbors = new Map(nodes.map((node) => [node.id, new Set<string>()]));
    for (const edge of validEdges) {
      neighbors.get(edge.source)?.add(edge.target);
      neighbors.get(edge.target)?.add(edge.source);
    }
    const order = new Map(nodes.map((node, index) => [node.id, index]));
    const queue = [focus];
    distances.set(focus, 0);
    for (let cursor = 0; cursor < queue.length && distances.size <= capacity; cursor++) {
      const id = queue[cursor];
      const depth = distances.get(id) ?? 0;
      if (depth >= Math.max(0, Math.floor(hops))) continue;
      const next = [...(neighbors.get(id) ?? [])].sort((a, b) => (order.get(a) ?? 0) - (order.get(b) ?? 0));
      for (const neighbor of next) {
        if (distances.has(neighbor)) continue;
        distances.set(neighbor, depth + 1);
        queue.push(neighbor);
        if (distances.size > capacity) break;
      }
    }
  } else {
    for (const node of nodes) distances.set(node.id, 0);
  }
  const reachable = [...distances.keys()];
  const included = new Set(reachable.slice(0, capacity));
  return {
    nodes: nodes.filter((node) => included.has(node.id)),
    edges: validEdges.filter((edge) => included.has(edge.source) && included.has(edge.target)),
    truncated: reachable.length > capacity,
  };
}

/** Search/type/author filters are strict: hidden events cannot act as traversal bridges. */
export function filterEventGraph(nodes: EventGraphNode[], edges: EventGraphEdge[], eventIds: Set<string>) {
  const visibleEvents = new Set(nodes.filter((node) => node.kind === "event" && eventIds.has(node.event_id ?? node.id)).map((node) => node.id));
  const visibleEdges = edges.filter((edge) => !edge.event_id || eventIds.has(edge.event_id));
  const entities = new Set(visibleEdges.flatMap((edge) => edge.kind === "relation" && edge.event_id && eventIds.has(edge.event_id) ? [edge.source, edge.target] : visibleEvents.has(edge.target) ? [edge.source] : visibleEvents.has(edge.source) ? [edge.target] : []));
  const visibleNodes = nodes.filter((node) => visibleEvents.has(node.id) || node.kind === "entity" && entities.has(node.id));
  const ids = new Set(visibleNodes.map((node) => node.id));
  return { nodes: visibleNodes, edges: visibleEdges.filter((edge) => ids.has(edge.source) && ids.has(edge.target)) };
}

/** Ordered event cards and collision-free entity lanes; no force simulation or random seed. */
export function layoutEventGraph(nodes: EventGraphNode[], edges: EventGraphEdge[]) {
  const events = nodes.filter((node) => node.kind === "event").sort((a, b) => (a.depth ?? 0) - (b.depth ?? 0) || (a.seq ?? 0) - (b.seq ?? 0) || a.id.localeCompare(b.id));
  const positions = new Map<string, GraphPoint>();
  const eventColumns = Math.min(3, Math.max(1, events.length));
  events.forEach((node, index) => positions.set(node.id, { x: 124 + (index % eventColumns) * 226, y: 124 + Math.floor(index / eventColumns) * 142 }));
  const eventRows = Math.max(1, Math.ceil(events.length / eventColumns));
  const entityY = 130 + eventRows * 142;
  const entities = nodes.filter((node) => node.kind === "entity").sort((a, b) => {
    const anchor = (id: string) => {
      const xs = edges.filter((edge) => edge.source === id || edge.target === id).map((edge) => positions.get(edge.source === id ? edge.target : edge.source)?.x).filter((x): x is number => x !== undefined);
      return xs.length ? xs.reduce((sum, x) => sum + x, 0) / xs.length : 0;
    };
    return anchor(a.id) - anchor(b.id) || a.id.localeCompare(b.id);
  });
  const entityColumns = Math.min(4, Math.max(1, entities.length));
  const width = Math.max(600, eventColumns * 226 + 22, entityColumns * 172 + 48);
  entities.forEach((node, index) => positions.set(node.id, { x: width / 2 + ((index % entityColumns) - (Math.min(entityColumns, entities.length - Math.floor(index / entityColumns) * entityColumns) - 1) / 2) * 172, y: entityY + Math.floor(index / entityColumns) * 96 }));
  return { positions, width, height: Math.max(400, entityY + Math.max(0, Math.ceil(entities.length / entityColumns) - 1) * 96 + 78), entityY };
}

export function graphEdgePath(edge: EventGraphEdge, a: GraphPoint, b: GraphPoint, sourceKind: EventGraphNode["kind"], targetKind: EventGraphNode["kind"]): string {
  if (edge.source === edge.target) return `M ${String(a.x - 14)} ${String(a.y - 23)} C ${String(a.x - 70)} ${String(a.y - 92)}, ${String(a.x + 70)} ${String(a.y - 92)}, ${String(a.x + 14)} ${String(a.y - 23)}`;
  if (sourceKind === "event" && targetKind === "event") {
    if (Math.abs(a.y - b.y) < 10) return `M ${String(a.x + 94)} ${String(a.y)} L ${String(b.x - 96)} ${String(b.y)}`;
    return `M ${String(a.x)} ${String(a.y + 43)} C ${String(a.x)} ${String(a.y + 84)}, ${String(b.x)} ${String(b.y - 83)}, ${String(b.x)} ${String(b.y - 44)}`;
  }
  if (sourceKind === "entity" && targetKind === "entity") {
    const top = Math.min(a.y, b.y) - 62;
    return `M ${String(a.x)} ${String(a.y - 23)} C ${String(a.x)} ${String(top)}, ${String(b.x)} ${String(top)}, ${String(b.x)} ${String(b.y - 24)}`;
  }
  const aOffset = a.y < b.y ? (sourceKind === "event" ? 43 : 23) : -(sourceKind === "event" ? 43 : 23);
  const bOffset = b.y < a.y ? (targetKind === "event" ? 44 : 24) : -(targetKind === "event" ? 44 : 24);
  return `M ${String(a.x)} ${String(a.y + aOffset)} C ${String(a.x)} ${String((a.y + b.y) / 2)}, ${String(b.x)} ${String((a.y + b.y) / 2)}, ${String(b.x)} ${String(b.y + bOffset)}`;
}
