# lessons-process — 流程、並行與檔案衛生知識

> 對象：任何涉及「同時間有別的 agent 在跑」、「日誌/案例檔案寫入」、
> 「commit 前檢查」的工作。

## §1 檔案編碼與行尾——損毀兩次的教訓

**發生過**：
- WORKLOG.md 編碼損毀 **兩次**（N1，0080e77 全文重建），被迫寫
  `data/scripts/check_worklog.py` 掛進 `make test`（check-worklog target）
  做永久防呆：編碼亂碼/條目遺失/案例數倒退直接讓測試失敗。
- **AGENTS.md 編輯損毀一次（2026-12-18，同類第三次）**：edit 工具寫入時
  產生 U+FFFD（「必須讀取」→「必須（損毀字元）取」）。修復方式：**byte 級 .Replace**
  （PowerShell `[char]0xFFFD` 定位 + UTF8-no-BOM 寫回），**不重寫整檔**——
  證明「編輯管線本身」會製造損毀，與編輯者無關；寫入中文後應 grep
  驗證一次。
- 案例檔行尾被工具改寫（N2/N9）→ `.gitattributes` 固定案例檔 LF +
  binary 規則 + `* text=auto`。

**規則**：
1. 寫 WORKLOG / 案例檔一律 UTF-8（無 BOM）、LF 行尾。
2. Windows PowerShell 輸出中文亂碼時，**不要**用它判讀檔案內容——
   用 `read` 工具或 `git diff`，不要「看起來亂碼就重寫檔案」。
3. **絕對禁止用 PowerShell 管線讀寫 repo 內任何 UTF-8 檔**
   （`Get-Content`/`-replace`/`Set-Content` 以系統 codepage 重解碼——
   2026-12-18 實錄：對 test_turn.c 做一次 `-replace` 即把全檔中文毀成
   `?`，被迫 git restore + 重做四個 edit。知識層失效又一例——**機械化
   規則：repo 檔的文字操作只用 read/edit/write 工具**，PowerShell
   僅用於跑命令與 byte 級操作）。
4. `make test` 先跑 check-worklog——日誌壞了測試就該紅。
5. 驗證指令的輸出**禁止接 `| Select-Object -First N`**（2026-12-18 M4-a
   實錄：Select-Object 收滿 N 行即關閉管線，mingw32-make 被中途殺掉 →
   假 exit 1、整套測試「看起來失敗」，差點誤判回歸）。長跑命令一律
   `cmd /c "... > temp檔 2>&1 && echo OK || echo FAIL"` 完整落盤再讀，
   判讀以檔案＋exit code 為準。**同日第二實錄**：同一行 cmd 內
   `... & echo EXIT:%ERRORLEVEL%` 之 %ERRORLEVEL% 於解析期展開——
   編譯失敗仍印 EXIT:0（M4-b 首編 static_assert 爆時險些誤判綠）；
   狀態回報一律 `&& echo OK || echo FAIL`，不得內插 %ERRORLEVEL%。

## §2 並行隔離——背景有人在跑，你在改什麼？

**發生過**（2026-12-18）：c-sim-verifier 正在重跑 `gen_turn_cases.mjs`
做確定性 sha 比對期間，M3d 產生器若 import / 修改它 = 污染比對基準。
處置：`gen_multiturn_cases.mjs` 採**自包含複製**基礎設施，不碰單回合產生器。

**規則**：
1. 開背景 subagent 前先宣告它會**讀/寫/重跑**哪些檔案。
2. 主對話與背景工作**絕不**同時修改同一檔案；共用只讀沒問題，
   會被「重跑生成/比對」的檔案連內容都不改。
3. 新建檔案（產生器寫新案例檔）通常安全——但先確認 make test 不會
   自動把它納入（`sim/tests/cases/turn_cases.txt` 是寫死路徑，新檔不會被
   舊 target 誤跑）。
4. 複驗員會跑 `make test`（含 check-worklog）——你更新 WORKLOG 時
   它可能正在讀：日誌 append 不影響（check_worklog 只做全文語意檢查），
   但**刪改歷史**會讓它讀到中間態。

## §3 WORKLOG 與 commit 紀律（AGENTS 摘要 + 實務補充）

- 只新增/補充，不刪除歷史；最新在最上方。
- 完成 ≠ 宣稱完成：WORKLOG 條目（含驗證指令與數字、commit hash）先寫，
  再 commit；「未更新日誌不得宣稱任務完成」。
- 「見本次提交」placeholder 允許（commit hash 事後才知道），
  但 commit 後**必須**回填 hash（先例：c06c17b 條目）。
- 一個 WORKLOG 條目 = 一個可複製的驗證故事：指令 + 實際數字
  （案例數/檢查數/fail=0），不是形容詞。
- **check_worklog 單調性之措辭陷阱（批六三收斂時實錄，2026-12-18）**：
  單調性規則的 regex 為 `turn (\d{3,5}) ?[^/]*/(\d{3,5})`——`[^/]*`
  **會跨行跨條目黏合**。條目若寫「turn 12467＋7217」（無斜線），
  引擎會黏到下一條目的「…24/7217」→ 誤判檢查數倒退（7217 < 歷史
  最大）→ worklog_prepend 回滾。**規則：條目驗證行須自帶斜線格式
  「turn <案例數>/<檢查數>」（如 `turn 138 案例/12467 檢查 fail=0`）**，
  讓左端匹配落在自己條目內；「turn 單回合 138/12467」因「turn 」後
  非數字不會自匹配（歷史條目靠舊條目的自帶斜線行通過屬僥倖）。

## §4 臨時檔案衛生

**發生過**：`temp_ontryhit.py` 驗證殘留（N-d，a58fd2e 清除）。

**規則**：臨時驗證腳本用 `/tmp` 或 `C:\Users\<user>\AppData\Local\Temp\opencode`
（環境核准的暫存目錄），**不得**留在 repo 內；用完即刪。
實驗用 one-off node 腳本用 `node -e "..."` 直接跑，不留檔。

## §7 編輯操作的事故模式（2026-12-18 建立 OKF 時連環踩坑之實錄）

**事故 0——印表不足 → 歸因錯誤（2026-12-18 雙死替換誤撤銷，複驗 B1 揭露）**：
dbg 腳本在 p2 提交後**沒印 p1 的狀態**，就把「R2 後 p1 已換」錯誤歸因為
「R2 choice 期補跑」，進而撤銷了其實正確的案例。**規則：歸因前先印全
——任何「X 在之後某時點才生效」的結論，必須有該時點前後的狀態印證；
缺一張印表，就先補印再歸因。** 複驗員用同場景獨立重跑＋探針（C 全綠
5124）證明撤銷錯誤——案例復原。

**事故 A——WORKLOG append 吞掉歷史條目標題**：以「條目頂部 `---` 分隔線 +
舊標題行」為 oldString 插入新條目時，newString 尾部忘了原樣保留舊標題行
→ 最新條目標題被吞、內容懸空。靠 `grep '^## '` 掃描全部條目數發現。
**防呆**：append 操作後必跑 `python data/scripts/check_worklog.py` +
`grep -c '^## '` 確認條目數只增不減；插入點邊界行必須在 newString 原樣出現。

**事故 B——描述事故反而引入事故字元**：在 WORKLOG 條目裡「引用」U+FFFD
損毀字元的字面字元（「必須■取」）→ check_worklog 的 PUA/FFFD 防呆直接
FAIL（防呆設計正確！）。**規則：描述編碼事故一律用文字（「損毀字元」、
「U+FFFD 字面」），永遠不要把該字元本身寫進任何 repo 檔案。**

**定位教訓**：PowerShell 的 `String.IndexOf`/console 顯示層在非 Ordinal /
舊 codepage 下會給出誤導資訊（IndexOf 回傳 0 但逐字掃描在 1134）。
**找特定字元一律用 for-loop 逐字 `[int]$c[$j] -eq 0xXXXX` 掃描**，
不信 IndexOf、不信 console 渲染。

## §8 知識層 → 機械層（OKF 條目的效力邊界；2026-12-18 第 5 次吞標題後立此原則）

**事實**：吞標題事故在 OKF §7 記錄之後**又發生了 2 次**（共 5 次）。
OKF 把「事後發現成本」從數小時壓到數分鐘（習慣性 grep/check 來自 §7），
但**發生率沒降**——因為錯誤不在知識層，在**構造 edit 呼叫的生成瞬間**：
oldString 邊界裡的舊標題是「定位錨點」，newString 的生成注意力全在
「新內容 + 結尾」上——「邊界行必須原樣出現在 newString」這條規則在
那一刻不在工作記憶的有效位置。**寫在牆上的規則擋不住趕工的手。**

**升級原則**：任何教訓在 OKF 記錄後**仍重犯 ≥2 次**，即證明知識層
無效，必須升級為機械層——讓錯誤**不可能發生**或**立即回滾**：
1. 換操作模式（首選）：把「高風險手術式操作」換成專用腳本——
   先例：WORKLOG 插入 → `worklog_prepend.py`（程式化 prepend 天然不吞行，
   自帶格式檢查＋check_worklog 原子回滾）。
2. 工具攔截（次選）：pre-commit / check_* 掛進 make test（先例：
   repo_guard、check_worklog）。
3. 只在 1/2 都不可行時，知識條目才作為最後防線存在——並明確標注
   「此條曾重犯 N 次，勿信自律」。

**判準**：修完 bug 後問自己——「下次同樣的錯，是靠我想起來擋住，
還是靠機器擋住？」答案若不是機器，這個修復就還沒完成。

## §6 機械防線已上線（2026-12-18；檢查不再燒 agent token）

- **git pre-commit hook**（`.githooks/pre-commit`；已 `git config core.hooksPath .githooks`）：
  staged 檔案跑 `data/scripts/repo_guard.py --staged`（U+FFFD/PUA byte 級掃描）
  ＋ `check_worklog.py`——損毀字元或 WORKLOG 結構破壞直接擋 commit。
  **e2e 已實證**：真實含 EF BF BD 的檔案被擋（exit 1、歷史潔淨）；
  並實戰抓到 `.okf/lessons-process.md` pos 350 一個人工沒發現的損毀字元。
- **repo_guard.py**（全 repo 模式）：全文字檔掃描 + WORKLOG 完整性，可手動跑。
  Windows 編碼防呆內建：git 輸出 UTF-8 解碼、stdout reconfigure。
- **okf-guard plugin**（`.opencode/plugins/okf-guard.ts`）：tool execute.after
  即時掃描構想——已載入但 hook 未生效（write/edit 後無攔截輸出；e2e 檔案
  確含 EF BF BD 仍無報），**待辦：查明 V2 tool hook 事件形狀**（可能需
  ctx.tool.hook 回傳 await / 事件欄位名不同）。在查明前，pre-commit 為
  唯一保證線——**commit 前的工作區損毀由 commit 時擋下**。
- 注意：**write 工具的 content 傳輸層會剝掉 U+FFFD 字面**——「用 write
  放壞字元造測試檔」無效（bytes 直捕實證 0 個 EF BF BD）；造壞字元測試
  檔必須用 PowerShell `[IO.File]::WriteAllBytes`。edit 工具則**曾真的**
  產出過 U+FFFD（AGENTS.md 事故）——兩工具路徑不同，勿混為一談。
- **2026-12-18 M4-c 實戰攔截（第四次同類事故）**：write 工具產出之
  WORKLOG 條目內文含一個損毀字元——worklog_prepend 之 U+FFFD 防呆
  當場拒寫、原子回滾（首次由前置腳本而非 pre-commit 攔下）。兩點
  教訓：(1) 寫入工具鏈**持續**會產損毀，任何中文寫入後皆以防呆腳本
  為準，勿信肉眼；(2) **「日誌插入」與「git commit」不得以分號串接
  同一行**——插入失敗時 commit 照跑，產生「無日誌之 commit」（本次
  靠 `commit --amend` 收斂）；日誌類操作先單獨跑過再 commit。

## §5 subagent 交接清單

給背景 agent（複驗員/訓練員）的 prompt 必含：
1. 「先讀 `docs/WORKLOG.md` 最新條目」+ 本任務的歷史上下文（它們是
   fresh context，不知道你在做什麼）。
2. **按任務路由 OKF（用戶指示：禁止全讀）**：只指名其任務對應的
   知識檔與小節（如「複驗案例 → 讀 lessons-calibration.md §1（空測）
   與 §2（種子掃描）」）；**不得寫「先讀 .okf 全部」**——多指定無關
   檔案 = 燒 prompt 額度（AGENTS 路由表為準）。
3. 明確判定標準（PASS/FAIL、B/N 分級）與輸出要求（指令+數字）。
4. 宣告它可動的範圍（唯讀？可以跑 make？可以寫臨時檔到哪裡）。
5. 不要叫它 poll 等待；完成自會回報。

## §9 Kaggle CLI / checkpoint partial-init 實戰坑（2026-12-21）

- **Kaggle CLI Windows console 為 cp950**：`kaggle kernels push` 遇到 kernel
  腳本含任何非 ASCII 字元（即使 UTF-8 合法）會報
  `'cp950' codec can't decode byte ...`、rc=1，但舊版 kernel 仍在跑（易誤判為
  新版本已 push）。**規則**：`kaggle_*/` 的 `train_*.py`/`export_*.py` 一律
  純 ASCII（註解也英文），push 後確認輸出 `Kernel version N successfully pushed`
  且 rc=0。
- **dataset 掛載競態**：`kaggle datasets version` 回報 `ready` 後立刻 push
  kernel，仍可能掛到尚未含新檔的舊版本（例：`FileNotFoundError('v33ft.pt')`）。
  對策：push kernel 前用 `kaggle datasets files <ds>` 確認新檔已列出；
  若 kernel 找不到剛上傳檔，直接重 push 一次即可。
