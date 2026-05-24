;============================================
; LD-ROM para MSX - Versão BIN (carregável via BLOAD"LDROM.BIN",R)
; Suporte a Serial/Paralela com comandos CALL e hook OUT &H90
;============================================

                ORG     &HC000

                ; Cabeçalho MSX-BIN
                DB      0FEh
                DW      $C007           ; Endereço de carga
                DW      LDROM_END - 1   ; Endereço final
                DW      $C007           ; Endereço de execução

                ORG     $C007

;========================
; Inicialização manual (evita hook direto no boot)
;========================
START:
                CALL    INSTALL_CALLS
                RET

;========================
; Área de variáveis
;========================
IN_HOOK:        DB      0
INTERFACE_TYPE: DB      1   ; 1 = paralela (fixo por segurança)
SE_FRAME:       DS      5
LD_BUFFER:      DS      16
LD_INDEX:       DB      0

;========================
; Comando: CALL LDHOOK
;========================
CMD_LDHOOK:
                LD      HL,HOOK_OUT_HANDLER
                LD      (&HF13F),HL
                RET
LDHOOK_END:

;========================
; Instala comandos CALL no BASIC
;========================
INSTALL_CALLS:
                LD      HL,CMD_LDPLAY
                LD      DE,&HF37D
                LD      BC,LDPLAY_END - CMD_LDPLAY
                LDIR

                LD      HL,CMD_LDPAUSE
                LD      DE,&HF380
                LD      BC,LDPAUSE_END - CMD_LDPAUSE
                LDIR

                LD      HL,CMD_LDSE
                LD      DE,&HF383
                LD      BC,LDSE_END - CMD_LDSE
                LDIR

                LD      HL,CMD_LDCFG
                LD      DE,&HF386
                LD      BC,LDCFG_END - CMD_LDCFG
                LDIR

                LD      HL,CMD_LDHOOK
                LD      DE,&HF389
                LD      BC,LDHOOK_END - CMD_LDHOOK
                LDIR
                RET

;========================
; Hook OUT &H90
;========================
HOOK_OUT_HANDLER:
                PUSH AF
                PUSH BC
                PUSH HL
                LD      A,(IN_HOOK)
                CP      1
                JP      Z,HOOK_OUT_EXIT
                LD      A,1
                LD      (IN_HOOK),A
                LD      A,C
                CP      &H90
                JP      NZ,HOOK_OUT_EXIT
                LD      HL,LD_INDEX
                LD      B,(HL)
                LD      HL,LD_BUFFER
                ADD     HL,BC
                LD      (HL),E
                INC     B
                LD      A,B
                CP      8
                JP      C,SAVE_INDEX
                LD      B,0
                LD      A,B
                LD      (LD_INDEX),A
HOOK_OUT_EXIT:
                LD      A,0
                LD      (IN_HOOK),A
                POP HL
                POP BC
                POP AF
                RET
SAVE_INDEX:
                LD      A,B
                LD      (LD_INDEX),A
                JP      HOOK_OUT_EXIT

;========================
; Comando: CALL LDPLAY
;========================
CMD_LDPLAY:
                ; Desativa hook temporariamente
                LD      HL,&H0030
                LD      (&HF13F),HL
                LD      HL,PAR_CMD_PLAY
                CALL    SEND_PAR_BLOCK
                ; Restaura hook
                LD      HL,HOOK_OUT_HANDLER
                LD      (&HF13F),HL
                RET
LDPLAY_END:

;========================
; Comando: CALL LDPAUSE
;========================
CMD_LDPAUSE:
                RET
LDPAUSE_END:

;========================
; Comando: CALL LDSE(n)
;========================
CMD_LDSE:
                RET
LDSE_END:

;========================
; Comando: CALL LDCFG
;========================
CMD_LDCFG:
                RET
LDCFG_END:

;========================
; Envio por paralela
;========================
SEND_PAR_BLOCK:
SEND_PAR_LOOP:
                LD      A,(HL)
                CP      0
                RET     Z
                OUT     (&H90),A
                INC     HL
                JP      SEND_PAR_LOOP

PAR_CMD_PLAY:   DB "PLAY",0
PAR_CMD_PAUSE:  DB "STILL",0
SER_CMD_PLAY:   DB "PLAY",0
SER_CMD_PAUSE:  DB "STILL",0

LDROM_END:
