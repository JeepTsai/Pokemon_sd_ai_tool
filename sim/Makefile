# sim/Makefile — M1 建置與驗證（Windows MinGW-w64 / Linux GCC / Clang）
#
# 用法（工作目錄 = sim/）：
#   make test       -O3 + OpenMP + 零警告，編譯並執行 test_staticdb
#   make sanitize   -O1 + ASAN/UBSAN，編譯並執行 test_staticdb
#   make clean      清除建置產物

ifeq ($(origin CC),default)
CC := gcc
endif

ifeq ($(OS),Windows_NT)
EXE := .exe
RUN :=
RM_CMD := del /Q
else
EXE :=
RUN := ./
RM_CMD := rm -f
endif

INCLUDES := -Iinclude
WARN     := -Wall -Wextra -Werror
CFLAGS_TEST := -std=c11 -O3 -fopenmp $(WARN) $(INCLUDES)
CFLAGS_SAN  := -std=c11 -O1 -g -fsanitize=address,undefined -fno-omit-frame-pointer $(WARN) $(INCLUDES)
LDFLAGS_SAN := -fsanitize=address,undefined
CFLAGS_TRAP := -std=c11 -O1 -g -fsanitize=undefined -fsanitize-undefined-trap-on-error -fno-omit-frame-pointer $(WARN) $(INCLUDES)

LIB_SRCS := src/rng.c src/staticdb.c
TEST_BIN := test_staticdb$(EXE)
SAN_BIN  := test_staticdb_san$(EXE)
TRAP_BIN := test_staticdb_trap$(EXE)

.PHONY: all test sanitize sanitize-trap clean

all: test

test: $(TEST_BIN)
	$(RUN)$(TEST_BIN)

$(TEST_BIN): $(LIB_SRCS) tests/test_staticdb.c include/ids.h include/rng.h include/state.h include/staticdb.h
	$(CC) $(CFLAGS_TEST) $(LIB_SRCS) tests/test_staticdb.c -o $@

sanitize: $(SAN_BIN)
	$(RUN)$(SAN_BIN)

$(SAN_BIN): $(LIB_SRCS) tests/test_staticdb.c include/ids.h include/rng.h include/state.h include/staticdb.h
	$(CC) $(CFLAGS_SAN) $(LIB_SRCS) tests/test_staticdb.c -o $@ $(LDFLAGS_SAN)

# 無 libasan/libubsan runtime 的 Windows MinGW-w64 GCC 替代方案：
# UBSAN 以 trap 模式運作（不需 runtime；偵測到 UB 直接異常終止）。ASAN 仍建議在 Linux/Clang 執行。
sanitize-trap: $(TRAP_BIN)
	$(RUN)$(TRAP_BIN)

$(TRAP_BIN): $(LIB_SRCS) tests/test_staticdb.c include/ids.h include/rng.h include/state.h include/staticdb.h
	$(CC) $(CFLAGS_TRAP) $(LIB_SRCS) tests/test_staticdb.c -o $@

clean:
	-$(RM_CMD) $(TEST_BIN) $(SAN_BIN) $(TRAP_BIN)
	-$(RM_CMD) staticdb_corrupt_test.bin
