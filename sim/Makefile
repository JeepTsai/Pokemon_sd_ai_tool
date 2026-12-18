# sim/Makefile — M1/M2 建置與驗證（Windows MinGW-w64 / Linux GCC / Clang）
#
# 用法（工作目錄 = sim/）：
#   make test            -O3 + OpenMP + 零警告，編譯並執行 test_staticdb 與 test_damage
#   make sanitize        -O1 + ASAN/UBSAN，編譯並執行兩個測試
#   make sanitize-trap   本機 Windows MinGW 替代（UBSAN trap 模式）
#   make clean           清除建置產物
#
# 傷害校準案例由 data/scripts/gen_calibration_cases.mjs 產生：
#   node ../data/scripts/gen_calibration_cases.mjs   （直接覆寫 tests/cases/damage_cases.txt）
# test_damage 執行時讀取 tests/cases/damage_cases.txt（預設路徑，可由 argv[1] 覆寫）。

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

LIB_SRCS := src/rng.c src/staticdb.c src/damage.c src/effects.c src/turn.c src/statcalc.c
TEST_BIN := test_staticdb$(EXE)
DMG_BIN  := test_damage$(EXE)
TURN_BIN := test_turn$(EXE)
SAN_BIN  := test_staticdb_san$(EXE)
SAN_DMG  := test_damage_san$(EXE)
TURN_SAN := test_turn_san$(EXE)
TRAP_BIN := test_staticdb_trap$(EXE)
TRAP_DMG := test_damage_trap$(EXE)
TURN_TRAP := test_turn_trap$(EXE)

TURN_HDRS := include/ids.h include/rng.h include/state.h include/staticdb.h include/damage.h \
             include/effects.h include/turn.h include/registry_ids.h

.PHONY: all test test-turn sanitize sanitize-trap clean check-worklog

all: test

# WORKLOG 完整性防呆（編碼亂碼/條目遺失/案例數倒退——多次損壞後之教訓）
check-worklog:
	@python ../data/scripts/check_worklog.py

test: check-worklog $(TEST_BIN) $(DMG_BIN) $(TURN_BIN)
	$(RUN)$(TEST_BIN)
	$(RUN)$(DMG_BIN)
	$(RUN)$(TURN_BIN)
	$(RUN)$(TURN_BIN) tests/cases/multiturn_cases.txt

test-turn: $(TURN_BIN)
	$(RUN)$(TURN_BIN)

$(TURN_BIN): $(LIB_SRCS) tests/test_turn.c $(TURN_HDRS)
	$(CC) $(CFLAGS_TEST) $(LIB_SRCS) tests/test_turn.c -o $@

$(TEST_BIN): src/rng.c src/staticdb.c tests/test_staticdb.c include/ids.h include/rng.h include/state.h include/staticdb.h
	$(CC) $(CFLAGS_TEST) src/rng.c src/staticdb.c tests/test_staticdb.c -o $@

$(DMG_BIN): $(LIB_SRCS) tests/test_damage.c include/ids.h include/rng.h include/state.h include/staticdb.h include/damage.h include/effects.h include/registry_ids.h
	$(CC) $(CFLAGS_TEST) $(LIB_SRCS) tests/test_damage.c -o $@

sanitize: $(SAN_BIN) $(SAN_DMG) $(TURN_SAN)
	$(RUN)$(SAN_BIN)
	$(RUN)$(SAN_DMG)
	$(RUN)$(TURN_SAN)
	$(RUN)$(TURN_SAN) tests/cases/multiturn_cases.txt

$(TURN_SAN): $(LIB_SRCS) tests/test_turn.c $(TURN_HDRS)
	$(CC) $(CFLAGS_SAN) $(LIB_SRCS) tests/test_turn.c -o $@ $(LDFLAGS_SAN)

$(SAN_BIN): src/rng.c src/staticdb.c tests/test_staticdb.c include/ids.h include/rng.h include/state.h include/staticdb.h
	$(CC) $(CFLAGS_SAN) src/rng.c src/staticdb.c tests/test_staticdb.c -o $@ $(LDFLAGS_SAN)

$(SAN_DMG): $(LIB_SRCS) tests/test_damage.c include/ids.h include/rng.h include/state.h include/staticdb.h include/damage.h include/effects.h include/registry_ids.h
	$(CC) $(CFLAGS_SAN) $(LIB_SRCS) tests/test_damage.c -o $@ $(LDFLAGS_SAN)

# 無 libasan/libubsan runtime 的 Windows MinGW-w64 GCC 替代方案：
# UBSAN 以 trap 模式運作（不需 runtime；偵測到 UB 直接異常終止）。ASAN 仍建議在 Linux/Clang 執行。
sanitize-trap: $(TRAP_BIN) $(TRAP_DMG) $(TURN_TRAP)
	$(RUN)$(TRAP_BIN)
	$(RUN)$(TRAP_DMG)
	$(RUN)$(TURN_TRAP)
	$(RUN)$(TURN_TRAP) tests/cases/multiturn_cases.txt

$(TURN_TRAP): $(LIB_SRCS) tests/test_turn.c $(TURN_HDRS)
	$(CC) $(CFLAGS_TRAP) $(LIB_SRCS) tests/test_turn.c -o $@

$(TRAP_BIN): src/rng.c src/staticdb.c tests/test_staticdb.c include/ids.h include/rng.h include/state.h include/staticdb.h
	$(CC) $(CFLAGS_TRAP) src/rng.c src/staticdb.c tests/test_staticdb.c -o $@

$(TRAP_DMG): $(LIB_SRCS) tests/test_damage.c include/ids.h include/rng.h include/state.h include/staticdb.h include/damage.h include/effects.h include/registry_ids.h
	$(CC) $(CFLAGS_TRAP) $(LIB_SRCS) tests/test_damage.c -o $@

clean:
	-$(RM_CMD) $(TEST_BIN) $(DMG_BIN) $(TURN_BIN) $(SAN_BIN) $(SAN_DMG) $(TURN_SAN) $(TRAP_BIN) $(TRAP_DMG) $(TURN_TRAP)
	-$(RM_CMD) staticdb_corrupt_test.bin
