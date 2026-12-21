// Progressive enhancement. Keep filters off the 3D canvas and nested controls.
(() => {
  const motion = matchMedia("(prefers-reduced-motion: reduce)");
  const clear = matchMedia("(prefers-reduced-transparency: reduce)");
  const pane = {
    bevel: 46, thickness: 96, slope: 2.5, blur: .45, dispersion: .9,
    shade: .16, rim: 2.35, edgeW: 6, sat: 1, edge: .34, light: 55,
    smooth: 1, materialize: 0, settle: 160, self: false,
  };
  const controls = { ...pane, bevel: 14, thickness: 34, edgeW: 3, dispersion: .35 };
  const active = [];
  const stop = () => active.splice(0).forEach(w => w.stop());
  function sync() {
    stop();
    const engine = window.Hyalite;
    if (motion.matches || clear.matches || navigator.connection?.saveData || !engine?.supported()) return;
    try {
      active.push(engine.watch(document.body,
        ".cw-sandbox-bar, .cw-stats-card, .cw-drawer, .cw-queues-panel, .cw-events-card, .panel", pane));
      active.push(engine.watch(document.body,
        ".cw-3d-hud-controls, .cw-3d-hud-hint, .cw-segmented, .cw-ctrl-btn:not(.cw-messages)", controls));
    } catch {
      stop();
    }
  }
  motion.addEventListener?.("change",sync);
  clear.addEventListener?.("change",sync);
  window.addEventListener("pagehide",stop);
  window.addEventListener("pageshow",sync);
})();