- **partial init + resume**：`train_bc.py` 允許從舊 config（無
  `mega_action_head`）載入共用權重，但 `_cur_cfg_d` 必須在 `if args.init_from`
  之前定義（否則 resume 到有 `--ref-ckpt` 的階段時 NameError）。
  另：Kaggle dataset 內 `ppo_bundle/` 可能解壓出舊版 `train_bc.py`，
  以 `glob` 搜尋時必須排除 `ppo_bundle` 路徑。


## §10 Showdown 無效 choice 被 `default` 掩蓋（雙 Mega，2026-12-21）

- **現象**：`--mega-mode prior` 在兩隻 active 都持 Mega 石時，`_mega_for_slot`
  各自回傳 1，choice 出現 `move hypervoice mega, move zapcannon 1 mega`；
  Showdown 回 `|error|[Invalid choice] Can't move: You can only mega-evolve
  once per battle`，client `_on_error` 送 `default`，**整回合變成預設/第一招**
  （決策紀錄 source=model 的當下看起來正常，但下一筆 error_retry 才現形）。
- **launch 前檢查**：每批 live log 必須統計 `decision.req == "error_retry"`
  與 `choice.count(" mega") > 1`；不能只看 source=model 或 win/loss。
  `live_v34_team195` 8 場有 7 場、`team344` 4 場、`team382_new` 3 場踩到。
- **修正**：`policy.select_mega_slots` 每回合只回一個 slot（並含 prior
  matchup gate 保留給 delta 最高的隊友）；`format_choice_from_actions` 硬性
  最多輸出一個 mega suffix；`client._on_error` 忽略非 `[Invalid choice]`
  （OTS rejected）與 too late，避免亂送 default。新增 regression tests：
  單 mega suffix、team preview OTS sets、Fake Out threat 目標、Mega 保留。
- **教訓**：`default` fallback 會把介面/合法性 bug 偽裝成「模型決策爛」；
  任何 `error` 行都要在 log 分析中當成高優先 bug 追。


## §11 不要針對單一隊伍 overfit（2026-12-22）

- 使用者要求：模型要能「隨便給一隊」都依隊伍與場面做有邏輯的決策；訓練的是通用邏輯，不是特定隊伍劇本。
- team382 只作 debug/smoke case；禁止 hardcode 隊伍物種/招式順序；單場敗因只能轉成一般狀態規則，且需在多隊/隨機 meta 隊伍/OTS-CTS/holdout 上回測，只對單隊有效的改動回退。
- heuristic 僅限機制性防呆/明確 bug；勝率主線是 Entity-Transformer 通用 BC/RL。評估需分 archetype、跨隊伍，不可只看固定隊伍 live 勝率或單一平均值。


## §12 通用化與戰術泛化是強制驗收指標（2026-12-22）

- AGENTS.md 硬性鐵則 #7 + 「通用決策與戰術泛化驗收指標」：模型需對任意合法隊伍與戰術（含 ally 互打點火、Weakness Policy/Justified、主動擊殺卡場隊友換更快後排、Last Respects、Protect/switch 預測等）都能思考，不得用 whitelist/if 枚舉。
- 所有合法目標/動作保留候選；heuristic 只作機制防呆；不得用 friendly-fire damage 鼓勵或硬禁 ally target。每版 policy 必須回報 fresh_human_replay_acc、cross_team_eval（分隊/holdout/OTS-CTS）、tactic_matrix_pass_rate、client_health、decision_audit_categories；commit 前跑 Generalization Checklist。
- 收到使用者糾正或 bug：自行抽象成通用 scenario + OKF + test/訓練資料，不得只修單一例子或等使用者提醒。

- **Top 500 標準／稀有不等於可忽略**：低頻但高手會用的戰術（點火/WP、主動犧牲換位、雙守住破局、Last Respects、Protect/switch 預測等）必須進 tactic matrix、training data、
are_tactic_recall 指標；不得以「很少遇到」或省事 fallback 忽略，也不得被整體 action_acc 平均掩蓋。

- **tactic_matrix \u57fa\u7dda\uff08v34/v35/v36\uff0cOTS\uff09**\uff1aMEMORIZE 24 scenario \u6709\u6548\uff0c\u4f46 ally-trigger \uff08WP Aqua Jet\u3001Justified\u3001Storm Drain\u3001Water Absorb\u3001Lightning Rod\u3001Flash Fire\u3001Thermal Exchange\uff09\u5728\u4e09\u7248\u90fd\u662f 0/7\uff1b
are_tactic_eval.py \u7684\u771f\u5be6 replay rare-target recall v36 \u5df2\u5347\u5230 0.52\uff08v35 0.11\uff09\u4f46 zero-shot \u5408\u6210\u5834\u666f\u4ecd\u5168\u6ec5\u3002\u4ee3\u8868\u8a13\u7df4\u8cc7\u6599\u4e0d\u53ea\u5f97\u91cd\u91cf oversample\uff0c\u9084\u8981\u88dc synthetic scenario/value \u8cc7\u6599\u6216\u63a8\u8ad6\u7aef\u641c\u5c0b\uff1b\u6b64\u5916 scenario team \u5fc5\u9808\u5151 Reg M-D mask \u6a21\u64ec\u5408\u6cd5\u9053\u5177\uff08Safety Goggles/Pixie Plate/Loaded Dice \u5728 mask \u4e0d\u5408\u6cd5\uff09\u3002
- **v36 OTS \u9000\u6b65\u9a57\u8b49**\uff1afresh unseen replay OTS acc v36 0.4324 vs v35 0.5405\uff08CTS 0.6045 vs 0.6059\uff09\uff1b\u96d6\u7136 rare recall \u5927\u5e45\u6539\u5584\uff0c\u4f46\u5728 OTS \u9000\u6b65\u89e3\u6c7a\u524d\u4e0d\u5347\u70ba\u6b63\u5f0f checkpoint\uff0c\u4e5f\u4e0d\u53ea\u770b\u55ae\u4e00\u5e73\u5747\u3002

