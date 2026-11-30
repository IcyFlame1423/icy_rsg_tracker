"""The run performance model: how many seconds a completed run lost against a top player on
the same seed.

    S = sum over buckets i of (t_i - T*_i)
    T*_i = W_i * f_i + sum over shortages k of gamma_ik * x_k   (+ zeta * (C - W_10) for the End)

The End (bucket 10) depends on the explosives (beds, anchors) at End enter, E:
- E >= 3: a zero cycle (E >= 5) or one cycle is expected. If the one cycle killed the dragon, the
  End time is capped at C (a bad perch isn't punished); if it missed, the whole End time counts.
- E <= 2: a two cycle (or more perches), whose top-player median M is expected; the time between
  M and the 90th percentile P is free (bad luck), and time past P counts again (a failed cycle):
  t_10 = min(t, M) + max(0, t - P).

0 is a run by a top player executed as well as they can (their median time in every bucket); a
typical top-player finish scores about +25 s. The coefficients were fitted on MCSR Ranked: the 30
top players by Elo, 20 recent matches each (4 per overworld seed type), see the model document.
Every value is in seconds (distances in blocks).
"""

from .timefmt import parse_time

# ---- Fitted and assumed coefficients ----

C = 90.0  # End cap: a zero cycle not done by then counts as a one cycle (if the one cycle is hit)
# With 2 explosives or fewer, more perches: (median, 90th percentile) of a top player's End fight.
# 2: a two cycle (T_Wagz's End fight time analysis: 3:20 median, 4:31 at the 90th percentile).
# 1 and 0: each further perch takes 1:19 longer, the two cycle's median over a full bow's (2:01).
MULTI_CYCLE = {2: (200.0, 271.0), 1: (279.0, 350.0), 0: (358.0, 429.0)}

# W_1 (spawn to leaving the last overworld structure) and W_2 (the rest of the time to nether
# enter: the Ranked median nether enter minus W_1), by the last overworld structure's type.
# W_1 from when the top players looted the structure (their first time, Ranked timelines):
# - buried treasure: Acquire Hardware (an iron ingot from the chest), median 16.4 s, plus 0.3 s
#   to close the chest (the median gap on the tracker's own buried treasure runs);
# - shipwreck: Acquire Hardware at the first chest, median 16.3 s, plus 7.5 s for the second
#   chest: getting to it, 1 s to loot it and swimming out (the median on the tracker's own
#   underwater shipwrecks with two chests, no blocks broken and no map chest);
# - ruined portal: Ice Bucket Challenge (obsidian from the chest), median 8.5 s, leaving out the
#   matches where it came after 60 s (obsidian from the bastion instead: none from 36 to 89 s);
# - desert temple: 31.05 s inside (entering to leaving, the average of 4 playoff runs) plus 8 s
#   to walk there (40 blocks, the average within 5 chunks, at 0.20 s per block);
# - village: assumed.
OVERWORLD = {
    "village": (105.0, 25.6),
    "shipwreck": (23.8, 91.3),
    "desert_pyramid": (39.0, 69.6),
    "ruined_portal": (8.5, 53.3),
    "buried_treasure": (16.7, 80.2),
    # Structureless (no structure of the five looted): iron mined in a cave and smelted. Not in
    # MCSR Ranked; estimated from Couriway's 100K no-reset runs (no deaths, final time within
    # the Tukey fences): his nether entry is a near-constant ~197 s behind top players' on the
    # four structure types he plays, so his structureless median (6:16) less that gap: 2:59
    # (95% interval 2:53-3:06).
    "": (0.0, 179.0),
}
STRUCTURE_NAMES = {"village": "village", "shipwreck": "shipwreck", "desert_pyramid": "desert temple",
                   "ruined_portal": "ruined portal", "buried_treasure": "buried treasure",
                   "": "no structure (structureless)"}
# W_4 (the bastion) is by route (BASTION_TIMES, below); this one, the mean of the four types', is
# for a run whose bastion isn't known.
W = {3: 31.6, 4: 113.31, 5: 26.0, 6: 17.1, 7: 55.0, 8: 92.7, 9: 26.5, 10: 51.7}

