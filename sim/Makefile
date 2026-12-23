# sim/Makefile — M1/M2 建置與驗證（Windows MinGW-w64 / Linux GCC / Clang）
#
# 用法（工作目錄 = sim/）：
#   make test            -O3 + OpenMP + 零警告，編譯並執行 test_staticdb、test_damage、
#                         test_turn（單回合＋multiturn）、test_api（M4-a/b）與
#                         test_encode（M4-c 觀測編碼）
#   make sanitize        -O1 + ASAN/UBSAN，編譯並執行全部測試
#   make sanitize-trap   本機 Windows MinGW 替代（UBSAN trap 模式；無 -fopenmp——
#                         api.c 之 #pragma omp 以 _OPENMP 守衛，序列執行、邏輯等價）
#   make dll             共享庫 sim.dll / libsim.so（bindings/ M4-d 對接用）
#   make bench           編譯 bench/bench_throughput（M4 N-b 正式吞吐基準；
#                         手動執行：bench_throughput [static_dir] [n_games] [max_turns]）
#   make test-bindings   M4-d Python 綁定 e2e（需 numpy＝requirements.txt；
#                         先建 sim.dll 再跑 bindings/test_bindings.py——
#                         跨語言指紋鎖 0x6A1B5E42；隨 BattleState ABI 更新）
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
PIC_FLAG :=
else
EXE :=
RUN := ./
RM_CMD := rm -f
PIC_FLAG := -fPIC
endif

INCLUDES := -Iinclude
WARN     := -Wall -Wextra -Werror
CFLAGS_TEST := -std=c11 -O3 -fopenmp $(WARN) $(INCLUDES)
CFLAGS_SAN  := -std=c11 -O1 -g -fsanitize=address,undefined -fno-omit-frame-pointer $(WARN) $(INCLUDES)
LDFLAGS_SAN := -fsanitize=address,undefined
CFLAGS_TRAP := -std=c11 -O1 -g -fsanitize=undefined -fsanitize-undefined-trap-on-error -fno-omit-frame-pointer $(WARN) $(INCLUDES)

LIB_SRCS := src/rng.c src/staticdb.c src/damage.c src/effects.c src/turn.c src/statcalc.c
# api.c = M4 façade（另行加入 API/BENCH/DLL target——test_staticdb 刻意最小連結）
TEST_BIN := test_staticdb$(EXE)
DMG_BIN  := test_damage$(EXE)
TURN_BIN := test_turn$(EXE)
API_BIN  := test_api$(EXE)
ENC_BIN  := test_encode$(EXE)
SAN_BIN  := test_staticdb_san$(EXE)
SAN_DMG  := test_damage_san$(EXE)
TURN_SAN := test_turn_san$(EXE)
API_SAN  := test_api_san$(EXE)
ENC_SAN  := test_encode_san$(EXE)
TRAP_BIN := test_staticdb_trap$(EXE)
TRAP_DMG := test_damage_trap$(EXE)
TURN_TRAP := test_turn_trap$(EXE)
API_TRAP := test_api_trap$(EXE)
ENC_TRAP := test_encode_trap$(EXE)
BENCH_BIN := bench_throughput$(EXE)
ifeq ($(OS),Windows_NT)
DLL_FILE := sim.dll
else
DLL_FILE := libsim.so
endif

TURN_HDRS := include/ids.h include/rng.h include/state.h include/staticdb.h include/damage.h \
             include/effects.h include/turn.h include/registry_ids.h
API_HDRS  := include/api.h tests/api_teams.h
ENC_HDRS  := include/encode.h

.PHONY: all test test-turn sanitize sanitize-trap dll bench test-bindings clean check-worklog

all: test

# WORKLOG 完整性防呆（編碼亂碼/條目遺失/案例數倒退——多次損壞後之教訓）
check-worklog:
	@python ../data/scripts/check_worklog.py

test: check-worklog $(TEST_BIN) $(DMG_BIN) $(TURN_BIN) $(API_BIN) $(ENC_BIN)
	$(RUN)$(TEST_BIN)
	$(RUN)$(DMG_BIN)
	$(RUN)$(TURN_BIN)
	$(RUN)$(TURN_BIN) tests/cases/multiturn_cases.txt
	$(RUN)$(API_BIN)
	$(RUN)$(ENC_BIN)

test-turn: $(TURN_BIN)
	$(RUN)$(TURN_BIN)

$(TURN_BIN): $(LIB_SRCS) tests/test_turn.c $(TURN_HDRS)
	$(CC) $(CFLAGS_TEST) $(LIB_SRCS) tests/test_turn.c -o $@

$(TEST_BIN): src/rng.c src/staticdb.c tests/test_staticdb.c include/ids.h include/rng.h include/state.h include/staticdb.h
	$(CC) $(CFLAGS_TEST) src/rng.c src/staticdb.c tests/test_staticdb.c -o $@

$(DMG_BIN): $(LIB_SRCS) tests/test_damage.c include/ids.h include/rng.h include/state.h include/staticdb.h include/damage.h include/effects.h include/registry_ids.h
	$(CC) $(CFLAGS_TEST) $(LIB_SRCS) tests/test_damage.c -o $@

$(API_BIN): $(LIB_SRCS) src/api.c src/encode.c tests/test_api.c $(TURN_HDRS) $(API_HDRS) $(ENC_HDRS)
	$(CC) $(CFLAGS_TEST) $(LIB_SRCS) src/api.c src/encode.c tests/test_api.c -o $@

$(ENC_BIN): $(LIB_SRCS) src/api.c src/encode.c tests/test_encode.c $(TURN_HDRS) $(API_HDRS) $(ENC_HDRS)
	$(CC) $(CFLAGS_TEST) $(LIB_SRCS) src/api.c src/encode.c tests/test_encode.c -o $@

# M4：對外 C API 共享庫（bindings/ 以 ctypes 載入；MinGW 預設全符號導出）。
# -static：自包含（libgomp/libgcc/winpthread 靜態連結）——ctypes 載入不依賴
# MinGW runtime DLL 在 PATH（deploy/ 與 bindings/ 之交付要求）。
$(DLL_FILE): $(LIB_SRCS) src/api.c src/encode.c $(TURN_HDRS) include/api.h include/encode.h
	$(CC) $(CFLAGS_TEST) $(PIC_FLAG) -static -shared $(LIB_SRCS) src/api.c src/encode.c -o $@

dll: $(DLL_FILE)

# M4 N-b：正式吞吐基準（編譯；執行為手動——數字隨機器而異，記錄於 WORKLOG）
bench: $(BENCH_BIN)

# M4-d：Python 綁定 e2e（DLL＋numpy；跨語言指紋鎖——經 ctypes 之 256 場
# rollout 聚合指紋必等於 C 端 test_api 釘死值 0x6A1B5E42）
test-bindings: $(DLL_FILE)
	python ../bindings/test_bindings.py

$(BENCH_BIN): $(LIB_SRCS) src/api.c bench/bench_throughput.c $(TURN_HDRS) $(API_HDRS)
	$(CC) $(CFLAGS_TEST) -Itests $(LIB_SRCS) src/api.c bench/bench_throughput.c -o $@

sanitize: $(SAN_BIN) $(SAN_DMG) $(TURN_SAN) $(API_SAN) $(ENC_SAN)
	$(RUN)$(SAN_BIN)
	$(RUN)$(SAN_DMG)
	$(RUN)$(TURN_SAN)
	$(RUN)$(TURN_SAN) tests/cases/multiturn_cases.txt
	$(RUN)$(API_SAN)
	$(RUN)$(ENC_SAN)

$(TURN_SAN): $(LIB_SRCS) tests/test_turn.c $(TURN_HDRS)
	$(CC) $(CFLAGS_SAN) $(LIB_SRCS) tests/test_turn.c -o $@ $(LDFLAGS_SAN)

