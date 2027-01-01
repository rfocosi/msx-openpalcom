;==============================================================================
; openpalcom_rom.asm - OpenPalcom LaserDeck 16 KB Cartridge ROM for MSX
;
; Loaded at Page 1 (0x4000-0x7FFF) with standard "AB" cartridge header and
; native STATEMENT vector for CALL / _ commands.
; Uses SLTWRK (2 bytes per slot/page) for RAM state (no fixed RAM address).
;==============================================================================

        .area   _CODE

_ROM_START:
        .ascii  "AB"                    ; MSX cartridge ROM signature
        .dw     ROM_INIT                ; INIT routine
        .dw     LD_STATEMENT_HANDLER    ; STATEMENT (CALL / _) handler
        .dw     0                       ; DEVICE handler (unused)
        .dw     0                       ; TEXT pointer (unused)
        .ds     6                       ; Reserved

;==============================================================================
; ROM_INIT - Initializes per-slot 2-byte workspace in SLTWRK
;   (HL)   = COM_MODE     = 1 (Parallel Printer Port default)
;   (HL+1) = RS232_INITED = 0
;==============================================================================
ROM_INIT:
        call    GET_WORK_PTR
        ld      (hl), #1
        inc     hl
        ld      (hl), #0
        ret

;==============================================================================
; GET_WORK_PTR - Returns HL pointing to this ROM's 2-byte Page 1 SLTWRK entry
; Preserves AF, BC, DE.
;==============================================================================
GET_WORK_PTR:
        push    af
        push    bc
        push    de

        call    RSLREG                  ; A = primary slot register (0xA8)
        rrca
        rrca
        and     #0x03                   ; A = Page 1 primary slot P (0..3)
        ld      c, a                    ; C = P
        ld      b, #0
        ld      hl, #EXPTBL
        add     hl, bc                  ; HL = EXPTBL + P
        ld      a, (hl)
        and     #0x80                   ; Slot expanded?
        jr      z, 10$                  ; If not expanded, secondary slot S = 0

        ld      hl, #SLTTBL
        add     hl, bc                  ; HL = SLTTBL + P
        ld      a, (hl)
        rrca
        rrca
        and     #0x03                   ; A = Page 1 secondary slot S (0..3)

10$:
        ; offset = (P << 5) | (S << 3) | 2  (Page 1 entry in SLTWRK)
        add     a, a                    ; S << 1
        add     a, a                    ; S << 2
        add     a, a                    ; S << 3
        ld      e, a
        ld      a, c                    ; P
        add     a, a                    ; << 1
        add     a, a                    ; << 2
        add     a, a                    ; << 3
        add     a, a                    ; << 4
        add     a, a                    ; << 5
        or      e
        or      #0x02                   ; Page 1 offset (+2)
        ld      e, a
        ld      d, #0
        ld      hl, #SLTWRK
        add     hl, de

        pop     de
        pop     bc
        pop     af
        ret

        .include "src/openpalcom_core.inc"

_ROM_END:
        .ds     0x3FFF - (_ROM_END - _ROM_START)
        .db     0xFF                    ; Pad ROM to exact 16,384 bytes