# Seed difficulty f = (alpha + beta d) / (alpha + beta d_bar), from quantile fits on Ranked.
FITS = {  # bucket: (alpha, beta per block, average distance d_bar)
    # Structure 1 and 2 are the bastion and the fortress in the order they were done (the bastion
    # first on Ranked, where these were fitted).
    3: (3.85, 0.2564, 112.0),     # nether enter to structure 1; d = portal to it, 0-224 blocks
    5: (0.0, 0.2031, 128.0),      # structure 1 to structure 2; d = between them, 0-256 blocks
    # Bucket 7 (first rod to blind) has no distance: it's getting the rods and building the blind
    # portal by the fortress; the travel to the stronghold is bucket 8. Only the drop luck L
    # changes it: f_7 = (W_7 + L) / W_7.
    # Blind to stronghold; d = n, structure 2 to the stronghold in nether blocks (from the home
    # portal without a blind portal), times the terrain between the blind and stronghold portals.
    # Fitted per overworld block (0.06953 s; median 1345 blocks) on distances simulated for Ranked
    # seeds: bastion within 10 chunks of 0,0 in the nether, fortress within 16 chunks of the
    # bastion, and the nearest of the first ring's 3 strongholds (1280-2816 blocks from 0,0, 120
    # degrees apart): 5-95% 445-2059 overworld blocks. Here in nether blocks (x 8 and / 8).
    8: (6.34, 0.55624, 168.125),
}
# Terrain along buckets 3, 5 and 8's routes and the way home (terrain.py: % of the chunks' blocks from y 30 to 90
# that are open). Levels set from 20 blind travels rated by hand, which the cutoffs match 17/20;
# the multipliers on the time per block from fitting those runs' travel times (each 10 points
# more open: about 8% faster per block; uncertain, so rounded), the same for every route.
TERRAIN_CUTOFFS = (30.0, 50.0)       # below 30% open: poor; below 50%: average; else good
TERRAIN = {"good": 0.9, "average": 1.1, "poor": 1.25}


def terrain_level(open_percent):
    if open_percent is None:
        return None
    return "poor" if open_percent < TERRAIN_CUTOFFS[0] else "average" if open_percent < TERRAIN_CUTOFFS[1] else "good"


# The overworld: distance doesn't come out of a fit (looting and finding lava swamp it), so the
# time per block is a travel speed, and W_1 and W_2 the intercepts: f_i = (W_i + beta_i (d_i -
# d_bar_i)) / W_i. Speeds in blocks per second:
SPRINT_JUMP = 7.127
SWIM = 2.2
BOAT = 8.0
# (beta_1, beta_2 in s per block; spawn -> structure range, structure -> portal range), the ranges
# from MCSR Ranked's seed filter (distances assumed evenly spread over them). On land, sprint
# jumping both ways; on ocean seeds, to the structure half swimming, half sprint jumping (the mean
# of the two speeds), and to the lava by boat.
LAND = (1 / SPRINT_JUMP, 1 / SPRINT_JUMP)
OCEAN = (1 / ((SWIM + SPRINT_JUMP) / 2), 1 / BOAT)
OVERWORLD_TRAVEL = {
    "village": (*LAND, 112.0, 96.0),          # within 7 chunks; lava pools near (taken as 96 blocks)
    "desert_pyramid": (*LAND, 80.0, 96.0),    # within 5 chunks; lava pools near
    "ruined_portal": (*LAND, 48.0, None),     # within 3 chunks; the portal is the structure
    "shipwreck": (*OCEAN, 64.0, 160.0),       # within 4 chunks; magma ravines within 10 chunks
    "buried_treasure": (*OCEAN, 80.0, 160.0),  # within 5 chunks; magma ravines within 10 chunks
}
BLAZE_S = 6.25   # per blaze killed at a spawner (4 blazes per 25 s cycle)
STRAYS = 3       # the first blazes are strays around the fortress, at no extra time