$(API_SAN): $(LIB_SRCS) src/api.c src/encode.c tests/test_api.c $(TURN_HDRS) $(API_HDRS) $(ENC_HDRS)
	$(CC) $(CFLAGS_SAN) $(LIB_SRCS) src/api.c src/encode.c tests/test_api.c -o $@ $(LDFLAGS_SAN)

$(ENC_SAN): $(LIB_SRCS) src/api.c src/encode.c tests/test_encode.c $(TURN_HDRS) $(API_HDRS) $(ENC_HDRS)
	$(CC) $(CFLAGS_SAN) $(LIB_SRCS) src/api.c src/encode.c tests/test_encode.c -o $@ $(LDFLAGS_SAN)

$(SAN_BIN): src/rng.c src/staticdb.c tests/test_staticdb.c include/ids.h include/rng.h include/state.h include/staticdb.h
	$(CC) $(CFLAGS_SAN) src/rng.c src/staticdb.c tests/test_staticdb.c -o $@ $(LDFLAGS_SAN)

$(SAN_DMG): $(LIB_SRCS) tests/test_damage.c include/ids.h include/rng.h include/state.h include/staticdb.h include/damage.h include/effects.h include/registry_ids.h
	$(CC) $(CFLAGS_SAN) $(LIB_SRCS) tests/test_damage.c -o $@ $(LDFLAGS_SAN)

# 無 libasan/libubsan runtime 的 Windows MinGW-w64 GCC 替代方案：
# UBSAN 以 trap 模式運作（不需 runtime；偵測到 UB 直接異常終止）。ASAN 仍建議在 Linux/Clang 執行。
sanitize-trap: $(TRAP_BIN) $(TRAP_DMG) $(TURN_TRAP) $(API_TRAP) $(ENC_TRAP)
	$(RUN)$(TRAP_BIN)
	$(RUN)$(TRAP_DMG)
	$(RUN)$(TURN_TRAP)
	$(RUN)$(TURN_TRAP) tests/cases/multiturn_cases.txt
	$(RUN)$(API_TRAP)
	$(RUN)$(ENC_TRAP)

$(TURN_TRAP): $(LIB_SRCS) tests/test_turn.c $(TURN_HDRS)
	$(CC) $(CFLAGS_TRAP) $(LIB_SRCS) tests/test_turn.c -o $@

$(API_TRAP): $(LIB_SRCS) src/api.c src/encode.c tests/test_api.c $(TURN_HDRS) $(API_HDRS) $(ENC_HDRS)
	$(CC) $(CFLAGS_TRAP) $(LIB_SRCS) src/api.c src/encode.c tests/test_api.c -o $@

$(ENC_TRAP): $(LIB_SRCS) src/api.c src/encode.c tests/test_encode.c $(TURN_HDRS) $(API_HDRS) $(ENC_HDRS)
	$(CC) $(CFLAGS_TRAP) $(LIB_SRCS) src/api.c src/encode.c tests/test_encode.c -o $@

$(TRAP_BIN): src/rng.c src/staticdb.c tests/test_staticdb.c include/ids.h include/rng.h include/state.h include/staticdb.h
	$(CC) $(CFLAGS_TRAP) src/rng.c src/staticdb.c tests/test_staticdb.c -o $@

$(TRAP_DMG): $(LIB_SRCS) tests/test_damage.c include/ids.h include/rng.h include/state.h include/staticdb.h include/damage.h include/effects.h include/registry_ids.h
	$(CC) $(CFLAGS_TRAP) $(LIB_SRCS) tests/test_damage.c -o $@

clean:
	-$(RM_CMD) $(TEST_BIN) $(DMG_BIN) $(TURN_BIN) $(API_BIN) $(ENC_BIN) $(SAN_BIN) $(SAN_DMG) $(TURN_SAN) $(API_SAN) $(ENC_SAN) $(TRAP_BIN) $(TRAP_DMG) $(TURN_TRAP) $(API_TRAP) $(ENC_TRAP) $(BENCH_BIN) $(DLL_FILE)
	-$(RM_CMD) staticdb_corrupt_test.bin
