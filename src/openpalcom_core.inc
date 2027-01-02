;==============================================================================
; openpalcom_core.inc - OpenPalcom LaserDeck shared P-BASIC CALL/_ extension core
;
; Implements Pioneer PX-7 P-BASIC CALL/_ commands using the Pioneer Level III
; RS-232C ASCII protocol (CR-terminated):
;   PL, ST, RJ, FR<n>SE, CH<n>SE, NF, NR, MF, MR, SF, SR,
;   0AD/1AD/2AD/3AD, 0DS/1DS, 0VD/1VD
;
; Transports (selected via CALL LDCFG(n)):
;   Mode 1 (default): Parallel Printer Port via BIOS LPTOUT (0x00A5)
;   Mode 2:           MSX RS-232C (Intel 8251 @ 0x80/0x81, 8253 @ 0x86/0x87)
;                     configured for 4800 baud 8N1 with bounded TxRDY timeout
;
; Target wrappers (openpalcom_rom.asm / openpalcom_bin.asm) MUST provide:
;   GET_WORK_PTR  -> returns HL pointing to 2-byte RAM workspace:
;                    (HL)   = COM_MODE     (1=parallel, 2=serial)
;                    (HL+1) = RS232_INITED (0=no, 1=yes)
;                    MUST preserve AF, BC, DE.
;
; Entry point:
;   LD_STATEMENT_HANDLER
;     In:  PROCNM (0xFD89) = null-terminated command name (max 15 chars)
;          HL              = BASIC text pointer right after command name
;     Out: If handled:     Carry = 0, HL past args (spaces skipped), A = (HL)
;          If not ours:    Carry = 1, HL restored
;          If bad syntax:  throws MSX-BASIC Syntax error via CALBAS(SNERR)
;==============================================================================

; MSX BIOS entry points (Page 0, directly callable from ROM and RAM)
CHPUT   =       0x00A2          ; Print char in A (preserves BC, DE, HL)
LPTOUT  =       0x00A5          ; Send raw byte in A to Centronics printer port
RSLREG  =       0x0138          ; Read primary slot register (port 0xA8) into A
CALBAS  =       0x0159          ; Inter-slot call to BASIC ROM routine in IX

; MSX system work area
PUTPNT  =       0xF3F8          ; Keyboard buffer write pointer
GETPNT  =       0xF3FA          ; Keyboard buffer read pointer
VALTYP  =       0xF663          ; Value type: 2=int, 3=str, 4=single, 8=double
KEYBUF  =       0xFBF0          ; Keyboard buffer (40 bytes)
EXPTBL  =       0xFCC1          ; Primary slot expansion flags (4 bytes)
SLTTBL  =       0xFCC5          ; Secondary slot register mirrors (4 bytes)
SLTWRK  =       0xFD09          ; Per-slot/page 2-byte workspace (128 bytes)
PROCNM  =       0xFD89          ; CALL statement name buffer (16 bytes)
H_GONE  =       0xFF43          ; BASIC GONE statement hook (5 bytes)

; MSX-BASIC ROM routines (Page 1 - ALWAYS call via CALBAS!)
SNERR   =       0x4055          ; Throw BASIC Syntax error
CHRGTR  =       0x4666          ; Increment HL, skip spaces, load A = (HL)
FRMEVL  =       0x4C64          ; Evaluate expression at (HL) into DAC
GETBYT  =       0x521C          ; Evaluate byte (0..255) -> A, E (updates HL)
FRQINT  =       0x542F          ; Evaluate uint16 (0..65535) -> DE (updates HL)
PTRGET  =       0x5EA4          ; Locate variable at (HL) -> DE, sets VALTYP
FRESTR  =       0x67D0          ; Pop string temp from DAC -> HL = [len, lo, hi]

; MSX standard RS-232C hardware ports (Intel 8251 USART + 8253 PIT)
RS232_DATA    = 0x80            ; 8251 Tx/Rx data register
RS232_STAT    = 0x81            ; 8251 status (R) / mode & command (W)
RS232_8253_C2 = 0x86            ; 8253 counter 2 (baud rate divisor)
RS232_8253_CT = 0x87            ; 8253 control word

; MSX-BASIC tokens
TOK_OFF =       0xEB            ; Tokenized "OFF"
TOK_ON  =       0x95            ; Tokenized "ON"

;==============================================================================
; LD_STATEMENT_HANDLER - Dispatches PROCNM against supported P-BASIC commands
;==============================================================================
LD_STATEMENT_HANDLER:
        push    hl              ; Save original BASIC text pointer

        ld      de, #CMD_TABLE
10$:
        ld      a, (de)         ; First byte of table entry (0 = end of table)
        or      a
        jr      z, 30$          ; End of table -> not our command

        ld      hl, #PROCNM
        call    MATCH_CMD_NAME
        jr      z, 20$          ; Match found!

        ; Advance DE past remaining bytes of pattern string (to null terminator)
15$:
        ld      a, (de)
        inc     de
        or      a
        jr      nz, 15$
        ; Skip 2-byte handler address
        inc     de
        inc     de
        jr      10$

