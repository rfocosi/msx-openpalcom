;============================================
; LD-CTRL para MSX - Versão BIN 
; Suporte a Serial/Paralela com comandos CALL
;============================================

; MSX BIOS
BOTTOM  EQU     0FC48h         ; Início área Basic

; Portas de E/S
PPI_A   EQU     090h           ; Porta A do 8255
PPI_B   EQU     091h           ; Porta B do 8255
PPI_C   EQU     092h           ; Porta C do 8255
PPI_CTL EQU     093h           ; Controle do 8255
UART_DT EQU     098h           ; Dados UART
UART_ST EQU     099h           ; Status UART

        ORG     8000h          ; Endereço de carregamento

HEADER:
        DB      0FEh           ; ID Binário
        DW      INIT           ; Endereço de início
        DW      END            ; Endereço final
        DW      INIT           ; Ponto de entrada

; Variáveis
COM_MODE:DB      0             ; 0=mostrar, 1=paralela, 2=serial
ERR_MSG: DB      "Invalid mode (0-2)",13,10,"$"

; Ponto de entrada
INIT:
        DI                     ; Desabilita interrupções
        LD      A,0C3h         ; JP instruction
        LD      (0F37Dh),A     ; LDPLAY hook
        LD      HL,CMD_LDPLAY
        LD      (0F37Eh),HL
        LD      A,0C3h
        LD      (0F380h),A     ; LDCFG hook
        LD      HL,CMD_LDCFG
        LD      (0F381h),HL
        EI                     ; Habilita interrupções
        RET

; Rotina de leitura de parâmetro
GET_PARAM:
        LD      HL,(BOTTOM)    ; Ponteiro para texto BASIC
        INC     HL             ; Pula '('
.SKIP:  
        LD      A,(HL)         ; Lê caractere
        CP      ' '            ; Espaço?
        JR      NZ,.CHECK      ; Se não, checa dígito
        INC     HL             ; Próximo caractere
        JR      .SKIP          ; Continua
.CHECK:
        CP      '0'            ; Menor que '0'?
        JR      C,.ERROR
        CP      '9'+1          ; Maior que '9'?
        JR      NC,.ERROR
        SUB     '0'            ; Converte para número
        OR      A              ; Limpa carry (sucesso)
        RET
.ERROR:
        SCF                    ; Seta carry (erro)
        RET

; Comando LDCFG
CMD_LDCFG:
        CALL    GET_PARAM      ; Lê parâmetro
        JR      C,.ERROR       ; Se carry=1, erro
        CP      3              ; Compara com 3
        JR      NC,.ERROR      ; Se >= 3, erro
        CP      0              ; Modo 0?
        JR      Z,.SHOW        ; Se sim, mostra modo
        LD      (COM_MODE),A   ; Senão, salva novo modo
        RET
.SHOW:
        LD      A,(COM_MODE)   ; Carrega modo atual
        ADD     A,'0'          ; Converte para ASCII
        LD      E,A            ; Para função BDOS
        LD      C,2            ; Função 2 - Imprime caractere
        CALL    5              ; Chama BDOS
        LD      E,13           ; Carriage return
        LD      C,2
        CALL    5
        RET
.ERROR:
        LD      DE,ERR_MSG     ; Mensagem de erro
        LD      C,9            ; Função 9 - String output
        CALL    5              ; Chama BDOS
        RET

; Comando LDPLAY
CMD_LDPLAY:
        CALL    GET_PARAM      ; Lê parâmetro
        JR      C,.ERROR       ; Se carry=1, erro
        PUSH    AF             ; Preserva comando
        LD      A,(COM_MODE)   ; Carrega modo
        CP      1              ; Paralela?
        JR      Z,.SEND_PAR
        CP      2              ; Serial?
        JR      Z,.SEND_SER
        POP     AF             ; Remove da pilha
        JR      .ERROR         ; Modo inválido
.SEND_PAR:
        POP     AF             ; Recupera comando
        CALL    SEND_PARALLEL
        RET
.SEND_SER:
        POP     AF             ; Recupera comando
        CALL    SEND_SERIAL
        RET
.ERROR:
        LD      DE,ERR_MSG     ; Mensagem de erro
        LD      C,9            ; Função 9 - Print string
        CALL    5              ; BDOS
        RET

; Rotinas de E/S
SEND_PARALLEL:
        PUSH    AF             ; Salva comando
        LD      A,82h          ; Modo 0: A=saída
        OUT     (PPI_CTL),A    ; Configura 8255
        POP     AF             ; Restaura comando
        OUT     (PPI_A),A      ; Envia comando
        RET

SEND_SERIAL:
        PUSH    AF             ; Salva comando
.WAIT:  IN      A,(UART_ST)    ; Lê status
        AND     20h            ; Buffer vazio?
        JR      Z,.WAIT        ; Espera se não
        POP     AF             ; Restaura comando
        OUT     (UART_DT),A    ; Envia
        RET

END:    END     INIT

