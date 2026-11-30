import struct
import tempfile
import unittest
from pathlib import Path

from icy_rsg_tracker.phases import GHOST_RECORD, Ghost, PhaseTracker, is_block, raw_materials


class RawMaterialsTest(unittest.TestCase):
    def test_crafted_items_count_as_what_they_are_made_of(self):
        totals, parts = raw_materials({
            "0": ("minecraft:bucket", 1), "1": ("minecraft:iron_pickaxe", 1), "2": ("minecraft:oak_log", 2),
            "3": ("minecraft:stick", 3), "4": ("minecraft:gold_nugget", 9), "5": ("minecraft:dirt", 20),
            "6": ("minecraft:bread", 5), "7": ("minecraft:white_bed", 3), "8": ("minecraft:flint", 4),
            "9": ("minecraft:stone_axe", 1), "10": ("minecraft:diamond", 2), "11": ("minecraft:tnt", 2),
        })
        self.assertEqual(totals, {"planks": 8 + 1.5 + 1 + 1, "other_blocks": 20, "iron": 6, "gold": 1,
                                  "diamonds": 2, "cobblestone": 3, "tnt": 2, "food": 5})
        self.assertEqual(parts["iron"], {"bucket": 1, "iron_pickaxe": 1})

    def test_blocks(self):
        for item in ("dirt", "oak_door", "netherrack", "soul_sand", "obsidian"):
            self.assertTrue(is_block(f"minecraft:{item}"), item)
        for item in ("ender_pearl", "iron_pickaxe", "water_bucket", "bread", "potion[fire_resistance]", "flint"):
            self.assertFalse(is_block(f"minecraft:{item}"), item)