- **Synthetic tactic 訓練與 target head（2026-12-22，v37–v42）**：
  - 只把 ally trigger 合成資料加入 BC、而 target head 係 state-only（不看 chosen move）時，模型會學成「只要我方有 trigger/support 特徵就 target ally」；即使 action head 仍選錯招（Moonblast 等），也會打自己隊友，屬高危 regression。v37/v38/v39/v40 都驗證過，不能只看 fresh replay acc 或 synthetic actor acc。
  - 正確方向：a) `--move-target-head` 讓 target logits 依 move candidate（[B,2,4move,4target]）；b) 合成資料必須有 **target-only negative rows**（同狀態下非 trigger 招式 → foe，kind=3，action loss 屏蔽、只訓 target），不能只有正樣本；c) inference 端 `ally_damage_penalty`（預設 5.0）用 obs damage score 做一般化比例罰分，不是 whitelist、也不是絕對禁打隊友。
  - v41（synth v41 + target-only negative rows）tactic_matrix OTS 11/24，cross-team vs v34 50.8%、vs v36 53.9%，friendly_fire_dmg=0、step_fail/retry=0；升為現任 checkpoint。v42（加 rare oversample）rare raw target recall 0.6444 最好但 cross-team vs v34 44.5%，不升。
  - Synthetic templates 必須使用 Reg M-D mask 合法道具（Safety Goggles / Pixie Plate / Loaded Dice 在測資不合法）；scenario/tactic 統計與 test 只能當決策診斷，不能取代 multi-team cross_team_eval 與 fresh replay audit。
  - 待改：ally_trigger 仍 1/7、protect/switch 0/4；status move（如 Parting Shot）在 synthetic-like 狀態仍可能 target ally（需更多 status negative rows 或 move-target 訓練）。

- **修正（2026-12-22 使用者回饋）：Parting Shot 點隊友不是 bug**：滅歌／pivot 體系常把 Parting Shot 點在隊友身上（合法戰術）。不得把「Parting Shot→ally」當成 suboptimal 或 negative target 強制改成 foe；synthetic target-only negative 生成器已排除 Parting Shot。所有 ally-target 合法戰術（含 Parting Shot、WP、Justified、卡場擊殺等）仍保持候選，交由狀態特徵／模型 target head 決定。

- **v43 / live 檢討（2026-12-22）**：`synth_v43` 把 switch 樣本 weight 拉到 3.0 後，v43 雖然 protect_switch 4/4，但 ally_trigger/ally_immune/field_tempo 出現大量錯誤換人（SW2/SW3），tactic_matrix 反而 10/25；不可靠單一 boost 權重。v41 live multiteam 8 場 3W–5L、rating 1020–1097，client 無 choice error，但離線 acc 提升仍未轉成天梯勝率；下一步需 live 敗場 replay audit（`audit_replays.py`）與 Parting Shot ally / ally trigger 正負樣本平衡訓練。

- **Mirror-fail fallback must cap to unfainted active count (2026-12-22):** game 2732608746 mirror failed at turn8; fallback sent 2 move choices while only 1 unfainted active remained -> Showdown `Invalid choice: You sent more choices than unfainted Pokemon` -> default retry. `fallback_choice_from_request` now counts request.side.pokemon active non-fainted entries, filters stale fainted active entries by agent.our_sets species/moves, caps choices to alive count, and returns a single choice when 1 active remains. All request fallbacks must cap to unfainted active count; never assume both request.active/mirror slots are legal. Tests: 18 OK.

- **v44 eval (2026-12-22):** synthetic v44 (Parting Shot ally 250 variants, protect 600 w2, switch 500 w1.5, protect_stall_tr 150) improved fresh replay (0.6062 all / 0.4865 OTS / 0.6078 CTS) and tactic_matrix OTS 12/25 (protect_low/repeat/TR stall/tailwind/TR/quickguard pass; parting_shot_ally passes in CTS, OTS target still picks Soundproof foe); but cross-team vs v34 53-75 (0.414) and vs v41 61-67 (0.477), rare recall slightly lower. Do NOT promote v44; keep v41 official. threatened_switch synthetic action acc still 0.000 despite 500 variants w1.5 - action head did not learn switch there; increasing switch weight caused over-switch in v43. Parting Shot ally scenario now has both foes immune (Good as Gold + Soundproof) for a valid test.

- **Called moves and Ally Switch |swap| in replay parser (2026-12-22):** `|move|...|[from] ...` called/triggered moves must stay in events/reveal but not become chosen actions; Ally Switch `|swap|` swaps active positions mid-turn so parse_replay must swap active_species/active_src/pre_slot maps and map later actor/target positions back to pre-turn slots. Without this, replay_to_sim rejects `duplicate action same slot` (live mirror_fail + BC dataset skipped ~10% chunk5 replays; 41/434 duplicate games -> 0 after fix). Tests: test_parse_replay.py 13 OK.

- **Parting Shot target semantics clarified by user (2026-12-22):** normally target a foe (stat drop + user pivots). Targeting an ally is only a special situation: Perish Song teams, forced-pivot situations, or when foes block/undesirable (Good as Gold / Soundproof etc). Never hardcode Parting Shot->ally or forbid it; synthetic data now has both `parting_shot_foe` (normal) and `parting_shot_ally` (both foes immune) + `parting_shot_perish_ally` (Perish Song context) positive templates, and tactic_matrix tests both `parting_shot_normal_foe` and `parting_shot_ally_pivot` / `parting_shot_perish_ally`.

- **v45 eval (2026-12-22):** real chunk5 + lighter synth_v44 (scale 0.35), init v41. fresh1 0.6062/0.4324/0.6086; rare target 0.2222; tactic_matrix 11/27 (parting_shot_normal_foe pass; perish_ally/ally_pivot fail); cross-team vs v41 61-67 (0.477). Not promoted; v41 stays official. Note chunk5 was included in v45 training so v45 chunk5 0.6111 is NOT unseen - only v41 0.5971 / v44 0.5994 on chunk5 are unseen baselines; wait for chunk6. v44 already passes normal_foe + perish_ally but fails both-immune ally pivot in OTS.

- **Parting Shot vs blocked foes = switch directly (2026-12-22 user correction):** When foes have Soundproof / Good as Gold, just switch out normally unless forced to be last out / Perish-Song special pivot. Do NOT force Parting Shot onto an ally just because foes are immune. Synthetic template `parting_shot_ally` (both foes immune) was removed and replaced by `parting_shot_blocked_switch` (label direct switch); keep `parting_shot_foe` normal and `parting_shot_perish_ally` special. tactic_matrix now tests blocked_switch (expect switch), normal_foe (expect foe), perish_ally (special ally).

- **Do not over-correct blocked Parting Shot into always-switch (2026-12-22):** If foes have Good as Gold / Soundproof, the model must neither waste Parting Shot nor blindly switch; label synthetic template `parting_shot_blocked_response` as attack at foe when high HP (~50%) and direct switch when low HP (~50%). tactic_matrix passes attack-at-foe OR switch, rejecting Parting Shot at blocked foe/ally. This avoids over-switch bias seen when switch labels are forced.

- **No HP-rule heuristic for blocked Parting Shot (2026-12-22 user correction):** decisions on whether to attack, switch, or use a special Parting Shot pivot depend on many factors (types, speed, field, status, threat, items), not just HP. Removed synthetic HP-based attack/switch template `gen_parting_shot_blocked_response`; keep real replay distribution + model state/value for blocked cases. `gen_parting_shot_foe` (normal foe) and `gen_parting_shot_perish_ally` (Perish Song special) remain; tactic_matrix blocked_response only accepts non-wasted response (attack at foe or switch), not a fixed HP split.

