/** Small outline symbols for the workspace shell. Paths use a common 24-unit grid. */
const paths = {
  team: "M2 20v-2a5 5 0 0 1 5-5h4a5 5 0 0 1 5 5v2M13 7a4 4 0 1 1-8 0 4 4 0 1 1 8 0M17 4q5 3 0 6m2 4q3 1 3 6",
  external: "M6 18 18 6M7 6h11v11",
  desk: "M4 8 12 3l8 5-8 5z M4 12l8 5 8-5 M4 16l8 5 8-5",
  rail: "M5 4h14a2 2 0 0 1 2 2v12a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2V6a2 2 0 0 1 2-2z M9 4v16",
  chat: "M6 18l-3 3V6a3 3 0 0 1 3-3h12a3 3 0 0 1 3 3v9a3 3 0 0 1-3 3z",
  search: "M17 10a7 7 0 1 1-14 0 7 7 0 1 1 14 0z M15 15l6 6",
  new: "M12 4H5a2 2 0 0 0-2 2v13a2 2 0 0 0 2 2h13a2 2 0 0 0 2-2v-7 M19 2l3 3-11 11-4 1 1-4z",
  activity: "M2 12h5l3-8 4 16 3-8h5",
  memory: "M4 5a2 2 0 0 1 2-2h13v18H6a2 2 0 0 1-2-2z M4 19a2 2 0 0 1 2-2h13 M8 8h7 M8 11h4",
  models: "M3 7l9-5 9 5v10l-9 5-9-5z M3 7l9 5 9-5 M12 12v10",
  settings: "M3 6h8m5 0h5 M3 12h3m5 0h10 M3 18h10m5 0h3 M16 6a2.5 2.5 0 1 0-5 0 2.5 2.5 0 1 0 5 0 M11 12a2.5 2.5 0 1 0-5 0 2.5 2.5 0 1 0 5 0 M18 18a2.5 2.5 0 1 0-5 0 2.5 2.5 0 1 0 5 0",
  windows: "M3 4h18v16H3z M3 9h18 M10 9v11",
  compare: "M3 5h18v14H3z M9 5v14m6 0V5",
  stream: "M4 6h16M4 12h16M4 18h10",
  check: "M4 12l5 5L20 6",
  send: "M12 20V4m-7 7 7-7 7 7",
  arrow: "M4 12h16m-6-6 6 6-6 6",
  back: "M10 5 3 11l7 6 M3 11h11a7 7 0 0 1 7 7v1",
  reset: "M5 5l14 14M19 5 5 19",
  copy: "M10 9h9a2 2 0 0 1 2 2v8a2 2 0 0 1-2 2h-9a2 2 0 0 1-2-2v-8a2 2 0 0 1 2-2z M4 16a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2h9a2 2 0 0 1 2 2",
  trash: "M3 6h18M9 6V3h6v3M5 6l1 15h12l1-15 M10 10v7m4-7v7",
  code: "M7 7l-5 5 5 5 M17 7l5 5-5 5 M14 4l-4 16",
  plan: "M4 5l1.5 2L9 3m3 3h8M4 12l1.5 2L9 10m3 3h8M4 19l1.5 2L9 17m3 3h8",
  terminal: "M4 6l6 6-6 6m9 0h7",
  folder: "M3 5h7l2 3h9v11H3z",
  seymour: "M1.5 12Q12-4 22.5 12 12 28 1.5 12z M15.5 12a3.5 3.5 0 1 1-7 0 3.5 3.5 0 0 1 7 0",
  claude: "M12 2v20 M2 12h20 M7 3.34l10 17.32 M3.34 7l17.32 10 M3.34 17 20.66 7 M7 20.66 17 3.34",
  codex: "M3 7l9-5 9 5v10l-9 5-9-5z M8 9l3 3-3 3m5 0h3",
  trajectory: "M5 4v16 M10 6h10 M10 12h7 M10 18h10",
  research: "M17 10a7 7 0 1 1-14 0 7 7 0 1 1 14 0z M15 15l6 6 M7 10h6m-3-3v6",
  primary: "M2 12h5l3-8 4 16 3-8h5",
  gallery: "M3 4h18v16H3z M3 16l5-5 4 4 3-3 6 6 M17 8a1 1 0 1 1-2 0 1 1 0 0 1 2 0",
  soul: "M12 21 4 13C-3 6 7 0 12 7c5-7 15-1 8 6z",
};
export type SymbolName = keyof typeof paths;

export function symbol(name: SymbolName) {
  const ns = "http://www.w3.org/2000/svg";
  const svg = document.createElementNS(ns, "svg");
  svg.setAttribute("viewBox", "0 0 24 24");
  svg.setAttribute("aria-hidden", "true");
  svg.setAttribute("class", "symbol");
  svg.setAttribute("stroke", "currentColor");
  svg.setAttribute("stroke-width", "1.7");
  svg.setAttribute("stroke-linecap", "round");
  svg.setAttribute("stroke-linejoin", "round");
  svg.setAttribute("fill", "none");
  const path = document.createElementNS(ns, "path");
  path.setAttribute("d", paths[name]);
  svg.append(path);
  return svg;
}
