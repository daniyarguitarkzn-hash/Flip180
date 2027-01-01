// Flip180 0.2.0, offsets relative to the start of the respective .text.
.text
#ifdef HELPER
.org 0x1b0
    b helper_name
.org 0x1b4
register_port:
    mov w2, #1
    mov x1, x23
.org 0x1fc
    b accepted
.org 0x200
receive:
.org 0x304
    b close_session
    mov w2, #0
    mov x1, x23
.org 0x318
close_server:
.org 0x320
finish:
.org 0x3850
helper_name:
    mov w1, #0xffff8001      // CUR_PROCESS_HANDLE
    svc #0x24                // GetProcessId
    cbnz w0, finish
    mov w3, w1
    add x23, sp, #0x40       // 12 unused bytes before the result at sp+0x4c
    mov x1, x23
    bl make_name
    b register_port
accepted:
    // The session has its own handle. Retire the name before any display I/O.
    mov x1, x23
    mov w2, #0
    svc #0x71
    ldr w20, [sp, #0x58]
    b receive
close_session:
    svc #0x16
    b close_server
#else
.org 0x688c
    bl save_pid
.org 0x6c9c
    add x1, sp, #0x20
    bl client_name
.org 0x33da0
save_pid:
    mov w20, w0
    cbnz w0, 1f
    ldr w3, [sp, #0x38]      // pm:shell LaunchProgram output
    str w3, [x19, #0x38]     // replaced by the reply magic on receipt
1:  ret
client_name:
    ldr w3, [x19, #0x38]
#endif
make_name:
    // "f18" + eight low-to-high nibbles mapped to A..P + NUL
    mov w4, #0x3166
    movk w4, #0x38, lsl #16
    str w4, [x1]
    mov w4, #3
2:  and w5, w3, #15
    add w5, w5, #'A'
    strb w5, [x1, x4]
    lsr w3, w3, #4
    add w4, w4, #1
    cmp w4, #11
    b.lo 2b
    strb wzr, [x1, #11]
    ret
