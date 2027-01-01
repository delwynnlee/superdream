// Brook. A white square crosses a 6 × 4 meadow in Mode 3.
// The test appends 24 terrain IDs followed by a BGR555 painting.
.syntax unified
.arm
.text
b .Lstart
.org 0xa0
.ascii "BROOK       BRKT00"
.byte 0x96
.org 0xc0
.Lstart:
 mov r0, #0x04000000
 mov r8, #0x02000000
 ldr r7, =0x08000800
 ldmia r7!, {r1-r6}
 stmia r8, {r1-r6}             // static map at EWRAM offset 0
 mov r9, #0x06000000
 str r7, [r0, #0xd4]
 str r9, [r0, #0xd8]
 ldr r1, =0x84004b00           // DMA3, 19200 words
 str r1, [r0, #0xdc]
 ldr r1, =0x403
 strh r1, [r0]
 add r10, r0, #0x130
 mov r4, #100
 mov r5, #60

// Restore or paint the 3 × 3 square, even when it straddles two tiles.
.macro paint restore
 mov r2, #240
 mla r3, r2, r5, r4
 add r6, r9, r3, lsl #1
 add r11, r7, r3, lsl #1
 mvn r1, #0
 .rept 3
  .irp dx, 0, 2, 4
   .if \restore
    ldrh r1, [r11, #\dx]
   .endif
   strh r1, [r6, #\dx]
  .endr
  add r6, r6, #480
  add r11, r11, #480
 .endr
.endm

.Lframe:
 strb r4, [r8, #64]
 strb r5, [r8, #80]
 paint 0
.Lvisible:
 ldrh r1, [r0, #6]
 cmp r1, #160
 bhs .Lvisible
.Lblank:
 ldrh r1, [r0, #6]
 cmp r1, #160
 blo .Lblank
 paint 1
 ldrh r1, [r10]
 tst r1, #16
 addeq r4, r4, #1
 tst r1, #32
 subeq r4, r4, #1
 tst r1, #128
 addeq r5, r5, #1
 tst r1, #64
 subeq r5, r5, #1
 cmp r4, #0
 movlt r4, #0
 cmp r4, #237
 movgt r4, #237
 cmp r5, #0
 movlt r5, #0
 cmp r5, #157
 movgt r5, #157
 b .Lframe
.ltorg
.org 2048
