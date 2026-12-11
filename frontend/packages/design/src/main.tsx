import "@fireside/ui/layers.css";
import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import "@fireside/ui/styles.css";
import "@fireside/play-ui/styles.css";
import "./gallery.css";
import { GalleryApp } from "./GalleryApp";

const root = document.getElementById("root");

if (!root) throw new Error("missing #root element");

createRoot(root).render(
  <StrictMode>
    <GalleryApp />
  </StrictMode>,
);
