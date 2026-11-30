"""How open the nether is between two points, read from the world's saved chunks.

For a route (say, the nether portal to the bastion), every chunk the straight line between the
two chunks' centres crosses is read, and its blocks from y 30 to 90 are counted: the share that
is open (air, lava, and anything with nothing to dig through) is the route's openness. More open
terrain is faster to cross; walls have to be dug through.

Optionally (before the bastion's fire resistance: bucket 3, and bucket 5 when the fortress
comes first) a lava ocean counts as closed: a column with lava
at the ocean's surface (y 31; the nether's sea level is 32) and nothing solid above it up to
y 90 has to be bridged, so all its blocks in the band count as closed.

Reads Minecraft 1.16's Anvil region files (saves/<world>/DIM-1/region/r.X.Z.mca) with the
standard library only. The saved world already has the player's own tunnels and bridges in it,
but a tunnel is a tiny part of a chunk's 16 x 16 x 61 blocks.
"""

import gzip
import math
import struct
import zlib
from pathlib import Path

Y_LOW, Y_HIGH = 30, 90                   # the band counted (inclusive)
AIR = {"minecraft:air", "minecraft:cave_air", "minecraft:void_air", "minecraft:fire", "minecraft:soul_fire",
       "minecraft:crimson_roots", "minecraft:warped_roots", "minecraft:nether_sprouts",
       "minecraft:weeping_vines", "minecraft:weeping_vines_plant", "minecraft:twisting_vines",
       "minecraft:twisting_vines_plant", "minecraft:crimson_fungus", "minecraft:warped_fungus",
       "minecraft:brown_mushroom", "minecraft:red_mushroom"}  # nothing to dig through
LAVA = {"minecraft:lava"}
OCEAN_Y = 31                             # the lava ocean's surface (sea level 32)


# ---- NBT (just enough to read a chunk) ----

def _read_nbt(data, pos, tag):
    if tag == 1:
        return data[pos], pos + 1
    if tag == 2:
        return struct.unpack_from(">h", data, pos)[0], pos + 2
    if tag == 3:
        return struct.unpack_from(">i", data, pos)[0], pos + 4
    if tag == 4:
        return struct.unpack_from(">q", data, pos)[0], pos + 8
    if tag == 5:
        return struct.unpack_from(">f", data, pos)[0], pos + 4
    if tag == 6:
        return struct.unpack_from(">d", data, pos)[0], pos + 8
    if tag == 7:
        n = struct.unpack_from(">i", data, pos)[0]
        return data[pos + 4:pos + 4 + n], pos + 4 + n
    if tag == 8:
        n = struct.unpack_from(">H", data, pos)[0]
        return data[pos + 2:pos + 2 + n].decode("utf-8", "replace"), pos + 2 + n
    if tag == 9:
        item, n = data[pos], struct.unpack_from(">i", data, pos + 1)[0]
        pos += 5
        out = []
        for _ in range(n):
            value, pos = _read_nbt(data, pos, item)
            out.append(value)
        return out, pos
    if tag == 10:
        out = {}
        while True:
            item = data[pos]
            pos += 1
            if item == 0:
                return out, pos
            n = struct.unpack_from(">H", data, pos)[0]
            name = data[pos + 2:pos + 2 + n].decode("utf-8", "replace")
            out[name], pos = _read_nbt(data, pos + 2 + n, item)
    if tag == 11:
        n = struct.unpack_from(">i", data, pos)[0]
        return list(struct.unpack_from(f">{n}i", data, pos + 4)), pos + 4 + 4 * n
    if tag == 12:
        n = struct.unpack_from(">i", data, pos)[0]
        return list(struct.unpack_from(f">{n}q", data, pos + 4)), pos + 4 + 8 * n
    raise ValueError(f"unknown NBT tag {tag}")


