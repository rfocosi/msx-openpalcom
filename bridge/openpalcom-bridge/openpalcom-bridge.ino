/*
 * openpalcom-bridge.ino - OpenPalcom Bridge (MSX Centronics to USB-Serial)
 *
 * Captures 5V TTL bytes written by MSX BIOS LPTOUT (0x00A5) on the standard
 * MSX 14-pin printer port and forwards them over USB serial to the Raspberry Pi
 * OpenPalcom LaserDeck player daemon (rpi/openpalcom-laserdeck.py).
 *
 * Supported targets (identical logical pin numbering on AVR, RP2040, RP2350):
 *   - 5V Arduino Uno / Nano / Pro Mini (ATmega328P): direct wiring, no level
 *     shifters required.
 *   - Raspberry Pi Pico (RP2040) / Pico 2 (RP2350) via Earle Philhower's
 *     arduino-pico core (rp2040:rp2040): MUST use 5V->3.3V level shifters on
 *     STROBE and D0..D7 (single-cycle SIO GPIO reads/writes).
 *   - Generic fallback (Mbed RP2040, Leonardo/Micro, ESP32, etc.).
 *
 * Pinout:
 *   MSX Pin 1  (/STROBE) -> D2  / GP2  (falling-edge interrupt)
 *   MSX Pin 11 (BUSY)    <- D3  / GP3  (HIGH = busy, LOW = ready)
 *   MSX Pin 2..5 (D0..3) -> D4..D7  / GP4..GP7
 *   MSX Pin 6..9 (D4..7) -> D8..D11 / GP8..GP11
 *   MSX Pin 14 (GND)     -- GND
 */

#include "bridge_logic.h"

#if defined(ARDUINO_ARCH_RP2040) && !defined(__MBED__)
#include <hardware/gpio.h>
#endif

#if defined(ESP32)
#define BRIDGE_ISR_ATTR IRAM_ATTR
#else
#define BRIDGE_ISR_ATTR
#endif

#define SERIAL_BAUD      115200UL
#define ENABLE_BUSY_SYNC 0       // 1 = hold MSX BUSY on SE/RJ until RPi sends R\r
#define ACK_TIMEOUT_MS   3000UL  // Max wait for R\r when ENABLE_BUSY_SYNC == 1

static const uint8_t PIN_STROBE = 2;
static const uint8_t PIN_BUSY   = 3;
static const uint8_t PIN_D0     = 4;

#ifdef LED_BUILTIN
static const uint8_t PIN_ACTIVITY_LED = LED_BUILTIN;
static unsigned long led_off_ms = 0;
#endif

static openpalcom_bridge::BridgeLogic bridge;

static inline void led_on(unsigned long now) {
#ifdef LED_BUILTIN
    digitalWrite(PIN_ACTIVITY_LED, HIGH);
    led_off_ms = now + 25UL;
#else
    (void)now;
#endif
}

static inline void led_service(unsigned long now) {
#ifdef LED_BUILTIN
    if (led_off_ms != 0 && static_cast<long>(now - led_off_ms) >= 0) {
        digitalWrite(PIN_ACTIVITY_LED, LOW);
        led_off_ms = 0;
    }
#else
    (void)now;
#endif
}

static inline void set_busy_high() {
#if defined(__AVR_ATmega328P__) || defined(__AVR_ATmega168__)
    PORTD |= (1 << PD3);
#elif defined(ARDUINO_ARCH_RP2040) && !defined(__MBED__)
    gpio_put(PIN_BUSY, 1);
#else
    digitalWrite(PIN_BUSY, HIGH);
#endif
}

static inline void set_busy_low() {
#if defined(__AVR_ATmega328P__) || defined(__AVR_ATmega168__)
    PORTD &= ~(1 << PD3);
#elif defined(ARDUINO_ARCH_RP2040) && !defined(__MBED__)
    gpio_put(PIN_BUSY, 0);
#else
    digitalWrite(PIN_BUSY, LOW);
#endif
}

static inline uint8_t read_data_byte() {
#if defined(__AVR_ATmega328P__) || defined(__AVR_ATmega168__)
    // D0..D3 on PD4..PD7, D4..D7 on PB0..PB3
    return static_cast<uint8_t>((PIND >> 4) | ((PINB & 0x0F) << 4));
#elif defined(ARDUINO_ARCH_RP2040) && !defined(__MBED__)
    // D0..D7 on contiguous GP4..GP11 — single-cycle SIO read (RP2040 & RP2350)
    return static_cast<uint8_t>((gpio_get_all() >> PIN_D0) & 0xFFU);
#else
    uint8_t val = 0;
    for (uint8_t i = 0; i < 8; i++) {
        if (digitalRead(PIN_D0 + i) == HIGH) {
            val |= static_cast<uint8_t>(1U << i);
        }
    }
    return val;
#endif
}

void BRIDGE_ISR_ATTR on_strobe_falling() {
    set_busy_high();
    uint8_t data = read_data_byte();
    bridge.push_byte(data, 0, true);
    if (!bridge.should_assert_busy()) {
        set_busy_low();
    }
}

void setup() {
    pinMode(PIN_STROBE, INPUT_PULLUP);
    pinMode(PIN_BUSY, OUTPUT);
    set_busy_high();  // Hold BUSY while initializing

    for (uint8_t i = 0; i < 8; i++) {
        pinMode(PIN_D0 + i, INPUT_PULLUP);
    }
#ifdef LED_BUILTIN
    pinMode(PIN_ACTIVITY_LED, OUTPUT);
    digitalWrite(PIN_ACTIVITY_LED, LOW);
#endif

    bridge.reset(ENABLE_BUSY_SYNC != 0);
    Serial.begin(SERIAL_BAUD);

    attachInterrupt(digitalPinToInterrupt(PIN_STROBE), on_strobe_falling, FALLING);
    set_busy_low();
}

void loop() {
    // 1. Drain buffered MSX bytes to USB serial
    uint8_t b = 0;
    while (true) {
        bool has_byte = false;
        noInterrupts();
        has_byte = bridge.pop_byte(b);
        interrupts();
        if (!has_byte) {
            break;
        }
        Serial.write(b);
        led_on(millis());
    }

    // 2. Process any replies from Raspberry Pi (e.g. R\r for BUSY sync)
    while (Serial.available() > 0) {
        uint8_t c = static_cast<uint8_t>(Serial.read());
        noInterrupts();
        bridge.feed_host_reply(c);
        interrupts();
    }

    // 3. Timestamp / timeout BUSY sync so the MSX can never freeze
    unsigned long now = millis();
    if (ENABLE_BUSY_SYNC) {
        noInterrupts();
        bridge.service_ack_timestamp(now);
        bridge.check_ack_timeout(now, ACK_TIMEOUT_MS);
        interrupts();
    }

    // 4. Release BUSY once below low watermark and not awaiting R\r
    noInterrupts();
    if (bridge.should_release_busy()) {
        set_busy_low();
    }
    interrupts();

    // 5. Turn off activity LED
    led_service(now);
}
