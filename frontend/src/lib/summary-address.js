// The address of the election summary: which election, and what is chosen in
// its parts (issues #231, #234). A link opens the same view, and Back and a
// reload return to it. An unknown value is nobody's choice: the part that
// reads it falls back to its default.
import { VIEW_PATHS } from "./routes.js";

const SUMMARY_PATH = VIEW_PATHS.aggBtn;
//: In the order they are written.
const SUMMARY_KEYS = ["rinkimai", "zemelapis", "rodyti", "turas", "savivaldybe", "sarasas"];

//: "?rinkimai=2024-seimo&sarasas=lsdp" -> { rinkimai, sarasas }.
function readSummary(search) {
  const params = new URLSearchParams(search);
  return Object.fromEntries(SUMMARY_KEYS.map(key => [key, params.get(key)]).filter(([, value]) => value));
}

function summaryPath(choices) {
  const params = new URLSearchParams(SUMMARY_KEYS.filter(key => choices[key]).map(key => [key, choices[key]]));
  return params.size ? `${SUMMARY_PATH}?${params}` : SUMMARY_PATH;
}

export { SUMMARY_PATH, readSummary, summaryPath };
