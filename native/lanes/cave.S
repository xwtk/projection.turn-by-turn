@ The bytes of CODE in lanes.c, at 0x2e340 (Thumb). iAP2ControlLaneInformationGroup(ctx, item, _, data, [sp] len)
@ jumps here. Same call as the library's own group parsers make.
        push    {r4, lr}
        sub     sp, #0x18
        ldr     r4, [sp, #0x20]         @ the group's length
        str     r0, [sp]                @ the context
        adr     r2, name
        str     r2, [sp, #4]
        adr     r2, value
        adds    r2, #1
        str     r2, [sp, #8]            @ where each value goes
        movs    r2, #1
        str     r2, [sp, #0xc]
        str     r1, [sp, #0x10]
        mov     r2, r3
        mov     r3, r4
        ldr     r0, list
        add     r0, pc                  @ 0x349e0, the lane's parameter list: index, status, angles, highlighted angle
        movs    r1, #4
        bl      iAP2SessionPacketParseParamListNew      @ 0x19f88
        movs    r0, #0
        add     sp, #0x18
        pop     {r4, pc}
        .balign 4
        .space  16
list:   .word   0x349e0 - (0x2e35e + 4)
name:   .asciz  "LaneInformation"
@ A place for one value while it is parsed: the message's component id in the context, which is passed on by then.
value:  ldr     r1, [sp]
        movs    r0, #0
        str     r0, [r1]
        add.w   r0, r3, #0x52000
        add.w   r0, r0, #0x6e0
        bx      lr
