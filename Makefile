DOCKER_IMG   ?= rfocosi/msx-sdcc-toolchain:latest
DOCKER_RUN    = docker run --rm -v $(CURDIR):/workspace $(DOCKER_IMG)
ARDUINO_FQBN ?= arduino:avr:uno

.PHONY: all rom bin bridge bridge-rp2040 bridge-rp2350 rpi-image-defconfig rpi-image test test-bridge clean

all: rom bin

rom:
	$(DOCKER_RUN) sdasm openpalcom_rom.asm

bin:
	$(DOCKER_RUN) sdasm openpalcom_bin.asm

bridge:
	@mkdir -p build/bridge
	arduino-cli compile --warnings all --fqbn $(ARDUINO_FQBN) --output-dir build/bridge bridge/openpalcom-bridge

bridge-rp2040:
	@mkdir -p build/bridge_rp2040
	arduino-cli compile --warnings all --fqbn rp2040:rp2040:rpipico --output-dir build/bridge_rp2040 bridge/openpalcom-bridge

bridge-rp2350:
	@mkdir -p build/bridge_rp2350
	arduino-cli compile --warnings all --fqbn rp2040:rp2040:rpipico2 --output-dir build/bridge_rp2350 bridge/openpalcom-bridge

test-bridge:
	@mkdir -p build
	g++ -std=c++11 -Wall -Wextra -Werror test/test_bridge_logic.cpp -o build/test_bridge_logic
	./build/test_bridge_logic
	@if command -v arduino-cli >/dev/null 2>&1; then \
		$(MAKE) bridge; \
		if arduino-cli core list | grep -q 'rp2040:rp2040'; then \
			$(MAKE) bridge-rp2040 bridge-rp2350; \
		fi; \
	fi

test: all test-bridge
	python3 test/verify_openmsx.py
	python3 -m unittest discover -s test -p 'test_*.py' -v

rpi-image-defconfig:
	./rpi-image/build.sh defconfig

rpi-image:
	./rpi-image/build.sh build

clean:
	rm -rf build/* target/*