20$:
        ; Match! DE points to the null terminator of the matched pattern string
        inc     de              ; Point to handler address lo byte
        ld      a, (de)
        ld      c, a
        inc     de
        ld      a, (de)
        ld      b, a            ; BC = handler address

        pop     hl              ; Restore HL (points after command name)
        call    SKIP_SPACES

        ; Invoke handler via push + ret trick
        ld      de, #CMD_DONE
        push    de
        push    bc
        ret

30$:
        pop     hl              ; Restore original HL
        scf                     ; Carry = 1 (not handled)
        ret

CMD_DONE:
        call    SKIP_SPACES     ; Ensure A = (HL) and trailing spaces skipped
        or      a               ; Carry = 0 (handled)
        ret

;==============================================================================
; Command Dispatch Table: null-terminated pattern string, then .dw handler
; Multi-word commands include both ASCII and MSX-BASIC tokenized ON/OFF forms.
;==============================================================================
CMD_TABLE:
        .ascii  "REMOTE"
        .db     0
        .dw     CMD_REMOTE

        .ascii  "SEARCH"
        .db     0
        .dw     CMD_SEARCH

        .ascii  "FRAME"
        .db     0
        .dw     CMD_FRAME

        .ascii  "FRAME OFF"
        .db     0
        .dw     CMD_FRAME_OFF

        .ascii  "FRAME "
        .db     TOK_OFF, 0
        .dw     CMD_FRAME_OFF

        .ascii  "CHAPTER"
        .db     0
        .dw     CMD_CHAPTER

        .ascii  "CHAPTER OFF"
        .db     0
        .dw     CMD_CHAPTER_OFF

        .ascii  "CHAPTER "
        .db     TOK_OFF, 0
        .dw     CMD_CHAPTER_OFF

        .ascii  "IMPOSE"
        .db     0
        .dw     CMD_IMPOSE

        .ascii  "IMPOSE OFF"
        .db     0
        .dw     CMD_IMPOSE_OFF

        .ascii  "IMPOSE "
        .db     TOK_OFF, 0
        .dw     CMD_IMPOSE_OFF

        .ascii  "MUTE"
        .db     0
        .dw     CMD_MUTE

        .ascii  "MUTE ON"
        .db     0
        .dw     CMD_MUTE_ON

        .ascii  "MUTE "
        .db     TOK_ON, 0
        .dw     CMD_MUTE_ON

        .ascii  "MUTE OFF"
        .db     0
        .dw     CMD_MUTE_OFF

        .ascii  "MUTE "
        .db     TOK_OFF, 0
        .dw     CMD_MUTE_OFF

        .ascii  "EXTV"
        .db     0
        .dw     CMD_EXTV

        .ascii  "VIDEO"
        .db     0
        .dw     CMD_VIDEO

        .ascii  "PAN"
        .db     0
        .dw     CMD_STUB

        .ascii  "LD"
        .db     0
        .dw     CMD_LD

        .ascii  "LDCFG"
        .db     0
        .dw     CMD_LDCFG

        .ascii  "LDRAW"
        .db     0
        .dw     CMD_LDRAW

        .ascii  "LDLIST"
        .db     0
        .dw     CMD_LDLIST

        .ascii  "LDLOAD"
        .db     0
        .dw     CMD_LDLOAD

        .ascii  "DEF UNIV"
        .db     0
        .dw     CMD_STUB

        .db     0x97
        .ascii  " UNIV"
        .db     0
        .dw     CMD_STUB

        .ascii  "DEV UNIV"
        .db     0
        .dw     CMD_STUB

        .ascii  "BLIND"
        .db     0
        .dw     CMD_STUB

        .ascii  "LCOPY"
        .db     0
        .dw     CMD_STUB

        .ascii  "SCLOAD"
        .db     0
        .dw     CMD_STUB

        .ascii  "SCSAVE"
        .db     0
        .dw     CMD_STUB

        .ascii  "SYMBOL"
        .db     0
        .dw     CMD_STUB

        .db     0               ; End of table

;==============================================================================
; Command Handlers
;==============================================================================

; CALL REMOTE(<dev>, "<str>")
; Translates Pioneer P-BASIC LD-700 remote codes to Level III RS-232C commands
CMD_REMOTE:
        call    EXPECT_LPAREN
        call    CALL_GETBYT     ; A, E = device number (0..15)
        cp      #16
        jr      nc, 90$
        call    EXPECT_COMMA
        call    EVAL_STR        ; B = len, DE = string ptr, HL preserved past expr
        call    EXPECT_RPAREN
        push    hl              ; Preserve BASIC text pointer across transmission
        call    TRANSLATE_REMOTE
        pop     hl
        ret
90$:
        jp      THROW_SNERR

; CALL SEARCH(<type>, F|C, <num>)  OR  shorthand CALL SEARCH(<num>)
CMD_SEARCH:
        call    EXPECT_LPAREN
        call    CALL_FRQINT     ; DE = first uint16 (type or frame number)
        call    SKIP_SPACES
        cp      #')'
        jr      nz, 10$

        ; Shorthand: CALL SEARCH(<frame>)
        inc     hl              ; Consume ')'
        jp      SEND_FR_SE

