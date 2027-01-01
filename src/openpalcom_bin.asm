;==============================================================================
; openpalcom_bin.asm - OpenPalcom LaserDeck RAM-resident binary (BLOAD ...,R)
;
; Load with:
;   CLEAR 200,&HBFFF
;   BLOAD "OPALCOM.BIN",R
;
; Hooks H.GONE (0xFF43) to intercept both CALL (0xCA) and _ (0x5F) statements
; before MSX-BASIC's ROM slot scan, dispatching into the shared P-BASIC core.
; Safe to BLOAD ...,R multiple times (idempotent hook installation).
;==============================================================================

        .area   _CODE

HEADER:
        .db     0xFE                    ; MSX BSAVE/BLOAD binary signature
        .dw     _BIN_START              ; Load start address (0xC007)
        .dw     _BIN_END - 1            ; Load end address (inclusive)
        .dw     BIN_INIT                ; Execution address (BLOAD ...,R)

_BIN_START:

;==============================================================================
; BIN_INIT - Installs MY_GONE_HOOK on H.GONE (0xFF43) idempotently
;==============================================================================
BIN_INIT:
        di

        ; Check if H.GONE already jumps to MY_GONE_HOOK (avoid loop on re-BLOAD)
        ld      a, (H_GONE)
        cp      #0xC3                   ; JP opcode?
        jr      nz, 10$
        ld      hl, (H_GONE + 1)
        ld      de, #MY_GONE_HOOK
        or      a
        sbc     hl, de
        jr      z, 20$                  ; Already installed! Preserve state.

10$:
        ; Save original 5 bytes of H.GONE (outside loaded range so re-BLOAD
        ; never overwrites OLD_GONE_HOOK or WORK_BYTES)
        ld      hl, #H_GONE
        ld      de, #OLD_GONE_HOOK
        ld      bc, #5
        ldir

        ; Initialize runtime state: COM_MODE=1 (parallel), RS232_INITED=0
        ld      hl, #WORK_BYTES
        ld      (hl), #1
        inc     hl
        ld      (hl), #0

        ; Install JP MY_GONE_HOOK at H.GONE
        ld      a, #0xC3
        ld      (H_GONE), a
        ld      hl, #MY_GONE_HOOK
        ld      (H_GONE + 1), hl

20$:
        ei
        ret

;==============================================================================
; GET_WORK_PTR - Returns HL pointing to 2-byte RAM workspace
; Preserves AF, BC, DE.
;==============================================================================
GET_WORK_PTR:
        ld      hl, #WORK_BYTES
        ret

;==============================================================================
; MY_GONE_HOOK - Intercepts H.GONE (0xFF43) for CALL (0xCA) and _ (0x5F)
;
; On entry from MSX-BASIC GONE (0x4646):
;   A  = current statement token byte at (HL)
;   HL = BASIC text pointer at start of statement
;   SP top = return address inside GONE (0x4649); caller return = NEWSTT (0x4601)
;==============================================================================
MY_GONE_HOOK:
        push    af
        cp      #0x5F                   ; '_' shorthand for CALL?
        jr      z, 10$
        cp      #0xCA                   ; CALL token?
        jr      z, 10$
        pop     af
        jp      OLD_GONE_HOOK

10$:
        push    hl                      ; Save original HL pointing at '_' / CALL
        inc     hl                      ; Advance past '_' or CALL token

        ; Skip leading spaces before command name
20$:
        ld      a, (hl)
        cp      #' '
        jr      nz, 25$
        inc     hl
        jr      20$

25$:
        ; Copy up to 15 chars into PROCNM (mirroring MSX-BASIC 0x55A7)
        ld      de, #PROCNM
        ld      b, #15
30$:
        ld      a, (hl)
        or      a
        jr      z, 40$
        cp      #':'
        jr      z, 40$
        cp      #'('
        jr      z, 40$
        ld      (de), a
        inc     de
        inc     hl
        djnz    30$

40$:
        ; Null-terminate and strip trailing spaces from PROCNM
        xor     a
        ld      (de), a
45$:
        ld      a, b
        cp      #15
        jr      z, 70$                  ; Empty command name -> chain to original
        dec     de
        ld      a, (de)
        cp      #' '
        jr      nz, 50$
        xor     a
        ld      (de), a
        inc     b
        jr      45$

50$:
        ; Skip spaces after command name and call shared handler
        call    SKIP_SPACES
        call    LD_STATEMENT_HANDLER
        jr      c, 70$                  ; Not our command -> chain to original

        ; Handled! Discard saved HL, saved AF, and GONE return address so RET
        ; goes straight back to NEWSTT (0x4601) with A = (HL)
        pop     bc
        pop     bc
        pop     bc
        ld      a, (hl)
        ret

70$:
        pop     hl
        pop     af
        jp      OLD_GONE_HOOK

        .include "src/openpalcom_core.inc"

_BIN_END:

; Resident uninitialized state placed PAST _BIN_END so re-BLOAD never clears it
OLD_GONE_HOOK = _BIN_END                ; 5 bytes: saved original H.GONE hook
WORK_BYTES    = _BIN_END + 5            ; 2 bytes: COM_MODE, RS232_INITED
