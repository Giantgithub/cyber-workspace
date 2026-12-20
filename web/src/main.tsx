import { createRoot } from "react-dom/client";
import { CyberWorkspace } from "./components/CyberWorkspace";
import "./shell.css";
import "./cyber-workspace.css";

createRoot(document.getElementById("root")!).render(<CyberWorkspace active />);