- **v41fix live smoke (2026-12-22):** after parse_replay called-move/Ally-Switch fixes and fallback unfainted-active cap, 8 multiteam games gave 5W-3L with zero |error|/default/invalid choice/missing target; audit mirror_fail=0, error_retry=0, default_decision=0 (action_diff 45, force_switch 14, mega_diff 6, target_suboptimal 4, repeat_protect 1). Keep v41 official; no active background training/live jobs (scheduled watcher/6h audit remain).

- **v46 eval and removing stale rigid HP-rule template (2026-12-22):** although `gen_parting_shot_blocked_response` was unregistered from TEMPLATES earlier, its HP-based attack/switch body was still in `gen_tactic_dataset.py` (dead rigid rule); removed it. Generated `synth_v46` with 16 templates (normal `parting_shot_foe` 250 variants + special `parting_shot_perish_ally` 250; no blocked template), 25,964 rows; merged with real `bc_v2_all_aux_sp` 50,092 at synth scale 0.35 -> `bc_v2_synth_v46.npz` 76,056 rows. Kaggle v46 (init v41, 3 epochs, lr 2.5e-5, KL 0.15, seed 51, 2,043 steps) best val 2.8903; ONNX `output_v46/v46.onnx` (formal checkpoint remains **v41**). Eval: fresh1 all 0.6069 (OTS 0.4324 / CTS 0.6093) vs v41 0.6036 (0.4865/0.6052) - all/CTS tiny up but OTS -5.4pp; rare_tactic_eval action 0.5521 / rare_action 0.4549 / rare_target 0.2017 / dmg_target 0.0241 (v41 0.5474/0.4592/0.2146/0.0602); tactic_matrix OTS 12/27 (normal_foe PASS, perish_ally PASS OTS, blocked_response FAIL because chooses Parting Shot->Gholdengo blocked by Good as Gold; ally_trigger 0/7, lightning_rod/expanding_force regressed), CTS 11/27 (normal_foe PASS, perish_ally/blocked_response FAIL); cross_team_eval vs v41 128 games 58-70 (wr 0.453), audit friendly_fire_dmg=0, step_fail/retry=0. Not promoted. Lesson: normal-foe synthetic data can pull Parting Shot into immune-foe contexts; do not over-correct with a rigid HP/forced switch/attack rule - blocked-immune states need general negative/state learning and per-mode/team evaluation.

- **Step-0 data hygiene and sim rejection audit (2026-12-22):** synthetic rows must have `win=-1` (unknown; `train_bc` value BCE already masks `win<0`), and `replay_turns` must have one entry per synthetic variant (was extended per row causing merged length mismatch). Fixed `gen_tactic_dataset.py` / `merge_bc_datasets.py`, added `test_synth_dataset.py`; regenerated `bc_v2_synth_v47.npz` (76,036 rows; replay_turns 10,029 == replay_ids; win has -1/0/1). Frozen unseen holdout `data/datasets/bc_v2_chunk6_aux_sp.npz`: 179 unseen replays (raw 00005 lines >=434 + 00006), 2,472 samples (OTS 12 / CTS 2,460), skipped 0, sha256 `C6A9CCEE444C691CB950EC7A2F54066204C92A691B8F8C2AA84C90C205859986`; v41 baseline all 0.5912 / OTS 0.4000 / CTS 0.5923 (bucket 1450-1599 0.6450, 1600-1699 0.5818, >=1700 0.5789; Protect 16.6%, switch 8.0%, Fake Out mismatch 47.1%). Chunk5 rejection audit (434 games): 47 stopped; 44 (93.6%) involve Ally Switch where C sim lacks Swap/active_slots swap semantics (parse has within-turn pre-slot mapping but sim state diverges); remaining 3 are 1 Illusion duplicate-species replacement ambiguity + 2 pivot switch followed by same-turn faint. Next sim fix is native Ally Switch Swap support with oracle tests (c-sim-verifier), not a replay-only workaround; chunk6 is clean (0 skipped).

- **v47 eval (2026-12-22):** after C-sim Ally Switch swap fix + recovered chunk5 (434/434, 6,072 samples, 0 skips) real BC = 50,852 (mixed 44,780 + chunk5_v2 6,072; replays 3,126) + corrected synth_v47 25,944 (`win=-1`, replay_turns aligned) @0.35 -> `bc_v2_synth_v47.npz` 76,796 rows / 10,076 replays (chunk6 holdout excluded). code-reviewer PASS; Kaggle v47 init v41 3 epochs lr2.5e-5 KL0.15 seed52 2,055 steps ~156.5s best_val 2.9294; `v47.onnx`. fresh1 all 0.6062 / OTS 0.4324 / CTS 0.6086 (v41 0.6036/0.4865/0.6052); chunk6 frozen holdout all **0.5997** / OTS 0.4000 / CTS 0.6008 (v41 0.5912/0.4000/0.5923, +0.85pp CTS); rare_tactic action 0.5525 / rare_action 0.4426 / rare_target 0.2128 / dmg 0.0361 (v41 0.5473/0.4553/0.2128/0.0602); tactic_matrix OTS 12/27 (normal_foe + perish_ally PASS OTS, blocked_response FAIL, ally_trigger 0/7), CTS 11/27; cross-team 128 games vs v41 **62-66 (wr 0.484)**, audit friendly_fire_dmg=0/step_fail/retry=0. **Not promoted; keep v41 official.** Lesson: recovered Ally Switch data + value mask improved frozen chunk6/fresh CTS slightly but OTS/rare-target/cross-team did not improve; do not keep data-only iteration, next v48 needs general mechanism features/1-ply value search.

- **Diagnostic phase / evaluation power (2026-12-22):** 128-game cross-team eval has ±4.4pp SE; v47's earlier 62-66 (0.484) vs v41 was within noise. Expanded paired 32 teams x 2 opponents x 4 seeds x OTS/CTS x sides = 1,024 games/manifest: seed4242 552-472 (wr 0.539, 95%CI 0.508..0.569), seed9001 523-501 (0.511, 0.480..0.541); combined 2,048 games **1,075-973 = 0.525 (95%CI 0.503..0.546), OTS 0.544 / CTS 0.506**, but rain/snow/trick_room archetypes remain unstable. Human OTS holdout is tiny (fresh1 37 slots, chunk6 20, holdout_v2 42) so OTS percentages are noisy; need more OTS bo3 data. New frozen `bc_v2_holdout_v2_aux_sp.npz` (855/868 unseen replays, 11,814 samples, sha256 `5072EFF0...`; rating>=1500 11,502 rows). Added `deploy/eval/eval_cross_team.py` CI/per-game/manifest/by-mode (fixed by_mode win/loss/draw order bug), `data/scripts/diag_model_errors.py`, `data/scripts/diag_tactic_logits.py`; report `docs/DIAGNOSTICS.md`. Real-only diagnosis: action top3 ~0.96 vs top1 ~0.59 (ranking/rerank opportunity); switch recall 0.18-0.24; target acc ~0.57, ally-target recall ~40%; Protect/status accuracy ~0.44-0.56; value acc ~0.72. Ally-trigger tactic failures are mainly action head ranking trigger move below default attack (Aqua Jet/Surf/Knock Off/Lava Plume); `obs_blend` target heuristic can pull ally-target raw logits to foe via damage/ally penalty (Aqua Jet example); blocked Parting Shot still picks Parting Shot. Next v48 priorities: 1-ply/top-k value rerank using C sim (preserve all legal targets), generic move-effectiveness/block features, target/switch improvements, larger OTS holdout; no more pure data reweighting; promotion gate requires 2x1024-game manifests + real-only/OTS diagnostics + tactic/rare/client health.

