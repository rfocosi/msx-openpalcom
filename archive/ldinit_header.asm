;============================================
; LDINIT.BIN com cabeçalho MSX-BIN incluído
; Executável via BLOAD"LDINIT.BIN",R
;============================================

                ORG     $E000

                DB      0FEh            ; MSX-BIN header
                DW      $E007           ; Load address (início do código após cabeçalho)
                DW      LDINIT_END - 1  ; End address
                DW      $E007           ; Execution address

                ORG     $E007

LDINIT_START:

                CALL    DETECT_INTERFACE
                CALL    INSTALL_CALLS
                LD      HL,HOOK_OUT_HANDLER
                LD      ($F13F),HL
                RET

INTERFACE_TYPE: DB      0
SE_FRAME:       DS      5
LD_BUFFER:      DS      16
LD_INDEX:       DB      0

INSTALL_CALLS:
                LD      HL,CMD_LDPLAY
                LD      DE,$F37D
                LD      BC,LDPLAY_END - CMD_LDPLAY
                LDIR

                LD      HL,CMD_LDPAUSE
                LD      DE,$F380
                LD      BC,LDPAUSE_END - CMD_LDPAUSE
                LDIR

                LD      HL,CMD_LDSE
                LD      DE,$F383
                LD      BC,LDSE_END - CMD_LDSE
                LDIR

                LD      HL,CMD_LDCFG
                LD      DE,$F386
                LD      BC,LDCFG_END - CMD_LDCFG
                LDIR
                RET

DETECT_INTERFACE:
                LD      A,1
                OUT     ($90),A
                IN      A,($91)
                CP      1
                JR      Z,USE_PARALLEL
USE_SERIAL:     LD      A,2
                LD      (INTERFACE_TYPE),A
                RET
USE_PARALLEL:   LD      A,1
                LD      (INTERFACE_TYPE),A
                RET

HOOK_OUT_HANDLER:
                LD      A,C
                CP      $90
                JP      NZ,ORIGINAL_OUT
                LD      HL,LD_INDEX
                LD      B,(HL)
                LD      HL,LD_BUFFER
                ADD     HL,BC
                LD      (HL),E
                INC     B
                LD      A,B
                CP      8
                JP      C,SAVE_INDEX
                LD      HL,LD_BUFFER
                LD      A,(HL)
                CP      'P'
                JP      Z,CHECK_PLAY
                CP      'S'
                JP      Z,CHECK_SE
                JP      CLEAR_BUFFER

CHECK_PLAY:
                LD      A,'L'
                INC     HL
                LD      A,(HL)
                CP      'L'
                LD      A,'A'
                INC     HL
                LD      A,(HL)
                CP      'A'
                LD      A,'Y'
                INC     HL
                LD      A,(HL)
                CP      'Y'
                JP      NZ,CLEAR_BUFFER
                CALL    CMD_LDPLAY
                JP      CLEAR_BUFFER

CHECK_SE:
                LD      A,'E'
                INC     HL
                LD      A,(HL)
                CP      'L'
                JP      NZ,CLEAR_BUFFER
                LD      DE,0
                LD      B,4
                LD      IX,LD_BUFFER+2
CONV_LOOP:
                LD      A,(IX)
                CP      '0'
                JP      C,CLEAR_BUFFER
                CP      '9'+1
                JP      NC,CLEAR_BUFFER
                SUB     '0'
                LD      L,E
                LD      H,D
                LD      D,H
                LD      E,L
                LD      HL,DE
                ADD     HL,HL
                ADD     HL,HL
                ADD     HL,DE
                ADD     HL,HL
                LD      D,H
                LD      E,L
                ADD     A,E
                LD      E,A
                LD      D,0
                INC     IX
                DJNZ    CONV_LOOP
                LD      A,"S"
                LD      (SE_FRAME),A
                LD      HL,SE_FRAME+1
                LD      A,"E"
                LD      (HL),A
                INC     HL
                CALL    NUM_TO_STRING
                LD      (HL),0
                LD      A,(INTERFACE_TYPE)
                CP      1
                JP      Z,SEND_PARALLEL_DYNAMIC
                CP      2
                JP      Z,SEND_SERIAL_DYNAMIC

