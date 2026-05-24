1. MSX envia byte via porta paralela para microcontrolador.
2. Arduino interpreta e envia comandos por RS-232 ao LD.
3. Permite comando serial com interface paralela.

Posso fornecer:
- Diagrama de ligação
- Código para MSX (`OUT` por endereço)
- Código Arduino (`Serial.write`)

---

## 📁 Estrutura de Arquivos Recomendada

```
/game
 ├── main.bas          # Código principal em MSX-BASIC
 ├── scenes.ldmap      # Script de mapeamento de cenas/vídeos
 ├── assets/           # Sprites e overlays (SC5/SC8)
 └── docs/             # Documentação e roteiro
```

---

## 📖 Exemplo de Roteiro de Cena

```txt
# Cena de abertura
SE 12000
WAIT 500
PLAY
WAITVID

# Decisão do jogador
STILL
OVERLAY ON
MOSTRAR_MENU()
```

---

## 📚 Referência de Modelos LD Compatíveis

- Pioneer LD-V2000 / LD-V4200 / LD-V4300D / LD-V8000
- Philips 22AV777
- Sony LDP-1500 (varia)
