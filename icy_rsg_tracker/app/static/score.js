// How a run's score was worked out (#score/<run_id>): the performance model's equation, the run's
// numbers bucket by bucket (each bucket's values beside its rank cutoffs), and each bucket's own
// equation with every variable and its value for this run.
import * as fmt from "./fmt.js";
import { $, getJSON, h, latestOnly, state } from "./common.js";
import { cutoffHead, cutoffRows, rankLabel, rankWithCutoffs } from "./ranks.js";

const fetchRun = latestOnly((id) =>
  getJSON(`/api/run?${new URLSearchParams({ instance: state.instance, run_id: id })}`));

/** Seconds, signed: "+564.7 s", "−12.3 s". */
export const signedSeconds = fmt.signedSeconds;
const secs = (s) => (s == null ? "–" : `${s.toFixed(1)} s`);
const num = (x, digits = 0) => (x == null ? "–" : (Math.round(x * 10 ** digits) / 10 ** digits).toLocaleString("en-US"));
const blocks = (x) => (x == null ? "unknown" : `${num(x)} blocks`);

// ---- Equation pieces ----
const v = (sym, sub, sup) => h("span", { class: "m-var" }, sym, sup != null ? h("sup", {}, sup) : null,
  sub != null ? h("sub", {}, sub) : null);
const op = (text) => h("span", { class: "m-op" }, text);
const frac = (top, bottom) => h("span", { class: "m-frac" }, h("span", { class: "m-num" }, top), h("span", { class: "m-den" }, bottom));
const sum = (lower, upper) => h("span", { class: "m-sum" }, h("span", { class: "m-lim" }, upper ?? ""),
  h("span", { class: "m-sigma" }, "Σ"), h("span", { class: "m-lim" }, lower));
const paren = (open, ...inner) => [h("span", { class: "m-paren" }, open), ...inner,
  h("span", { class: "m-paren" }, { "(": ")", "[": "]" }[open])];
const eq = (...parts) => h("div", { class: "m-eq", role: "math" }, parts);
const bar = (sym, sub) => h("span", { class: "m-var" }, h("span", { class: "m-bar" }, sym), h("sub", {}, sub));

export const scorePage = {
  id: "score",
  tab: "runs",
  usesWindow: () => false,
  init() {},
  async load(route) {
    const d = await fetchRun(route.runId);
    if (!d) return null;
    draw(d, route.runId);
    return "";
  },
};

function draw(d, runId) {
  const run = d.run;
  const name = run.world_number == null ? run.world_name : `World #${run.world_number}`;
  const back = $("score-back");
  back.href = `#run/${encodeURIComponent(runId)}`;
  back.textContent = `← ${name}`;
  $("score-title").textContent = `How ${name}'s score is worked out`;
  const sc = d.score;
  if (!sc) {
    $("score-body").replaceChildren(h("section", { class: "card spaced" },
      h("p", {}, "This run has no score. ", d.unscored_reason ?? "")));
    return;
  }
  // Each card gets its own copy: an element can only be in one place on the page.
  $("score-body").replaceChildren(
    summaryCard(sc), equationCard(), bucketsCard(sc, bucketDefs(sc)), subEquationsCard(sc, bucketDefs(sc)),
    allowancesCard(sc), creditsCard());
}

const UNRANKED = "Not ranked: varies little with skill-level";

function summaryCard(sc) {
  return h("section", { class: "card spaced" },
    h("div", { class: "score-hero" },
      h("div", {}, h("div", { class: "label" }, "Score"), h("div", { class: "score-value" }, signedSeconds(sc.score))),
      h("div", {}, h("div", { class: "label" }, "Rank"),
        h("div", { class: "score-value" }, rankWithCutoffs(sc, "rank-icon-big"))),
      h("p", { class: "sub" },
        `A top player would have achieved an RTA of ${fmt.timeTenths(sc.buckets.reduce((t, b) => t + b.expected, 0) * 1000)}.`)));
}

/** The lost-time cutoffs for each rank in one part of the run (shown under its rows). */
function partCutoffs(part) {
  if (!part) return h("p", { class: "sub" }, `${UNRANKED}.`);
  const together = part.buckets.length > 1 ? ` (buckets ${part.buckets.join("–")} together)` : "";
  const end = part.part === "End" ? " The End is ranked on its whole RTA, not capped." : "";
  return h("div", { class: "part-cutoffs" },
    h("p", { class: "sub" }, `${part.name}${together}: the most each tier would take on this seed.${end}`),
    h("table", { class: "data-table score-table rank-cutoffs" },
      cutoffHead(["Rank", "× top player", "RTA at most", "Lost at most"]),
      h("tbody", {}, cutoffRows(part.cutoffs, part.rank,
        (c) => [`${c.ratio.toFixed(2)}×`, secs(c.rta), signedSeconds(c.lost)]))));
}

function equationCard() {
  const i = "i";
  const expected = [
    v("W", i), op("·"), v("f", i), op("+"), sum(h("span", {}, "k")), v("γ", "i,k"), v("x", "k"),
  ];
  return h("section", { class: "card spaced" },
    h("h2", {}, "The equation"),
    eq(v("S"), op("="), sum(h("span", {}, "i = 1"), "10"), ...paren("(", v("t", i), op("−"), tStar(i))),
    eq(tStar(i), op("="), ...expected),
    h("p", { class: "sub" }, "The score adds up, over the ten buckets, the run's RTA ", v("t", i),
      " minus the RTA ", tStar(i), " a top player is expected to take on this seed with this run's resources: their median ", v("W", i),
      " on an average seed, times the seed difficulty ", v("f", i), " (1 on an average seed), plus an allowance ",
      v("γ", "i,k"), " for each resource shortage ", v("x", "k"), ". Each bucket's own equation is below."));
}

// ---- Each bucket's equation and variables ----

const tStar = (i) => v("T", i, "*");
const allowanceSum = (i) => [op("+"), sum(h("span", {}, "k")), v("γ", `${i},k`), v("x", "k")];

// A stables layout's gaps as said on the page: "gold left" -> "Left good gap", and so on.
const GAPS = { left: "Left good gap", right: "Right good gap", both: "Left & Right good gaps", neither: "No good gaps" };
const cap = (w) => w[0].toUpperCase() + w.slice(1);
const layoutText = (type, layout) => {
  if (type === "bridge") {  // "triple / single": left and right, from the bridge
    const [left, right] = layout.split(" / ");
    return right ? `Left ${cap(left)}, Right ${cap(right)}` : layout;
  }
  return layout.replace(/gold (left|right|both|neither)$/, (_, g) => GAPS[g]);
};

/** {i: {eq: [equation elements], vars: [[symbol, meaning, this run]]}} for buckets 1-10. */
function bucketDefs(sc) {
  const x = sc.inputs, c = sc.constants;
  const B = Object.fromEntries(sc.buckets.map((b) => [b.bucket, b]));
  const fit = (k) => c.fits[k];
  const terrain = (k) => {
    const t = x.terrain[k];
    return t.open == null ? "unknown (×1)" : `${t.open}% open, ${t.level}: ×${t.g}`;
  };
  const gMeaning = (route) => `Terrain along ${route}: how open the nether is (% of blocks from y 30 to 90 that aren't solid, in the chunks crossed). Below ${c.terrain_cutoffs[0]}% poor (×${c.terrain.poor} on the RTA per block), below ${c.terrain_cutoffs[1]}% average (×${c.terrain.average}), else good (×${c.terrain.good})`;
  const time = (i, meaning) => [v("t", i), meaning ?? "RTA the run spent in this bucket", secs(B[i].t)];
  const top = (i, meaning) => [v("W", i), meaning ?? "A top player's median RTA here on an average seed", secs(B[i].W)];
  const diff = (i) => [v("f", i), "Seed difficulty (1 = an average seed)", B[i].f.toFixed(2)];
  const allowances = (i) => sc.shortages.filter((s) => s.gamma[i]).map((s) =>
    [[v("γ", `${i},k`), " ", v("x", "k")], s.name,
     s.x ? `${num(s.x, 1)} × ${s.gamma[i]} s = ${(s.x * s.gamma[i]).toFixed(1)} s` : "none", { allowance: true, had: !!s.x }]);
  const result = (i) => [
    [tStar(i), "Expected: what a top player would take on this seed with this run's resources", secs(B[i].expected)],
    [[v("t", i), op("−"), tStar(i)], "Lost (positive: slower than a top player)", signedSeconds(B[i].lost)],
  ];
  const withF = (i, ...f) => [eq(tStar(i), op("="), v("W", i), op("·"), v("f", i), ...allowanceSum(i)), eq(v("f", i), op("="), ...f)];
  const plain = (i) => [eq(tStar(i), op("="), v("W", i), ...allowanceSum(i))];
  const fitFrac = (k, d, g) => frac([v("α", k), op("+"), v("β", k), v(...d), ...(g ? [v("g", k)] : [])], [v("α", k), op("+"), v("β", k), bar(...d)]);
  const fitRows = (k, label) => {
    const [a, b, dbar] = fit(k);
    return [[[v("α", k), ", ", v("β", k)], `${label}: fixed RTA and RTA per block (fitted on MCSR Ranked)`, `${a} s, ${b} s/block`],
            [bar("d", k), "The distance on an average seed (the middle of the assumed range)", blocks(dbar)]];
  };
  const ow = (i, d, meaning) => {
    const travel = x.ow_travel;
    const range = travel ? travel[i + 1] : null;
    const dbar = range == null ? null : range / 2;
    const ocean = x.structure === "shipwreck" || x.structure === "buried_treasure";
    const how = i === 1 ? (ocean ? "half swimming, half sprint jumping (the mean of the two speeds)" : "sprint jumping")
      : (ocean ? "by boat" : "sprint jumping");
    return {
      eq: travel ? withF(i, frac([v("W", i), op("+"), v("β", i), ...paren("(", v("d", i), op("−"), bar("d", i))], [v("W", i)]))
        : plain(i),
      vars: [
        time(i),
        [v("W", i), "A top player's median RTA here on an average seed of the run's seed type (its last overworld structure)",
          `${x.structure_name[0].toUpperCase()}${x.structure_name.slice(1)}, ${secs(B[i].W)}`],
        [v("d", i), meaning, blocks(d)],
        ...(travel ? [[bar("d", i), "The distance on an average seed of this type (the middle of the seed filter's range)", dbar == null ? "–" : blocks(dbar)],
                      [v("β", i), `Overworld travel: ${how}`, `${travel[i - 1].toFixed(4)} s/block (${(1 / travel[i - 1]).toFixed(2)} blocks/s)`],
                      diff(i)]
          : [["", "Structureless: no seed difficulty here", "f = 1"]]),
        ...allowances(i), ...result(i),
      ],
    };
  };
  const [a8, b8, d8bar] = fit("8");
  const fewer = x.multi_cycle;
  return {
    1: ow(1, x.d1, "Straight-line distance from spawn to the seed-type structure"),
    2: ow(2, x.d2, "Straight-line distance from leaving that structure to the nether portal"),
    3: {
      eq: withF(3, fitFrac("3", ["d", "3"], true)),
      vars: [time(3), top(3), [v("d", "3"), "Straight-line distance from the nether portal to structure 1 (the first of the bastion and the fortress)", blocks(x.d3)],
        ...fitRows("3", "Bucket 3"), [v("g", "3"), `${gMeaning("the portal to structure 1")}; a lava ocean counts as closed`, terrain("3")],
        diff(3), ...allowances(3), ...result(3)],
    },
    4: {
      eq: plain(4),
      vars: [time(4),
        [v("W", "4"), "A top player's time in the bastion with the predicted ideal route (by bastion type, layout, enter)",
          x.bastion.name ? `${x.bastion.name}: ${num(x.bastion.time, 1)} s`
            : x.bastion.type ? `${x.bastion.type} (route unknown): ${num(x.bastion.time, 1)} s` : `unknown: ${num(x.bastion.time, 1)} s`],
        ["Bastion", "The first bastion entered and its layout", x.bastion.type ? `${x.bastion.type}${x.bastion.layout ? `: ${layoutText(x.bastion.type, x.bastion.layout)}` : ""}` : "unknown"],
        ["Iron pickaxe", "An iron (or better) pickaxe before the nether", x.iron_pick == null ? "unknown" : x.iron_pick ? "Yes" : "No"],
        ...allowances(4), ...result(4)],
    },
    5: {
      eq: withF(5, fitFrac("5", ["d", "5"], true)),
      vars: [time(5), top(5), [v("d", "5"), "Straight-line distance from leaving structure 1 to structure 2 (the bastion and the fortress, in the order they were done)", blocks(x.d5)],
        ...fitRows("5", "Bucket 5"), [v("g", "5"), `${gMeaning("structure 1 to structure 2")}; fortress first, a lava ocean counts as closed`, terrain("5")],
        diff(5), ["Fire resistance", "Fire resistance potions obtained", x.fire_res == null ? "unknown" : num(x.fire_res)],
        [v("p"), `Most ender pearls held at once. A top player needs ${num(x.pearls_needed, 1)} on this seed: ${c.eye_pearls} for the eyes, ${c.zero_cycle_pearls} for a zero cycle, and ${num(x.travel_pearls, 1)} for travel (1 per ${num(c.travel_blocks_per_pearl, 1)} nether blocks of the ${num(x.travel_blocks)} travelled between structures, home and to the stronghold)`,
          x.pearls == null ? "unknown" : `${num(x.pearls)}${x.travel_short ? ` (${num(x.travel_short, 1)} short for travel)` : ""}`],
        ...allowances(5), ...result(5)],
    },
    6: { eq: plain(6), vars: [time(6), top(6), ...allowances(6), ...result(6)] },
    7: {
      eq: [...withF(7, frac([v("W", "7"), op("+"), v("L")], [v("W", "7")])),
        eq(v("L"), op("="), v("β", null, "blaze"), ...paren("[", "max(0, ", v("k"), op("−"), v("k", "0"), ")", op("−"), "max(0, 2", v("r"), op("−"), v("k", "0"), ")"))],
      vars: [time(7), top(7, "A top player's median RTA getting the rods and building the blind portal by the fortress (no distance: the way to the stronghold is bucket 8)"),
        [[v("k"), ", ", v("r")], "Blazes killed and blaze rods obtained", x.kills == null ? "unknown" : `${num(x.kills)} blazes, ${num(x.rods)} rods`],
        [v("k", "0"), "Stray blazes, killed around the fortress at no extra RTA", `${c.strays}`],
        [v("β", null, "blaze"), "RTA per blaze killed at a spawner (4 per 25 s cycle)", `${c.blaze_s} s`],
        [v("L"), "Drop luck: spawner blazes killed beyond 2 per rod, in seconds (positive = unlucky)", x.luck == null ? "unknown" : signedSeconds(x.luck)],
        diff(7),
        [v("d", "home"), `The way back to the home portal from the last blaze kill, when there's no blind portal (under ${c.blind_portal_obsidian} obsidian leaving the bastion and no diamond pickaxe)`,
          x.home == null ? "unknown" : `${blocks(x.home)}; ${x.obsidian_at_bastion_exit == null ? "obsidian unknown" : `${num(x.obsidian_at_bastion_exit)} obsidian`}, ${x.diamond_pickaxe ? "a diamond pickaxe" : "no diamond pickaxe"}${x.no_blind_portal ? " (a shortage)" : ""}`],
        [v("g", "home"), gMeaning("the way home"), terrain("home")],
        ...allowances(7), ...result(7)],
    },
    8: {
      eq: withF(8, frac([v("α", "8"), op("+"), v("β", "8"), v("d", "8"), v("g", "8")], [v("α", "8"), op("+"), v("β", "8"), bar("d", "8")])),
      vars: [time(8), top(8),
        [v("d", "8"), x.no_blind_portal
          ? "Nether straight-line distance from the home portal to the stronghold (no blind portal: the blind is at the home portal)"
          : "Nether straight-line distance from structure 2 to the stronghold (n: overworld blocks ÷ 8; from the fortress, or from leaving the bastion when the fortress came first)",
          blocks(x.d8)],
        [bar("d", "8"), "The median on Ranked seeds (simulated from the seed filter and the first stronghold ring)", blocks(d8bar)],
        [[v("α", "8"), ", ", v("β", "8")], "Fixed RTA and RTA per nether block (fitted on MCSR Ranked per overworld block, × 8)", `${a8} s, ${b8} s/block`],
        ["Fire resistance", "Fire resistance potions obtained", x.fire_res == null ? "unknown" : num(x.fire_res)],
        [v("g", "8"), gMeaning("the blind portal to the stronghold portal (none if they're the same portal)"), terrain("8")],
        diff(8), ...allowances(8), ...result(8)],
    },
    9: { eq: plain(9), vars: [time(9), top(9), ...allowances(9), ...result(9)] },
    10: {
      eq: [eq(v("t", "10"), op("="), h("span", { class: "m-cases" },
          h("span", {}, "min(", v("t", "End"), ", ", v("C"), ")", h("span", { class: "m-note" }, "E ≥ 3, one cycle hit")),
          h("span", {}, v("t", "End"), h("span", { class: "m-note" }, "E ≥ 3, one cycle missed")),
          h("span", {}, "min(", v("t", "End"), ", ", v("M", "E"), ")", op("+"), "max(0, ", v("t", "End"), op("−"), v("P", "E"), ")",
            h("span", { class: "m-note" }, "E ≤ 2")))),
        eq(tStar(10), op("="), h("span", { class: "m-cases" },
          h("span", {}, "min(", v("C"), ", ", v("W", "10"), ...allowanceSum(10), op("+"), v("ζ"), ...paren("(", v("C"), op("−"), v("W", "10")), ")",
            h("span", { class: "m-note" }, "E ≥ 3")),
          h("span", {}, v("M", "E"), h("span", { class: "m-note" }, "E ≤ 2")))),
        eq(v("ζ"), op("="), "0 if ", v("p", "End"), " ≥ 3; 0.75 if ", v("p", "End"), " = 2; 1 if ", v("p", "End"), " ≤ 1")],
      vars: [
        [v("t", "End"), "RTA in the End: the run's final RTA minus the RTA to End enter", secs(x.end_time)],
        [v("t", "10"), "The End as counted: capped when the one cycle killed the dragon, the bad luck past the median free with more perches", secs(B[10].t)],
        [v("E"), "Beds and respawn anchors usable at End enter, held or craftable (3 or 4 is a shortage; 2 or fewer means more perches)", x.explosives == null ? "unknown" : num(x.explosives)],
        ["One cycle hit", "The dragon died within 30 s of the first bed or anchor blown up in the End", x.one_cycle_hit == null ? "unknown (counted as hit)" : x.one_cycle_hit ? "Yes" : "No"],
        [v("C"), "End cap when the one cycle is hit: a zero cycle not done by then counts as a one cycle", `${c.C} s`],
        [v("W", "10"), "A top player's median End with 5 or more explosives (3 or 4 add the explosives allowance)", fewer ? "– (2 or fewer)" : secs(B[10].W)],
        [[v("M", "E"), ", ", v("P", "E")], "With 2 or fewer explosives: a top player's median End and its 90th percentile (2: two cycle; each explosive fewer adds a perch, 1:19)",
          fewer ? `${secs(fewer.median)}, ${secs(fewer.p90)}` : "– (3 or more explosives)"],
        [v("p", "End"), "Ender pearls and leftover eyes of ender held at End enter (a zero cycle needs 3)", x.end_pearls == null ? "unknown" : num(x.end_pearls)],
        [v("ζ"), "Chance a pearl shortage rules out a zero cycle", `${x.zeta}`],
        ...allowances(10), ...result(10)],
    },
  };
}

/** A bucket's variables as a small table (symbol and this run; the meaning on hover). Only the
 *  shortages the run had are listed. */
function valuesTable(def) {
  const rows = def.vars.filter(([, , , kind]) => !kind?.allowance || kind.had);
  const had = rows.some(([, , , kind]) => kind?.allowance);
  if (!had && def.vars.some(([, , , kind]) => kind?.allowance)) {
    rows.splice(rows.length - 2, 0, [[v("γ", "i,k"), " ", v("x", "k")], "Resource shortages this run had in this bucket", "none"]);
  }
  return h("table", { class: "data-table vars-table bucket-values" },
    h("tbody", {}, rows.map(([sym, meaning, value]) =>
      h("tr", { title: meaning }, h("td", { class: "sym" }, sym), h("td", {}, value)))));
}

function varsTable(def) {
  return h("div", { class: "table-scroll" }, h("table", { class: "data-table vars-table" },
    h("thead", {}, h("tr", {}, ["Symbol", "Meaning", "This run"].map((t) => h("th", { scope: "col" }, t)))),
    h("tbody", {}, def.vars.map(([sym, meaning, value]) =>
      h("tr", {}, h("td", { class: "sym" }, sym), h("td", {}, meaning), h("td", {}, value))))));
}

function subEquationsCard(sc, defs) {
  return h("section", { class: "card spaced" },
    h("h2", {}, "Each bucket's equation"),
    h("p", { class: "sub" }, "How each bucket's expected RTA ", tStar("i"), " is worked out, and every value it uses for this run. ",
      "Distances are straight lines in blocks; the allowances are in the table after this one."),
    sc.buckets.map((b) => h("div", { class: "bucket-equation" },
      h("h3", {}, `Bucket ${b.bucket}: ${b.name}`),
      defs[b.bucket].eq,
      varsTable(defs[b.bucket]))));
}

