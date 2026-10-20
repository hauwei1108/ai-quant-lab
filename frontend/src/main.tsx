import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import App from "./app";
import { initSettings } from "./settings";

// The theme is applied before the first render; CSP forbids an inline script.
initSettings();
createRoot(document.getElementById("root")!).render(<StrictMode><App /></StrictMode>);