class PhaseTest(unittest.TestCase):
    """Play logs built event by event: times are ms (real and in-game move together)."""

    def setUp(self):
        self.p = PhaseTracker()
        self.t = 1_000_000

    def at(self, ms):
        self.t += ms

    def send(self, kind, data):
        self.p.event({"time": self.t, "type": kind, "data": data,
                      "speedrunigt": {"igt": self.t - 999_000, "rta": self.t - 999_000}})

    def structures(self, *names):
        self.send("inside_structures", {"structures": [f"minecraft:{n}" for n in names]})

    def stat(self, stat, diff=1):
        self.send("stat", {"stat": stat, "value": 0, "diff": diff})

    def dimension(self, old, new, old_pos=None, pos=None):
        self.send("dimension", {"old_dimension": f"minecraft:{old}", "dimension": f"minecraft:{new}",
                                "old_position": old_pos, "position": pos})

    def chest(self):
        self.send("screen", {"title": {"translate": "container.chest"}, "is_pause": False})
        self.at(500)
        self.send("screen", {"title": None, "is_pause": False})

    def inv(self, **slots):
        self.send("inventory_slots", {"slots": {k[1:]: v and {"id": f"minecraft:{v[0]}", "Count": v[1]}
                                                 for k, v in slots.items()}})

    def test_overworld(self):
        self.chest()                                        # the chest is opened just before Hermes notices
        self.at(1000); self.structures("buried_treasure")
        self.at(2000); self.structures()
        self.at(5000); self.structures("village")           # walked through, no chest
        self.at(5000); self.structures()
        self.at(5000); self.structures("ocean_ruin")        # doesn't count as the last structure
        self.at(5000); self.structures()
        self.inv(s0=("bucket", 1), s1=("oak_planks", 10))
        self.at(20_000); self.dimension("overworld", "the_nether")
        ow = self.p.summary(None)["overworld"]
        self.assertEqual([(s["structure"], s["looted"]) for s in ow["structures"]],
                         [("buried_treasure", True), ("village", False), ("ocean_ruin", False)])
        self.assertEqual(ow["to_nether"], {"structure": "village", "ms": 30_000, "distance": None})  # no ghost
        self.assertEqual((ow["materials"]["iron"], ow["materials"]["planks"]), (3, 10))

    def test_nether(self):
        self.inv(s0=("netherrack", 20), s1=("gold_ingot", 30))
        self.dimension("overworld", "the_nether")
        self.at(1000); self.stat("minecraft.used:minecraft.netherrack", 6); self.stat("minecraft.used:minecraft.ender_pearl")
        self.at(9000); self.structures("bastion_remnant")
        self.at(1000); self.stat("minecraft.used:minecraft.netherrack", 3)  # in the bastion: not counted
        self.at(20_000); self.structures()
        self.at(10_000); self.structures("bastion_remnant")  # back in for a moment: still one visit
        self.at(10_000); self.structures()
        self.at(60_000); self.structures("bastion_remnant")  # a minute later: another visit
        self.at(5_000); self.structures()
        self.at(20_000); self.structures("fortress")
        self.at(30_000); self.stat("minecraft.picked_up:minecraft.blaze_rod")
        self.at(40_000); self.stat("minecraft.picked_up:minecraft.blaze_rod")
        ne = self.p.summary(None)["nether"]
        self.assertEqual(ne["to_structure"]["structure"], "bastion_remnant")
        self.assertEqual((ne["to_structure"]["ms"], ne["to_structure"]["blocks"]), (10_000, 6))
        self.assertEqual(ne["first_rod_ms"], 30_000)
        columns = self.p.summary(None)["columns"]
        self.assertEqual((columns["bastion_time"], columns["first_to_last_rod"]), (41_000 + 5_000, 40_000))
        # The bastion was left the last time before the fortress (bastion first).
        self.assertEqual(ne["inventory"], {"at": "bastion_exit", "slots": {"0": ["netherrack", 20], "1": ["gold_ingot", 30]}})

    def test_inventory_at_bastion_exit_in_a_fort_first_run(self):
        self.dimension("overworld", "the_nether")
        self.at(1000); self.inv(s0=("netherrack", 20))
        self.at(9000); self.structures("fortress")
        self.at(9000); self.structures()
        self.at(9000); self.structures("bastion_remnant")
        self.at(9000); self.inv(s0=("netherrack", 20), s1=("ender_pearl", 12))  # traded
        self.at(9000); self.structures()
        self.at(9000); self.inv(s1=("ender_pearl", 10))  # after leaving: not shown
        self.assertEqual(self.p.summary(None)["nether"]["inventory"],
                         {"at": "bastion_exit", "slots": {"0": ["netherrack", 20], "1": ["ender_pearl", 12]}})

    def test_a_fortress_before_the_bastion_without_rods_is_on_the_way_to_it(self):
        """Into the nether in a fortress, to the bastion, back for rods: buckets 3 to 6 follow the
        model's route (portal, bastion, fortress), not the order the structures were entered."""
        def buckets():
            columns = self.p.summary(None)["columns"]
            return [columns[f"bucket_{i}"] for i in range(3, 8)]
        self.dimension("overworld", "the_nether")
        self.at(5000); self.structures("fortress")
        self.at(20_000); self.structures()
        self.at(30_000); self.structures("bastion_remnant")
        self.at(100_000); self.structures()
        self.at(40_000); self.structures("fortress")
        self.at(20_000); self.inv(_3=("blaze_rod", 1)); self.stat("minecraft.picked_up:minecraft.blaze_rod")
        self.at(30_000); self.dimension("the_nether", "overworld", {"x": 100, "y": 60, "z": 0}, {"x": 800, "y": 60, "z": 0})
        self.assertEqual(buckets(), [55_000, 100_000, 40_000, 20_000, 30_000])
        self.assertEqual(self.p.summary(None)["nether"]["to_structure"]["structure"], "bastion_remnant")

    def test_rods_before_the_bastion_keep_the_fortress_first(self):
        """Fortress first: the way from the fortress to the bastion is bucket 5 (the way between the
        structures), and from the bastion to the blind bucket 7, with the rods."""
        self.dimension("overworld", "the_nether")
        self.at(30_000); self.structures("fortress")
        self.at(15_000); self.inv(_3=("blaze_rod", 1)); self.stat("minecraft.picked_up:minecraft.blaze_rod")
        self.at(50_000); self.structures()
        self.at(25_000); self.structures("bastion_remnant")
        self.at(120_000); self.structures()
        self.at(20_000); self.dimension("the_nether", "overworld", {"x": 0, "y": 60, "z": 0}, {"x": 0, "y": 60, "z": 0})
        s = self.p.summary(None)
        self.assertEqual(s["nether"]["to_structure"]["structure"], "fortress")
        self.assertEqual([s["columns"][f"bucket_{i}"] for i in range(3, 8)], [30_000, 120_000, 25_000, 15_000, 70_000])

    def test_terrain_routes_go_between_structure_1_and_2(self):
        """Bucket 3 portal to structure 1, 5 structure 1 to 2 (bucket 7 has no route: it's the
        rods and the blind portal); a lava ocean is closed before the bastion. Positions here are the time, as x."""
        def routes(fortress_first):
            self.setUp()
            self.inv(_0=("netherrack", 1))
            self.dimension("overworld", "the_nether", {"x": 0, "y": 60, "z": 0}, {"x": 0, "y": 60, "z": 0})
            marks = {}
            first, second = ("fortress", "bastion_remnant") if fortress_first else ("bastion_remnant", "fortress")
            for name in (first, second):
                self.at(10_000); self.structures(name); marks[f"{name} in"] = self.t
                if name == "fortress":
                    self.at(10_000); self.inv(_3=("blaze_rod", 6)); self.stat("minecraft.picked_up:minecraft.blaze_rod")
                self.at(10_000); self.structures(); marks[f"{name} out"] = self.t
            self.at(10_000); self.dimension("the_nether", "overworld", {"x": -1, "y": 60, "z": 0}, {"x": -8, "y": 60, "z": 0})
            got = self.p.terrain_routes(lambda time: {"x": time, "z": 0})
            return {b: (start["x"], end["x"], closed) for b, (start, end, closed) in got.items()}, marks
        got, m = routes(fortress_first=False)
        self.assertEqual(got, {3: (0, m["bastion_remnant in"], True),
                               5: (m["bastion_remnant out"], m["fortress in"], False)})
        # Back into the nether through the blind portal, out at the stronghold: bucket 8's route.
        self.at(10_000); self.dimension("overworld", "the_nether")
        self.at(10_000); self.dimension("the_nether", "overworld", {"x": 300, "y": 60, "z": 0}, {"x": 2400, "y": 60, "z": 0})
        self.at(10_000); self.structures("stronghold")
        start, end, closed = self.p.terrain_routes(lambda time: {"x": time, "z": 0})[8]
        self.assertEqual((start, end, closed), ({"x": -1, "z": 0}, {"x": 300, "z": 0}, False))
        got, m = routes(fortress_first=True)
        self.assertEqual(got, {3: (0, m["fortress in"], True),
                               5: (m["fortress out"], m["bastion_remnant in"], True)})

    def test_the_way_home_from_the_last_blaze_kill(self):
        """Obsidian held leaving the bastion, and the last blaze killed before the blind to the home
        portal (positions here are the time, as x; the home portal's nether side is x 0)."""
        self.dimension("overworld", "the_nether", {"x": 0, "y": 60, "z": 0}, {"x": 0, "y": 60, "z": 0})
        self.at(10_000); self.structures("bastion_remnant")
        self.at(10_000); self.inv(_5=("obsidian", 8), _6=("obsidian", 4))
        self.at(10_000); self.structures()
        self.at(10_000); self.inv(_5=("obsidian", 20))     # after the bastion: doesn't count
        self.at(10_000); self.structures("fortress")
        self.at(10_000); self.stat("minecraft.killed:minecraft.blaze")
        self.at(10_000); self.stat("minecraft.killed:minecraft.blaze"); last = self.t
        self.inv(_3=("blaze_rod", 6))
        self.at(10_000); self.dimension("the_nether", "overworld", {"x": 5, "y": 60, "z": 0}, {"x": 40, "y": 60, "z": 0})
        self.at(10_000); self.dimension("overworld", "the_nether")
        self.stat("minecraft.killed:minecraft.blaze")          # after the blind: not the last kill
        self.assertEqual(self.p.summary(None)["columns"]["obsidian_at_bastion_exit"], 12)
        start, end, closed = self.p.terrain_routes(lambda time: {"x": time, "z": 0})["home"]
        self.assertEqual((start["x"], end, closed), (last, {"x": 0, "z": 0}, False))

    def test_the_first_bastion_entered(self):
        self.dimension("overworld", "the_nether")
        self.at(10_000); self.structures("bastion_remnant"); first = self.t
        self.at(10_000); self.structures()
        self.at(60_000); self.structures("bastion_remnant")  # another visit later
        self.assertEqual(self.p.bastion_entered_at, first)

    def test_pearls_and_eyes_at_end_enter(self):
        self.dimension("overworld", "the_nether")
        self.inv(_1=("ender_pearl", 16), _2=("ender_eye", 12))
        self.at(60_000); self.dimension("the_nether", "overworld", {"x": 0, "y": 60, "z": 0}, {"x": 0, "y": 60, "z": 0})
        self.at(60_000); self.inv(_1=("ender_pearl", 1), _2=("ender_eye", 2))  # eyes placed, pearls thrown
        self.dimension("overworld", "the_end")
        self.assertEqual(self.p.summary(None)["columns"]["end_pearls"], 3)

    def test_inventory_at_fortress_enter_without_a_bastion(self):
        self.dimension("overworld", "the_nether")
        self.at(1000); self.inv(s0=("netherrack", 20))
        self.at(9000); self.structures("fortress")
        self.assertEqual(self.p.summary(None)["nether"]["inventory"],
                         {"at": "fortress_enter", "slots": {"0": ["netherrack", 20]}})

    def test_blind_and_stronghold(self):
        self.dimension("overworld", "the_nether")
        self.inv(_3=("blaze_rod", 7))
        self.at(60_000); self.dimension("the_nether", "overworld", {"x": 100, "y": 60, "z": 0}, {"x": 800, "y": 60, "z": 0})
        self.at(20_000); self.dimension("overworld", "the_nether")  # back in, to a portal nearer the stronghold
        self.at(30_000); self.dimension("the_nether", "overworld", {"x": 130, "y": 90, "z": 40}, {"x": 1040, "y": 60, "z": 320})
        self.at(60_000); self.structures("stronghold")
        self.stat("minecraft.used:minecraft.ender_eye")            # thrown, picked back up
        self.at(3000); self.stat("minecraft.picked_up:minecraft.ender_eye")
        self.at(9000); self.stat("minecraft.used:minecraft.ender_eye", 9)
        self.at(2000); self.dimension("overworld", "the_end", {"x": 800, "y": 30, "z": 300}, {"x": 100, "y": 50, "z": 0})
        s = self.p.summary(None)
        self.assertEqual(s["stronghold"], {"eyes_placed": 9})
        blind = s["nether"]["blind"]
        self.assertEqual((blind["nether_distance"], blind["distance"]), (50, 400))  # y doesn't count

    def test_blind_portal_used_to_the_stronghold(self):
        self.dimension("overworld", "the_nether")
        self.inv(_3=("ender_eye", 12))
        self.at(60_000); self.dimension("the_nether", "overworld", {"x": 100, "y": 60, "z": 0}, {"x": 800, "y": 60, "z": 0})
        self.at(60_000); self.structures("stronghold")
        self.assertEqual(self.p.summary(None)["nether"]["blind"]["distance"], 0)

    def test_the_blind_needs_a_blaze_rod_powder_or_eye(self):
        """The blind is the first moment in the overworld, after the nether, holding a blaze rod,
        blaze powder or an eye of ender: leaving without one (or dying) isn't it."""
        def buckets(p):
            return {k: v for k, v in p.summary(None)["columns"].items() if k in ("bucket_7", "bucket_8")}
        self.dimension("overworld", "the_nether")
        self.at(10_000); self.structures("fortress")
        self.at(10_000); self.dimension("the_nether", "overworld", {"x": 10, "y": 60, "z": 0}, {"x": 80, "y": 60, "z": 0})
        self.assertEqual(self.p.exits, [])                  # out with nothing: not the blind
        self.at(5000); self.dimension("overworld", "the_nether")
        self.at(5000); self.inv(_3=("blaze_rod", 1)); self.stat("minecraft.picked_up:minecraft.blaze_rod")
        self.at(20_000); self.send("respawn", {"was_alive": False}); self.inv(_3=None)  # died, rods lost
        self.dimension("the_nether", "overworld", {"x": 20, "y": 60, "z": 0}, {"x": 0, "y": 70, "z": 0})
        self.assertEqual(self.p.exits, [])                  # a death isn't the blind either
        self.at(30_000); self.dimension("overworld", "the_nether")
        self.at(10_000); self.inv(_3=("blaze_rod", 6)); self.stat("minecraft.picked_up:minecraft.blaze_rod")
        self.at(40_000); self.dimension("the_nether", "overworld", {"x": 100, "y": 60, "z": 0}, {"x": 800, "y": 60, "z": 0})
        self.assertEqual([e[0] for e in self.p.exits], [self.t])
        self.at(60_000); self.structures("stronghold")
        # Bucket 7 is from the first rod (the one lost too: getting them again counts) to the blind.
        self.assertEqual(buckets(self.p), {"bucket_7": 100_000, "bucket_8": 60_000})

    def test_the_blind_when_a_blaze_item_is_got_in_the_overworld(self):
        self.dimension("overworld", "the_nether")
        self.at(10_000); self.dimension("the_nether", "overworld", {"x": 100, "y": 60, "z": 0}, {"x": 800, "y": 60, "z": 0})
        self.at(15_000); self.inv(_5=("ender_eye", 1))     # e.g. from a chest
        self.assertEqual(self.p.exits, [(self.t, {"x": 100, "z": 0}, {"x": 800, "z": 0})])

    def test_seed_type_is_the_last_looted_structure_of_the_five(self):
        self.stat("minecraft.custom:minecraft.jump")        # the run's first event, at 1 s
        self.at(1000); self.chest(); self.at(1000); self.structures("village")
        self.at(9000); self.structures()                    # left the village at 12.5 s
        self.at(5000); self.chest(); self.structures("mineshaft")
        self.at(5000); self.structures()                    # a mineshaft: not one of the five
        self.at(4000); self.structures("shipwreck")         # walked through, nothing looted
        self.at(4000); self.structures()
        self.at(10_000); self.dimension("overworld", "the_nether")
        c = self.p.summary(None)["columns"]
        self.assertEqual((c["last_structure"], c["bucket_1"]), ("village", 12_500))
        self.assertEqual(c["bucket_1"] + c["bucket_2"], 41_000 - 1000)  # everything before the nether

    def test_a_ruined_portal_is_the_seed_type_only_when_its_the_only_one(self):
        for others, expected in ((["village"], "village"), ([], "ruined_portal")):
            self.setUp()
            self.stat("minecraft.custom:minecraft.jump")
            for name in [*others, "ruined_portal"]:          # the portal looted last
                self.at(1000); self.chest(); self.at(1000); self.structures(name)
                self.at(5000); self.structures()
            before = self.p.summary(None)["columns"]["last_structure"]  # before the nether, too
            self.at(10_000); self.dimension("overworld", "the_nether")
            self.assertEqual((before, self.p.summary(None)["columns"]["last_structure"]), (expected, expected))

    def test_a_ruined_portals_bucket_1_ends_when_its_chest_closes(self):
        self.stat("minecraft.custom:minecraft.jump")          # real time 1 s
        self.at(5000); self.structures("ruined_portal")       # 6 s
        self.at(2000); self.chest()                           # opened at 8 s, closed at 8.5 s
        self.at(40_000); self.dimension("overworld", "the_nether")  # lit at the portal: never left it
        c = self.p.summary(None)["columns"]
        self.assertEqual((c["last_structure"], c["bucket_1"], c["bucket_2"]), ("ruined_portal", 8_500, 39_000))  # timing starts at the first event (1 s)

    def test_a_ruined_portal_chest_opened_just_before_hermes_notices(self):
        self.stat("minecraft.custom:minecraft.jump")
        self.at(5000); self.chest()                           # opened at 6 s, closed at 6.5 s
        self.at(500); self.structures("ruined_portal")        # Hermes says inside it at 7 s
        self.at(20_000); self.structures()
        self.at(10_000); self.dimension("overworld", "the_nether")
        c = self.p.summary(None)["columns"]
        self.assertEqual((c["last_structure"], c["bucket_1"]), ("ruined_portal", 6_500))

    def test_buried_treasure_from_a_chest_outside_any_structure(self):
        # Hermes never reports being inside a buried treasure (its structure is the chest block).
        self.stat("minecraft.custom:minecraft.jump")         # real time 1 s
        self.at(20_000); self.chest()                        # opened at 21 s, closed at 21.5 s
        self.at(5000); self.chest()                          # 26.5-27 s: the same treasure, opened again
        self.at(30_000); self.chest()                        # 57 s: a chest somewhere else
        self.at(10_000); self.dimension("overworld", "the_nether")
        self.p.add_buried_treasures(lambda time: time < 1_050_000)  # only the first two are at a treasure
        c = self.p.summary(None)["columns"]
        self.assertEqual(self.p.summary(None)["overworld"]["structures"], [{"structure": "buried_treasure", "looted": True}])
        self.assertEqual((c["last_structure"], c["bucket_1"]), ("buried_treasure", 27_000))  # the last close

    def test_buried_treasure_reported_seconds_after_its_chest(self):
        # Hermes can report the treasure (standing in its chest block) after the chest is opened,
        # too late for the chest to count as opened on entering (run 44421): still looted.
        self.stat("minecraft.custom:minecraft.jump")         # real time 1 s
        self.at(20_000); self.chest()                        # opened at 21 s, closed at 21.5 s
        self.at(4_000); self.structures("buried_treasure")   # 25.5 s
        self.at(1_000); self.structures()                    # left at 26.5 s
        self.at(60_000); self.dimension("overworld", "the_nether")
        self.p.add_buried_treasures(lambda time: True)
        c = self.p.summary(None)["columns"]
        self.assertEqual(self.p.summary(None)["overworld"]["structures"], [{"structure": "buried_treasure", "looted": True}])
        self.assertEqual((c["last_structure"], c["bucket_1"]), ("buried_treasure", 26_500))  # leaving its block

    def test_one_cycle_hit(self):
        for wait, hit in ((12_000, 1), (150_000, 0)):
            self.setUp()
            self.stat("minecraft.custom:minecraft.jump")
            self.at(60_000); self.dimension("overworld", "the_nether")
            self.at(60_000); self.dimension("overworld", "the_end")
            self.at(200_000); self.stat("minecraft.used:minecraft.white_bed", 4)  # a late perch: fine
            self.at(wait); self.stat("minecraft.killed:minecraft.ender_dragon")
            self.assertEqual(self.p.summary(None)["columns"]["one_cycle_hit"], hit)

    def test_one_cycle_with_a_bed_kill(self):
        """A bed or anchor kill isn't the player's (no kill stat): leaving through the exit portal
        says the last blast killed the dragon. Anchors placed early and a bed placed to land on and
        broken again aren't the first blast."""
        for last_bed, hit in ((3_000, 1), (40_000, 0)):
            self.setUp()
            self.stat("minecraft.custom:minecraft.jump")
            self.at(60_000); self.dimension("overworld", "the_nether")
            self.at(60_000); self.dimension("overworld", "the_end")
            self.at(5_000); self.stat("minecraft.used:minecraft.white_bed")    # to land on
            self.at(1_000); self.stat("minecraft.mined:minecraft.white_bed")
            self.at(10_000); self.stat("minecraft.used:minecraft.respawn_anchor", 3)  # set up early
            self.at(60_000); self.stat("minecraft.used:minecraft.white_bed")
            self.at(last_bed); self.stat("minecraft.used:minecraft.white_bed")
            self.assertIsNone(self.p.summary(None)["columns"]["one_cycle_hit"])  # still fighting
            self.at(15_000); self.send("respawn", {"was_alive": True})
            self.dimension("the_end", "overworld")
            self.assertEqual(self.p.summary(None)["columns"]["one_cycle_hit"], hit)

    def test_structureless(self):
        self.stat("minecraft.custom:minecraft.jump")
        self.at(30_000); self.dimension("overworld", "the_nether")
        c = self.p.summary(None)["columns"]
        self.assertEqual((c["last_structure"], c["bucket_1"], c["bucket_2"]), ("", 0, 30_000))

    def test_nothing_after_lan(self):
        self.send("game_info", {"open_to_lan": True, "cheats_allowed": True})
        self.dimension("overworld", "the_nether")
        self.assertEqual(self.p.summary(None)["nether"], {})


def write_ghost(folder, ticks):
    """ticks: [(time ms, x, z)]."""
    ghosts = Path(folder) / "ghosts"
    ghosts.mkdir(exist_ok=True)
    data = b"".join(GHOST_RECORD.pack(t, x, 64.0, z, 0.0, 0.0, 20.0, 0, 0x20) for t, x, z in ticks)
    (ghosts / "player.ghost").write_bytes(data)
    return data


class GhostTest(unittest.TestCase):
    def test_positions(self):
        with tempfile.TemporaryDirectory() as d:
            data = write_ghost(d, [(1000 + 50 * i, 3.0 * i, 4.0 * i) for i in range(11)])
            ghost = Ghost.read(Path(d), 1000)
            self.assertEqual(ghost.position(1120), {"x": 6.0, "y": 64.0, "z": 8.0})  # the tick at or before
            self.assertIsNone(ghost.position(900))                        # before the ghost starts
            self.assertIsNone(ghost.position(9000))                       # long after it ends
            (Path(d) / "ghosts" / "player.ghost").write_bytes(data[:-3])  # not whole records: not read
            self.assertIsNone(Ghost.read(Path(d), 1000))

    def test_straight_line_distances(self):
        p = PhaseTracker()
        t = [1_000_000]

        def send(kind, data, ms=0):
            t[0] += ms
            p.event({"time": t[0], "type": kind, "data": data, "speedrunigt": {"igt": t[0] - 999_000}})

        send("dimension", {"old_dimension": None, "dimension": "minecraft:overworld", "position": {"x": 0, "y": 70, "z": 0}})
        send("inside_structures", {"structures": ["minecraft:shipwreck"]}, 10_000)       # at 300, 400
        send("inside_structures", {"structures": []}, 10_000)                             # left at 300, 420
        send("inside_structures", {"structures": ["minecraft:village"]}, 10_000)         # at 300, 1000
        send("inside_structures", {"structures": []}, 10_000)                             # left at 300, 1040
        send("dimension", {"old_dimension": "minecraft:overworld", "dimension": "minecraft:the_nether",
                           "old_position": {"x": 300, "y": 60, "z": 1100}, "position": {"x": 37, "y": 60, "z": 137}}, 10_000)
        send("inside_structures", {"structures": ["minecraft:bastion_remnant"]}, 30_000)  # at 37, 237
        where = {1_010_000: (300, 400), 1_020_000: (300, 420), 1_030_000: (300, 1000), 1_040_000: (300, 1040),
                 1_080_000: (37, 237)}
        with tempfile.TemporaryDirectory() as d:
            write_ghost(d, [(time, x, z) for time, (x, z) in sorted(where.items())])
            s = p.summary(Ghost.read(Path(d), 1_000_000))
        self.assertEqual(s["columns"]["spawn_to_structures"], 500 + 600)
        self.assertEqual(s["overworld"]["to_nether"]["distance"], 60)
        self.assertEqual(s["columns"]["to_first_structure"], 100)


if __name__ == "__main__":
    unittest.main()