function bucketsCard(sc, defs) {
  // Each part's rank, in its first bucket's row, spanning the part's buckets.
  const rankCell = (bucket) => {
    if (sc.unranked_buckets.includes(bucket)) {
      return h("td", { class: "muted", title: UNRANKED }, "Not ranked");
    }
    const part = sc.parts.find((p) => p.buckets.includes(bucket));
    if (!part || part.buckets[0] !== bucket) return null;  // spanned from the row above
    return h("td", { rowspan: String(part.buckets.length), class: "rank-cell",
                     title: `${part.name}: ${part.ratio.toFixed(2)}× a top player's time` }, rankLabel(part.rank));
  };
  // Clicking a bucket's row shows its part's cutoffs and its buckets' values, under the part's last row.
  const partOf = (bucket) => sc.parts.find((p) => p.buckets.includes(bucket)) ?? null;
  const details = new Map();  // part (or unranked bucket) -> its cutoffs row
  const detailFor = (bucket) => {
    const part = partOf(bucket);
    const key = part ? part.part : `b${bucket}`;
    if (!details.has(key)) {
      const numbers = part ? part.buckets : [bucket];
      const values = h("div", { class: "bucket-values-list" }, numbers.map((n) => h("div", {},
        h("p", { class: "sub" }, `Bucket ${n}: this run's values (hover for what each one is)`), valuesTable(defs[n]))));
      details.set(key, h("tr", { class: "cutoffs-row", hidden: "" },
        h("td", { colspan: "9" }, h("div", { class: "bucket-detail" }, partCutoffs(part), values))));
    }
    return details.get(key);
  };
  const toggle = (bucket) => {
    const detail = detailFor(bucket);
    detail.hidden = !detail.hidden;
    const part = partOf(bucket);
    for (const tr of body.querySelectorAll("tr[data-bucket]")) {
      const b = Number(tr.dataset.bucket);
      if (part ? part.buckets.includes(b) : b === bucket) tr.setAttribute("aria-expanded", String(!detail.hidden));
    }
  };
  const rows = sc.buckets.map((b) => h("tr", {
    class: "clickable", tabindex: "0", "data-bucket": String(b.bucket), "aria-expanded": "false",
    title: "Show each rank's cutoff for this part, and its values",
    onclick: () => toggle(b.bucket),
    onkeydown: (e) => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); toggle(b.bucket); } },
  },
    h("td", {}, h("span", { class: "expand-mark", "aria-hidden": "true" }), `${b.bucket}`), h("td", {}, b.name),
    h("td", { class: "num" }, secs(b.t)),
    h("td", { class: "num" }, secs(b.W)),
    h("td", { class: "num" }, b.f.toFixed(2)),
    h("td", { class: "num" }, b.allowance ? `+${b.allowance.toFixed(1)} s` : "–"),
    h("td", { class: "num" }, secs(b.expected)),
    h("td", { class: `num strong ${b.lost > 0 ? "behind" : "ahead"}` }, signedSeconds(b.lost)),
    rankCell(b.bucket)));
  const body = h("tbody", {}, sc.buckets.flatMap((b, k) => {
    const part = partOf(b.bucket);
    const last = !part || part.buckets[part.buckets.length - 1] === b.bucket;
    return last ? [rows[k], detailFor(b.bucket)] : [rows[k]];
  }));
  const terms = sc.buckets.map((b) => `(${b.t.toFixed(1)} − ${b.expected.toFixed(1)})`).join(" + ");
  return h("section", { class: "card spaced" },
    h("h2", {}, "This run, bucket by bucket"),
    h("p", { class: "sub" }, "Expected = top-player RTA × seed difficulty + allowances. Lost = the run's RTA − expected. ",
      "Rank: the best MCSR Ranked tier whose runs this part matches or beats (as fast as a player at the bottom of the tier) (its RTA ÷ the expected RTA; the End uncapped, against the End expected with the run's explosives and pearls). ",
      "Buckets 1–2, 4–5 and 7–8 are ranked together; buckets 3 and 6 aren't ranked, since they vary little with skill-level. ",
      "Click a bucket to see each rank's cutoff for its part, and the values its expected RTA comes from."),
    h("div", { class: "table-scroll" }, h("table", { class: "data-table score-table" },
      h("thead", {}, h("tr", {}, ["#", "Bucket", "RTA tᵢ", "Top player Wᵢ", "Difficulty fᵢ", "Allowances", "Expected T*ᵢ", "Lost tᵢ − T*ᵢ", "Rank"]
        .map((t, k) => h("th", { scope: "col", class: k > 1 && k < 8 ? "num" : "" }, t)))),
      body,
      h("tfoot", {}, h("tr", {}, h("td", {}), h("td", { class: "strong" }, "Score S"),
        h("td", { colspan: "5" }), h("td", { class: "num strong" }, signedSeconds(sc.score)),
        h("td", { class: "strong" }, rankLabel(sc.rank)))))),
    h("p", { class: "sub score-sum" }, "S = ", terms, ` = ${signedSeconds(sc.score)}`));
}

