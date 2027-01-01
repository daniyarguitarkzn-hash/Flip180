"""Execute consecutive actions on the same packaged NRO with simulated Horizon services."""
from struct import pack, unpack_from
from unicorn import Uc, UC_ARCH_ARM64, UC_MODE_ARM, UC_HOOK_CODE, UC_HOOK_INTR, UC_HOOK_MEM_WRITE
from unicorn.arm64_const import (UC_ARM64_REG_X0 as X0, UC_ARM64_REG_LR as LR,
    UC_ARM64_REG_PC as PC, UC_ARM64_REG_SP as SP, UC_ARM64_REG_TPIDRRO_EL0 as TP)
from build import OUT, OVL, ZipFile

TLS, STACK, GUI, END = 0x60000, 0x65000, 0x66000, 0x68000
DSI, DC, CLK = 0x70000, 0x71000, 0x73000
STATE, ACTIVE = 0x51100, 0x4bf58
with ZipFile(OUT) as z:
    assert z.testzip() is None and not any(n.endswith(".nsp") for n in z.namelist())
    image = z.read(OVL)
assert image.count(b"0.3.0") == 3
assert image[0x4c000:0x4c004] == b"ASET"
assert image[0x50f0:0x50f4] == b"MOD0"


def startup():
    # Exercise the original CRT at a nonzero load address, including RELR.
    n = Uc(UC_ARCH_ARM64, UC_MODE_ARM)
    base = 0x12340000
    n.mem_map(base, 0x70000)
    n.mem_write(base, image[:0x4c000])
    n.mem_write(base+STATE, b"x"*24)
    n.reg_write(SP, base+STACK)

    def permissions(n, intno, data):
        svc = unpack_from("<I", n.mem_read(n.reg_read(PC)-4, 4))[0] >> 5 & 0xffff
        assert svc in (2, 3)
        n.reg_write(X0, 0)

    n.hook_add(UC_HOOK_INTR, permissions)
    n.emu_start(base, base+0x50c0, count=100000)
    assert n.reg_read(PC) == base+0x50c0
    assert not any(n.mem_read(base+STATE, 24))
    assert n.mem_read(base+0x48000, 8) == pack("<Q", base+0x60c0)


startup()
m = Uc(UC_ARCH_ARM64, UC_MODE_ARM)
m.mem_map(0, 0x90000)
m.mem_write(0, image[:0x4c000])
m.mem_write(GUI+0xb0, pack("<Q", GUI+0xc0))
m.mem_write(0x4bfc8, pack("<Q", GUI+0x200))
sent, closed = [], []
model, panel, dock, fail = 1, 0x090010, 0, 0
for addr, value in [(CLK+16, 1<<27), (CLK+20, 1<<16), (DC+0xc8, 0x20),
                    (DC+0x1024, 0x050002d0), (DSI+0x2c, 1), (DSI+0x40, 2)]:
    m.mem_write(addr, pack("<I", value))


def word(addr):
    return unpack_from("<I", m.mem_read(addr, 4))[0]


def run(start, end):
    m.ctl_flush_tb()  # Each context switch uses a different stop address.
    m.emu_start(start, end, count=30000)
    assert m.reg_read(PC) == end, (hex(m.reg_read(PC)), hex(end))


def stub(m, addr, size, data):
    arg = m.reg_read(X0)
    if addr in (0xb8d4, 0xba50):  # system counter
        m.reg_write(X0, 100)
        m.reg_write(PC, addr+4)
        return
    if addr == 0x13a80:
        service = pack("<Q", m.reg_read(X0+1)).rstrip(b"\0")
        handle = {b"set:sys": 31, b"omm": 32, b"nvdrv:s": 33}[service]
        m.mem_write(arg, pack("<IIII", handle, 1, 0, 0))
    if addr == 0x15b0:
        m.mem_write(arg, bytes([22, 2, 0]))
    if addr == 0x1600:
        m.mem_write(arg, pack("<I", model))
    m.reg_write(X0, 0x80020 if addr == 0x24ea0 else 0)
    m.reg_write(PC, m.reg_read(LR))