CLEAR_BUFFER:
                LD      B,0
SAVE_INDEX:
                LD      A,B
                LD      (LD_INDEX),A
                RET

ORIGINAL_OUT:
                JP      $0030

CMD_LDPLAY:
                LD      A,(INTERFACE_TYPE)
                CP      1
                JP      Z,SEND_PARALLEL_PLAY
                CP      2
                JP      Z,SEND_SERIAL_PLAY
                RET
LDPLAY_END:

CMD_LDPAUSE:
                LD      A,(INTERFACE_TYPE)
                CP      1
                JP      Z,SEND_PARALLEL_PAUSE
                CP      2
                JP      Z,SEND_SERIAL_PAUSE
                RET
LDPAUSE_END:

CMD_LDSE:
                CALL    GET_ARG
                LD      A,"S"
                LD      (SE_FRAME),A
                LD      HL,SE_FRAME+1
                LD      A,"E"
                LD      (HL),A
                INC     HL
                CALL    NUM_TO_STRING
                LD      (HL),0
                LD      A,(INTERFACE_TYPE)
                CP      1
                JP      Z,SEND_PARALLEL_DYNAMIC
                CP      2
                JP      Z,SEND_SERIAL_DYNAMIC
                RET
LDSE_END:

CMD_LDCFG:
                LD      A,1
                LD      (INTERFACE_TYPE),A
                RET
LDCFG_END:

SEND_PARALLEL_PLAY:    LD HL,PAR_CMD_PLAY: JP SEND_PAR_BLOCK
SEND_PARALLEL_PAUSE:   LD HL,PAR_CMD_PAUSE: JP SEND_PAR_BLOCK
SEND_SERIAL_PLAY:      LD HL,SER_CMD_PLAY: JP SEND_SER_BLOCK
SEND_SERIAL_PAUSE:     LD HL,SER_CMD_PAUSE: JP SEND_SER_BLOCK
SEND_PARALLEL_DYNAMIC: LD HL,SE_FRAME: JP SEND_PAR_BLOCK
SEND_SERIAL_DYNAMIC:   LD HL,SE_FRAME: JP SEND_SER_BLOCK

SEND_PAR_BLOCK:
SEND_PAR_LOOP:
                LD      A,(HL)
                CP      0
                RET     Z
                OUT     ($90),A
                INC     HL
                JP      SEND_PAR_LOOP

SEND_SER_BLOCK:
SEND_SER_LOOP:
                LD      A,(HL)
                CP      0
                RET     Z
                CALL    SEND_SERIAL_CHAR
                INC     HL
                JP      SEND_SER_LOOP

SEND_SERIAL_CHAR:
                RET

GET_ARG:
                CALL    $001C
                RET

NUM_TO_STRING:
                LD      C,1000
                CALL    DIGIT
                LD      C,100
                CALL    DIGIT
                LD      C,10
                CALL    DIGIT
                LD      C,1
                CALL    DIGIT
                RET

DIGIT:
                LD      B,0
NEXT_SUB:
                INC     B
                LD      HL,DE
                OR      A
                SBC     HL,BC
                JR      C,DONE_DIGIT
                LD      DE,HL
                JP      NEXT_SUB
DONE_DIGIT:
                DEC     B
                ADD     A,"0"
                LD      (HL),A
                INC     HL
                RET

PAR_CMD_PLAY:   DB "PLAY",0
PAR_CMD_PAUSE:  DB "STILL",0
SER_CMD_PLAY:   DB "PLAY",0
SER_CMD_PAUSE:  DB "STILL",0

LDINIT_END:
