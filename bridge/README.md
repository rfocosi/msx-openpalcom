# OpenPalcom Bridge — MSX Centronics Parallel-to-USB-Serial Bridge

Forwards bytes written by MSX BIOS `LPTOUT` (`0x00A5`) on the MSX printer port safely over USB serial (`115200` baud) to the OpenPalcom LaserDeck player daemon (`rpi/openpalcom-laserdeck.py`).

Uses a falling-edge hardware interrupt (`INT0`) on `/STROBE` and direct port reads on ATmega328P so short MSX `/STROBE` pulses (~4.2 µs on MSX1, ~2.1 µs on Turbo R) are latched reliably without dropping bytes.

---

## 5V vs 3.3V Safety Warning

- **5V Arduino Uno / Nano / Pro Mini (ATmega328P):** Wire **directly** to the MSX 5V TTL printer port (no level shifters needed).
- **3.3V boards (RP2040 / Raspberry Pi Pico / ESP32):** **Never connect directly to the MSX.** Use 5V→3.3V level shifters (or voltage dividers on inputs and a 3.3V→5V buffer on `BUSY`).
- **Raspberry Pi GPIO:** Do **not** wire the MSX printer port directly to Pi GPIOs. Plug the Arduino into the Pi over USB instead (`/dev/ttyACM0` or `/dev/ttyUSB0`).

---

## Wiring: MSX 14-Pin Printer Port → Arduino Uno / Nano (5V)

| MSX Pin | Signal | Direction | Arduino Pin | AVR Port |
| :---: | :--- | :--- | :---: | :---: |
| **1** | `/STROBE` | MSX → Arduino | **D2** (`INT0`) | `PD2` |
| **2** | `D0` (LSB) | MSX → Arduino | **D4** | `PD4` |
| **3** | `D1` | MSX → Arduino | **D5** | `PD5` |
| **4** | `D2` | MSX → Arduino | **D6** | `PD6` |
| **5** | `D3` | MSX → Arduino | **D7** | `PD7` |
| **6** | `D4` | MSX → Arduino | **D8** | `PB0` |
| **7** | `D5` | MSX → Arduino | **D9** | `PB1` |
| **8** | `D6` | MSX → Arduino | **D10** | `PB2` |
| **9** | `D7` (MSB) | MSX → Arduino | **D11** | `PB3` |
| **11** | `BUSY` | Arduino → MSX | **D3** | `PD3` |
| **14** | `GND` | Common | **GND** | `GND` |

Pins 10, 12, and 13 are not connected.

### Standard MSX 14-Pin Female Port Face

```text
  07  06  05  04  03  02  01
   o   o   o   o   o   o   o
   o   o   o   o   o   o   o
  14  13  12  11  10  09  08
```

*(Note: Brazilian Gradiente Expert machines use a 26-pin printer connector and Sakhr AX-990 uses a DB-25 — map `STROBE`, `D0`–`D7`, `BUSY`, and `GND` from your machine's service manual.)*

---

## Flashing

### Arduino IDE

1. Open `bridge/openpalcom-bridge/openpalcom-bridge.ino`.
2. Select **Arduino Uno** or **Arduino Nano** and its serial port.
3. Click **Upload**.

### `arduino-cli`

```bash
arduino-cli compile --fqbn arduino:avr:uno bridge/openpalcom-bridge
arduino-cli upload -p /dev/ttyACM0 --fqbn arduino:avr:uno bridge/openpalcom-bridge
```

*(For a classic Nano with old bootloader, use `arduino:avr:nano:cpu=atmega328old`.)*

---

## Raspberry Pi Pico (RP2040) & Pico 2 (RP2350)

Uses the exact same sketch with **single-cycle Pico SDK SIO GPIO reads/writes** (`gpio_get_all()` / `gpio_put()`) under Earle Philhower's `arduino-pico` core (`rp2040:rp2040`). Native USB CDC enumerates directly as `/dev/ttyACM0` on the Raspberry Pi 4/5.

### Pinout: MSX 14-Pin Printer Port → Pico / Pico 2 (3.3V)

| MSX Pin | Signal | Direction | Pico GPIO | Physical Pin |
| :---: | :--- | :--- | :---: | :---: |
| **1** | `/STROBE` | MSX → Level Shifter → Pico | **GP2** | **4** |
| **2** | `D0` (LSB) | MSX → Level Shifter → Pico | **GP4** | **6** |
| **3** | `D1` | MSX → Level Shifter → Pico | **GP5** | **7** |
| **4** | `D2` | MSX → Level Shifter → Pico | **GP6** | **9** |
| **5** | `D3` | MSX → Level Shifter → Pico | **GP7** | **10** |
| **6** | `D4` | MSX → Level Shifter → Pico | **GP8** | **11** |
| **7** | `D5` | MSX → Level Shifter → Pico | **GP9** | **12** |
| **8** | `D6` | MSX → Level Shifter → Pico | **GP10** | **14** |
| **9** | `D7` (MSB) | MSX → Level Shifter → Pico | **GP11** | **15** |
| **11** | `BUSY` | Pico → MSX (see note) | **GP3** | **5** |
| **14** | `GND` | Common | **GND** | **3** |

### 3.3V Level-Shifting Guide (Mandatory for RP2040 & RP2350)

- **Recommended (cleanest & fastest):** Power a **74LVC245** (8-channel, 5V-tolerant inputs) at **3.3V** for `D0..D7`, plus one channel of a second **74LVC245** / **74LVC125** / **CD4050B** for `/STROBE`.
- **Simple DIY alternative:** Put a **`1 kΩ` / `2 kΩ` resistor voltage divider** (`5V × 2/3 = 3.33V`) on each of the 9 MSX→Pico inputs (`/STROBE`, `D0..D7`).
- **`BUSY` output (`GP3` → MSX Pin 11):** A 3.3V CMOS output meets standard 5V 74LS TTL `V_IH = 2.0V` directly, or buffer through a 74HCT gate for a full 5V swing.
- **RP2350-E9 note:** The sketch configures inputs with `INPUT_PULLUP` (never pull-down), and push-pull 74LVC245 outputs avoid RP2350-E9 input latch-up cleanly.

### Installing the Core & Flashing (RP2040 / RP2350)

```bash
# Add Earle Philhower's arduino-pico board index once
arduino-cli config add board_manager.additional_urls \
  https://github.com/earlephilhower/arduino-pico/releases/download/global/package_rp2040_index.json
arduino-cli core update-index
arduino-cli core install rp2040:rp2040

# Build via Makefile
make bridge-rp2040   # Raspberry Pi Pico (RP2040) -> build/bridge_rp2040/
make bridge-rp2350   # Raspberry Pi Pico 2 (RP2350) -> build/bridge_rp2350/

# Upload (hold BOOTSEL on first flash if needed)
arduino-cli upload -p /dev/ttyACM0 --fqbn rp2040:rp2040:rpipico bridge/openpalcom-bridge
arduino-cli upload -p /dev/ttyACM0 --fqbn rp2040:rp2040:rpipico2 bridge/openpalcom-bridge
```

---

## `ENABLE_BUSY_SYNC` Option

In `openpalcom-bridge.ino`:

- **`ENABLE_BUSY_SYNC 0` (default):** Non-blocking mode. `BUSY` is only raised when the 64-byte ring buffer reaches high-watermark (`56` bytes) and released at `48` bytes.
- **`ENABLE_BUSY_SYNC 1`:** Search-complete sync mode. After forwarding `SE\r` or `RJ\r`, the bridge holds `BUSY` high so MSX `LPTOUT` waits until the Raspberry Pi replies `R\r` (with a `3000 ms` safety timeout so the MSX never freezes if the Pi is disconnected).

---

## Running End-to-End with the Raspberry Pi

Plug the Arduino into the Raspberry Pi via USB (appears as `/dev/ttyACM0` on Uno or `/dev/ttyUSB0` on CH340 Nano clones) and run:

```bash
python3 rpi/openpalcom-laserdeck.py \
  --video ld_fast.mkv \
  --capture /dev/video0 \
  --serial /dev/ttyACM0 --baud 115200 \
  --cas-audio-sink "alsasink device=plughw:1,0" \
  --chapters chapters.json
```

---

## Host Unit Tests

The pure-C++ ring buffer, `BUSY` hysteresis, overflow counter, and `R\r` sync/timeout logic live in `bridge/openpalcom-bridge/bridge_logic.h` and are tested directly on Linux with `g++`:

```bash
make test-bridge
```
