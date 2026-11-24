import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import "@fireside/ui/styles.css";
import "../fonts.css";
import "../workbench.css";
import "../app.css";
import { applyFontSelection, readFontSelection } from "../fontChoices";
import { PagesApp } from "./PagesApp";

// Use the font selected in the component preview.
const fonts = readFontSelection();
applyFontSelection(fonts);
if (fonts.chinese.deferred === true || fonts.english.deferred === true) void import("../bilingual-fonts.css");

const root = document.getElementById("root");
if (!root) throw new Error("missing #root element");

createRoot(root).render(
  <StrictMode>
    <PagesApp />
  </StrictMode>,
);