10$:
        ; Full form: CALL SEARCH(<type>, F|C, <num>)
        call    EXPECT_COMMA
        call    SKIP_SPACES
        cp      #'"'
        jr      z, 20$

        ; Unquoted F or C
        call    TO_UPPER
        ld      c, a            ; C = 'F' or 'C'
        inc     hl
        jr      30$

20$:
        ; Quoted "F" or "C"
        call    EVAL_STR        ; B = len, DE = ptr
        ld      a, b
        or      a
        jr      z, 90$
        ld      a, (de)
        call    TO_UPPER
        ld      c, a

30$:
        ; Validate target selector is 'F' or 'C'
        ld      a, c
        cp      #'F'
        jr      z, 40$
        cp      #'C'
        jr      nz, 90$

40$:
        push    bc              ; Save selector in C
        call    EXPECT_COMMA
        call    CALL_FRQINT     ; DE = frame/chapter number
        call    EXPECT_RPAREN
        pop     bc
        ld      a, c
        cp      #'C'
        jp      z, SEND_CH_SE
        jp      SEND_FR_SE

90$:
        jp      THROW_SNERR

; CALL FRAME  |  CALL FRAME(<num>)
CMD_FRAME:
        cp      #'('
        jr      z, 10$
        push    hl
        ld      hl, #STR_1DS_CR
        call    SEND_STR
        pop     hl
        ret
10$:
        inc     hl              ; Consume '('
        call    CALL_FRQINT     ; DE = frame number
        call    EXPECT_RPAREN
        jp      SEND_FR_SE

; CALL FRAME OFF
CMD_FRAME_OFF:
        push    hl
        ld      hl, #STR_0DS_CR
        call    SEND_STR
        pop     hl
        ret

; CALL CHAPTER  |  CALL CHAPTER(<num>[, ...])
CMD_CHAPTER:
        cp      #'('
        ret     nz              ; Bare CALL CHAPTER -> safe no-op
        inc     hl              ; Consume '('
        call    CALL_FRQINT     ; DE = chapter number
        call    SKIP_SPACES
        cp      #')'
        jr      z, 10$
        cp      #','
        jr      nz, 90$
        ; Optional trailing args (e.g. ", GOSUB 1000"): skip to matching ')'
        call    SKIP_TO_RPAREN
        jr      20$
10$:
        inc     hl              ; Consume ')'
20$:
        jp      SEND_CH_SE
90$:
        jp      THROW_SNERR

; CALL CHAPTER OFF
CMD_CHAPTER_OFF:
        ret                     ; Safe no-op

; CALL IMPOSE  |  CALL IMPOSE(<mode>)
; Modes: 0 -> MSX only (0VD), 1 -> superimpose (1VD), 2+ -> LD only (2VD)
CMD_IMPOSE:
        cp      #'('
        jr      nz, 20$         ; Bare CALL IMPOSE -> 1VD\r
        inc     hl              ; Consume '('
        call    CALL_GETBYT     ; A = mode
        push    af
        call    EXPECT_RPAREN
        pop     af
        or      a
        jr      z, CMD_IMPOSE_OFF
        cp      #1
        jr      z, 20$
        push    hl
        ld      hl, #STR_2VD_CR
        call    SEND_STR
        pop     hl
        ret
20$:
        push    hl
        ld      hl, #STR_1VD_CR
        call    SEND_STR
        pop     hl
        ret

; CALL IMPOSE OFF
CMD_IMPOSE_OFF:
        push    hl
        ld      hl, #STR_0VD_CR
        call    SEND_STR
        pop     hl
        ret

; CALL MUTE  |  CALL MUTE(<mode>)
; Modes: 0 -> stereo on (3AD), 1 -> mute (0AD), 2 -> right/ch2 (2AD), 3 -> left/ch1 (1AD)
CMD_MUTE:
        cp      #'('
        jr      nz, CMD_MUTE_ON ; Bare CALL MUTE -> mute (0AD)
        inc     hl              ; Consume '('
        call    CALL_GETBYT     ; A = mode
        push    af
        call    EXPECT_RPAREN
        pop     af
        push    hl
        ld      hl, #STR_3AD_CR
        cp      #0
        jr      z, 10$
        ld      hl, #STR_0AD_CR
        cp      #1
        jr      z, 10$
        ld      hl, #STR_2AD_CR
        cp      #2
        jr      z, 10$
        ld      hl, #STR_1AD_CR
        cp      #3
        jr      z, 10$
        ld      hl, #STR_0AD_CR
10$:
        call    SEND_STR
        pop     hl
        ret

; CALL MUTE ON
CMD_MUTE_ON:
        push    hl
        ld      hl, #STR_0AD_CR
        call    SEND_STR
        pop     hl
        ret

; CALL MUTE OFF
CMD_MUTE_OFF:
        push    hl
        ld      hl, #STR_3AD_CR
        call    SEND_STR
        pop     hl
        ret

; CALL EXTV(<var>) - Sets numeric variable to 1 (external video present)
CMD_EXTV:
        call    EXPECT_LPAREN
        call    SKIP_SPACES
        ld      ix, #PTRGET
        call    CALBAS          ; DE = pointer to variable value, sets VALTYP
        call    EXPECT_RPAREN
        push    hl              ; Save BASIC text pointer
        ld      a, (VALTYP)
        ex      de, hl          ; HL = pointer to variable value
        cp      #2              ; Integer (2 bytes: 0x01, 0x00)
        jr      z, 10$
        cp      #4              ; Single precision BCD (4 bytes: 41 10 00 00)
        jr      z, 20$
        cp      #8              ; Double precision BCD (8 bytes: 41 10 00...)
        jr      z, 30$
        pop     hl
        jp      THROW_SNERR     ; String or unsupported type

10$:
        ld      (hl), #0x01
        inc     hl
        ld      (hl), #0x00
        pop     hl
        ret

20$:
        ld      b, #4
        jr      40$

30$:
        ld      b, #8

40$:
        ld      (hl), #0x41
        inc     hl
        ld      (hl), #0x10
        inc     hl
        dec     b
        dec     b
50$:
        ld      (hl), #0x00
        inc     hl
        djnz    50$
        pop     hl
        ret

; CALL VIDEO  |  CALL VIDEO(<mode>[, ...])
; Modes: 0 -> MSX only (0VD), 1 -> superimpose (1VD), 2+ -> LD only (2VD)
CMD_VIDEO:
        cp      #'('
        jr      nz, 20$         ; Bare CALL VIDEO -> 1VD\r
        inc     hl              ; Consume '('
        call    CALL_GETBYT     ; A = mode
        push    af
        call    SKIP_SPACES
        cp      #')'
        jr      z, 10$
        call    SKIP_TO_RPAREN
        jr      15$
10$:
        inc     hl              ; Consume ')'
15$:
        pop     af
        or      a
        jr      nz, 18$
        push    hl
        ld      hl, #STR_0VD_CR
        call    SEND_STR
        pop     hl
        ret
18$:
        cp      #1
        jr      z, 20$
        push    hl
        ld      hl, #STR_2VD_CR
        call    SEND_STR
        pop     hl
        ret
20$:
        push    hl
        ld      hl, #STR_1VD_CR
        call    SEND_STR
        pop     hl
        ret

; Safe no-op stub for PX-7 compatibility commands (PAN, DEF/DEV UNIV, BLIND,
; LCOPY, SCLOAD, SCSAVE, SYMBOL). Consumes optional "(...)" argument list.
CMD_STUB:
        cp      #'('
        ret     nz
        inc     hl              ; Consume '('
        jp      SKIP_TO_RPAREN

; CALL LDRAW("<cmd>") - Raw Pioneer Level III RS-232C pass-through.
; Sends string bytes directly; appends CR (0x0D) unless already CR-terminated.
CMD_LDRAW:
        call    EXPECT_LPAREN
        call    EVAL_STR        ; B = len, DE = string ptr, HL preserved
        call    EXPECT_RPAREN
        ld      a, b
        or      a
        ret     z               ; Empty string -> nothing to send
        push    hl              ; Preserve BASIC text pointer
10$:
        ld      a, (de)
        ld      c, a            ; Track last transmitted byte
        call    SEND_BYTE
        inc     de
        djnz    10$
        ld      a, c
        cp      #0x0D           ; Already CR-terminated?
        jr      z, 20$
        ld      a, #0x0D
        call    SEND_BYTE
20$:
        pop     hl
        ret

; CALL LDLIST  |  CALL LDLIST(<page>)
;   bare   -> send LDLIST\r (show page 1 or advance to next page if visible)
;   <page> -> send LDLIST <page>\r (0 = hide, >=1 = jump to page)
CMD_LDLIST:
        cp      #'('
        jr      z, 10$
        push    hl
        ld      hl, #STR_LDLIST_CR
        call    SEND_STR
        pop     hl
        ret
10$:
        inc     hl              ; Consume '('
        call    CALL_GETBYT     ; A = page (0..255)
        push    af
        call    EXPECT_RPAREN
        pop     af
        push    hl
        push    af
        ld      hl, #STR_LDLIST_SP
        call    SEND_STR
        pop     af
        ld      e, a
        ld      d, #0
        call    SEND_UINT16
        ld      a, #0x0D
        call    SEND_BYTE
        pop     hl
        ret

; CALL LDLOAD(<n>) - Sends "LDLOAD <n>\r" (1-based media index)
CMD_LDLOAD:
        call    EXPECT_LPAREN
        call    CALL_GETBYT     ; A = media index (0..255)
        push    af
        call    EXPECT_RPAREN
        pop     af
        push    hl
        push    af
        ld      hl, #STR_LDLOAD_SP
        call    SEND_STR
        pop     af
        ld      e, a
        ld      d, #0
        call    SEND_UINT16
        ld      a, #0x0D
        call    SEND_BYTE
        pop     hl
        ret