# Resource allowances gamma (seconds) by bucket.
# Fire resistance: the nether travel without it (structure 1 to 2, and to the stronghold).
ONE_FIRE_RES = {8: 10.0}
NO_FIRE_RES = {5: 20.0, 8: 10.0}
FEW_EXPLOSIVES = {10: 50.0}          # fewer than 5 usable at End enter
EXPLOSIVES_NEEDED = 5
# Ender pearls a top player needs: 12 for the eyes that fill the portal, 3 for a zero cycle, and
# one per TRAVEL_BLOCKS_PER_PEARL nether blocks of travel: structure 1 to 2 (d_5), the way home
# without a blind portal, and to the stronghold (d_8). The rate is set so an average seed (d_5 128,
# d_8 168) needs 6, as assumed before (21 in all). Each travel pearl short costs TRAVEL_PEARL_S,
# split between those buckets by how far each one travels.
EYE_PEARLS = 12
ZERO_CYCLE_PEARLS = 3
TRAVEL_PEARL_S = 10.0
TRAVEL_BLOCKS_PER_PEARL = (FITS[5][2] + FITS[8][2]) / 6
NO_IRON_PICK = {4: 19.8}             # fitted: ruined portal bastions, which give no iron pick
# The blind takes two portals (20 obsidian): one by the fortress to measure the stronghold in the
# overworld, and a second at its nether coordinates, after travelling there through the nether.
# Under 20 obsidian leaving the bastion and no diamond pickaxe, a top player instead goes back to
# the home portal to measure, so that only the second portal has to be built:
# - bucket 7 (to the blind) gets the way from the last blaze kill to the home portal, per nether
#   block (times the route's terrain factor), at bucket 5's nether travel speed (fire resistance);
# - bucket 8's nether travel is from the home portal to the stronghold, not from structure 2.
# Counted even if the runner built a blind portal anyway: a top player is assumed to go home.
BLIND_PORTAL_OBSIDIAN = 20
HOME_TRAVEL = {7: FITS[5][1]}

BUCKET_NAMES = {
    1: "Spawn to last overworld structure", 2: "Last structure to nether enter",
    3: "Nether enter to Structure 1", 4: "Bastion", 5: "Structure 1 to Structure 2", 6: "Fortress to first rod",
    7: "First rod to blind", 8: "Blind to stronghold", 9: "Stronghold to End", 10: "End",
}