- **v48 + generic mechanism tactical scoring (2026-12-22):** tested 1-ply full joint search prototype: with fixed opponent greedy prediction + post-step value/handcrafted HP evaluation it over-values Protect/switch (predicted attack blocked, real opponent adapts), so do NOT use full action replacement search; constrained observable mechanism scoring (`deploy/inference/mech.py`) without hard bans was neutral same-model 1024 games (.496, 508-516) while raising tactic matrix v47 OTS 12->22/27, CTS 11->15/27 (v48 OTS 14->19, CTS 14->19). All mechanism features must stay obs-only (OTS/CTS, no hidden decode leak); keep ally damaging targets legal, lethal-hit guard, preserve `--no-tactical` ablation. v48 Kaggle 8-epoch continuation on identical `bc_v2_synth_v47.npz` improved real-only holdout (holdout_v2 action .6002 vs v47 .5942/v41 .5888; target .6407 vs .5730/.5719; value acc .7356 vs .7259/.7189; synthetic templates .5608 vs .5375/.5191) but regressed cross-team vs v47 (230-282=.449, 512 games) and vs v41 was only neutral (.495 tactical / .508 no-tactical, 2048 games) with rare dmg target recall 0.000 vs v47 .0361 — do NOT promote v48; keep v41 official; future training must early-stop/checkpoint against cross-team manifests and avoid BC/synthetic overfit losing C-sim strength.

- **v47 promotion confirmation under deployed tactical stack (2026-12-22):** with default observable mechanism scoring on both sides, v47 vs v41 second manifest seed9001 was 501-523 (.489, CI .459-.520); combined two 1,024-game manifests = 1,026-1,022 (.5010, CI .4794-.5226; OTS .517, CTS .485). The raw no-tactical v47 edge (.525 over 2,048) shrinks when both use the improved v41+tactical baseline; keep v41 official, do not promote v47. Lesson: promotion comparisons must run both candidate and baseline under the actual deployed inference stack, and tactical gains can raise baseline more than candidate.

- **Workflow rule (revised after user feedback: review before adjusting, no drift under uncertainty).** Not every doc/small fix needs a subagent; but any data/hyperparameter/training/inference-policy change must first have a short decision review: state the failing metric/distribution, rule out confounders (same split/seed, tactical stack on/off, CI power), rank root-cause hypotheses with evidence, pre-register the primary metric + guardrail metrics + rollback criteria, and make one axis change (or explicit factorial ablation). Use `code-reviewer` for high-risk training/data/architecture changes and whenever direction is uncertain; do not change policy just because one metric looks better. Record hypothesis/result/decision in WORKLOG/OKF.

- **v51a low-rating OTS data expansion lesson (2026-12-22):** adding 199 unseen bo3 OTS replays (2,774 rows, mostly <1200/unknown) to v47 data improved high-ref OTS holdout action modestly (v49 .4057 → e1 .4232 / e0 .4119) but did NOT significantly beat official v49a_e2 on paired 2×1,024 manifests (best e0 .5107 CI .4891-.5323), and regressed guardrails: tactic matrix OTS 20→19 / CTS 16→14-15, rare_action .4872→.4359, template holdout action .4795→.4500-.4727, CTS v4 target .5846→.5740-.5799. Decision: reject v51a, keep v49a_e2. Lesson: low-rating OTS volume is not a substitute for high-quality tactical/OTS supervision; single-axis data additions must protect rare/tactic recall and both-mode targets, and guardrail regressions (even directional) veto promotion. Also audit all eval sets' replay_ids against every train/holdout before reporting (fresh1 was in-sample in v47; chunk6⊂holdout_v2).

- **Subagent 背景程序清理（2026-12-22 使用者回饋）：** code-reviewer 曾在 subagent 內啟動兩個未等待的 background shell（`audit55_integrity.py`、`audit55_integrity2.py`），審查已回報 PASS 後程序仍卡住並讓子代理維持 running。規則：subagent prompt 要明文禁止未等待的背景審計 shell；大型 NPZ 完整性檢查改用精簡 foreground/timeout 腳本，避免同時載入多個大陣列；每次 subagent 結束後用 `Get-CimInstance Win32_Process` 檢查並終止遺留 process tree，再確認 reviewer session 已完成。不得誤殺必要服務（另保留中的 kernel status watcher）。
- **Live validation pitfalls（2026-12-23 v56a_e2 batch 1）：** (1) Showdown ladder API 的 `toplist` 以 **elo** 排序；battle `|player|...|rating` 與用戶可見分數是 **elo**（`rpr` 是另一欄位，勿把 rpr floor 當 live 分數線）。查 cutoff 要取 #500 的 `elo`，並用同一欄位對帳 account profile。 (2) Showdown `Recharge` 是 locked pseudo-move：request 只有 `{move:"Recharge", id:"recharge"}`（無 `target`、不在 moves.csv），fallback 不可只送 `move recharge`，需對 choosable target 補 `1`（`move recharge 1`）；所有 locked move request 無 target 時要用 dex target 或哨兵決定 target。 (3) Opponent 可在 OTS 前 reject open team sheets，server 會回 `|error|An opponent has already rejected open team sheets.`；這是外部 protocol 事件，需與無效 choice/fallback 分開記帳，但正式 `client_health` 仍要列原因。 (4) 8-game live batch v56a_e2 1W-7L、elo 1091→1040（profile），即使離線 4v4 小正，live 未證明能爬分；live gate 仍以分數線/維持性與 health 0 為準，不因小樣本離線 gate 通過就升版。 (5) **Live/eval parity gap（2026-12-23 停 live 後抓到）**：`deploy/showdown/agent.py` `choose_move_choice` 原本沒有鏡像 `OnnxPolicy.choose_actions` 的 tactical stack（沒呼叫 `mech.move_components`/`switch_bonus` 與 `mech.pick_target_tactical`），所以 live 實際跑的是非 tactical policy，而離線 gate/tactic matrix 是 tactical on；正式 live 驗證前必須有 parity regression test（mock tactical functions 確認 live path 呼叫且 choice 改變），且 live/eval 任何策略開關改動要同步檢查兩條路徑。 (6) 修正後 second live batch 仍 2W–6L（7 records + 1 idle timeout；profile elo 1090.54→1071.91，W51/L109），voluntary switches=0、Protect=15；`battle idle timeout (240s)` on old battle room after joining a new battle room was caused by late lines recreating a stale BattleSession when `cur_battle=None`; fixed by `ShowdownClient.finished_rooms` guard in `on_battle_end`/`_handle_room_line` + regression test (`test_finished_battle_room_not_reopened_by_late_lines`); 21 client tests OK. Live JSONL audit `action_diff` is not interpretable because replay logs omit team-preview/bring order—use audit only for mirror/fallback health flags.

- **Inference joint-mechanism bug (2026-12-23, v49 live replay diagnosis):** live 8-game replay showed tactical-scored slot heads chosen independently can pair Helping Hand with partner Protect/status/Tailwind (7/17 HH wasted) and Fake Out into Psychic Terrain/priority-block abilities. Fix in `policy.choose_slot_classes` shared by OnnxPolicy and live agent (pair enumeration, HH bonus removed + waste penalty when partner non-damaging, keep all legal classes), plus `obs_priority_blocked` (Psychic Terrain grounded + Armor Tail/Queenly Majesty/Dazzling) in policy/mech/_pick_target; tests `test_showdown_client.py` 28 OK, `test_mech.py` 8 OK; tactic matrix v49 OTS 20/CTS 16 unchanged; live-state replay 10/54 changed, HH→Protect 0. C sim still lacks Psychic Terrain/Queenly priority block (separate c-sim-verifier task); policy heuristic only mitigates inference, rollouts/self-play remain approximate. Lesson: any per-slot action heuristic must be consistency-checked against the partner's chosen action; never assume C sim mechanics match Showdown until checked against dist.
- **v61a data-addition + reviewer N-level lessons (2026-12-23):** adding 1,769 unused high-rating main-ladder replays (25,330 rows, CTS 25,318/OTS 12) improved holdout_v2/CTS v4/OTS v4/v5 action+target+value but reduced switch recall (.164-.177, OTS v4 .103-.107), tactic matrix (OTS 19, CTS 14), template action (.434-.468), e0 protect .176 → rejected by pre-registered gate (no primary). Reviewer N3: training kernel should also assert `--init-from`/ref checkpoint sha (not only code/test/data/assets); v61 script lacked it (low risk). Reviewer N1/N2: data additions change effective OTS/CTS ratio, total steps/warmup share, and val split membership, so val_loss/best cannot be compared to v56 directly and conclusions must be scoped to the actual added mode. Lesson: do not treat "more high-rating CTS data" as a universal upgrade; preserve OTS/tactic/switch behavior via balanced data/mix or architecture, and re-evaluate per-mode.

- **CTS training data leaky reconstruction lesson (2026-12-23, Phase A):** `build_cts_sets` in `data/scripts/replay_to_sim.py` builds no-showteam teams from ALL-game reveal_events; encode(is_ots=0) masks only opponent, so ally visible moves include future-used moves and omit unused moves (mean 2.53 legal moves, 75% slots <4 in real CTS vs 3.90/10% OTS). Such CTS rows are NOT live CTS (live own team full + opponent temporal reveals) and not gate CTS (own full + opponent fully masked). Never train/evaluate live CTS policy on no-showteam CTS rows as if live-aligned; generate clean CTS views from OTS replays with `build_bc_dataset.py --obs-mode both` (verified turn1 own full moves, foe hidden) or implement a proper own-team temporal reconstruction. Also always split synthetic vs real validation rows when tuning switch calibration: synthetic rows have ~0 switch prevalence and zero predicted switches and skewed earlier val PR curves. v62a schedule kernel ran on leaky data before this diagnosis and is shelved unexported; official stays v49a_e2 pending protocol approval for clean-CTS data/gate revision.

- **v66a reviewer B/N + switch gate 教訓（2026-12-23, §7.44）：** `batch["ids"]` 是 `[B,234]`（12 mon×17 + global 30），任何 mon token view 前必先 `[:, :NUM_MONS*OBS_MON_IDS]` 否則 shape crash；helper/find_asset 必傳 `os.path.dirname(os.path.abspath(__file__))`，Kaggle code dataset 有 moves.csv 但 CWD 無，本機 repo fallback 掩蓋 bug；改 train_bc.py 後同步重算 kernel script 的 EXPECTED_TRAIN_SHA/EXPECTED_TEST_SHA、parser freshness flags、上傳新 code dataset 並等 status ready。v66a class-balanced protect/status/switch action CE 使 protect/status/target/value 多數 epoch 達 clean CTS gate，但 switch recall 全 epoch .147-.177 < .21：weight 只作用 10-way action CE，factorized switch gate BCE 仍未被 class-balance（正例 ~10%、gate_weight 0.5）；下一個結構軸需對 gate BCE 加 opt-in positive weighting，而不是再調 action switch_weight 或 schedule。

- **Noisy-rollout reference cannot rank candidates（2026-12-23，plan 010 交接時複核 §7.57 診斷）：** `diag_search_value.py` 第一版以每個候選 4 場 rollout 的平均當參照（標準差上限 .25），40 個狀態的 top-1 一致率 .475、Spearman .161 被記為「value 排序接近隨機」。但參照值的雜訊遠大於前幾名候選的真實差距時，再好的 value head 也量不出一致率，這個結論尚未證實（WORKLOG 2026-12-23「交接：淺層搜尋下一步改依 plan 010」條目）。同一批還有兩個判讀陷阱：(a) 溫度與 Platt 屬於單調校準，不改變同一狀態下候選的排序，只修正偏差，所以不能拿校準當排序問題的解法；(b) pilot 的 4v4（seed 4242、前 16 隊、前 4 個 seed）使用的隊伍配對與 seed 是正式 manifest 的子集，`diag_search_value.py` 的預設 seed 也與正式 manifest 相同（4242），診斷與調參因此和正式評估共用同一批隊伍。**規則**：(1) 用 rollout 當參照來評估排序之前，先以 sqrt(p(1-p)/n) 估參照值的標準差，場數必須讓它小於想分辨的差距；各候選共用亂數種子（模擬器亂數的分歧與 numpy 種子都要相同），並回報以狀態為單位的 bootstrap CI。(2) 診斷與調參不得使用正式評估的 seed（4242、9001）。**驗證**：`python deploy/expectimax/diag_search_value.py --rollouts 32 --paired-seeds --seed 31337` 的輸出須含一致率與 Spearman 的 95% CI（`--paired-seeds` 與 CI 由 plan 010 步驟 1 新增）。

- **plan 010 步驟 4 code-reviewer B/N 教訓（2026-12-24，§7.60–§7.61）：** reviewer 對 rollout payoff 回報 B1（唯一阻斷）＋N1–N9。B1：預註冊 §5.5「必報項目」要求 tactic matrix 總數與**各情境分項**（含「搜尋傷害戰術」情境），但 §7.61/WORKLOG 只寫總數 20/27 與 search_harm 0，分項只留在暫存 JSON → **規則：預註冊列為必報的每一項（含分項表、失敗清單、category、health/延遲量測集）都要寫進 repo 內的 DIAGNOSTICS/WORKLOG 再提交，不能只存在 temp 檔**。N 級可泛化教訓：(a) 診斷延遲的狀態集必須涵蓋**固定 tactic/長回合情境**，只量 OTS 收集狀態會低估（count=8 在 200 診斷狀態 mean 501ms/p95 919ms 無逾時，但 tactic matrix avg 1,456ms/call、13/27 timeout fallback、19/27；降 count=4 才 20/27、0 timeout）→ 預註冊定案前用最壞情境集量 p50/p95/max；(b) `opp_first_action="sampled"` 在 greedy policy 下呼叫 `choose_actions` 是確定性選招，不是分布抽樣；報告消融前先用 rng-sensitive 探針確認語意，避免把「預設 target/排序差異」誤寫成抽樣 vs top1；(c) 正式評估 JSON 只記 total_ms/calls 時，文件中 p50/p95/max 必須明註量測集，且把預註冊 config JSON 存入 repo 固定路徑；(d) 同模型確定性自對弈的 1-ply best-response 增益（4,096 場 wr .6387）可能高於對人類/異質對手，protocol/解凍 live 前需補多對手/人類 replay 證據；(e) 边界路径也需测试锁住（strict int config、signature 判断 `_skip_search` 而非 catch TypeError 重启用 search、`deploy/eval` sys.path、首回合 step 失败 fallback、部分 timeout 平均保留），本次修完 `test_shallow_search.py` 13 OK、tactic 20/27 不变。複驗 PASS（B=0）剩餘 N：候選 i>0 發生 `_rollout_abort`（完成場數不足）時仍回 None 會丟棄先前最佳候選，matrix 部分列亦整體退回且該 timeout 不計 `rollout_timeouts`（Stage 2 前補語意）；部分 timeout 仍回最佳候選時同時計 `searched` 與 `fallback_timeout`，讀表需注意；`_search` 保留最佳候選不重複計 timeout 與首回合 `default_choice` 重試尚未直接單測；protocol/解凍前仍須補多對手/人類 replay 證據。

## §10 Plan 011 G7/live parity 與 gate 報告教訓（2026-12-24，code-reviewer B1–B3、N1–N7）

- **gate 子量測集也要逐項對照門檻**：Plan 011 G6 要求 `rollout_unfinished rate ≤0.1%` 且量測集包含 27 個 tactic 情境；實際 `8/216=3.70%` 全在 `last_respects` 的 30 回合 horizon cutoff（`steps=248=8×31`，非步進錯誤），正式 G1 eval 0/226,480、G3 0/3,440。教訓：報告「全過」前必須把**每個子量測集的分母與分子**列出來；horizon cutoff 與步進失敗要分開診斷；預註冊門檻不可事後改，超標只能判 FAIL、記失敗或取得使用者明示 waiver 並寫入 plan/DIAGNOSTICS/WORKLOG/README。
- **live timeout 契約不可只做 i==0**：`ShallowSearcher._search` 只測 `time_limit_ms=0` 的立即逾時；候選 0 完成後候選 1 逾期仍回傳最佳候選，違反「逾時回 plain」且 live 會誤當 `model_search`。修正：非 value payoff 任何 deadline 逾期都回 `None` 並記 health；live 另偵測 `rollout_timeouts` 增量與 `timed_out`，即使部分 rollout 已回值也回 plain。測試須覆蓋 partial deadline（不只是 0ms）。
- **live parity 需覆蓋 fallback 矩陣**：只測成功路徑不算 G7；必須有 exception、None、timeout（含內部 rollout timeout delta）、illegal/NONE candidate、non-greedy、CTS 不呼叫、`allowed_team_indices`/`mega_allowed_by_slot`、`make_record` per-battle delta／legacy agent 安全 getter、config loader 測試。
- **live 候選要雙重驗證**：request 合法 class + brought team indices + request Mega eligibility 都傳入 searcher；回傳候選仍要驗證 active slot 非 NONE/非法 class，否則回 plain。`search_health` 跨場為累積值，JSONL 應記 per-battle delta 避免 `--games N` 重複加總。
- **報告可重現性**：G3 來源拆解要對帳（31=18+11+2，額外清單中另 2 筆不在輸出）；protect/ally-target 等 category 不能只留欄位未填；G5 所有必報 audit 分項（protect/guard/fake_out 等）要列；manifest 與 config/npz sha256 入版控，且交付的 manifest key 必須能直接驅動 audit 工具（`audit_search_human_replay.py` 接受 `replay_ids`/`audited_replay_ids`/`extra_replay_ids`，附測試；本次以 manifest 單獨重跑得到相同 31/215/683）。
- **Live validation 抓到 Helping Hand self-target（2026-12-24）**：Plan 011 live 小批次第 3 場（team 344）search 選出 `move helpinghand -2`（slot1 指向自己），Showdown 回 `[Invalid choice] Can't move: Invalid target for Helping Hand`，client 觸發 `error_retry`/`default`。根因：`policy._pick_target` 與 `shallow_search._valid_targets` 對 `adjacentally` 只排除 foe、未排除自己的槽位（`mech.valid_targets_for_move` 有排除，plain/search 路徑沒有）。修正：`policy._pick_target` 與 `shallow_search._valid_targets(..., slot=)` 對非 `adjacentallyorself` 排除 self-target；`format_choice_from_actions` 與 live candidate validation 再加一層拒絕 self-target；補 `test_valid_targets_excludes_self_for_ally_only_moves`、`test_format_rejects_self_target_ally_only_move`；tactic matrix 重跑維持 20/27、unfinished 8、timeouts 0。教訓：合法 target 空間不只 action class，self-target 防呆必須同時套在 plain/search/format/live validation；live 批次必須逐場檢查 `[Invalid choice]`/error_retry/default。
- **Live 10 場敗因診斷（2026-12-24）**：nominal 5W-5L 中 3 勝為對手 forfeit（games 3/6/8），完成對局實為 **2W-5L**；非 OTS/CTS 完成 **0W-3L**、OTS 2W-2L（僅 4/10 對手接受 OTS）。loss 類別：Fake Out 使 Helping Hand 浪費、Delphox +2 setup 未處理、Encore 鎖 Tailwind 未 switch、Trick Room + Eruption 的 fast/frail lead matchup、Incineroar Flare Blitz 反傷 trade、Torkoal vs Volcarona 殘局 4HP 差。教訓：live 指標必須分開 completed vs forfeit 與 OTS vs 非 OTS；非 OTS 路徑 search 依設計關閉，是主要強度缺口；audit action_diff/mega_diff 是 search / mega prior 與 pure policy 差異，不是全部錯誤；live `mega_mode=prior` 與 offline gate `off` 的 parity gap 需在下一代評估對齊。
