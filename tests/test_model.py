import unittest

from icy_rsg_tracker import model


def row(**changes):
    """A finished run that's exactly a top player's median on an average seed."""
    r = {
        "result": "finished", "cheats_from_rta": "", "last_structure": "shipwreck",
        "to_first_structure": "112", "bastion_to_fortress": "128", "fortress_to_stronghold": "168.125", "spawn_to_structure": "32", "structure_to_portal": "80",
        "blazes_killed": "12", "blaze_rods": "6", "fire_resistance": "3", "ender_pearls": "24",
        "explosives": "6", "iron_pick": "1",
    }
    w = {1: model.OVERWORLD["shipwreck"][0], 2: model.OVERWORLD["shipwreck"][1], **model.W}
    for i in range(1, 10):
        r[f"bucket_{i}"] = f"{int(w[i] // 60)}:{w[i] % 60:06.3f}"
    total = sum(w[i] for i in range(1, 11))
    r["final_rta"] = f"{int(total // 60)}:{total % 60:06.3f}"
    r.update(changes)
    return r


class ScoreTest(unittest.TestCase):
    def test_a_top_players_median_run_scores_zero(self):
        self.assertAlmostEqual(model.score(row())["score"], 0, places=1)

    def test_seconds_lost_add_up(self):
        base = row()
        m, s = base["final_rta"].split(":")
        slower = float(m) * 60 + float(s) + 20
        # 20 s slower from blind to stronghold (1:32.7 -> 1:52.7), so the run ends 20 s later.
        sc = model.score(row(bucket_8="1:52.700", final_rta=f"{int(slower // 60)}:{slower % 60:06.3f}"))
        self.assertAlmostEqual(sc["score"], 20, places=1)
        self.assertAlmostEqual(sc["buckets"][7]["lost"], 20, places=1)

    def test_a_far_bastion_is_allowed_for(self):
        near, far = model.score(row(to_first_structure="20")), model.score(row(to_first_structure="220"))
        self.assertLess(far["buckets"][2]["expected"], 100)
        self.assertGreater(far["buckets"][2]["expected"], near["buckets"][2]["expected"])
        self.assertLess(far["score"], near["score"])  # same time, harder seed: a better score

    def test_ranks(self):
        top30, netherite = model.RANKS[-1][1], model.RANKS[-2][1]
        self.assertEqual(model.rank_for(top30["total"], "total"), "Top 30")
        self.assertEqual(model.rank_for(netherite["total"], "total"), "Netherite")
        self.assertEqual(model.rank_for(netherite["total"] + 0.01, "total"), "Diamond III")
        self.assertEqual(model.rank_for(model.RANKS[0][1]["total"] + 0.01, "total"), "Coal")
        self.assertEqual(model.rank_for(1.0, "9"), "Netherite")    # 1.0x: between top 30 and Netherite
        for key in ("total", *model.RANK_PARTS):                   # every level better than the one before
            values = [ratios[key] for _, ratios in model.RANKS]
            self.assertEqual(values, sorted(values, reverse=True), key)

    def test_a_tier_takes_longer_on_a_longer_seed(self):
        """Every bucket 1.50x what a top player is expected to take (between Emerald II's 1.554 and
        Emerald III's 1.465) is Emerald II on an average seed and on a far stronghold alike: a
        tier's time scales with the seed instead of adding fixed seconds."""
        ranks = []
        for far in ("168.125", "300"):
            expected = {b["bucket"]: b["expected"] for b in model.score(row(fortress_to_stronghold=far))["buckets"]}
            t = {i: expected[i] * 1.50 for i in expected}
            clock = lambda s: f"{int(s // 60)}:{s % 60:06.3f}"
            r = row(fortress_to_stronghold=far, final_rta=clock(sum(t.values())),
                    **{f"bucket_{i}": clock(t[i]) for i in range(1, 10)})
            ranks.append(model.score(r)["rank"])
        self.assertEqual(ranks, ["Emerald II", "Emerald II"])

    def test_a_run_at_top_player_times_ranks_top_30(self):
        sc = model.score(row())
        self.assertIn(sc["rank"], ("Top 30", "Netherite"))  # 1.0x: just under the top 30's 1.045 median
        for part in sc["parts"]:  # exactly a top player's time: 1.0x, between the two
            self.assertIn(part["rank"], ("Top 30", "Netherite"), part["name"])
        self.assertEqual(sc["unranked_buckets"], [3, 6])

    def test_no_blind_portal_adds_the_way_home_to_bucket_7(self):
        """Under 20 obsidian leaving the bastion and no diamond pickaxe: bucket 7 is allowed the way
        from the last blaze kill to the home portal, at bucket 5's speed, times its terrain."""
        def expected_7(**kw):
            r = row(kill_to_home="100", terrain_home="60", **kw)
            return next(b["expected"] for b in model.score(r)["buckets"] if b["bucket"] == 7)
        home = model.FITS[5][1] * 100 * model.TERRAIN["good"]
        self.assertAlmostEqual(expected_7(obsidian_at_bastion_exit="12", diamond_pickaxe="0"),
                               model.W[7] + home, places=3)
        self.assertAlmostEqual(expected_7(obsidian_at_bastion_exit="20", diamond_pickaxe="0"), model.W[7], places=3)
        self.assertAlmostEqual(expected_7(obsidian_at_bastion_exit="0", diamond_pickaxe="1"), model.W[7], places=3)
        self.assertAlmostEqual(expected_7(), model.W[7], places=3)  # unknown: no shortage

    def test_no_blind_portal_starts_bucket_8_at_the_home_portal(self):
        """The blind is at the home portal, so bucket 8's nether travel to the stronghold is from
        there (300 nether blocks), not from the fortress (168)."""
        def expected_8(**kw):
            r = row(kill_to_home="100", home_to_stronghold="300", ender_pearls="40", **kw)  # pearls to spare
            return next(b["expected"] for b in model.score(r)["buckets"] if b["bucket"] == 8)
        alpha, beta, d_bar = model.FITS[8]
        self.assertAlmostEqual(expected_8(obsidian_at_bastion_exit="12", diamond_pickaxe="0"),
                               model.W[8] * (alpha + beta * 300) / (alpha + beta * d_bar), places=3)
        self.assertAlmostEqual(expected_8(obsidian_at_bastion_exit="20", diamond_pickaxe="0"),
                               model.W[8] * (alpha + beta * 168.125) / (alpha + beta * d_bar), places=3)

    def test_bucket_8_in_nether_blocks_and_its_terrain(self):
        """The fit in nether blocks is the overworld fit (0.06953 s per block, median 1345) / 8,
        and the terrain between the blind and stronghold portals scales the time per block."""
        alpha, beta, d_bar = model.FITS[8]
        self.assertAlmostEqual(beta / 8, 0.06953, places=6)
        self.assertAlmostEqual(d_bar * 8, 1345, places=6)
        b8 = {o: model.score(row(fortress_to_stronghold="250", terrain_8=o))["buckets"][7]["expected"]
              for o in ("", "20", "80")}
        self.assertAlmostEqual(b8["20"], model.W[8] * (alpha + beta * 250 * model.TERRAIN["poor"]) / (alpha + beta * d_bar), places=3)
        self.assertLess(b8["80"], b8[""])  # good terrain: quicker than unknown (x1)

    def test_bastion_route_names(self):
        name = model.bastion_route_name
        self.assertEqual(name("stables_gap_left", "single / double / single, gold both"), "Stables Left good gap")
        self.assertEqual(name("stables_gap_right", "single / double / single, gold right"), "Stables Right good gap")
        self.assertEqual(name("stables_triple_gap_left", "double / triple / single, gold left"), "Stables Middle Triple to Left gap")
        self.assertEqual(name("stables_triple_gap_right", "single / single / triple, gold right"), "Stables Right Triple to Right gap")
        self.assertEqual(name("stables_triple_only", "triple / double / single, gold neither"), "Stables Left Single Triple")
        self.assertEqual(name("stables_double_triple_connected", "single / triple / triple, gold left"), "Stables Double Triple")
        self.assertEqual(name("stables_double_triple_divorced", "triple / single / triple, gold both"),
                         "Stables Double Triple Divorced")
        self.assertEqual(name(None, "single / double / single, gold neither"), "Stables: no route (no triple, no good gap)")
        self.assertEqual(name("bridge", "single / triple", via_triple=1), "Bridge Triple to chalice")
        self.assertEqual(name("bridge", "triple / single", via_triple=0), "Bridge Donkey Kong")   # left triple
        self.assertEqual(name("bridge", "triple / triple"), "Bridge Donkey Kong")
        self.assertEqual(name("bridge", "single / triple"), "Bridge Soog")
        self.assertEqual(name("bridge_tnt_dk_soog", "single / single"), "Bridge Soog with TNT")
        self.assertEqual(name("bridge", "single + triple"), "Bridge Donkey Kong or Soog")  # read before left and right

    def test_bastion_routes(self):
        route = model.bastion_route
        self.assertEqual(route("bridge", "single / single"), "bridge")
        self.assertEqual(route("bridge", "triple / single", tnt=1), "bridge_tnt_dk_soog")
        self.assertEqual(route("bridge", "triple / single", tnt=1, via_triple=1), "bridge")  # TTC: TNT doesn't help
        self.assertEqual(route("bridge", "single / triple", tnt=0, via_triple=0), "bridge")
        self.assertEqual(route("treasure", ""), "treasure")
        self.assertEqual(route("housing", "ruin", entry_y=40), "housing_manhunt")
        self.assertEqual(route("housing", "single", entry_y=56), "housing_top_down")
        self.assertIsNone(route("housing", "single"))  # height unknown
        for layout, expected in (
                ("single / double / single, gold right", "stables_gap_right"),
                ("single / double / single, gold both", "stables_gap_left"),
                ("single / double / single, gold neither", None),  # no gold: no route
                ("single / single / triple, gold left", "stables_triple_gap_left"),
                ("triple / single / double, gold right", "stables_triple_gap_right"),
                ("double / triple / single, gold neither", "stables_triple_only"),
                ("triple / triple / single, gold left", "stables_double_triple_connected"),
                ("single / triple / triple, gold neither", "stables_double_triple_connected"),
                ("triple / double / triple, gold both", "stables_double_triple_divorced"),
                ("triple / triple / triple, gold neither", "stables_triple_triple")):
            self.assertEqual(route("stables", layout), expected, layout)
        # Times not set yet: W_4.
        self.assertEqual(model.bastion_time({"bastion_type": "bridge", "tnt_at_nether": "1"}),
                         ("bridge_tnt_dk_soog", model.BASTION_TIMES["bridge_tnt_dk_soog"]))
        self.assertEqual(model.bastion_time({"bastion_type": "bridge", "tnt_at_nether": "0"}),
                         ("bridge", model.BASTION_TIMES["bridge"]))
        self.assertEqual(model.bastion_time({}), (None, model.W[4]))  # unknown: W_4

    def test_travel_pearls_by_distance(self):
        """12 pearls for the eyes, 3 for a zero cycle, and 1 per 49.35 nether blocks of travel
        (an average seed: 6, 21 in all); 10 s per travel pearl short, split by distance."""
        avg = model.score(row(ender_pearls="21"))
        self.assertAlmostEqual(avg["inputs"]["pearls_needed"], 21, places=6)
        self.assertEqual(avg["inputs"]["travel_short"], 0)
        far = model.score(row(ender_pearls="21", bastion_to_fortress="128", fortress_to_stronghold="464.25"))
        self.assertAlmostEqual(far["inputs"]["travel_pearls"], 12, places=2)   # twice the travel
        self.assertAlmostEqual(far["inputs"]["travel_short"], 6, places=2)
        gamma = next(s["gamma"] for s in far["shortages"] if s["name"] == "Travel pearls short")
        self.assertAlmostEqual(gamma["5"] + gamma["8"], 10, places=1)
        self.assertAlmostEqual(gamma["5"], 10 * 128 / (128 + 464.25), places=2)
        few = model.score(row(ender_pearls="10"))  # below the eyes and zero cycle: all travel short
        self.assertAlmostEqual(few["inputs"]["travel_short"], 6, places=2)

    def test_zeta_from_pearls_and_eyes_at_end_enter(self):
        zeta = lambda **kw: model.score(row(**kw))["inputs"]["zeta"]
        self.assertEqual(zeta(ender_pearls="40", end_pearls="1"), 1.0)  # many held once: not what counts
        self.assertEqual(zeta(end_pearls="2"), 0.75)
        self.assertEqual(zeta(end_pearls="3"), 0.0)
        self.assertEqual(zeta(), 0.0)  # unknown

    def test_bucket_4_is_the_bastion_routes_time(self):
        def expected_4(**kw):
            return next(b["expected"] for b in model.score(row(**kw))["buckets"] if b["bucket"] == 4)
        self.assertEqual(expected_4(bastion_type="stables", bastion_layout="double / triple / single, gold neither"),
                         model.BASTION_TIMES["stables_triple_only"])
        self.assertAlmostEqual(expected_4(bastion_type="stables"), model.BASTION_TYPE_TIMES["stables"])  # no layout
        self.assertAlmostEqual(expected_4(), model.W[4])  # no bastion known: the four types' average
        self.assertAlmostEqual(model.W[4], sum(model.BASTION_TYPE_TIMES.values()) / 4, places=2)

    def test_the_end_is_ranked_against_its_explosives_and_pearls(self):
        """A top player's End for the run's resources is 1.0x on the End part: a one cycle (C)
        with 3 explosives or 1 pearl, the two cycle's median with 2 explosives, and so on."""
        def end_part(end_s, **kw):
            r = row(**kw)
            inputs = model.score(r)["inputs"]
            total = inputs["final_rta"] - inputs["end_time"] + end_s
            r["final_rta"] = f"{int(total // 60)}:{total % 60:06.3f}"
            return next(p for p in model.score(r)["parts"] if p["part"] == "End")
        for end_s, kw in ((model.C, {"explosives": "3"}), (model.C, {"end_pearls": "1"}),
                          (model.MULTI_CYCLE[2][0], {"explosives": "2"}),
                          (model.MULTI_CYCLE[0][0], {"explosives": "0"}),
                          (model.W[10], {})):
            part = end_part(end_s, **kw)
            self.assertAlmostEqual(part["ratio"], 1.0, places=3, msg=kw)
            self.assertIn(part["rank"], ("Top 30", "Netherite"), kw)
        # The same 90 s End ranks worse with every resource than with a forced one cycle.
        self.assertGreater(end_part(model.C)["ratio"], end_part(model.C, explosives="3")["ratio"])

    def test_overworld_distance_at_a_travel_speed(self):
        far = model.score(row(spawn_to_structure="64", structure_to_portal="160"))["buckets"]
        swim_run = 1 / ((model.SWIM + model.SPRINT_JUMP) / 2)   # shipwreck: to it half swimming, half sprint jumping
        self.assertAlmostEqual(far[0]["expected"] - model.OVERWORLD["shipwreck"][0], swim_run * 32, places=2)
        self.assertAlmostEqual(far[1]["expected"] - model.OVERWORLD["shipwreck"][1], 80 / model.BOAT, places=2)  # by boat
        rp = model.score(row(last_structure="ruined_portal", spawn_to_structure="0", structure_to_portal="300"))
        self.assertAlmostEqual(rp["buckets"][0]["expected"], model.OVERWORLD["ruined_portal"][0] - 24 / model.SPRINT_JUMP, places=2)
        self.assertAlmostEqual(rp["buckets"][1]["f"], 1.0)  # the portal is the structure

    def test_a_far_stronghold_is_allowed_for(self):
        near, far = (model.score(row(fortress_to_stronghold=str(n)))["buckets"] for n in (60, 250))
        self.assertLess(near[7]["expected"], model.W[8])
        self.assertGreater(far[7]["expected"], model.W[8])
        self.assertEqual(far[6]["expected"], near[6]["expected"])  # bucket 7: the rods and the blind portal, no distance

    def test_terrain_scales_the_time_per_block(self):
        b = {lvl: model.score(row(terrain_3=str(o)))["buckets"][2]
             for lvl, o in (("poor", 20), ("average", 40), ("good", 80))}
        alpha, beta, _ = model.FITS[3]
        for lvl, bucket in b.items():
            f = (alpha + beta * 112 * model.TERRAIN[lvl]) / (alpha + beta * 112)  # an average distance
            self.assertAlmostEqual(bucket["expected"], model.W[3] * f, places=2)
        self.assertEqual(model.score(row())["buckets"][2]["f"], 1.0)  # no terrain known: as before

    def test_shortages_raise_the_expected_time(self):
        base = model.score(row())
        short = model.score(row(iron_pick="0", fire_resistance="0", ender_pearls="18"))
        self.assertAlmostEqual(base["score"] - short["score"], 19.8 + 30 + 3 * 10, places=1)

    def end(self, seconds, **changes):
        """The End bucket of a run that spends `seconds` in the End."""
        base = row(**changes)
        m, s = base["final_rta"].split(":")
        final = float(m) * 60 + float(s) - model.W[10] + seconds
        return model.score(row(final_rta=f"{int(final // 60)}:{final % 60:06.3f}", **changes))["buckets"][9]

    def test_a_one_cycle_that_hits_is_capped(self):
        b = self.end(300, explosives="4", one_cycle_hit="1")
        self.assertEqual((b["t"], b["expected"]), (model.C, model.C))  # a bad perch costs nothing
        b = self.end(300, explosives="10", end_pearls="1", one_cycle_hit="1")
        self.assertEqual(b["expected"], model.C)                     # no pearls: no zero cycle

    def test_a_missed_one_cycle_counts_in_full(self):
        b = self.end(300, explosives="4", one_cycle_hit="0")
        self.assertAlmostEqual(b["t"], 300, places=1)
        self.assertAlmostEqual(b["lost"], 300 - model.C, places=1)

    def test_two_explosives_or_fewer_expect_more_perches(self):
        for explosives, (median, p90) in model.MULTI_CYCLE.items():
            lucky, unlucky, failed = (self.end(t, explosives=str(explosives)) for t in (median - 30, p90 - 5, p90 + 60))
            self.assertAlmostEqual(lucky["lost"], -30, places=1)    # faster than the median: a gain
            self.assertAlmostEqual(unlucky["lost"], 0, places=1)    # bad luck up to the 90th percentile: free
            self.assertAlmostEqual(failed["lost"], 60, places=1)    # past it: counted again

    def test_only_finished_runs_without_cheats_before_the_end(self):
        self.assertIsNone(model.score(row(result="reset")))
        self.assertIsNone(model.score(row(cheats_from_rta="5:00.000")))
        final = row()["final_rta"]
        self.assertIsNotNone(model.score(row(cheats_from_rta=final)))  # /seed after finishing

    def test_structureless_runs_get_their_own_overworld_time(self):
        sc = model.score(row(last_structure=""))
        self.assertEqual((sc["buckets"][0]["W"], sc["buckets"][1]["W"]), (0.0, 179.0))
        self.assertIsNone(model.score(row(last_structure="mineshaft")))  # an old row: rebuild


if __name__ == "__main__":
    unittest.main()