# ---- Ranks: which MCSR Ranked tier a run (or a part of it) is as good as ----
# From 590 completed Ranked matches (end of season 11): 10 per overworld seed type for each tier
# from Iron I to Netherite, won by a player whose Elo before the match was in the middle of the
# tier (its center +- 20% of its width; Netherite 2000-2200). Buried treasure below Emerald (those
# tiers don't get the seeds) is their shipwreck runs with the overworld 0.82x as long (buried
# treasure / shipwreck on Emerald and up). Each run scored like the top players (an average seed).
# Every level is a ratio, time / a top player's time, so a tier's time scales with the seed: a
# longer distance costs a slower player more. Each tier's median ratio is fitted with a logistic
# curve in Elo (R2 0.93-0.99) and read at the tier's lower Elo edge (Iron I 600, Gold I 900, Emerald I
# 1200, Diamond I 1500, Diamond II 1650, Diamond III 1800, Netherite 2000), so a run ranks as a tier
# anywhere from its lower edge up: the whole tier, its middle +- half its width. (Read at the middle,
# a tier was its upper half and the lower half of the tier above.)
# - total: the finish (the End capped, as in the score) / the top players' total;
# - total and 4+5: with each match's bastion as a top player's for its type (BASTION_TYPE_TIMES:
#   Ranked gives the type, not the layout), so that a run's bastion can be its route's time;
# - the parts (see RANK_PARTS); the End uncapped (Ranked has no explosive counts), against W_10.
#   A run's End is ranked against what a top player is expected to take with its explosives and
#   pearls instead (bucket 10's expected: W_10, C with a forced one cycle, or the multi-cycle median).
# Top 30 is the top-player sample's own medians. Below Iron I is Coal (its runs vary too much).
# (tier, {"total" or part: time / top-player time}), worst first.
RANKS = [
    ("Iron I", {"total": 2.828, "1+2": 2.168, "4+5": 2.51, "7+8": 2.679, "9": 5.629, "End": 2.797}),
    ("Iron II", {"total": 2.545, "1+2": 2.017, "4+5": 2.313, "7+8": 2.417, "9": 4.77, "End": 2.788}),
    ("Iron III", {"total": 2.306, "1+2": 1.882, "4+5": 2.129, "7+8": 2.194, "9": 4.065, "End": 2.768}),
    ("Gold I", {"total": 2.102, "1+2": 1.76, "4+5": 1.96, "7+8": 2.005, "9": 3.487, "End": 2.728}),
    ("Gold II", {"total": 1.93, "1+2": 1.652, "4+5": 1.809, "7+8": 1.843, "9": 3.013, "End": 2.649}),
    ("Gold III", {"total": 1.784, "1+2": 1.555, "4+5": 1.676, "7+8": 1.706, "9": 2.625, "End": 2.504}),
    ("Emerald I", {"total": 1.659, "1+2": 1.469, "4+5": 1.56, "7+8": 1.588, "9": 2.306, "End": 2.267}),
    ("Emerald II", {"total": 1.554, "1+2": 1.393, "4+5": 1.46, "7+8": 1.489, "9": 2.044, "End": 1.951}),
    ("Emerald III", {"total": 1.465, "1+2": 1.327, "4+5": 1.376, "7+8": 1.404, "9": 1.83, "End": 1.623}),
    ("Diamond I", {"total": 1.389, "1+2": 1.268, "4+5": 1.306, "7+8": 1.331, "9": 1.654, "End": 1.36}),
    ("Diamond II", {"total": 1.296, "1+2": 1.193, "4+5": 1.222, "7+8": 1.242, "9": 1.447, "End": 1.135}),
    ("Diamond III", {"total": 1.224, "1+2": 1.131, "4+5": 1.159, "7+8": 1.173, "9": 1.294, "End": 1.047}),
    ("Netherite", {"total": 1.152, "1+2": 1.066, "4+5": 1.1, "7+8": 1.102, "9": 1.149, "End": 1.011}),
    ("Top 30", {"total": 1.062, "1+2": 0.983, "4+5": 1.033, "7+8": 1.012, "9": 0.993, "End": 0.994}),
]
# The parts ranked, by bucket. Buckets 3 and 6 aren't: they vary little with skill-level (from
# Iron to the top 30, less than the run-to-run noise).
# 1+2: the structure can be left at any point; 4+5: Ranked can't tell them apart; 7+8: the
# player can blind at any point from 1 to 6 rods.
RANK_PARTS = {"1+2": (1, 2), "4+5": (4, 5), "7+8": (7, 8), "9": (9,), "End": (10,)}
RANK_PART_NAMES = {"1+2": "Overworld", "4+5": "Bastion and Structure 1 to 2", "7+8": "First rod to stronghold",
                   "9": "Stronghold to End", "End": "End"}
UNRANKED_BUCKETS = (3, 6)


def rank_for(ratio, key):
    """The best tier whose level (the time / top-player time, "total" or a part, of a run at the
    tier's lower Elo edge) the run's matches or beats; "Coal" below Iron I."""
    best = "Coal"
    for name, ratios in RANKS:
        if ratio <= ratios[key]:
            best = name
    return best


def _num(text):
    try:
        return float(text) if text not in ("", None) else None
    except ValueError:
        return None


def _seconds(text):
    ms = parse_time(text) if text else None
    return None if ms is None else ms / 1000


# ---- The bastion's route, by its type and layout ----
# A top player's bastion (bucket 4) by route, in seconds. None: not set yet (W_4 is used).
BASTION_TIMES = {
    "housing_manhunt": 120,           # entered from the bottom (below y 56)
    "housing_top_down": 112,          # entered from higher up
    "treasure": 105,
    "bridge": 114,                    # Donkey Kong, Soog or triple-to-chalice: about the same
    "bridge_tnt_dk_soog": 101,        # Bridge with TNT: a little faster, only for DK or Soog
    "stables_gap_left": 133,          # no triple: the gold gap (left if both)
    "stables_gap_right": 139,         # a little longer: down the stairs
    "stables_triple_gap_left": 133,   # one triple, then the gold gap
    "stables_triple_gap_right": 139,
    "stables_triple_only": 75,       # one triple, no gold gap
    "stables_double_triple_connected": 92,  # two triples side by side
    "stables_double_triple_divorced": 110,   # left and right triples, the middle not
    "stables_triple_triple": 118,     # all three triples
}
HOUSING_MANHUNT_Y = 56


