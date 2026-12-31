DOCKER_IMG ?= rfocosi/msx-sdcc-toolchain:latest
DOCKER_RUN  = docker run --rm -v $(CURDIR):/workspace $(DOCKER_IMG)

.PHONY: all rom bin test clean

all: rom bin

rom:
	$(DOCKER_RUN) sdasm ldrom.asm

bin:
	$(DOCKER_RUN) sdasm ldctrl.asm

test: all
	python3 test/verify_openmsx.py

clean:
	rm -f build/* target/*
