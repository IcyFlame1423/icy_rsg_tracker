import unittest

from icy_rsg_tracker import terrain


def section(y, fill):
    """A 16x16x16 section: fill(x, y, z) -> block name, packed the way 1.16 saves it."""
    names, states = [], []
    for i in range(4096):
        name = fill(i % 16, y * 16 + i // 256, (i // 16) % 16)
        if name not in names:
            names.append(name)
        states.append(names.index(name))
    bits = max(4, (len(names) - 1).bit_length())
    per_long = 64 // bits
    longs = []
    for k in range(0, 4096, per_long):
        word = 0
        for j, value in enumerate(states[k:k + per_long]):
            word |= value << (j * bits)
        longs.append(word - (1 << 64) if word >= 1 << 63 else word)
    return {"Y": y, "Palette": [{"Name": n} for n in names], "BlockStates": longs}


class TerrainTest(unittest.TestCase):
    def test_counts_open_blocks_in_the_band(self):
        # Solid below y 60, air above; lava fills y 30-39.
        def fill(x, y, z):
            if 30 <= y < 40:
                return "minecraft:lava"
            return "minecraft:netherrack" if y < 60 else "minecraft:air"
        level = {"Sections": [section(y, fill) for y in range(0, 8) if y != 5]}  # y 80-95: not saved, all air
        open_blocks, total = terrain.chunk_counts(level)
        self.assertEqual(total, 61 * 256)
        self.assertEqual(open_blocks, (90 - 60 + 1) * 256 + 10 * 256)  # lava counts as open

    def test_a_lava_ocean_is_closed_for_bucket_3(self):
        # Lava up to y 31 (the ocean); above it, half the chunk (x < 8) open to the roof, the
        # other half with a netherrack ledge at y 50.
        def fill(x, y, z):
            if y <= 31:
                return "minecraft:lava"
            return "minecraft:netherrack" if x >= 8 and y == 50 else "minecraft:air"
        level = {"Sections": [section(y, fill) for y in range(0, 8)]}
        open_blocks, _ = terrain.chunk_counts(level)
        self.assertEqual(open_blocks, 61 * 256 - 128)             # only the ledge is solid
        ocean, _ = terrain.chunk_counts(level, ocean_closed=True)
        self.assertEqual(ocean, 128 * 60)                          # open-sky ocean half: closed

    def test_route_chunks_follow_the_line_between_chunk_centres(self):
        self.assertEqual(terrain.route_chunks({"x": 1, "z": 1}, {"x": 40, "z": 2}), [(0, 0), (1, 0), (2, 0)])
        diagonal = terrain.route_chunks({"x": 0, "z": 0}, {"x": 47, "z": 47})
        self.assertEqual((diagonal[0], diagonal[-1]), ((0, 0), (2, 2)))

    def test_structure_start_in_a_chunk(self):
        import struct, tempfile, zlib
        from pathlib import Path

        def nbt_compound(d):  # just enough NBT writing for this test
            out = b""
            for k, v in d.items():
                key = struct.pack(">H", len(k)) + k.encode()
                if isinstance(v, dict):
                    out += b"\x0a" + key + nbt_compound(v)
                else:
                    out += b"\x08" + key + struct.pack(">H", len(v)) + v.encode()
            return out + b"\x00"
        level = {"Level": {"Structures": {"Starts": {"buried_treasure": {"id": "minecraft:buried_treasure"},
                                                      "village": {"id": "INVALID"}}}}}
        data = zlib.compress(b"\x0a\x00\x00" + nbt_compound(level))
        chunk = struct.pack(">IB", len(data) + 1, 2) + data
        region = bytearray(8192)
        i = 4 * ((-7 & 31) + (-11 & 31) * 32)          # chunk (-7, -11) of region r.-1.-1
        region[i:i + 4] = (2 << 8 | 1).to_bytes(4, "big")  # at sector 2, 1 sector long
        region += chunk + bytes(-len(chunk) % 4096)
        with tempfile.TemporaryDirectory() as d:
            (Path(d) / "r.-1.-1.mca").write_bytes(bytes(region))
            self.assertTrue(terrain.has_structure(d, -102.3, -166.8, "buried_treasure"))   # in chunk (-7, -11)
            self.assertFalse(terrain.has_structure(d, -102.3, -166.8, "village"))          # not generated there
            self.assertFalse(terrain.has_structure(d, -90.0, -166.8, "buried_treasure"))  # the next chunk: not saved

    def test_bastion_layouts(self):
        """Pieces as saved in real worlds (#40443's stables, New World (1)'s housing, #39422's
        bridge): the start piece first, boxes [x0, y0, z0, x1, y1, z1]."""
        def piece(t, x0, z0, x1, z1, rot="NONE"):
            return {"t": t, "BB": [x0, 0, z0, x1, 0, z1], "rot": rot}
        stables = [piece("hoglin_stable/air_base", -192, 324, -119, 395),
                   piece("hoglin_stable/walls/wall_base", -176, 352, -161, 367),
                   piece("hoglin_stable/ramparts/ramparts_3", -176, 352, -161, 367),
                   piece("hoglin_stable/walls/side_wall_1", -178, 368, -163, 383, "COUNTERCLOCKWISE_90"),
                   piece("hoglin_stable/walls/side_wall_0", -178, 336, -163, 351, "COUNTERCLOCKWISE_90"),
                   piece("hoglin_stable/ramparts/ramparts_3", -178, 368, -163, 383),
                   piece("hoglin_stable/ramparts/ramparts_1", -178, 336, -163, 351)]
        self.assertEqual(terrain._layout("stables", stables), "single / single / triple, gold left")
        # Turned around (the front the other way): left and right swap.
        turned = [dict(p, rot="CLOCKWISE_180") if i == 0 else p for i, p in enumerate(stables)]
        self.assertEqual(terrain._layout("stables", turned), "triple / single / single, gold right")
        housing = [piece("units/air_base", 3, 112, 48, 157, "CLOCKWISE_90"),
                   piece("units/walls/wall_base", 15, 96, 30, 111), piece("units/walls/connected_wall", -1, 96, 14, 111),
                   piece("units/ramparts/ramparts_0", 15, 96, 30, 111), piece("units/ramparts/ramparts_2", -1, 96, 14, 111)]
        self.assertEqual(terrain._layout("housing", housing), "ruin")
        bridge = [piece("bridge/starting_pieces/entrance_base", -287, -320, -256, -305),
                  piece("bridge/ramparts/rampart_1", -303, -318, -288, -303),
                  piece("bridge/ramparts/rampart_0", -255, -318, -240, -303),
                  piece("bridge/bridge_pieces/bridge", -278, -351, -263, -321)]  # to the north
        bridge[1]["BB"][1], bridge[1]["BB"][4] = 56, 87  # the triple's height, on its wall (y 32-55)
        # Seen from the bridge (north, looking south): the east rampart is on the left.
        self.assertEqual(terrain._layout("bridge", bridge), "single / triple")
        turned = [dict(p, BB=[-p["BB"][3], 0, -p["BB"][5], -p["BB"][0], 0, -p["BB"][2]]) for p in bridge]  # half a turn
        self.assertEqual(terrain._layout("bridge", turned), "single / triple")
        self.assertTrue(terrain._over_triple(bridge, -295, -310, 60))    # into the triple rampart
        self.assertFalse(terrain._over_triple(bridge, -295, -310, 45))   # through the wall under it
        self.assertFalse(terrain._over_triple(bridge, -248, -310, 60))   # the single rampart
        self.assertFalse(terrain._over_triple(bridge, -270, -312, 60))   # the entrance between them
        self.assertEqual(terrain._layout("treasure", [piece("treasure/big_air_full", 0, 0, 40, 40)]), "")

    def test_no_saved_chunks(self):
        self.assertIsNone(terrain.openness("no-such-folder", {"x": 0, "z": 0}, {"x": 100, "z": 0}))


if __name__ == "__main__":
    unittest.main()
