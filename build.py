"""Rebuild the local Flip180 0.2.0 SD package with per-process ports."""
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
OUT = ROOT / "Flip180-0.2.1-SD.zip"


def assemble(helper):
    with TemporaryDirectory() as tmp:
        obj, raw = Path(tmp)/"ports.o", Path(tmp)/"ports.bin"
        flags = ["-DHELPER"] if helper else []
        run(["clang", "--target=aarch64-none-elf", *flags, "-c", ROOT/"ports.S", "-o", obj], check=True)
        run(["llvm-objcopy", "-O", "binary", "-j", ".text", obj, raw], check=True)
        return raw.read_bytes()


def patch_overlay(data):
    patch = assemble(False)
    if len(patch) > 0x34000 or any(data[0x33da0:0x34000]):
        raise ValueError("Overlay text padding")
    ovl = bytearray(data.replace(b"0.2.0", b"0.2.1"))
    ovl[0x688c:0x6890] = patch[0x688c:0x6890]
    ovl[0x6c9c:0x6ca4] = patch[0x6c9c:0x6ca4]
    ovl[0x33da0:len(patch)] = patch[0x33da0:]
    return ovl


def patch_helper(data):
    # This pinned PFS0 contains main followed by main.npdm.
    header = bytearray(data[:96])
    size = unpack_from("<Q", header, 24)[0]
    nso = data[96:96+size]
    h = bytearray(nso[:256])
    ro, rw = (unpack_from("<I", h, i)[0] for i in (32, 48))
    text = bytearray(lz4.block.decompress(nso[256:ro], 0x3850))
    patch = assemble(True)
    text[0x1b0:0x1bc] = patch[0x1b0:0x1bc]
    text[0x1fc:0x200] = patch[0x1fc:0x200]
    text[0x304:0x310] = patch[0x304:0x310]
    text.extend(patch[0x3850:])
    text.extend(bytes(-len(text) % 16))
    if len(text) > 0x4000:
        raise ValueError("NSO text overlaps rodata")
    blob = lz4.block.compress(bytes(text), store_size=False)
    delta = 256 + len(blob) - ro
    for offset, value in [(24, len(text)), (32, ro+delta), (48, rw+delta), (96, len(blob))]:
        pack_into("<I", h, offset, value)
    h[160:192] = sha256(text).digest()
    pack_into("<Q", header, 24, size+delta)
    pack_into("<Q", header, 40, size+delta)
    return header + h + blob + data[96+ro:]


if __name__ == "__main__":
    ovl, nsp = (SD/OVL).read_bytes(), (SD/NSP).read_bytes()
    if (sha256(ovl).hexdigest() != "ad661bfcb7d2d9f66093fab6d3d82233eb7821b513f3844e6f8d15875608d97c"
            or sha256(nsp).hexdigest() != "ecf55b23f8d3945091f33298d5f0eec5a74eae4b5880f4c9f9b3d5bbedd872c2"):
        raise ValueError("Expected the original Flip180 0.2.0 SD files")
    new_ovl, new_nsp = patch_overlay(ovl), patch_helper(nsp)
    with ZipFile(OUT, "w", ZIP_DEFLATED) as z:
        z.writestr(OVL, new_ovl)
        z.writestr(NSP, new_nsp)
        z.write(SD/"Flip180/LICENSE", "Flip180/LICENSE")
        z.write(ROOT/"0.2.1.md", "Flip180/README.md")
    print(OUT)