def bastion_route(kind, layout, entry_y=None, tnt=None, via_triple=None):
    """The route a top player takes through the bastion (a BASTION_TIMES key), from the columns
    bastion_type, bastion_layout, bastion_entry_y, tnt_at_nether and bastion_via_triple; None if
    unknown, or for a stables with no triple and no gold gap (no gold: no route)."""
    if kind == "bridge":
        # Entered from the triple: triple-to-chalice, TNT or not. Otherwise Donkey Kong or Soog,
        # quicker with TNT (any, at nether enter).
        return "bridge_tnt_dk_soog" if tnt and not via_triple else "bridge"
    if kind == "treasure":
        return "treasure"
    if kind == "housing":
        if entry_y is None:
            return None
        return "housing_manhunt" if entry_y < HOUSING_MANHUNT_Y else "housing_top_down"
    if kind != "stables" or not layout or ", gold " not in layout:
        return None
    ramparts, gold = layout.split(", gold ")
    triples = [i for i, r in enumerate(ramparts.split(" / ")) if r == "triple"]
    gap = {"left": "left", "both": "left", "right": "right"}.get(gold)  # the left gap is quicker
    if len(triples) == 3:
        return "stables_triple_triple"
    if len(triples) == 2:
        return "stables_double_triple_divorced" if triples == [0, 2] else "stables_double_triple_connected"
    if len(triples) == 1:
        return f"stables_triple_gap_{gap}" if gap else "stables_triple_only"
    return f"stables_gap_{gap}" if gap else None


SIDES = ("Left", "Middle", "Right")


def bastion_route_name(route, layout=None, via_triple=None, tnt=None):
    """The route's name as shown (score page), e.g. "Stables Middle Triple to Left gap"."""
    triples = []
    if layout and ", gold " in layout:
        triples = [SIDES[k] for k, r in enumerate(layout.split(", gold ")[0].split(" / ")) if r == "triple"]
    gap = route.rsplit("_", 1)[-1].capitalize() if route and route.endswith(("_left", "_right")) else None
    if route is None:
        return "Stables: no route (no triple, no good gap)" if layout and "gold neither" in layout else None
    if route in ("bridge", "bridge_tnt_dk_soog"):
        if route == "bridge" and via_triple:
            return "Bridge Triple to chalice"
        # Seen from the bridge: Donkey Kong with a left triple, else Soog ("+": read before left and right).
        name = ("Bridge Donkey Kong or Soog" if not layout or " / " not in layout
                else "Bridge Donkey Kong" if layout.split(" / ")[0] == "triple" else "Bridge Soog")
        return f"{name} with TNT" if route == "bridge_tnt_dk_soog" else name
    if route == "stables_triple_gap_left" or route == "stables_triple_gap_right":
        return f"Stables {triples[0] if triples else '?'} Triple to {gap} gap"
    if route == "stables_triple_only":
        return f"Stables {triples[0] if triples else '?'} Single Triple"
    return {
        "housing_manhunt": "Housing Manhunt", "housing_top_down": "Housing Top-down", "treasure": "Treasure",
        "stables_gap_left": "Stables Left good gap", "stables_gap_right": "Stables Right good gap",
        "stables_double_triple_connected": "Stables Double Triple",
        "stables_double_triple_divorced": "Stables Double Triple Divorced",
        "stables_triple_triple": "Stables Triple triple",
    }.get(route, route)


def _stables_time():
    """A top player's stables over its 108 configurations (3 kinds of rampart in each of 3 places,
    gold or not in each of 2 gaps), each taken as equally likely; the 8 with no route (no triple,
    no gold gap) left out."""
    times = [BASTION_TIMES[route]
             for left in ("single", "double", "triple") for middle in ("single", "double", "triple")
             for right in ("single", "double", "triple") for gold in ("both", "left", "right", "neither")
             if (route := bastion_route("stables", f"{left} / {middle} / {right}, gold {gold}"))]
    return sum(times) / len(times)


# A top player's bastion by type when its route isn't known, and for the rank levels (Ranked gives
# the bastion type, not its layout or the way in): housing manhunt and top-down half each, bridge
# without TNT.
BASTION_TYPE_TIMES = {
    "housing": (BASTION_TIMES["housing_manhunt"] + BASTION_TIMES["housing_top_down"]) / 2,
    "stables": _stables_time(),
    "bridge": BASTION_TIMES["bridge"],
    "treasure": BASTION_TIMES["treasure"],
}


def bastion_time(row):
    """(route, a top player's bastion seconds) for a runs.csv row: the route's time; without a
    route (or its time), the type's (BASTION_TYPE_TIMES); without the type, W_4."""
    kind = row.get("bastion_type") or None
    route = bastion_route(kind, row.get("bastion_layout") or None,
                          _num(row.get("bastion_entry_y")), _num(row.get("tnt_at_nether")),
                          _num(row.get("bastion_via_triple")))
    time = BASTION_TIMES.get(route) if route else None
    if time is None:
        time = BASTION_TYPE_TIMES.get(kind, W[4])
    return route, time


def unscored_reason(row):
    """Why a run has no score, or None if it can be scored."""
    if row.get("result") != "finished":
        return "Only finished runs are scored."
    if not row.get("bucket_1"):
        return "This run's Hermes data hasn't loaded yet."
    final = _seconds(row.get("final_rta"))
    if final is None or any(_seconds(row.get(f"bucket_{i}")) is None for i in range(1, 10)):
        return "This run's times are incomplete."
    cheats = _seconds(row.get("cheats_from_rta"))
    if cheats is not None and cheats < final:  # opened to LAN before finishing (after is fine: /seed)
        return "This run was opened to LAN with cheats before it finished."
    if (row.get("last_structure") or "") not in OVERWORLD:  # imported before the seed type rule
        return "Rebuild from records (Settings) to score this run."
    return None


def score(row):
    """The run's score and how it was worked out, or None if it can't be scored (see
    unscored_reason)."""
    if unscored_reason(row):
        return None
    final = _seconds(row.get("final_rta"))
    t = {i: _seconds(row.get(f"bucket_{i}")) for i in range(1, 10)}
    end_time = max(0.0, final - sum(t.values()))
    explosives = _num(row.get("explosives"))
    hit = _num(row.get("one_cycle_hit"))
    multi = MULTI_CYCLE.get(int(explosives)) if explosives is not None and explosives <= 2 else None
    if multi:
        median, p90 = multi
        t[10] = min(end_time, median) + max(0.0, end_time - p90)
    else:
        t[10] = end_time if hit == 0 else min(end_time, C)  # a missed one cycle counts in full

    # ---- The run's inputs ----
    structure = row.get("last_structure") or ""
    w1, w2 = OVERWORLD[structure]
    w = {1: w1, 2: w2, **W}
    bastion_route_, w[4] = bastion_time(row)  # the bastion: its route's top-player time
    if multi:
        w[10] = multi[0]
    n = _num(row.get("fortress_to_stronghold"))
    d = {3: _num(row.get("to_first_structure")), 5: _num(row.get("bastion_to_fortress")),
         8: n}
    kills, rods = _num(row.get("blazes_killed")), _num(row.get("blaze_rods"))
    luck = None
    if kills is not None and rods is not None:
        luck = BLAZE_S * (max(0, kills - STRAYS) - max(0, 2 * rods - STRAYS))
    fire_res = _num(row.get("fire_resistance"))
    pearls = _num(row.get("ender_pearls"))
    iron_pick = _num(row.get("iron_pick"))
    obsidian, diamond_pick = _num(row.get("obsidian_at_bastion_exit")), _num(row.get("diamond_pickaxe"))
    home = _num(row.get("kill_to_home"))
    no_blind_portal = (obsidian is not None and obsidian < BLIND_PORTAL_OBSIDIAN
                       and diamond_pick == 0 and home is not None)
    home_to_stronghold = _num(row.get("home_to_stronghold"))
    if no_blind_portal and home_to_stronghold is not None:
        d[8] = home_to_stronghold  # the blind is at the home portal

    # ---- Seed difficulty ----
    f = {i: 1.0 for i in range(1, 11)}
    openness = {i: _num(row.get(f"terrain_{i}")) for i in (3, 5, 8, "home")}
    g = {i: TERRAIN[terrain_level(openness[i])] if openness[i] is not None else 1.0 for i in (3, 5, 8, "home")}
    for i, (alpha, beta, d_bar) in FITS.items():
        if d[i] is None:
            continue  # unknown distance (no ghost file, or the structures weren't in order)
        f[i] = max(0.0, (alpha + beta * d[i] * g.get(i, 1.0)) / (alpha + beta * d_bar))
    if luck is not None:  # bucket 7: the rods, and the drop luck
        f[7] = max(0.0, (W[7] + luck) / W[7])
    ow = {1: _num(row.get("spawn_to_structure")), 2: _num(row.get("structure_to_portal"))}
    if structure in OVERWORLD_TRAVEL:
        beta1, beta2, *ranges = OVERWORLD_TRAVEL[structure]
        for i, beta, top in ((1, beta1, ranges[0]), (2, beta2, ranges[1])):
            if top is not None and ow[i] is not None and w[i] > 0:
                f[i] = max(0.0, (w[i] + beta * (ow[i] - top / 2)) / w[i])

    # ---- Resource shortages ----
    # Travel pearls: by the nether travel on this seed (an unknown distance taken as average).
    travel = {5: d[5] if d[5] is not None else FITS[5][2], 8: d[8] if d[8] is not None else FITS[8][2]}
    if no_blind_portal:
        travel[7] = home
    travel_blocks = sum(travel.values())
    travel_pearls = travel_blocks / TRAVEL_BLOCKS_PER_PEARL
    pearls_needed = EYE_PEARLS + ZERO_CYCLE_PEARLS + travel_pearls
    travel_short = round(min(travel_pearls, max(0.0, pearls_needed - pearls)), 2) if pearls is not None else 0
    per_travel_pearl = {i: round(TRAVEL_PEARL_S * b / travel_blocks, 2) for i, b in travel.items() if b} if travel_blocks else {}
    # The zero cycle: by the pearls and leftover eyes held at End enter (unknown: no shortage).
    end_pearls = _num(row.get("end_pearls"))
    zeta = 0.0 if end_pearls is None or end_pearls >= ZERO_CYCLE_PEARLS or multi else (0.75 if end_pearls == 2 else 1.0)
    home_blocks = round(home * g["home"], 1) if no_blind_portal else 0
    shortages = [
        ("Only 1 fire resistance potion", 1 if fire_res == 1 else 0, ONE_FIRE_RES),
        ("No fire resistance potions", 1 if fire_res == 0 else 0, NO_FIRE_RES),
        ("Only 3 or 4 explosives at End enter",
         1 if explosives is not None and 2 < explosives < EXPLOSIVES_NEEDED else 0, FEW_EXPLOSIVES),
        ("Travel pearls short", travel_short, per_travel_pearl),
        ("No iron pickaxe before the nether", 1 if iron_pick == 0 else 0, NO_IRON_PICK),
        (f"Under {BLIND_PORTAL_OBSIDIAN} obsidian and no diamond pickaxe: back to the home portal (nether blocks, terrain-adjusted)",
         home_blocks, HOME_TRAVEL),
    ]

    buckets = []
    for i in range(1, 11):
        allowance = sum(gamma.get(i, 0) * x for _, x, gamma in shortages)
        expected = w[i] * f[i] + allowance
        if i == 10 and not multi:
            expected = min(C, expected + zeta * (C - w[10]))
        buckets.append({"bucket": i, "name": BUCKET_NAMES[i], "t": t[i], "W": w[i], "f": f[i],
                        "allowance": expected - w[i] * f[i], "expected": expected, "lost": t[i] - expected})
    total = sum(b["lost"] for b in buckets)
    # Each part's rank, and the most RTA (and lost) each tier would take on it on this seed.
    parts = []
    for key, numbers in RANK_PARTS.items():
        shown = sum(buckets[i - 1]["expected"] for i in numbers)  # the table's expected
        # The End uncapped, like the Ranked samples, against the expected End for the run's
        # explosives and pearls (a one cycle forced by few of either, or a two or more cycle).
        time = end_time if key == "End" else sum(t[i] for i in numbers)
        base = shown
        ratio = time / base
        parts.append({"part": key, "name": RANK_PART_NAMES[key], "buckets": list(numbers),
                      "ratio": ratio, "rank": rank_for(ratio, key),
                      "cutoffs": [{"rank": name, "ratio": r[key], "rta": r[key] * base,
                                   "lost": r[key] * base - shown} for name, r in RANKS]})
    # The run's time / the time a top player is expected to take on this seed with its resources.
    expected_total = sum(b["expected"] for b in buckets)
    total_ratio = sum(b["t"] for b in buckets) / expected_total
    return {
        "score": total,
        "ratio": total_ratio,
        "rank": rank_for(total_ratio, "total"),
        # The most RTA (the End counted as in the score) and score each tier would have on this seed.
        "cutoffs": [{"rank": name, "ratio": r["total"], "rta": r["total"] * expected_total,
                     "score": (r["total"] - 1) * expected_total} for name, r in RANKS],
        "parts": parts,
        "unranked_buckets": list(UNRANKED_BUCKETS),
        "buckets": buckets,
        "inputs": {
            "bastion": {"type": row.get("bastion_type") or None, "layout": row.get("bastion_layout") or None,
                        "route": bastion_route_, "time": w[4],
                        "name": bastion_route_name(bastion_route_, row.get("bastion_layout") or None,
                                                   _num(row.get("bastion_via_triple")))},
            "structure": structure, "structure_name": STRUCTURE_NAMES[structure], "d3": d[3], "d8": d[8],
            "d1": ow[1], "d2": ow[2], "ow_travel": OVERWORLD_TRAVEL.get(structure),
            "terrain": {str(i): {"open": openness[i], "level": terrain_level(openness[i]), "g": g[i]}
                        for i in (3, 5, 8, "home")}, "d5": d[5], "n": n,
            "obsidian_at_bastion_exit": obsidian, "diamond_pickaxe": diamond_pick, "home": home,
            "home_to_stronghold": home_to_stronghold,
            "no_blind_portal": no_blind_portal,
            "kills": kills, "rods": rods, "luck": luck, "fire_res": fire_res, "pearls": pearls,
            "travel_short": travel_short, "pearls_needed": pearls_needed, "travel_pearls": travel_pearls,
            "travel_blocks": travel_blocks, "zeta": zeta, "end_pearls": end_pearls, "explosives": explosives, "iron_pick": iron_pick,
            "final_rta": final, "end_time": end_time, "one_cycle_hit": hit,
            "multi_cycle": None if not multi else {"median": multi[0], "p90": multi[1]},
        },
        "shortages": [{"name": name, "x": x, "gamma": {str(k): v for k, v in gamma.items()}}
                      for name, x, gamma in shortages],
        "constants": {"C": C, "fits": {str(k): v for k, v in FITS.items()}, "blaze_s": BLAZE_S, "strays": STRAYS,
                      "eye_pearls": EYE_PEARLS, "zero_cycle_pearls": ZERO_CYCLE_PEARLS,
                      "travel_blocks_per_pearl": TRAVEL_BLOCKS_PER_PEARL, "explosives_needed": EXPLOSIVES_NEEDED,
                      "multi_cycle": {str(k): v for k, v in MULTI_CYCLE.items()},
                      "terrain_cutoffs": TERRAIN_CUTOFFS, "terrain": TERRAIN,
                      "blind_portal_obsidian": BLIND_PORTAL_OBSIDIAN},
    }
