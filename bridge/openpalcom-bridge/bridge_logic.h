#ifndef OPENPALCOM_BRIDGE_LOGIC_H
#define OPENPALCOM_BRIDGE_LOGIC_H

#include <stddef.h>
#include <stdint.h>

namespace openpalcom_bridge {

struct BridgeLogic {
    static const uint8_t RX_BUF_SIZE = 64;  // Must remain a power of two
    static const uint8_t RX_BUF_MASK = RX_BUF_SIZE - 1;
    static const uint8_t BUSY_HIGH_WATER = 56;
    static const uint8_t BUSY_LOW_WATER = 48;

    uint8_t buf[RX_BUF_SIZE];
    volatile uint8_t head;
    volatile uint8_t tail;
    volatile uint32_t overflow_count;

    bool enable_busy_sync;
    volatile bool waiting_for_ack;
    volatile bool ack_timestamp_pending;
    uint32_t ack_wait_start_ms;

    uint8_t prev2;
    uint8_t prev1;
    uint8_t last_reply;

    static uint8_t to_upper(uint8_t b) {
        if (b >= 'a' && b <= 'z') {
            return static_cast<uint8_t>(b - 0x20);
        }
        return b;
    }

    void reset(bool busy_sync = false) {
        head = 0;
        tail = 0;
        overflow_count = 0;
        enable_busy_sync = busy_sync;
        waiting_for_ack = false;
        ack_timestamp_pending = false;
        ack_wait_start_ms = 0;
        prev2 = 0;
        prev1 = 0;
        last_reply = 0;
    }

    uint8_t available() const {
        return static_cast<uint8_t>((head - tail) & RX_BUF_MASK);
    }

    bool should_assert_busy() const {
        return available() >= BUSY_HIGH_WATER || waiting_for_ack;
    }

    bool should_release_busy() const {
        return available() <= BUSY_LOW_WATER && !waiting_for_ack;
    }

    bool push_byte(uint8_t b, uint32_t now_ms = 0, bool defer_timestamp = false) {
        uint8_t next_head = static_cast<uint8_t>((head + 1) & RX_BUF_MASK);
        if (next_head == tail) {
            overflow_count++;
            return false;
        }
        buf[head] = b;
        head = next_head;

        if (enable_busy_sync && b == '\r') {
            bool is_se = (prev2 == 'S' && prev1 == 'E');
            bool is_rj = (prev2 == 'R' && prev1 == 'J');
            if (is_se || is_rj) {
                waiting_for_ack = true;
                if (defer_timestamp) {
                    ack_timestamp_pending = true;
                } else {
                    ack_wait_start_ms = now_ms;
                    ack_timestamp_pending = false;
                }
            }
        }

        prev2 = prev1;
        prev1 = to_upper(b);
        return true;
    }

    bool pop_byte(uint8_t &out) {
        if (head == tail) {
            return false;
        }
        out = buf[tail];
        tail = static_cast<uint8_t>((tail + 1) & RX_BUF_MASK);
        return true;
    }

    void service_ack_timestamp(uint32_t now_ms) {
        if (ack_timestamp_pending) {
            ack_wait_start_ms = now_ms;
            ack_timestamp_pending = false;
        }
    }

    void feed_host_reply(uint8_t b) {
        if ((b == '\r' || b == '\n') && last_reply == 'R') {
            waiting_for_ack = false;
            ack_timestamp_pending = false;
        }
        last_reply = to_upper(b);
    }

    bool check_ack_timeout(uint32_t now_ms, uint32_t timeout_ms) {
        if (!waiting_for_ack) {
            return false;
        }
        if (ack_timestamp_pending) {
            ack_wait_start_ms = now_ms;
            ack_timestamp_pending = false;
            return false;
        }
        if (static_cast<uint32_t>(now_ms - ack_wait_start_ms) >= timeout_ms) {
            waiting_for_ack = false;
            return true;
        }
        return false;
    }
};

}  // namespace openpalcom_bridge

#endif  // OPENPALCOM_BRIDGE_LOGIC_H
