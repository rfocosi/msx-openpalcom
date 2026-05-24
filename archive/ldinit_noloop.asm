;============================================
; LDINIT.BIN com proteção contra loop de hook
; Executável com BLOAD"LDINIT.BIN",R
;============================================

                ORG     $E000

                DB      0FEh
                DW      $E007
                DW      LDINIT_END - 1
                DW      $E007

                ORG     $E007

LDINIT_START:

                LD      A,0
                LD      (IN_HOOK),A
                CALL    DETECT_INTERFACE
                CALL    INSTALL_CALLS
                LD      HL,HOOK_OUT_HANDLER
                LD      ($F13F),HL
                RET

IN_HOOK:        DB      0
INTERFACE_TYPE: DB     0
SE_FRAME:       DS     5
LD_BUFFER:      DS     16
LD_INDEX:       DB     0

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
                PUSH AF
                PUSH BC
                PUSH HL

                LD      A,(IN_HOOK)
                CP      1
                JP      Z,HOOK_EXIT

                LD      A,1
                LD      (IN_HOOK),A

                LD      A,C
                CP      $90
                JP      NZ,HOOK_EXIT

                LD      HL,LD_INDEX
                LD      B,(HL)
                LD      HL,LD_BUFFER
                ADD     HL,BC
                LD      (HL),E
                INC     B
                LD      A,B
                CP      8
                JP      C,SAVE_INDEX
                ; Aqui normalmente se processaria, mas evitamos OUT
                ; em hook direto para evitar loop

CLEAR_BUFFER:
                LD      B,0
SAVE_INDEX:
                LD      A,B
                LD      (LD_INDEX),A

HOOK_EXIT:
                LD      A,0
                LD      (IN_HOOK),A
                POP HL
                POP BC
                POP AF
                RET

CMD_LDPLAY:
                ; Aqui sim podemos enviar por OUT
                LD      A,(INTERFACE_TYPE)
                CP      1
                JP      Z,SEND_PARALLEL_PLAY
                CP      2
                JP      Z,SEND_SERIAL_PLAY
                RET
LDPLAY_END:

CMD_LDPAUSE:
                RET
LDPAUSE_END:

CMD_LDSE:
                RET
LDSE_END:

CMD_LDCFG:
                RET
LDCFG_END:

SEND_PARALLEL_PLAY:
                LD HL,PAR_CMD_PLAY
SEND_PAR_LOOP:
                LD A,(HL)
                CP 0
                RET Z
                OUT ($90),A
                INC HL
                JP SEND_PAR_LOOP

SEND_SERIAL_PLAY:
                RET

PAR_CMD_PLAY:   DB "PLAY",0

LDINIT_END: