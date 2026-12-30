@ Exit numbers. EXIT in lanes.c, at 0x2e3a4 (Thumb), after CODE. Two calls in the library go through here instead.

@ iAP2ControlRouteStartGuidanceUpdate's call of iAP2SessionPacketMakePacketUsingParamListNew(.., [sp] msg, list, 4, name, get)
@ The request's list has the component ids (0), a name of the library's own (3, never sent), SourceName (1) and
@ SourceSupportsRouteGuidance (2). It gets a copy with SupportsExitInfo (3, no value) in place of the name.
send:   push    {r4, r5, r6, r7, lr}
        sub     sp, #116                @ 5 arguments, 4 rows of 24 bytes
        mov     r4, r0
        mov     r5, r1
        mov     r6, r2
        mov     r7, r3
        ldr     r0, [sp, #140]          @ the list
        add     r1, sp, #20
        movs    r2, #24                 @ row 0
s0:     subs    r2, #4
        ldr     r3, [r0, r2]
        str     r3, [r1, r2]
        bne     s0
        adds    r0, #48                 @ rows 2 and 3
        adds    r1, #24
        movs    r2, #48
s1:     subs    r2, #4
        ldr     r3, [r0, r2]
        str     r3, [r1, r2]
        bne     s1
        adds    r1, #48
        movs    r2, #24
        movs    r3, #0
s2:     subs    r2, #4
        str     r3, [r1, r2]
        bne     s2
        movs    r3, #1                  @ in use
        strh    r3, [r1]
        movs    r3, #3                  @ SupportsExitInfo
        strh    r3, [r1, #2]
        movs    r3, #12                 @ no value
        str     r3, [r1, #4]
        ldr     r0, [sp, #136]
        str     r0, [sp]
        add     r0, sp, #20
        str     r0, [sp, #4]
        ldr     r0, [sp, #144]
        str     r0, [sp, #8]
        ldr     r0, [sp, #148]
        str     r0, [sp, #12]
        ldr     r0, [sp, #152]
        str     r0, [sp, #16]
        mov     r0, r4
        mov     r1, r5
        mov     r2, r6
        mov     r3, r7
        bl      #MAKE
        add     sp, #116
        pop     {r4, r5, r6, r7, pc}

@ iAP2ControlRouteGuidanceManeuverUpdate's call of iAP2SessionPacketParseParamListNew(list, 13, data, len, [sp] ctx, name,
@ get, 1, 0): a copy of the list with a 14th row, ExitInfo (13, a string).
recv:   push    {r4, r5, r6, r7, lr}
        sub     sp, #356                @ 5 arguments, 14 rows
        mov     r6, r2
        mov     r7, r3
        add     r1, sp, #20
        movw    r2, #312
r0_:    subs    r2, #4
        ldr     r3, [r0, r2]
        str     r3, [r1, r2]
        bne     r0_
        add.w   r1, r1, #312
        movs    r2, #24
        movs    r3, #0
r1_:    subs    r2, #4
        str     r3, [r1, r2]
        bne     r1_
        movs    r3, #13                 @ ExitInfo
        strh    r3, [r1, #2]
        movs    r3, #10                 @ a string
        str     r3, [r1, #4]
        ldr     r0, [sp, #376]
        str     r0, [sp]
        ldr     r0, [sp, #380]
        str     r0, [sp, #4]
        adr     r0, get
        adds    r0, #1
        str     r0, [sp, #8]
        ldr     r0, [sp, #388]
        str     r0, [sp, #12]
        ldr     r0, [sp, #392]
        str     r0, [sp, #16]
        add     r0, sp, #20
        movs    r1, #14
        mov     r2, r6
        mov     r3, r7
        bl      #PARSE
        add     sp, #356
        pop     {r4, r5, r6, r7, pc}
        .balign 4
@ Where a value goes while it is parsed: ExitInfo uses the place of the distance's text (6), which is passed on by then.
get:    cmp     r0, #13
        it      eq
        moveq   r0, #6
        b.w     #GETP
