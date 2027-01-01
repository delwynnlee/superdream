"""Generate local, original GBA programs from source. No installed ROMs needed."""

from pathlib import Path
import struct

from ios.Packages.Grove import fixture


def brook():
    program = fixture.assemble(Path(__file__).with_name("fixtures") / "Brook.s")
    tiles = bytes([1, 0, 0, 2, 0, 1,
                   0, 0, 0, 2, 0, 0,
                   0, 3, 3, 3, 3, 0,
                   1, 0, 0, 2, 0, 1])
    colors = (0x39C764, 0x174632, 0x419EDF, 0xD6905B)
    palette = [struct.pack("<H", fixture.color(c)) * 40 for c in colors]
    painting = b"".join(b"".join(palette[t] for t in tiles[i:i+6]) * 40
                        for i in range(0, len(tiles), 6))
    return program + tiles + painting
