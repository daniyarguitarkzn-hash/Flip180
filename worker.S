// AArch64 offsets in the combined image. Keep the existing UI and LCD protocol.
.text
.org 0x174
helper:
.org 0x1b0
    b ready
.org 0x200
receive:
.org 0x308
    b cleanup
.org 0x320
cleanup:
.org 0x790
    adr x1, state
    ldr x1, [x1, #16]
.org 0x1850
    b sm_init
.org 0x1a00
    b sm_exit
.org 0x1b20
    b sm_get_service

.org 0x2000
// state = ready, server, client, thread, aligned transfer buffer
launch:
    adr x20, state
    ldr x0, [x20, #16]
    cbnz x0, buffer_ready
    // Keep the transfer pages reserved until the overlay arena is discarded.
    mov x0, #0x9000
    bl malloc
    cbnz x0, allocated
    mov w20, #0xd201
    b failed
allocated:
    add x0, x0, #0xfff
    and x0, x0, #-4096
    str x0, [x20, #16]
buffer_ready:
    adr x0, report
    mov w1, #0
    mov x2, #0x54
    bl clear
    adr x0, report
    mov w1, #0x3832
    movk w1, #0x4631, lsl #16
    str w1, [x0]
    mov x2, #0
    mov x3, #0
    svc #0x40               // CreateSession, no global port or process lookup
    cbnz w0, launch_failed
    stp w1, w2, [x20, #4]
    adr x1, worker
    mov x2, x20
    adr x3, stack_top
    mov w4, #0x31
    mov w5, #-2
    svc #8                  // CreateThread
    cbnz w0, abort_session
    str w1, [x20, #12]
    mov w0, w1
    svc #9                  // StartThread
    cbnz w0, abort_thread
    b pending
abort_thread:
    mov w21, w0
    ldr w0, [x20, #12]
    svc #0x16
    mov w0, w21
abort_session:
    mov w21, w0
    ldr w0, [x20, #4]
    svc #0x16
    ldr w0, [x20, #8]
    svc #0x16
    stp xzr, xzr, [x20]
    mov w0, w21
launch_failed:
    mov w20, w0
    b failed

worker:
    // libnx mutexes use the calling thread handle in ThreadVars.
    ldr w1, [x0, #12]
    mrs x2, tpidrro_el0
    str w1, [x2, #0x1e4]
    bl helper
    svc #0xa                // ExitThread
    brk #0
ready:
    adr x1, state
    ldr w20, [x1, #4]
    str w20, [sp, #0x58]
    mov w2, #1
    stlr w2, [x1]
    b receive
poll:
    adr x1, state
    ldar w0, [x1]
    cbnz w0, send
    // Show which system call is pending during discovery.
    adr x2, report
    ldp w3, w4, [x2, #8]
    stp w3, w4, [x19, #0x40]
    b next_frame
send:
    ldr w1, [x1, #8]
    b connected

// Close the client first: a pending trial then rolls back in the worker.
// Join before reusing its stack or returning code pages to the loader.
stop:
    stp x19, x30, [sp, #-16]!
    adr x19, state
    adr x1, active
    str wzr, [x1]
    ldr w0, [x19, #8]
    cbz w0, stopped
    svc #0x16
wait:
    add x1, x19, #12
    mov w2, #1
    mov x3, #-1
    svc #0x18
    mov w1, #0xec01          // cancelled wait
    cmp w0, w1
    b.eq wait
    ldr w0, [x19, #12]
    svc #0x16
    stp xzr, xzr, [x19]
stopped:
    ldp x19, x30, [sp], #16
    ret

.org 0x3340
clear:
.org 0x6d10
    b stop
.org 0xb860
    b launch
.org 0xb89c
failed:
.org 0xb8d0
pending:
.org 0xbc9c
    b poll
.org 0xbcbc
connected:
.org 0xbcd0
next_frame:
.org 0x137b0
sm_init:
.org 0x13960
sm_exit:
.org 0x13a80
sm_get_service:
.org 0x24ea0
malloc:
.org 0x4bf58
active:
.org 0x51000
report:
.org 0x51100
state:
.org 0x59000
stack_top:
