#include <cassert>
#include <cstdint>
#include <cstdio>
#include <cstring>
#include <string>

#include "../bridge/openpalcom-bridge/bridge_logic.h"

using openpalcom_bridge::BridgeLogic;

static void push_str(BridgeLogic &b, const char *s, uint32_t now_ms = 0) {
    while (*s) {
        assert(b.push_byte(static_cast<uint8_t>(*s++), now_ms));
    }
}

static std::string pop_all(BridgeLogic &b) {
    std::string out;
    uint8_t ch = 0;
    while (b.pop_byte(ch)) {
        out.push_back(static_cast<char>(ch));
    }
    return out;
}

static void test_fifo_and_wraparound() {
    BridgeLogic b;
    b.reset(false);
    assert(b.available() == 0);
    assert(b.should_release_busy());
    assert(!b.should_assert_busy());

    // Exercise ring-buffer wraparound across 200 bytes
    for (int i = 0; i < 200; i++) {
        uint8_t expected = static_cast<uint8_t>('A' + (i % 26));
        assert(b.push_byte(expected));
        assert(b.available() == 1);
        uint8_t got = 0;
        assert(b.pop_byte(got));
        assert(got == expected);
        assert(b.available() == 0);
    }
    assert(b.overflow_count == 0);
}

static void test_busy_watermarks_and_overflow() {
    BridgeLogic b;
    b.reset(false);

    for (uint8_t i = 0; i < BridgeLogic::BUSY_HIGH_WATER - 1; i++) {
        assert(b.push_byte(i));
        assert(!b.should_assert_busy());
    }
    // Hit high watermark (56)
    assert(b.push_byte(99));
    assert(b.available() == BridgeLogic::BUSY_HIGH_WATER);
    assert(b.should_assert_busy());
    assert(!b.should_release_busy());

    // Fill to capacity (63 usable slots in 64-byte ring buffer)
    for (uint8_t i = BridgeLogic::BUSY_HIGH_WATER; i < BridgeLogic::RX_BUF_SIZE - 1; i++) {
        assert(b.push_byte(i));
    }
    assert(b.available() == BridgeLogic::RX_BUF_SIZE - 1);

    // Next push must fail and increment overflow_count
    assert(!b.push_byte(0xAA));
    assert(b.overflow_count == 1);

    // Drain down until low watermark (48)
    uint8_t out = 0;
    while (b.available() > BridgeLogic::BUSY_LOW_WATER) {
        assert(b.pop_byte(out));
        if (b.available() > BridgeLogic::BUSY_LOW_WATER) {
            assert(!b.should_release_busy());
        }
    }
    assert(b.available() == BridgeLogic::BUSY_LOW_WATER);
    assert(b.should_release_busy());
    assert(!b.should_assert_busy());
}

static void test_busy_sync_ack_and_timeout() {
    BridgeLogic b;
    b.reset(true);

    // PL\r should NOT wait for ack
    push_str(b, "PL\r", 100);
    assert(!b.waiting_for_ack);
    assert(!b.should_assert_busy());
    assert(pop_all(b) == "PL\r");

    // FR1500SE\r SHOULD hold BUSY until R\r arrives
    push_str(b, "FR1500SE\r", 200);
    assert(b.waiting_for_ack);
    assert(b.should_assert_busy());
    assert(!b.should_release_busy());
    assert(pop_all(b) == "FR1500SE\r");

    // Unrelated reply does not release BUSY
    b.feed_host_reply('X');
    b.feed_host_reply('\r');
    assert(b.waiting_for_ack);

    // Lowercase/uppercase R\r releases BUSY
    b.feed_host_reply('R');
    assert(b.waiting_for_ack);
    b.feed_host_reply('\r');
    assert(!b.waiting_for_ack);
    assert(b.should_release_busy());

    // RJ\r with deferred ISR timestamp + uint32 wraparound timeout
    const char *rj = "rj\r";
    for (size_t i = 0; i < std::strlen(rj); i++) {
        assert(b.push_byte(static_cast<uint8_t>(rj[i]), 0, true));
    }
    assert(b.waiting_for_ack);
    assert(b.ack_timestamp_pending);

    uint32_t start = 0xFFFFF800UL;  // Close to 32-bit wraparound
    b.service_ack_timestamp(start);
    assert(!b.ack_timestamp_pending);

    assert(!b.check_ack_timeout(static_cast<uint32_t>(start + 2999UL), 3000UL));
    assert(b.waiting_for_ack);
    assert(b.check_ack_timeout(static_cast<uint32_t>(start + 3000UL), 3000UL));
    assert(!b.waiting_for_ack);
}

int main() {
    test_fifo_and_wraparound();
    test_busy_watermarks_and_overflow();
    test_busy_sync_ack_and_timeout();
    std::puts("[PASS] All bridge_logic tests passed");
    return 0;
}