; CALL LD  |  CALL LD(<mode>)
;   bare or 1 -> send LD\r and queue RUN"CAS:"\r (Palcom cassette .BAS boot)
;   2         -> send LD\r and queue BLOAD"CAS:",R\r (binary cassette boot)
;   0         -> send PL\r only (play without cassette load)
CMD_LD:
        cp      #'('
        jr      nz, 10$         ; Bare CALL LD -> mode 1
        inc     hl              ; Consume '('
        call    CALL_GETBYT     ; A = mode
        push    af
        call    EXPECT_RPAREN
        pop     af
        or      a
        jr      z, 30$          ; Mode 0 -> play only (PL\r)
        cp      #2
        jr      z, 20$          ; Mode 2 -> BLOAD"CAS:",R\r
10$:
        ; Mode 1 (default): send LD\r and queue RUN"CAS:"\r
        push    hl
        ld      hl, #STR_LD_CR
        call    SEND_STR
        ld      hl, #STR_RUN_CAS
        call    QUEUE_KEYS
        pop     hl
        ret
20$:
        ; Mode 2: send LD\r and queue BLOAD"CAS:",R\r
        push    hl
        ld      hl, #STR_LD_CR
        call    SEND_STR
        ld      hl, #STR_BLOAD_CAS
        call    QUEUE_KEYS
        pop     hl
        ret
30$:
        ; Mode 0: play only (PL\r)
        push    hl
        ld      hl, #STR_PL_CR
        call    SEND_STR
        pop     hl
        ret

; Resets MSX KEYBUF read/write pointers and queues null-terminated string at HL
QUEUE_KEYS:
        di
        ld      de, #KEYBUF
        ld      (GETPNT), de
10$:
        ld      a, (hl)
        or      a
        jr      z, 20$
        ld      (de), a
        inc     hl
        inc     de
        jr      10$
20$:
        ld      (PUTPNT), de
        ei
        ret

; CALL LDCFG(<mode>)
;   0 = print current mode ("1 = Parallel printer port" or "2 = RS-232C") via BIOS CHPUT
;   1 = Parallel Printer Port (LPTOUT)
;   2 = MSX RS-232C (8251 @ 0x80/0x81)
CMD_LDCFG:
        call    EXPECT_LPAREN
        call    CALL_GETBYT     ; A = mode
        push    af
        call    EXPECT_RPAREN
        pop     af

        cp      #0
        jr      z, 10$
        cp      #1
        jr      z, 20$
        cp      #2
        jr      z, 30$

        ; Invalid mode (>= 3): print message via BIOS CHPUT
        push    hl
        ld      hl, #ERR_MODE_MSG
        call    PRINT_STR
        pop     hl
        ret

10$:
        ; Mode 0: print current COM_MODE ("Number = Device") via BIOS CHPUT
        push    hl
        call    GET_WORK_PTR
        ld      a, (hl)
        cp      #2
        ld      hl, #STR_MODE2_MSG
        jr      z, 15$
        ld      hl, #STR_MODE1_MSG
15$:
        call    PRINT_STR
        pop     hl
        ret

20$:
        ; Mode 1: Parallel Printer Port
        push    hl
        call    GET_WORK_PTR
        ld      (hl), #1
        pop     hl
        ret

30$:
        ; Mode 2: MSX RS-232C (8251)
        push    hl
        call    GET_WORK_PTR
        ld      (hl), #2
        call    INIT_RS232
        pop     hl
        ret

;==============================================================================
; TRANSLATE_REMOTE - Converts P-BASIC LD-700 remote string (DE, len B)
; into Pioneer Level III RS-232C commands
;==============================================================================
TRANSLATE_REMOTE:
        ld      a, b
        or      a
        ret     z               ; Empty string

10$:
        ld      a, (de)
        inc     de
        dec     b

        cp      #' '            ; Skip spaces
        jr      z, 90$

        call    TO_UPPER
        ld      c, a            ; C = command letter

        ; Check optional modifier byte ('+', '-', '/', '@')
        xor     a               ; Default modifier = 0 (none)
        ld      h, a            ; H = modifier (0 if none)
        ld      a, b
        or      a
        jr      z, 20$          ; No more bytes

        ld      a, (de)
        cp      #'+'
        jr      z, 15$
        cp      #'-'
        jr      z, 15$
        cp      #'/'
        jr      z, 15$
        cp      #'@'
        jr      z, 15$
        jr      20$             ; Next byte is not a modifier, leave it
15$:
        ld      h, a            ; Save modifier in H
        inc     de
        dec     b

20$:
        push    de
        push    bc
        ld      a, c            ; A = command letter, H = modifier
        call    DISPATCH_REM_CMD
        pop     bc
        pop     de

90$:
        ld      a, b
        or      a
        jr      nz, 10$
        ret

; Dispatches single remote command (A = uppercase letter, H = modifier or 0)
DISPATCH_REM_CMD:
        cp      #'P'
        jr      z, 10$
        cp      #'S'
        jr      z, 20$
        cp      #'M'
        jr      z, 30$
        cp      #'F'
        jr      z, 40$
        cp      #'D'
        jr      z, 50$
        cp      #'A'
        jr      z, 60$
        cp      #'C'
        jr      z, 70$
        ret                     ; 'W' (wait) or unknown -> safe no-op

10$:    ; P: P+ or P -> PL, P/ -> ST, P@ -> RJ
        ld      a, h
        cp      #'/'
        ld      hl, #STR_ST_CR
        jr      z, 99$
        cp      #'@'
        ld      hl, #STR_RJ_CR
        jr      z, 99$
        ld      hl, #STR_PL_CR
        jr      99$

