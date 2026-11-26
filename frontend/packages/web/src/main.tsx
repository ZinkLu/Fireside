import { StrictMode } from "react";
import { createRoot } from "react-dom/client";

import "@fireside/ui/src/styles/system.css";
import "./app/shell.css";
import "./app/hearth.css";
import "./app/gap-t.css";

import { App } from "./app/App";
import { initReadingPrefs } from "./shared/readingPrefs";

initReadingPrefs();

const rootEl = document.getElementById("root");

if (!rootEl) throw new Error("missing #root element");

createRoot(rootEl).render(
  <StrictMode>
    <App />
  </StrictMode>,
);
