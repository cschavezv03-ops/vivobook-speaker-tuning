CC ?= cc
CFLAGS ?= -O3 -Wall -Wextra
LIB = build/speaker_tuning.so

all: $(LIB)

$(LIB): src/speaker_tuning.c src/ladspa_abi.h
	@mkdir -p build
	$(CC) $(CFLAGS) -std=gnu11 -fPIC -fvisibility=hidden -ffp-contract=fast -shared -o $@ $< -lm

test: $(LIB)
	python3 -m unittest discover -s tests -v

clean:
	rm -rf build

.PHONY: all test clean