20$:    ; S: S+ -> NF, S- -> NR, S -> ST
        ld      a, h
        cp      #'+'
        ld      hl, #STR_NF_CR
        jr      z, 99$
        cp      #'-'
        ld      hl, #STR_NR_CR
        jr      z, 99$
        ld      hl, #STR_ST_CR
        jr      99$

30$:    ; M: M+ -> MF, M- -> MR, M -> MF
        ld      a, h
        cp      #'-'
        ld      hl, #STR_MR_CR
        jr      z, 99$
        ld      hl, #STR_MF_CR
        jr      99$

40$:    ; F: F+ -> SF, F- -> SR, F -> SF
        ld      a, h
        cp      #'-'
        ld      hl, #STR_SR_CR
        jr      z, 99$
        ld      hl, #STR_SF_CR
        jr      99$

50$:    ; D: D+ -> 1DS, D- -> 0DS, D -> 1DS
        ld      a, h
        cp      #'-'
        ld      hl, #STR_0DS_CR
        jr      z, 99$
        ld      hl, #STR_1DS_CR
        jr      99$

60$:    ; A: A+ or A -> 3AD, A- -> 0AD
        ld      a, h
        cp      #'-'
        ld      hl, #STR_0AD_CR
        jr      z, 99$
        ld      hl, #STR_3AD_CR
        jr      99$

70$:    ; C: C+ -> 120SP, C- -> 30SP, C -> 60SP
        ld      a, h
        cp      #'+'
        ld      hl, #STR_120SP_CR
        jr      z, 99$
        cp      #'-'
        ld      hl, #STR_30SP_CR
        jr      z, 99$
        ld      hl, #STR_60SP_CR

99$:
        jp      SEND_STR

;==============================================================================
; Pioneer Command Formatting Helpers
;==============================================================================

; Sends "FR<decimal DE>SE\r" (preserves HL)
SEND_FR_SE:
        push    hl
        push    de
        ld      hl, #STR_FR
        call    SEND_STR
        pop     de
        call    SEND_UINT16
        ld      hl, #STR_SE_CR
        call    SEND_STR
        pop     hl
        ret

; Sends "CH<decimal DE>SE\r" (preserves HL)
SEND_CH_SE:
        push    hl
        push    de
        ld      hl, #STR_CH
        call    SEND_STR
        pop     de
        call    SEND_UINT16
        ld      hl, #STR_SE_CR
        call    SEND_STR
        pop     hl
        ret

;==============================================================================
; Parsing & Matching Helpers
;==============================================================================