def syscall(m, intno, data):
    global entry, request, reply
    svc = word(m.reg_read(PC)-4) >> 5 & 0xffff
    x0, x1, x2, x3 = (m.reg_read(X0+i) for i in range(4))
    tls = m.reg_read(TP)
    rc, r1, r2 = 0, 0, 0
    if svc == fail:
        rc = 0xd201
    elif svc == 0x40:
        r1, r2 = 11, 12
    elif svc == 8:
        entry = x1
        assert x2 == STATE and x3 == 0x59000
        r1 = 13
    elif svc == 9:
        assert x0 == 13
    elif svc == 0x18:
        assert word(x1) == 13 and x2 == 1
    elif svc == 0x16:
        closed.append(x0)
    elif svc == 0x15:
        assert x1 == 0x81000 and x2 == 0x8000
        r1 = 34
    elif svc == 0x21:
        assert x0 in (31, 32, 33)
        if word(tls) != 2:
            result = dock if x0 == 32 else 0
            if m.reg_read(PC) == 0x1d24 and m.reg_read(LR) == 0xae4:
                m.mem_write(word(tls+32), pack("<I", panel)[:3])
            m.mem_write(tls, pack("<IIII4sIIIQ", 0, 10, 0, 0, b"SFCO", 0, 0, 0, result))
    elif svc == 0x55:
        r1 = {0x60006000: CLK, 0x54200000: DC, 0x54300000: DSI}[x2]
        r2 = x3
    elif svc == 0x43:
        if not x2:
            assert x3 == 11
            reply = bytes(m.mem_read(tls, 96))
            rc = 0xea01
        elif request:
            assert word(x1) == 11
            m.mem_write(tls, request)
            request = None
        else:
            rc = 0xea01
    elif svc == 0xa:
        m.emu_stop()
    else:
        assert svc == 0xb, hex(svc)
    for i, val in enumerate([rc, r1, r2]):
        m.reg_write(X0+i, val)


for fn in (0x137b0, 0x13960, 0x13a80, 0x15b0, 0x1600, 0x733c, 0x24ea0, 0xb8d4, 0xba50):
    m.hook_add(UC_HOOK_CODE, stub, begin=fn, end=fn)
m.hook_add(UC_HOOK_INTR, syscall)
m.hook_add(UC_HOOK_MEM_WRITE, lambda m,t,a,s,v,d: sent.append(v),
           begin=DSI+0x28, end=DSI+0x28)


def check(cmd, follow, expected, code=0):
    global request, reply
    sent.clear()
    closed.clear()
    m.reg_write(SP, STACK)
    m.reg_write(TP, TLS)
    m.reg_write(LR, END)
    m.reg_write(X0, GUI)
    m.reg_write(X0+1, cmd)
    run(0xb80c, END)
    if fail in (8, 9, 0x40):
        assert word(GUI+0x44) == 0xd201 and not sent
        assert sorted(closed) == {8:[11,12],9:[11,12,13],0x40:[]}[fail]
        return
    assert word(GUI+0x30) == cmd
    m.reg_write(X0, GUI)
    run(0xbc84, END)  # worker not scheduled yet
    ui = m.context_save()
    m.reg_write(SP, 0x59000)
    m.reg_write(TP, TLS+0x1000)
    m.reg_write(X0, STATE)
    run(entry, 0x200)
    assert word(STATE) == 1
    assert word(0x51050) == 0
    for op in [cmd] + ([follow] if follow is not None else []):
        worker = m.context_save()
        m.context_restore(ui)
        m.reg_write(X0, GUI)
        m.reg_write(X0+1, op)
        m.reg_write(LR, END)
        run(0xbc84 if op == cmd else 0xb8f8, 0x180d8)
        assert m.reg_read(X0) == 12
        request = bytes(m.mem_read(TLS, 12))
        reply = None
        ui = m.context_save()
        m.context_restore(worker)
        run(m.reg_read(PC), 0x2a4 if op == 1 and not code else 0x20d8)
        assert reply and not request
        worker = m.context_save()
        m.context_restore(ui)
        m.mem_write(TLS, reply)
        m.reg_write(X0, 0)
        run(0xb940, END)
        assert word(GUI+0x3c) == code, (word(GUI+0x3c),word(GUI+0x40),word(GUI+0x44))
        ui = m.context_save()
        m.context_restore(worker)
    if cmd == 1 and not code and follow is None:
        run(0x2a4, 0x20d8)
        m.context_restore(ui)
        m.reg_write(LR, END)
        run(0x6d10, END)
    assert sent == expected, sent
    assert not word(ACTIVE) and not any(m.mem_read(STATE, 16))
    assert sorted(x for x in closed if x < 20) == [11,12,13]
    print(cmd, follow, "code", code, [hex(x) for x in sent], "OK")


check(5, None, [])
check(1, 3, [0x33615])
check(2, None, [0x3615])
check(1, 4, [0x33615, 0x3615])
check(1, None, [0x33615, 0x3615])
m.mem_write(DSI+0x4c, b"\1")
check(1, None, [], 6)
m.mem_write(DSI+0x4c, b"\0")
dock = 1
check(1, None, [], 3)
dock, model = 0, 2
check(1, None, [], 1)
model, panel = 3, 0x123456
check(1, None, [], 2)
panel = 0x260010
fail = 0x15
check(1, None, [], 7)
assert word(GUI+0x40) == 7 and word(GUI+0x44) == 0xd201
for fail in (8, 9, 0x40):
    check(1, None, [])
fail = 0
check(1, 3, [0x33615])