def _chunk(region_dir, cx, cz, cache):
    """A chunk's NBT ("Level" compound), or None if it isn't saved."""
    key = (cx >> 5, cz >> 5)
    if key not in cache:
        try:
            cache[key] = (Path(region_dir) / f"r.{key[0]}.{key[1]}.mca").read_bytes()
        except OSError:
            cache[key] = None
    data = cache[key]
    if not data:
        return None
    i = 4 * ((cx & 31) + (cz & 31) * 32)
    offset = int.from_bytes(data[i:i + 3], "big") * 4096
    if not offset or offset + 5 > len(data):
        return None
    length, compression = int.from_bytes(data[offset:offset + 4], "big"), data[offset + 4]
    raw = data[offset + 5:offset + 4 + length]
    try:
        raw = zlib.decompress(raw) if compression == 2 else gzip.decompress(raw) if compression == 1 else None
    except (zlib.error, OSError):
        return None
    if raw is None or raw[0] != 10:
        return None
    root, _ = _read_nbt(raw, 3 + struct.unpack_from(">H", raw, 1)[0], 10)
    return root.get("Level")


SOLID, OPEN, LIQUID = 0, 1, 2


def _kinds(level, y_low, y_high):
    """{y: [kind of each of the layer's 256 blocks, index z * 16 + x]} for y_low..y_high."""
    sections = {s.get("Y"): s for s in level.get("Sections") or [] if isinstance(s, dict)}
    layers = {}
    for sy in range(y_low // 16, y_high // 16 + 1):
        lo, hi = max(y_low, sy * 16), min(y_high, sy * 16 + 15)
        section = sections.get(sy)
        palette, states = (section or {}).get("Palette"), (section or {}).get("BlockStates")
        if not palette or not states:  # a section that isn't saved is all air
            for y in range(lo, hi + 1):
                layers[y] = [OPEN] * 256
            continue
        kinds = [OPEN if p.get("Name") in AIR else LIQUID if p.get("Name") in LAVA else SOLID for p in palette]
        bits = max(4, (len(palette) - 1).bit_length())
        per_long, mask = 64 // bits, (1 << bits) - 1
        for y in range(lo, hi + 1):
            base = (y - sy * 16) * 256
            layer = []
            for index in range(base, base + 256):
                value = ((states[index // per_long] & 0xFFFFFFFFFFFFFFFF) >> ((index % per_long) * bits)) & mask
                layer.append(kinds[value] if value < len(kinds) else SOLID)
            layers[y] = layer
    return layers


def chunk_counts(level, ocean_closed=False):
    """(open blocks, all blocks) from y Y_LOW to Y_HIGH in a chunk: air and lava are open, but
    with ocean_closed, every block in a lava ocean column is closed."""
    layers = _kinds(level, min(Y_LOW, OCEAN_Y), Y_HIGH)
    band = range(Y_LOW, Y_HIGH + 1)
    open_blocks = 0
    for column in range(256):
        if ocean_closed and layers[OCEAN_Y][column] == LIQUID and all(
                layers[y][column] != SOLID for y in range(OCEAN_Y + 1, Y_HIGH + 1)):
            continue  # open lava ocean: has to be bridged
        open_blocks += sum(1 for y in band if layers[y][column] != SOLID)
    return open_blocks, 256 * len(band)


def route_chunks(a, b):
    """The chunks the line between the centres of a's and b's chunks crosses, in order."""
    ax, az = (math.floor(a["x"]) >> 4) * 16 + 8, (math.floor(a["z"]) >> 4) * 16 + 8
    bx, bz = (math.floor(b["x"]) >> 4) * 16 + 8, (math.floor(b["z"]) >> 4) * 16 + 8
    steps = max(1, int(math.hypot(bx - ax, bz - az)))
    seen = []
    for k in range(steps + 1):
        x, z = ax + (bx - ax) * k / steps, az + (bz - az) * k / steps
        c = (math.floor(x) >> 4, math.floor(z) >> 4)
        if not seen or seen[-1] != c:
            seen.append(c)
    return seen


def openness(region_dir, a, b, ocean_closed=False):
    """Percent of open blocks (y 30-90) in the chunks between points a and b ({x, z}, nether
    coordinates), or None if none of them is saved. ocean_closed: lava oceans count as closed."""
    if not a or not b:
        return None
    cache, open_blocks, total = {}, 0, 0
    for cx, cz in route_chunks(a, b):
        level = _chunk(region_dir, cx, cz, cache)
        if level is None:
            continue
        o, t = chunk_counts(level, ocean_closed)
        open_blocks += o
        total += t
    return round(100 * open_blocks / total, 1) if total else None


def has_structure(region_dir, x, z, name):
    """Whether the saved chunk holding block (x, z) starts the structure `name` (e.g.
    "buried_treasure"). False if the chunk isn't saved."""
    level = _chunk(region_dir, math.floor(x) >> 4, math.floor(z) >> 4, {})
    starts = ((level or {}).get("Structures") or {}).get("Starts") or {}
    start = starts.get(name) or starts.get(f"minecraft:{name}")
    return bool(start) and start.get("id") != "INVALID"


# ---- Bastions: type and layout, from the structure's pieces ----

# A bastion's pieces name their templates (bastion/<group>/...). The groups by type:
BASTION_TYPES = {"units": "housing", "hoglin_stable": "stables", "treasure": "treasure", "bridge": "bridge"}
# The chests on each rampart template (from the 1.16.1 templates): single is 1 chest, double 2
# single chests, triple a double chest and a single one, ruin none.
RAMPARTS = {
    "units/ramparts/ramparts_0": "triple", "units/ramparts/ramparts_1": "single", "units/ramparts/ramparts_2": "ruin",
    "bridge/ramparts/rampart_0": "single", "bridge/ramparts/rampart_1": "triple",
    "hoglin_stable/ramparts/ramparts_1": "triple", "hoglin_stable/ramparts/ramparts_2": "double",
    "hoglin_stable/ramparts/ramparts_3": "single",
}
# Stables: the lower section under a side rampart has gold (side_wall_1, 12 gold blocks: a good
# gap) or a chest and no gold (side_wall_0).
GOLD_GAP = "hoglin_stable/walls/side_wall_1"
# Bridge: the triple rampart and the plate on its side. Entering into them, at rampart height
# (from y 56; not through the wall under it), is entering from the triple (triple-to-chalice).
BRIDGE_TRIPLE = ("bridge/ramparts/rampart_1", "bridge/rampart_plates/plate_0")
# Stables: the front (the starting stairs' side of the middle wall) for the start piece's rotation.
FRONT = {"NONE": (1, 0), "CLOCKWISE_90": (0, 1), "CLOCKWISE_180": (-1, 0), "COUNTERCLOCKWISE_90": (0, -1)}
BASTION_RADIUS = 6  # chunks around a point searched for the bastion's start


def _centre(bb):
    return (bb[0] + bb[3]) / 2, (bb[2] + bb[5]) / 2


def _on(piece, base):
    """Whether piece sits on base (its centre inside base's box, seen from above)."""
    x, z = _centre(piece["BB"])
    bb = base["BB"]
    return bb[0] <= x <= bb[3] and bb[2] <= z <= bb[5]


def bastion_at(region_dir, x, z, y=None):
    """(type, layout, via_triple) of the bastion whose box holds nether block (x, z), or None if
    no saved chunk nearby starts one that does. via_triple: for a bridge, whether (x, y, z) is in
    its triple rampart or plate (BRIDGE_TRIPLE; None without y), else None. type: housing, stables, treasure or bridge.
    layout:
    - housing: the left rampart (ruin, single or triple; the right one is always a triple);
    - bridge: its ramparts left and right, seen from the front (the bridge's side): "triple / single";
    - stables: the ramparts left to right seen from the front (the starting stairs), then which
      side gaps have gold ("single / single / triple, gold left");
    - treasure: "" (always the same)."""
    cache, cx0, cz0 = {}, math.floor(x) >> 4, math.floor(z) >> 4
    for cx in range(cx0 - BASTION_RADIUS, cx0 + BASTION_RADIUS + 1):
        for cz in range(cz0 - BASTION_RADIUS, cz0 + BASTION_RADIUS + 1):
            starts = ((_chunk(region_dir, cx, cz, cache) or {}).get("Structures") or {}).get("Starts") or {}
            start = starts.get("minecraft:bastion_remnant") or starts.get("bastion_remnant")
            bb = (start or {}).get("BB")
            if not start or start.get("id") == "INVALID" or not bb or not (bb[0] <= x <= bb[3] and bb[2] <= z <= bb[5]):
                continue
            pieces = []
            for child in start.get("Children") or []:
                location = (child.get("pool_element") or {}).get("location") or ""
                if "bastion/" in location and child.get("BB"):
                    pieces.append({"t": location.split("bastion/", 1)[1], "BB": child["BB"], "rot": child.get("rotation")})
            if not pieces:
                return None
            kind = BASTION_TYPES.get(pieces[0]["t"].split("/")[0])
            if not kind:
                return None
            via = _over_triple(pieces, x, z, y) if kind == "bridge" and y is not None else None
            return kind, _layout(kind, pieces), via
    return None


def _over_triple(pieces, x, z, y):
    """Whether (x, y, z) is in the triple rampart or its plate (at or above its bottom: the
    rampart starts at y 56, on its wall), within a block (positions aren't whole blocks)."""
    return any(p["t"] in BRIDGE_TRIPLE and p["BB"][0] <= x <= p["BB"][3] + 1 and p["BB"][2] <= z <= p["BB"][5] + 1
               and y >= p["BB"][1] for p in pieces)


def _layout(kind, pieces):
    ramparts = [p for p in pieces if p["t"] in RAMPARTS]
    if kind == "bridge":
        # The front is the side the bridge sticks out from the entrance; left and right as seen
        # from there (looking along the bridge at the bastion).
        entrance = next((p for p in pieces if p["t"] == "bridge/starting_pieces/entrance_base"), None)
        bridge = next((p for p in pieces if p["t"] == "bridge/bridge_pieces/bridge"), None)
        if not entrance or not bridge or len(ramparts) != 2:
            return ""
        (ex, ez), (bx, bz) = _centre(entrance["BB"]), _centre(bridge["BB"])
        fx, fz = (1 if bx > ex else -1, 0) if abs(bx - ex) > abs(bz - ez) else (0, 1 if bz > ez else -1)
        left = lambda p: (_centre(p["BB"])[0] - ex) * -fz + (_centre(p["BB"])[1] - ez) * fx > 0
        ordered = sorted(ramparts, key=lambda p: not left(p))  # the left one first
        return " / ".join(RAMPARTS[p["t"]] for p in ordered)
    if kind == "housing":
        walls = [p for p in pieces if p["t"] == "units/walls/connected_wall"]
        left = next((p for p in ramparts if walls and _on(p, walls[0])), None)
        return RAMPARTS[left["t"]] if left else ""
    if kind == "stables":
        base = next((p for p in pieces if p["t"] == "hoglin_stable/walls/wall_base"), None)
        fx, fz = FRONT.get(pieces[0]["rot"] or "NONE", (1, 0))
        if not base:
            return ""
        bx, bz = _centre(base["BB"])

        def side(p):  # > 0 left, < 0 right, seen from the front (facing the way back from it)
            x, z = _centre(p["BB"])
            return (x - bx) * -fz + (z - bz) * fx
        sides = {"left": [], "middle": [], "right": []}
        for p in ramparts:
            s = side(p)
            sides["middle" if abs(s) < 4 else "left" if s > 0 else "right"].append(RAMPARTS[p["t"]])
        gaps = [p for p in pieces if p["t"].startswith("hoglin_stable/walls/side_wall")]
        gold = [("left" if side(p) > 0 else "right") for p in gaps if p["t"] == GOLD_GAP]
        where = "both" if len(gold) == 2 else gold[0] if gold else "neither"
        order = " / ".join(sides[k][0] if sides[k] else "?" for k in ("left", "middle", "right"))
        return f"{order}, gold {where}"
    return ""
