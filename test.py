"""Exercise the packaged ARM64 client and server with simulated Horizon and LCD."""
from struct import pack, unpack_from
from unicorn import Uc, UC_ARCH_ARM64, UC_MODE_ARM, UC_HOOK_CODE, UC_HOOK_INTR, UC_HOOK_MEM_WRITE
from unicorn.arm64_const import (UC_ARM64_REG_X0 as X0, UC_ARM64_REG_X1 as X1,
    UC_ARM64_REG_X2 as X2, UC_ARM64_REG_X19 as X19, UC_ARM64_REG_LR as LR,
    UC_ARM64_REG_PC as PC, UC_ARM64_REG_SP as SP, UC_ARM64_REG_TPIDRRO_EL0 as TP)
from build import SD, OUT, OVL, NSP, ZipFile, lz4, sha256

TLS, STACK, GUI, END = 0x50000, 0x60000, 0x61000, 0x62000
DSI, DC, CLK = 0x70000, 0x71000, 0x73000


def load_helper(nsp):
    size = unpack_from("<Q", nsp, 24)[0]
    assert unpack_from("<Q", nsp, 40)[0] == size
    assert nsp[96+size:] == (SD/NSP).read_bytes()[-1032:]
    nso = nsp[96:96+size]
    image = bytearray(0x7000)
    for i in range(3):
        off, addr, length = unpack_from("<III", nso, 16+16*i)
        count = unpack_from("<I", nso, 96+4*i)[0]
        data = lz4.block.decompress(nso[off:off+count], length)
        assert sha256(data).digest() == nso[160+32*i:192+32*i]
        image[addr:addr+length] = data
    return bytes(image)


def cpu(code):
    m = Uc(UC_ARCH_ARM64, UC_MODE_ARM)
    m.mem_map(0, 0x80000)
    m.mem_write(0, code)
    m.reg_write(SP, STACK)
    m.reg_write(TP, TLS)
    m.reg_write(LR, END)
    return m


def run(m, start, end):
    m.emu_start(start, end, count=20000)
    assert m.reg_read(PC) == end, hex(m.reg_read(PC))


def request(overlay, pid, cmd):
    m = cpu(overlay)
    m.reg_write(X19, GUI)
    m.mem_write(STACK+0x38, pack("<Q", pid))
    run(m, 0x688c, 0x6890)
    m.mem_write(GUI+0x30, pack("<I", cmd))
    m.reg_write(X0, GUI)
    run(m, 0x6c84, 0x130c8)
    name = bytes(m.mem_read(m.reg_read(X1), 12)).split(b"\0")[0]
    # First poll sees either a stale server or a helper still starting.
    m.reg_write(X0, 0x10601 if name in closed else 0xf201)
    m.reg_write(X1, 0)
    run(m, 0x130cc, 0x6cdc)
    if name in closed:
        m.reg_write(X1, 3 * 19200000)  # expired startup deadline
        run(m, 0x6ce0, 0x6d28)
        assert unpack_from("<III", m.mem_read(GUI+0x3c, 12)) == (9, 23, 0x10601)
        return m, name, None
    m.reg_write(X1, 192000)
    run(m, 0x6ce0, 0x6cd8)
    m.reg_write(X0, GUI)
    run(m, 0x6c84, 0x130c8)
    assert bytes(m.mem_read(m.reg_read(X1), 12)) == name+b"\0"
    m.reg_write(X0, 0)
    m.reg_write(X1, 21)
    run(m, 0x130cc, 0x130d8)
    return m, name, bytes(m.mem_read(TLS, 12))


def check(pid, cmd, follow, expected, busy=False):
    client, name, msg = request(ovl, pid, cmd or 5)  # cmd=0 drops the connection attempt
    assert len(name) == 11 and name not in closed
    m = cpu(helper)
    m.mem_write(0x7048, pack("<QQQ", DSI, DC, CLK))
    for addr, value in [(CLK+16, 1<<27), (CLK+20, 1<<16), (DC+0xc8, 0x20),
                        (DC+0x1024, 0x050002d0), (DSI+0x2c, 1), (DSI+0x40, 2),
                        (DSI+0x4c, int(busy))]:
        m.mem_write(addr, pack("<I", value))
    events, sent, replies = [], [], []
    pending = [msg]
    if follow:
        pending.append(pack("<III", 16+follow, 1, 0x46313832))

    def stub(m, addr, size, data):
        m.reg_write(X0, 0)
        m.reg_write(PC, m.reg_read(LR))

    def syscall(m, intno, data):
        svc = unpack_from("<I", m.mem_read(m.reg_read(PC)-4, 4))[0] >> 5 & 0xffff
        x1, x2 = m.reg_read(X1), m.reg_read(X2)
        rc, result = 0, 0
        if svc == 0x24:
            assert x1 == 0xffff8001
            result = pid
        elif svc == 0x71:
            assert bytes(m.mem_read(x1, 12)) == name+b"\0"
            events.append("register" if x2 else "unlink")
            result = 11
        elif svc == 0x18:
            if not cmd:
                rc = 0xea01
        elif svc == 0x41:
            assert x1 == 11
            events.append("accept")
            result = 12
        elif svc == 0x43:
            if not x2:
                replies.append(bytes(m.mem_read(TLS, 96)))
                rc = 0xea01
            elif pending:
                assert events[-1] == "unlink"
                m.mem_write(TLS, pending.pop(0))
            else:
                rc = 0xea01
        elif svc == 0x16:
            events.append(m.reg_read(X0))
        else:
            assert svc == 0xb, hex(svc)
        m.reg_write(X0, rc)
        m.reg_write(X1, result)

    for fn in (0x1850, 0x650, 0x49c, 0x1a00):  # sm, hardware discovery, handheld mode, sm exit
        m.hook_add(UC_HOOK_CODE, stub, begin=fn, end=fn)
    m.hook_add(UC_HOOK_INTR, syscall)
    m.hook_add(UC_HOOK_MEM_WRITE, lambda m,t,a,s,v,d: sent.append(v),
               begin=DSI+0x28, end=DSI+0x28)
    run(m, 0x174, END)
    assert events == (["register","accept","unlink",12,11] if cmd else ["register","unlink",11]), events
    assert sent == expected, sent
    if cmd:
        client.mem_write(TLS, replies[0])
        client.reg_write(X0, 0)
        run(client, 0x6940, 0x6a0c)
        assert client.mem_read(GUI+0x38, 84) == replies[0][12:]
        assert unpack_from("<I", replies[0], 16)[0] == (6 if busy else 0)
    closed.add(name)
    print(name.decode(), cmd, follow, [hex(x) for x in sent], "OK")


with ZipFile(OUT) as z:
    assert z.testzip() is None
    ovl, helper = z.read(OVL), load_helper(z.read(NSP))
assert ovl.count(b"0.2.1") == 3
closed = {b"flip180v2"}
assert request((SD/OVL).read_bytes(), 101, 1)[2] is None
print("0.2.0 simulated stale port: code=9 stage=port rc=00010601")
check(101, 5, None, [])
check(102, 1, 3, [0x33615])
check(103, 1, 4, [0x33615, 0x3615])
check(104, 1, None, [0x33615, 0x3615])
check(105, 2, None, [0x3615])
check(106, 1, None, [], busy=True)
check(0xabcdef10, 0, None, [])
