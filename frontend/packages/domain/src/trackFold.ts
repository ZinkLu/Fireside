export interface FoldNode { id: string; col: number; row: number; isKeyAct: boolean; isDraft: boolean; isTip: boolean; fold?: { ids: string[]; expanded: boolean } }
/** Collapse only uninterrupted non-key runs; every fork, draft and tip remains a named node. */
export function foldTrackNodes<T extends FoldNode>(nodes: T[], edges: { from: string; to: string; isForkEdge: boolean }[], expanded: ReadonlySet<string> = new Set(), focus?: string) {
  const alias = new Map<string, string>();
  const hidden = new Set<string>();
  const folded = new Map<string, { ids: string[]; expanded: boolean }>();
  for (const col of new Set(nodes.map((node) => node.col))) {
    const column = nodes.filter((node) => node.col === col).sort((a, b) => a.row - b.row);
    let sequence: T[] = [];
    const finish = () => {
      if (sequence.length >= 3) {
        const ids = sequence.map((node) => node.id), first = ids[0];
        const open = expanded.has(first) || Boolean(focus && ids.includes(focus));
        folded.set(first, { ids, expanded: open });
        if (!open) for (const id of ids.slice(1)) { hidden.add(id); alias.set(id, first); }
      }
      sequence = [];
    };
    for (const node of column) {
      if (node.isKeyAct || node.isDraft || node.isTip) { finish(); continue; }
      const previous = sequence.at(-1);
      if (previous && !edges.some((edge) => edge.from === previous.id && edge.to === node.id)) finish();
      sequence.push(node);
    }
    finish();
  }
  const visible = nodes.filter((node) => !hidden.has(node.id));
  const rows = [...new Set(visible.map((node) => node.row))].sort((a, b) => a - b);
  const next = visible.map((node) => ({ ...node, row: rows.indexOf(node.row) + 1, ...(folded.has(node.id) ? { fold: folded.get(node.id) } : {}) }));
  const seen = new Set<string>();
  const nextEdges = edges.flatMap((edge) => {
    const from = alias.get(edge.from) ?? edge.from, to = alias.get(edge.to) ?? edge.to, key = `${from}:${to}`;
    if (from === to || seen.has(key)) return [];
    seen.add(key); return [{ ...edge, from, to }];
  });
  return { nodes: next, edges: nextEdges, rowCount: rows.length };
}
export function adjacentTrackNode(nodes: readonly FoldNode[], currentId: string, key: string) {
  const current = nodes.find((node) => node.id === currentId);
  if (!current) return undefined;
  const vertical = key === "ArrowUp" || key === "ArrowDown";
  const direction = key === "ArrowUp" || key === "ArrowLeft" ? -1 : 1;
  return nodes.filter((node) => node.id !== currentId && (vertical ? node.col === current.col && (node.row - current.row) * direction > 0 : (node.col - current.col) * direction > 0))
    .sort((a, b) => vertical ? Math.abs(a.row - current.row) - Math.abs(b.row - current.row) : Math.abs(a.col - current.col) - Math.abs(b.col - current.col) || Math.abs(a.row - current.row) - Math.abs(b.row - current.row))[0]?.id;
}
