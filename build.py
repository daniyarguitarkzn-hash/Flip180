"""Combine the pinned Flip180 0.2.0 LCD worker and overlay into one 4IFIR NRO."""
from hashlib import sha256
from pathlib import Path
from struct import pack_into, unpack_from
from subprocess import run
from tempfile import TemporaryDirectory
from zipfile import ZipFile, ZIP_DEFLATED
import lz4.block

ROOT = Path(__file__).resolve().parent
SD = ROOT / "base"
OVL = "switch/.overlays/Flip180.ovl"
NSP = "atmosphere/contents/42000000F11F0180/exefs.nsp"
OUT = ROOT / "Flip180-0.3.0-SD.zip"
PREFIX = 0x5000


def assemble():
    with TemporaryDirectory() as tmp:
        obj, raw = Path(tmp)/"worker.o", Path(tmp)/"worker.bin"
        run(["clang", "--target=aarch64-none-elf", "-c", ROOT/"worker.S", "-o", obj], check=True)
        run(["llvm-objcopy", "-O", "binary", "-j", ".text", obj, raw], check=True)
        return raw.read_bytes()


def combine(ovl, nsp):
    if (sha256(ovl).hexdigest() != "ad661bfcb7d2d9f66093fab6d3d82233eb7821b513f3844e6f8d15875608d97c"
            or sha256(nsp).hexdigest() != "ecf55b23f8d3945091f33298d5f0eec5a74eae4b5880f4c9f9b3d5bbedd872c2"):
        raise ValueError("Expected the original Flip180 0.2.0 SD files")
    nso = nsp[96:]
    img = bytearray(PREFIX) + ovl.replace(b"0.2.0", b"0.3.0")
    for start, addr, size_field in [(16, 0, 96), (32, 0x4000, 100)]:
        off, dest, length = unpack_from("<III", nso, start)
        size = unpack_from("<I", nso, size_field)[0]
        if dest != addr or dest+length > PREFIX:
            raise ValueError("Unexpected NSO layout")
        img[dest:dest+length] = lz4.block.decompress(nso[off:off+size], length)

    # Keep the original CRT, MOD0 and RELR tables together at their original
    # relative offsets. Only the loader-facing NRO header sees the prefix.
    img[:128] = img[PREFIX:PREFIX+128]
    for off, delta in [(0, PREFIX//4), (4, PREFIX), (24, PREFIX), (36, PREFIX),
                       (40, PREFIX), (48, PREFIX), (56, 0x9000), (PREFIX+0xfc, 0x9000)]:
        pack_into("<I", img, off, unpack_from("<I", img, off)[0] + delta)

    # Redirect the helper's report, device pointers and service globals to
    # dedicated pages beyond the overlay BSS. Page-relative code stays PIC.
    pages = {0x6000: 0x51000, 0x7000: 0x52000, 0x18000: 0x53000}
    for pc in range(0x174, 0x1ee0, 4):
        op = unpack_from("<I", img, pc)[0]
        if op & 0x9f000000 != 0x90000000:
            continue
        page = pc//4096 + ((op >> 29) & 3) + ((op >> 5) & 0x7ffff)*4
        if page*4096 in pages:
            rel = pages[page*4096]//4096 - pc//4096
            pack_into("<I", img, pc, 0x90000000 | (rel & 3)<<29 | (rel >> 2)<<5 | (op & 31))

    patch = assemble()
    for pos in (0x1b0, 0x308, 0x790, 0x794, 0x1850, 0x1a00, 0x1b20, 0x6d10, 0xb860, 0xbc9c):
        img[pos:pos+4] = patch[pos:pos+4]
    img[0x2000:0x3100] = patch[0x2000:0x3100]
    img[0x397aa:0x397c4] = "Проверка...".encode().ljust(26, b"\0")
    img[0x40:0x60] = sha256(img[0x80:0x39000]).digest()
    return img


if __name__ == "__main__":
    overlay = combine((SD/OVL).read_bytes(), (SD/NSP).read_bytes())
    with ZipFile(OUT, "w", ZIP_DEFLATED) as z:
        z.writestr(OVL, overlay)
        z.write(SD/"Flip180/LICENSE", "Flip180/LICENSE")
        z.write(ROOT/"0.3.0.md", "Flip180/README.md")
    print(OUT)
