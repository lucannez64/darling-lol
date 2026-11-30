CC ?= cc
CLANG ?= clang
CFLAGS ?= -D_GNU_SOURCE -O2 -g -Wall -Wextra -std=c11 -Wno-deprecated-declarations
PKG_CONFIG ?= pkg-config
# Ask pkg-config where OpenSSL lives: the Nix FHS compiler does not search
# /usr/include, so a plain -lcrypto build misses openssl/evp.h (issue #383).
CRYPTO_CFLAGS := $(shell $(PKG_CONFIG) --cflags libcrypto 2>/dev/null)
CRYPTO_LIBS := $(shell $(PKG_CONFIG) --libs libcrypto 2>/dev/null)
CPPFLAGS += $(CRYPTO_CFLAGS)
LDLIBS ?= $(if $(CRYPTO_LIBS),$(CRYPTO_LIBS),-lcrypto)

BIN := dc-codesign
FUZZ_BIN := dc-parse-fuzz
SRC := main.c dc_codesign.c
FUZZ_FLAGS := -D_GNU_SOURCE -g -O1 -fsanitize=fuzzer,address,undefined -fno-omit-frame-pointer

.PHONY: all clean test fuzz fuzz-run

all: $(BIN)

$(BIN): $(SRC) dc_codesign.h
	$(CC) $(CPPFLAGS) $(CFLAGS) -o $@ $(SRC) $(LDLIBS)

test: $(BIN)
	./test.sh

$(FUZZ_BIN): fuzz/dc_parse_fuzz.c dc_codesign.c dc_codesign.h
	$(CLANG) $(CPPFLAGS) $(FUZZ_FLAGS) -o $@ fuzz/dc_parse_fuzz.c dc_codesign.c $(LDLIBS)

fuzz: $(FUZZ_BIN)

fuzz-run: $(FUZZ_BIN)
	./fuzz/run.sh 60

clean:
	rm -f $(BIN) $(FUZZ_BIN)