function allowancesCard(sc) {
  const buckets = [4, 5, 6, 7, 8, 9, 10];
  return h("section", { class: "card spaced" },
    h("h2", {}, "Resource allowances"),
    h("p", { class: "sub" }, "Seconds a top player is allowed in each bucket for each shortage (γ), and how much of each shortage this run had (x). The pearl row is per pearl short (10 s, split between the buckets by how far each travels on this seed) and the home portal one per nether block back to it; the zero cycle term ζ is separate."),
    h("div", { class: "table-scroll" }, h("table", { class: "data-table score-table" },
      h("thead", {}, h("tr", {}, h("th", { scope: "col" }, "Shortage"), h("th", { scope: "col", class: "num" }, "This run x"),
        ...buckets.map((b) => h("th", { scope: "col", class: "num" }, `Bucket ${b}`)))),
      h("tbody", {}, sc.shortages.map((s) => h("tr", { class: s.x ? "" : "muted" },
        h("td", {}, s.name), h("td", { class: "num strong" }, num(s.x)),
        ...buckets.map((b) => h("td", { class: "num" }, s.gamma[b] ? `${s.gamma[b]} s` : "–"))))))));
}

function creditsCard() {
  const link = (href, text) => h("a", { href, target: "_blank", rel: "noopener" }, text);
  return h("section", { class: "card spaced" },
    h("h2", {}, "Where the numbers come from"),
    h("ul", { class: "credits" },
      h("li", {}, h("strong", {}, "Top-player times and seed difficulty: "),
        "the ", link("https://mcsrranked.com", "MCSR Ranked"), " public API. The 30 highest-rated players, 20 recent ranked matches each (4 per overworld seed type), with older matches and players ranked 31–70 held out to test the model."),
      h("li", {}, h("strong", {}, "Structureless overworld: "),
        "Couriway's 100K no-reset tracker. His nether entries on structure seeds set how far behind top players they are, which gives a top player's structureless RTA (2:59)."),
      h("li", {}, h("strong", {}, "Ranks: "),
        "590 completed ", link("https://mcsrranked.com", "MCSR Ranked"), " matches from the end of season 11: 10 per overworld seed type for each tier from Iron I to Netherite, ",
        "won by a player in the middle of the tier. A tier is a multiple of a top player's time (overall and for each part), fitted against Elo with a smooth curve and read at the bottom of each tier (so a run as good as anywhere in a tier ranks as it), ",
        "so a longer seed gives every tier a longer time, not a fixed number of seconds more. ",
        "Tiers below Emerald don't get buried treasure seeds: those are their shipwreck runs with the overworld 0.82× as long (buried treasure ÷ shipwreck from Emerald up). ",
        "Top 30 level is the top-player sample itself; below Iron I is Coal."),
      h("li", {}, h("strong", {}, "End fight times: "),
        "T_Wagz's End fight time analysis: the two cycle and full bow distributions, for runs with 2 explosives or fewer.")),
    h("p", { class: "sub" }, "Resource allowances, bastion RTA, blaze cycles and distance ranges are estimates set by hand."));
}
