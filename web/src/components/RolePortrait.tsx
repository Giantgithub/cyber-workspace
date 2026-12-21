import { phase, phases, type Process } from "../projects";

// A small, stable 2D portrait. One drawing per role, one marker per process.
export function RolePortrait({ identity, threads }: { identity: string; threads: Process[] }) {
  const hash = Array.from(identity).reduce((n, c) => (n * 31 + (c.codePointAt(0) || 0)) >>> 0, 7);
  const variant =
    identity === "tool:codex"
      ? 0
      : identity === "tool:antigravity"
        ? 1
        : identity === "tool:claude"
          ? 2
          : identity === "tool:runner"
            ? 3
            : 4 + (hash % 4);
  const hair = ["#332a29", "#252938", "#563c2c", "#262834", "#3a302b", "#473834", "#25242a", "#593b2d"][
    variant
  ];
  const skin = ["#edc39d", "#d89870", "#f1c3a6", "#bf8669", "#eab998"][hash % 5];
  const shirt = ["#556d9f", "#357f78", "#b66c48", "#50505b", "#79719c", "#4b8983", "#576b80", "#a38350"][
    variant
  ];
  const state = phases.find((k) => threads.some((p) => phase(p) === k)) || "paused";
  const active = state === "running" || state === "wait";
  const glasses = [1, 4, 6].includes(variant);
  const phones = variant === 0 || variant === 5;
  return (
    <svg viewBox="0 0 120 94" className={"pv-avatar pv-" + state} aria-hidden="true">
      <ellipse cx="60" cy="85" rx="44" ry="6" fill="#191919" opacity=".06" />
      <path d="M34 70V45q0-10 10-10h31q11 0 11 10v25" fill="#e2e3e6" />
      <path d="M38 70V45q0-7 7-7h30q7 0 7 7v25" fill="#cbcdd2" />
      {variant === 1 && <circle fill={hair} cx="75" cy="15" r="10" />}
      {variant === 5 && <rect x="37" y="17" width="46" height="40" rx="14" fill={hair} />}
      <path d="M33 72q3-24 19-26h16q17 3 19 26" fill={shirt} />
      <path d="M48 47l12 16 12-16" fill="white" opacity=".8" />
      <rect x="54" y="40" width="12" height="13" rx="6" fill={skin} />
      <g className="pv-face">
        <rect x="39" y="9" width="42" height="35" rx="16" fill={hair} />
        <rect x="37" y="28" width="46" height="11" rx="5" fill={skin} />
        <rect x="42" y="14" width="36" height="35" rx="15" fill={skin} />
        <path
          fill={hair}
          d={
            variant % 2
              ? "M40 30C35 2 83 0 80 29L73 20Q59 26 46 20L42 32Z"
              : "M40 29Q37 18 42 13Q43 9 41 6Q48 10 55 7Q82 0 80 28Q72 26 70 18Q61 26 45 24L42 33Z"
          }
        />
        {variant === 2 && <path d="M38 24Q39 3 59 3Q80 3 82 24Z" fill="#b25b36" />}
        {variant === 2 && <rect x="37" y="17" width="46" height="8" rx="4" fill="#df8354" />}
        {variant === 7 && (
          <path d="M37 23Q42 1 62 4Q83 5 81 24ZM45 24Q65 18 91 22Q90 28 45 24" fill={shirt} />
        )}
        {glasses && (
          <g stroke="#303138" strokeWidth="1.7" fill="#ffffff3b">
            <rect x="45" y="27" width="13" height="10" rx="4" />
            <rect x="62" y="27" width="13" height="10" rx="4" />
            <path d="M58 30h4" />
          </g>
        )}
        <g fill="none" stroke="#302727" strokeWidth="2.4" strokeLinecap="round">
          <path d={active ? "M52 31v2m16-2v2" : "M50 33h4m12 0h4"} />
          <path d="M57.5 40q2.5 2 5 0" strokeWidth="1.35" />
        </g>
        {phones && (
          <g fill="#282931">
            <path d="M37 31Q34 4 60 4Q86 4 83 31" fill="none" stroke="#282931" strokeWidth="4" />
            <rect x="34" y="25" width="8" height="16" rx="4" />
            <rect x="78" y="25" width="8" height="16" rx="4" />
          </g>
        )}
      </g>
      <path fill="#c9cbd0" d="M16 75h88v5l-7 4H23l-7-4Z" />
      <path fill="#f7f7f8" stroke="#d8dade" strokeWidth=".75" d="M28 62h64l12 14q0 3-5 3H21q-5 0-5-3Z" />
      <g fill={skin}>
        <ellipse cx="36" cy="67" rx="7" ry="4" />
        <ellipse cx="84" cy="67" rx="7" ry="4" />
      </g>
      {active ? (
        <g>
          <path fill="#41444d" d="M37 54q0-3 3-3h40q3 0 3 3l-4 19H41Z" />
          <circle cx="60" cy="62" r="3" fill="white" />
          <rect x="37" y="72" width="46" height="3" rx="1.5" fill="#9498a1" />
        </g>
      ) : (
        <g>
          <rect x="39" y="65" width="42" height="9" rx="2" fill="#a4a7af" />
          <path d="M41 66h37" stroke="#d9dbe2" strokeWidth="2" />
        </g>
      )}
      <circle cx="91" cy="70" r="3" className="pv-led" />
      {state === "sleep" && (
        <g transform="translate(85 4)">
          <circle cx="11" cy="11" r="11" fill="#795aaf" />
          <path fill="white" d="M12 4a7 7 0 1 0 6 10A7 7 0 0 1 12 4" />
        </g>
      )}
      {state === "wait" && (
        <g transform="translate(84 2)">
          <path d="M1 12Q0 1 13 1Q25 1 25 12Q25 23 12 23L5 27L6 21Q1 19 1 12" fill="#2674d6" />
          <path d="M13 7v6m0 4v.1" stroke="white" strokeWidth="3" strokeLinecap="round" />
        </g>
      )}
    </svg>
  );
}