; Matches null-terminated PROCNM (HL) against pattern string (DE).
; Case-insensitive; collapses consecutive spaces inside PROCNM.
; Returns Z=1 on exact match (DE left at pattern's null terminator), Z=0 otherwise.
MATCH_CMD_NAME:
10$:
        ld      a, (de)         ; Pattern char
        or      a
        jr      z, 50$          ; End of pattern: PROCNM must also be at end

        cp      #' '            ; Space in pattern?
        jr      nz, 20$
        ; Require at least one space in PROCNM, then skip extra spaces
        ld      a, (hl)
        cp      #' '
        jr      nz, 90$
15$:
        inc     hl
        ld      a, (hl)
        cp      #' '
        jr      z, 15$
        inc     de
        jr      10$

20$:
        ld      b, a            ; B = expected uppercase/token byte
        ld      a, (hl)
        or      a
        jr      z, 90$          ; PROCNM ended too early
        call    TO_UPPER
        cp      b
        jr      nz, 90$
        inc     hl
        inc     de
        jr      10$

50$:
        ; Pattern ended; ensure PROCNM has no trailing non-space characters
        ld      a, (hl)
        or      a
        ret     z               ; Z=1 exact match!
        cp      #' '
        jr      nz, 90$
        inc     hl
        jr      50$

90$:
        or      #1              ; Z=0 mismatch
        ret

SKIP_SPACES:
        ld      a, (hl)
        cp      #' '
        ret     nz
        inc     hl
        jr      SKIP_SPACES

EXPECT_LPAREN:
        call    SKIP_SPACES
        cp      #'('
        jr      nz, THROW_SNERR
        inc     hl
        ret

EXPECT_RPAREN:
        call    SKIP_SPACES
        cp      #')'
        jr      nz, THROW_SNERR
        inc     hl
        ret

EXPECT_COMMA:
        call    SKIP_SPACES
        cp      #','
        jr      nz, THROW_SNERR
        inc     hl
        ret

THROW_SNERR:
        ld      ix, #SNERR
        jp      CALBAS

CALL_GETBYT:
        call    SKIP_SPACES
        ld      ix, #GETBYT
        jp      CALBAS

CALL_FRQINT:
        call    SKIP_SPACES
        ld      ix, #FRQINT
        jp      CALBAS

; Evaluates string expression at (HL). Returns B = len, DE = str ptr. Preserves HL.
EVAL_STR:
        call    SKIP_SPACES
        ld      ix, #FRMEVL
        call    CALBAS
        push    hl              ; Save BASIC text pointer (FRESTR overwrites HL!)
        ld      ix, #FRESTR
        call    CALBAS          ; HL = pointer to [len, addr_lo, addr_hi]
        ld      b, (hl)
        inc     hl
        ld      e, (hl)
        inc     hl
        ld      d, (hl)
        pop     hl              ; Restore BASIC text pointer
        ret

; Scans HL forward to matching ')' (assuming opening '(' was already consumed).
; Tracks nested parens, string literals, and MSX-BASIC inline numeric tokens.
SKIP_TO_RPAREN:
        ld      d, #1           ; Paren nesting depth
10$:
        ld      a, (hl)
        or      a
        ret     z               ; Stop at end of line

        cp      #'"'
        jr      z, 30$          ; Skip string literal
        cp      #'('
        jr      z, 20$
        cp      #')'
        jr      z, 25$

        ; Skip MSX-BASIC inline numeric constants so binary bytes aren't misread
        cp      #0x0B           ; Octal constant (2 bytes)
        jr      z, 42$
        cp      #0x0C           ; Hex constant (2 bytes)
        jr      z, 42$
        cp      #0x0E           ; Line number (2 bytes)
        jr      z, 42$
        cp      #0x0F           ; Byte constant 10..255 (1 byte)
        jr      z, 41$
        cp      #0x1C           ; Integer constant (2 bytes)
        jr      z, 42$
        cp      #0x1D           ; Single float (4 bytes)
        jr      z, 44$
        cp      #0x1F           ; Double float (8 bytes)
        jr      z, 48$

        inc     hl
        jr      10$

20$:
        inc     d
        inc     hl
        jr      10$

25$:
        inc     hl
        dec     d
        ret     z               ; Matched outer ')'
        jr      10$

30$:
        inc     hl              ; Skip opening '"'
35$:
        ld      a, (hl)
        or      a
        ret     z
        inc     hl
        cp      #'"'
        jr      nz, 35$
        jr      10$

41$:    inc     hl              ; 1 extra byte
        inc     hl
        jr      10$

42$:    ld      bc, #3          ; opcode + 2 extra bytes
        add     hl, bc
        jr      10$

44$:    ld      bc, #5          ; opcode + 4 extra bytes
        add     hl, bc
        jr      10$

48$:    ld      bc, #9          ; opcode + 8 extra bytes
        add     hl, bc
        jr      10$

TO_UPPER:
        cp      #'a'
        ret     c
        cp      #'z'+1
        ret     nc
        sub     #0x20
        ret

;==============================================================================
; Formatting & Output Routines
;==============================================================================

; Prints null-terminated string at HL to MSX screen using BIOS CHPUT
PRINT_STR:
10$:
        ld      a, (hl)
        or      a
        ret     z
        call    CHPUT
        inc     hl
        jr      10$

; Sends unsigned 16-bit integer in DE (0..65535) as ASCII decimal (no leading zeros)
SEND_UINT16:
        ld      c, #0           ; C = leading digit flag (0 = suppress zeros)

        ld      hl, #10000
        call    SEND_DEC_DIGIT
        ld      hl, #1000
        call    SEND_DEC_DIGIT
        ld      hl, #100
        call    SEND_DEC_DIGIT
        ld      hl, #10
        call    SEND_DEC_DIGIT

        ; Always emit units digit (even when value is 0)
        ld      a, e
        add     a, #'0'
        jp      SEND_BYTE

; Helper: divides DE by HL, outputs digit if non-zero or C!=0. Updates DE = rem.
SEND_DEC_DIGIT:
        ld      b, #0           ; Digit counter
10$:
        push    de              ; Save current value
        ex      de, hl          ; HL = value, DE = divisor
        or      a               ; Clear carry
        sbc     hl, de          ; HL = value - divisor
        jr      c, 20$          ; Underflow -> done
        ex      de, hl          ; HL = divisor, DE = new value
        inc     sp              ; Discard saved DE
        inc     sp
        inc     b
        jr      10$
20$:
        ex      de, hl          ; Restore HL = divisor
        pop     de              ; Restore DE = remainder
        ld      a, b
        or      a
        jr      nz, 30$         ; Non-zero digit -> emit
        ld      a, c
        or      a
        ret     z               ; Suppress leading zero
30$:
        ld      c, #1           ; Subsequent zeros are significant
        ld      a, b
        add     a, #'0'
        jp      SEND_BYTE

; Sends null-terminated string at HL via active transport
SEND_STR:
10$:
        ld      a, (hl)
        or      a
        ret     z
        call    SEND_BYTE
        inc     hl
        jr      10$

; Sends single byte in A via active transport. Preserves HL, DE, BC.
SEND_BYTE:
        push    hl
        push    de
        push    bc
        ld      c, a            ; Save byte to send in C

        call    GET_WORK_PTR
        ld      a, (hl)         ; A = COM_MODE
        cp      #2
        jr      z, 20$

        ; Mode 1 (default): Parallel Printer Port via BIOS LPTOUT
        ld      a, c
        call    LPTOUT
        jr      90$

20$:
        ; Mode 2: MSX RS-232C (Intel 8251 @ 0x80/0x81)
        inc     hl
        ld      a, (hl)         ; RS232_INITED?
        or      a
        jr      nz, 30$
        call    INIT_RS232

30$:
        ; Poll TxRDY (bit 0 = 0x01) with bounded 16-bit timeout
        ld      de, #0xFFFF
35$:
        in      a, (#RS232_STAT)
        and     #0x01
        jr      nz, 40$
        dec     de
        ld      a, d
        or      e
        jr      nz, 35$
        jr      90$             ; Timeout: don't hang if no RS-232C hardware

40$:
        ld      a, c
        out     (#RS232_DATA), a

90$:
        pop     bc
        pop     de
        pop     hl
        ret

; Initializes MSX standard 8253 PIT + 8251 USART for 4800 baud 8N1
INIT_RS232:
        push    af
        push    hl

        ; 8253 Counter 2: Mode 3 square wave, LSB/MSB, divisor 24 (4800 baud)
        ld      a, #0xB6
        out     (#RS232_8253_CT), a
        ld      a, #0x18        ; LSB = 24
        out     (#RS232_8253_C2), a
        xor     a               ; MSB = 0
        out     (#RS232_8253_C2), a

        ; 8251 software reset sequence (3x 0x00, then 0x40)
        xor     a
        out     (#RS232_STAT), a
        nop
        out     (#RS232_STAT), a
        nop
        out     (#RS232_STAT), a
        nop
        ld      a, #0x40        ; Internal reset
        out     (#RS232_STAT), a
        nop

        ; Mode: async, 16x baud factor, 8 data bits, no parity, 1 stop bit (0x4E)
        ld      a, #0x4E
        out     (#RS232_STAT), a
        nop

        ; Command: TxEN, DTR, RxEN, Error reset, RTS (0x37)
        ld      a, #0x37
        out     (#RS232_STAT), a

        call    GET_WORK_PTR
        inc     hl
        ld      (hl), #1        ; RS232_INITED = 1

        pop     hl
        pop     af
        ret

;==============================================================================
; Constant Strings (Pioneer Level III RS-232C ASCII commands, CR-terminated)
;==============================================================================
STR_PL_CR:      .ascii  "PL"
                .db     0x0D, 0
STR_LD_CR:      .ascii  "LD"
                .db     0x0D, 0
STR_LDLIST_CR:  .ascii  "LDLIST"
                .db     0x0D, 0
STR_LDLIST_SP:  .ascii  "LDLIST "
                .db     0
STR_LDLOAD_SP:  .ascii  "LDLOAD "
                .db     0
STR_RUN_CAS:    .ascii  "RUN"
                .db     0x22
                .ascii  "CAS:"
                .db     0x22, 0x0D, 0
STR_BLOAD_CAS:  .ascii  "BLOAD"
                .db     0x22
                .ascii  "CAS:"
                .db     0x22
                .ascii  ",R"
                .db     0x0D, 0
STR_ST_CR:      .ascii  "ST"
                .db     0x0D, 0
STR_RJ_CR:      .ascii  "RJ"
                .db     0x0D, 0
STR_NF_CR:      .ascii  "NF"
                .db     0x0D, 0
STR_NR_CR:      .ascii  "NR"
                .db     0x0D, 0
STR_MF_CR:      .ascii  "MF"
                .db     0x0D, 0
STR_MR_CR:      .ascii  "MR"
                .db     0x0D, 0
STR_SF_CR:      .ascii  "SF"
                .db     0x0D, 0
STR_SR_CR:      .ascii  "SR"
                .db     0x0D, 0
STR_0DS_CR:     .ascii  "0DS"
                .db     0x0D, 0
STR_1DS_CR:     .ascii  "1DS"
                .db     0x0D, 0
STR_0VD_CR:     .ascii  "0VD"
                .db     0x0D, 0
STR_1VD_CR:     .ascii  "1VD"
                .db     0x0D, 0
STR_2VD_CR:     .ascii  "2VD"
                .db     0x0D, 0
STR_0AD_CR:     .ascii  "0AD"
                .db     0x0D, 0
STR_1AD_CR:     .ascii  "1AD"
                .db     0x0D, 0
STR_2AD_CR:     .ascii  "2AD"
                .db     0x0D, 0
STR_3AD_CR:     .ascii  "3AD"
                .db     0x0D, 0
STR_120SP_CR:   .ascii  "120SP"
                .db     0x0D, 0
STR_60SP_CR:    .ascii  "60SP"
                .db     0x0D, 0
STR_30SP_CR:    .ascii  "30SP"
                .db     0x0D, 0
STR_FR:         .ascii  "FR"
                .db     0
STR_CH:         .ascii  "CH"
                .db     0
STR_SE_CR:      .ascii  "SE"
                .db     0x0D, 0
STR_MODE1_MSG:  .ascii  "1 = Parallel printer port"
                .db     0x0D, 0x0A, 0
STR_MODE2_MSG:  .ascii  "2 = RS-232C"
                .db     0x0D, 0x0A, 0
ERR_MODE_MSG:   .ascii  "Invalid mode (0-2)"
                .db     0x0D, 0x0A, 0
