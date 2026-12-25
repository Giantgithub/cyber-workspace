import { english, selectLanguage } from "./locale";
import { createRoot } from "react-dom/client";
import { CyberWorkspace } from "./components/CyberWorkspace";
import "./shell.css";
import "./cyber-workspace.css";
import "./glass.css";
import "./projects.css";
import "./timeline.css";

const root = createRoot(document.getElementById("root")!);
function render(language: string) {
  selectLanguage(language);
  root.render(<CyberWorkspace active key={language} onLanguage={render} />);
}
let initial = "en";
try {initial = localStorage.getItem("cw-language") || "en";} catch { /* private mode */ }
render(initial);
window.addEventListener("storage", e => {
  if (e.key === "cw-language" && e.newValue !== (english ? "en" : "zh")) render(e.newValue ?? "zh");
});
