import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import "@fireside/ui/styles.css";
import "../fonts.css";
import "./directory.css";
import { applyFontSelection, readFontSelection } from "../fontChoices";
import { Directory } from "./Directory";

applyFontSelection(readFontSelection());

const root = document.getElementById("root");
if (!root) throw new Error("missing #root element");

createRoot(root).render(
  <StrictMode>
    <Directory />
  </StrictMode>,
);
