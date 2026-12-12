/** Vite must serve the CRDT module next to its WASM asset during development. */
export const editorOptimizeDeps = { exclude: ["#loro", "loro-crdt", "loro-crdt/browser"] };
