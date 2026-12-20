# STATE.md - 現在地（最優先で更新）

> このファイルは「数週間空いても復帰できる」ための現在地メモ。
> Claude Code / Cursor / 人間が、最初に読む。

## 再開するならここから

- **現在地（2026-12-20）**　3d-1（`2a6b8da`）から3d-2の独立観察画面へ。六問答を固定し、今回の判断と理由を次の入力に含める。実通信は既定OFF。Windowsで実応答を2回観察し、判断の形成と維持を確認した。結果は[開発日誌](LOGBOOK.md)へ。
- **再開時**　通常はスタブで開発する。既存Jobは作業コピーを指定し、HUDでSaveより先にLoadする。実通信は本人の明示判断で[運用手順](LLM_BUDGET.md)に従う。通常運用の再開に初期化・再チャージ・許可の再発行は不要。
- **次の10分**　[3d-2 観察手順](RC_REFLECTION.md)と開発日誌を読み、刑事の認識から次の行動をどう選ぶか検討する。例として、証人Aがその場で提示できる送信履歴を、刑事がまだ見ていない場面を使える。

## 0. いま何を作ってる？
- プロジェクト: hybrid_gm_ai（ナラティブゲームシミュレーションエンジン）
- 直近の方向性: ネオノワール「落魄の刑事 vs 愉快犯」シナリオを軸に、会話アクションを実装して"遊べる体験"を強化

- RO（Reversible Operator）：プレイヤー側の常駐オペレーター層。ログ編集→方針（優先度/制約/評価）パッチ→RC_AI誘導を担う。
  - Reversibleとは、以下の立場・役割の可逆性を指す。
  - 1.指し手の可逆性（Human↔RO）
    - 通常は RO→RC が自然だが、状況によって プレイヤーがROから指示を受けて動く（RO→プレイヤー→RC）順も成立する。
  - 2.視点・没入の可逆性（メタ観察↔物語没入）
    - プレイヤーがメタ観察（ログ収集／優先度決定／状況把握）を行うモード
    - ROが感情・物語に没入し、RC_AI寄りの機能（局所判断）を担うモード
    - → 普段と逆が成立する＝Reversible
  - 3.ルール提案・承認の可逆性（提案者↔承認者）
    - ルール提案→承認のような特殊アクションにおいて、立場を逆にできる（RO提案／人間承認 ⇄ 人間提案／RO承認）。
  - 4.コーチングの可逆性（助言者↔育成対象）
    - 通常はROがアドバイスを与える側だが、人間がROをコーチングし育成することもある。

# Future Design Note: RC / switch_character

フルRCの処理設計について重要な方針が固まりつつある。

- フルRCは、プレイヤーと同一シーンにいる場合はローカル行動AIとして細かく動く。
- プレイヤーの視界外・別地点にいる場合は、戦略的/物語的な行動ログ生成モードで動く。
- ログ生成は switch_character 時の後付けではなく、ゲーム時間の進行に合わせて実際に生成される。
- switch_character 時には、その蓄積ログと現在状態を参照し、その時点からローカル操作へ切り替える。

詳細は `general_documents/future_goals/RC_switch_character_design_principles.md` に整理する。

### Design Note: actor別 HUD Action Proposal

AI提案HUDは、将来的に「現在操作中RC」の提案だけを表示する方針。

- 操作RC = 刑事 → 刑事向けAI提案のみ表示
- 操作RC = 愉快犯 → 愉快犯向けAI提案のみ表示
- 非操作中RCの提案は通常HUDに混ぜず、必要なら Debug / GM View / RC Activity Panel に分離する

次工程では、Action Proposal / Shadow / Advisory / Display item に `actor_id` を持たせ、
provider側で `current active_char` に一致する提案だけをHUDへ返すことを検討する。

この方針により、AI提案の実行可能化へ進む前に、
「誰が実行する提案なのか」を明確にできる。

### Design Note: HUDアクション合成 / GUIアクションコンパイル

HUDアクション合成、GUIアクションコンパイル、GUIアクションとHUDアクションの責務分離については、
`general_documents/future_goals/HUD_ACTION_SYNTHESIS_AND_GUI_COMPILE.md` を参照する。

重要な方針:

- GUIアクションはHUDアクションの旧実装ではない。
- GUIアクションは世界状態を動かす基礎動詞。
- HUDアクションは、GUIアクション・TPO・discovery・RC状態を物語的に束ねた高レベル候補。
- Session51ではHUDアクション合成エンジン本実装やGUIアクションコンパイル本実装までは行わない。
- まずはpackベースの小さなTPO縦切りを進める。
- TPO / current_target / same-location / Operation設計は `general_documents/future_goals/gm_ai_tpo_operation_design_260630.md` を参照。
- MicroGoal と Operation.MiniGoal の関係は `general_documents/future_goals/gm_ai_microgoal_operation_minigoal_260630.md` を参照。

current_target と narrative_targetの違い：

- actor.current_target = そのRCが意識している対象
- gui.selected_target = GUI上で選択中の対象
- hud.narrative_target = HUD候補生成上の物語対象
- world.current_focus = 演出焦点

- RC別 perceived_world / RC行動認知ループの将来設計は `general_documents/future_goals/gm_ai_rc_perception_loop_memo_260706.md` を参照。

## 1. すぐ動かす（入口コマンド）
- Run:
  - `python -m src.simulation`
- Test:
  - `pytest -q`
- RC（回帰/自動挙動）:
  - （例）`python -m src.simulation --rc` / `python -m src.rc_ai` など
  - 現状のRC起動方法: TODO（確定したらここに1行で）

## 2. 現在地と工程別の記録

### Session62-B-3d-2 — 自分の判断を読み返す（2026-12-20）

- 独立した観察画面で、刑事が判断と簡潔な理由を残す。次回は同じ六問答と操作記録に、過去の認識、各版の理由、前回の要約を添える。変化なしの場合、要約はこの観察中だけ引き継ぎ、MemoryとRevisionは増やさない。背景の愉快犯や人格の指示は入力に含めない。
- `reflection_only` と `Player / memory_belief / 刑事 / think`、通常運用台帳、本人の都度確認がすべて必要。会話用の `dialogue_only` と分離。通信中に世界ロックを保持せず、精算後に検証済みの提案を3d-1の5分枠で自動確定する。旧版の台帳読取に関する注意と設定は[観察手順](RC_REFLECTION.md)へ。
- 試験は `python -m pytest -ra tests/test_rc_reflection.py`。SDKの通信先をテスト用に差し替え、実通信・本番台帳操作をせずに検証。通常プレイへの導入と自律思考は未接続。

### Session62-B-3d-1 — 六問答のあとで（2026-12-19、オフライン試験）

- 明示的な `GameCommand("think", actor_id)` を、同期の `ActionPipeline.think_mock` が設定された場合だけ実行できる。通常の選択肢・自動進行・会話中・Loadからは起動しない。3cの1案用試験関数は独立して残す。
- 1回の思考は暫定5分、案は `{"proposals": [...]}` で0〜5件。開始時の本人の経験と認識だけを一度渡す。各案は3cの形式を使い、同じ認識の更新は一度まで。根拠にできるのは開始時に提示された本人のMemoryとRevisionのみ。同時に考えた案は次回から読める。
- 3bの書き手で全案をコピー上で検証し、完了時に本人分をまとめて反映する。承認操作なし。判断保留もそのまま保存。全件同時刻で版の順序はsequenceで区別。無変更・維持でも5分。新規の同文・同判断・同確信度は増やさず、確信度だけの変更には既存IDと最新版を求める。言い換えの自動統合はしない。
- 不正な案やMock失敗時は全案を破棄し、時間消費なし。進行中に本人の記録・世界が変わった場合は上書きしない。既に進行した世界は巻き戻さない。
- 二人のシナリオに限定し、他方のNPCは同じ5分内に待機5分か観察3分を最大1回実行できる。残り時間だけを進める。会話の時間消費は引き続き0分。歩行との同時実行や汎用の並行スケジューラーは保留。
- 検証は `python -m pytest -ra tests/test_rc_thinking.py`。3d-1の「考える」はプレビュー用。実LLMにこの同期処理を直結しない。通常プレイへの導入、通信予算と権限、解釈用入力の上限は別途検討する。

### Session62-B-3c — 行動と自己解釈の分離（2026-12-17、オフライン試験）

- `src.rc_interpretation.build_performance_input` にだけ本人の演技指示を渡せる。任意設定で、人間操作とAI操作を区別しない。`build_interpretation_input` は本人の経験、Operationの認識、主観的認識の全履歴から毎回組み立てる。役名を指示せず、人格設定、演者の内部理由、ROの意図、他人の非公開情報、証言IDを直接渡さない。発言や過去の認識自体に残った内容は本人の経験として読める。
- 3aの検証済み問答から自分の発言と相手の返答を一組として参照する。保存済みのMemoryは増やさない。役名を含むMemory IDは入力ごとに M1 等に置換し、保存時に復元する。現段階では全件を使う。共通の認識処理に対し、会話記録の対象は引き続き刑事と証人A。
- `interpret_once(world, actor_id, mock=...)` は明示呼び出しごとに同期で1案を処理する試験用の入口。理由だけなら無変更。新規はIDなし、更新は本人の認識IDと提示した最新Revision IDを指定。3bの検証を通し、維持理由はその回の結果だけに残す。入力が途中で変化した案と不正な案は反映しない。通常プレイからの呼び出し、実LLM、演技指示の保存や変容、シンクロ度は未接続。
- 検証は `python -m pytest tests/test_rc_interpretation.py`。プレビューの愉快犯は架空のOperation記憶と固定応答による実験であり、自発的な気付きの実証ではない。

### Session62-B-3b — ハートの器と投影機（2026-12-12）

- `src.rc_belief.apply_subjective_belief(world, BeliefChange(...))` で本人の `actor_beliefs` に `kind: subjective` を保存。形成はID指定なし、更新は `belief_id` と `expected_revision_id` を指定する。古い版や他人の根拠は拒否。各版の理由・世界時刻・本人のMemory IDと参照Revision IDを残す。人物ごとの確定順 `sequence` で同時刻の前後を区別する。
- 命題・肯否・主観的確信度・状態の4項目が同じなら `maintained` を返し、版を増やさない。保留は判断・確信度ともに `null`。撤回後の復活、別ID間で矛盾する認識の共存を許容。既存の `operation_state` は別契約のまま。
- `get_actor_beliefs` とRCContextBundleには主観的認識の有効な最新版だけを渡す。IPは操作人物の現在の認識を自動表示。「認識の履歴」と `get_subjective_history` で撤回も含めて参照できる。根拠IDは3aのMemory経由で発言原本にたどれる。会話・Loadからの自動解釈はまだ行わない。

### Session62-B-3a — 刑事が聞いた経験（2026-12-11）

- 確定済みの一往復ごとに、証人Aの返答を聞いた刑事の `actor_memories` に `dialogue_heard` を記録する。雑談も含む。発言全文は `dialogue_history` に一度だけ保存する。Loadでは同じ規則で不足分を補い、自動保存・通信はしない。
- HUDのMは操作人物の有効な記憶を種類別に数え、話者・世界時刻・生成元・発言IDを端末に表示する。原本は `src.rc_memory.get_actor_memory_sources(world, "刑事")` の各組から取得できる。Operation記憶の組は原本欄が `None`。直近取得の既定5件は保存上限ではない。
- 3aは聞いた経験まで。証言認定、物証の取得、主観的Beliefの更新、行動選択の変更は行わない。

### Session62-B-2b — 証人Aの自由応答と再会（2026-12-08完了）

- 文書整理後の `c00f65f` を基点に実装。Windowsのオフライン検証は全1,086件成功（既存1,036＋追加50）。実プレイでも、終了と日付変更をまたいで同じ世界をLoadし、前回の話を踏まえた会話が続いた。
- 人物に許された知識と同じ二人の直近最大5往復を使い、Gatewayで予約・入力計測・生成・精算する。通常運用でも実通信対象はPlayerが刑事として証人Aに話す場合に限定。切替後も前の人物の履歴が画面に残る点は、人物別表示の改善候補。
- **開発者所感（12月6日）**　証人にブラックコーヒーを買いたくなり、証言の裏付けも取りたくなった。GM-AIという舞台装置に記録された証人Aに、知性が宿ったと実感した記念日。これはプレイ体験の記録であり、LLMの内的状態についての科学的な結論は含まない。

### 次工程 Session62-B-3d-2以降 — 刑事の解釈と判断

- Player操作中も刑事自身の認識を観測する。将来のROは関係依存型（C案）。命令に従うかは過去の経験・信頼関係・Beliefに委ねる。人間のプレイヤーにもROにも認識を却下する権限は与えない。シンクロ度、心値RGBとの接続、命令への反応は今回の対象外。

- `dialogue_history` の話者・聞き手・発言ID・本文・時刻を出典とし、複数発言から読み取る証言、聞いた経験（Memory）、刑事の解釈（Belief）、世界の真実を分ける。自由応答の証言認定は未実装。「メールを見せられる」と聞いても、刑事が記録を直接確認したことにはならない。認識の変化が次の行動にどうつながるかを検討する。
- コーヒー購入、物証確認、会社への連絡は必要になったときの舞台装置の候補。刑事（RC_AI）と証人Aの自律会話も将来課題。
- 会話終了からSaveまでにゲーム内で半日近く経過した。原因は未調査。現実時間と世界時間を分け、観測・検証中にも世界が進む場合の扱いを検討する。

以降の工程別メモは各記録日時点のもの。再開時の優先事項は冒頭を参照。

### Session62-B-2a — 通信許可・永続予算・非同期Dialogue（2026-12-03）

- `feature/session62-dialogue` の1bコミット `fbbb5d2` を基点に実装。通常起動は `llm.mode=off` のスタブ。正規の刑事の一発言から、許可判定、五つの予算条件、永続予約、一回限りのMock送信、精算までを検証した。旧Guardは全モードの拒否を維持。
- 台帳はWindowsユーザー単位でゲーム保存から独立。既定は未精算1件で新規通信を止める。会話は継続でき、応答待ちも背景RCが動く。Loadや終了で古くなった返答の費用は精算し、発言は新worldへ追加しない。運用・設定・CLI例は [LLM_BUDGET.md](LLM_BUDGET.md) に記載。
- Windowsで全1,036件成功（従来918＋追加118、失敗・スキップ0）。Tk表示、SDKのメモリ内transport、別プロセス間排他、送信前後の強制終了を含む。2aの実装・検証中は実API通信・本番台帳操作ともに0件。手動確認済み、`35ef7a8` にプッシュ済み。
- 2aで保留した実モデルの入力計測と本番通信は2bで接続した。

### Session62-B-1b — 警察署での証人Aとの会話（2026-11-30）

- `feature/session62-dialogue`、基点 `5c8cfef`。実装・自動テスト・GUI手動確認済み。
- 刑事のActorModeをWITNESSまたはPURSUEにし、`camera_skew_noticed` をInject。HUDで「聞き込みを始める」→「聞き込み先を一件選ぶ」。刑事が「警察署_控室」にいるとGUIの「証人に話しかける」から開始できる。自由入力・話題別スタブ・`/end`による終了に対応。
- 1bの会話消費は0分。会話中も愉快犯の既存tickを維持し、wait/observeだけを発言間の残予算内で確定する。HUD Autoや切替など、参加者に干渉する行動は保留または拒否する。
- `director_world.dialogue_history` が全発言を保持する。Saveは確定済みの一往復単位、Loadは履歴を再表示して通常入力へ戻る。`witness_a_email_time` はスタブの固定証言に付くID。
- ソケット・名前解決を遮断した全件テストは918 passed（失敗・スキップ0）。実TkのEntryとplayer_loopで5往復・通常Action復帰・Save/Loadを確認。実API通信なし。設定とAGENTS.mdの既存差分を保持。

### Session62-B-1a — LLM Guardの安全性整備（2026-11-24）

- `feature/session62-dialogue` の `58df322` から作業。`config.yml` と未追跡 `AGENTS.md` の既存ローカル変更を保持。実効設定はOFF。commit/pushはユーザー確認待ち。
- LLM Guardは `GM_USE_STUB=1` / `CI=true` を最優先し、欠落・不正・読込失敗を拒否する。YAMLが `off` を文字列または `False` に解釈してもAPI送信は閉じる。設定ファイル全体を辞書として読めない場合は既定値で起動する。
- `dialogue_only` は専用送信経路の実装まで拒否。旧 `player_only` / `rc_only` / `all` も現在は拒否する。`allow_actions` と旧頻度制限は許可条件から外し、旧オムニ・旧探索はローカル応答へ。旧ルール生成とキー診断スクリプトは既定無効化。
- ソケット接続・名前解決を遮断したpytestで904件成功。51件を追加し、設定異常時の初期化、HUD Autoからの `rest`、旧送信経路の定型応答と開発スクリプトの無効化を確認。実API通信・キー操作・SDK変更・実画面操作は未実施。
- 次の一手は、刑事としてGUIで証人1人に話しかけ、スタブで3〜5往復して通常Actionへ戻れるようにすること。Responses API、予算台帳、Memory・Belief接続は後続工程。

### Session62-A: GUIレイアウトとDialogue表示の器 — 2026-11-23

- 共通ブランチ `feature/session62-dialogue` 上で実装。準備3文書はユーザーが手動commit/push済み。開始時HEADとローカル追跡originは `f496f82` で一致（今回のfetchは未実施）。以下の準備時点の「未実施」は解消済み。
- `src/gui.py` の既存Textを左約1/3へ配置し、右上にScene Viewのplaceholder、右下にスクロール可能なDialogue Text、最下部に既存Entryを配置。初期1100×700、左右/上下のPanedWindowで比率調整可能。固定サイズ・最大化の強制なし。
- `log_q` の `{"mode": "dialogue", "speaker": "証人", "text": "本文"}` をGUIスレッドで追記し、発言者を色分け。`{"mode": "dialogue_clear"}` はDialogueだけを消す。Text内の一時表示履歴であり、world/saveの正本ではない。通常のturn/note更新・既存clearでは会話を消さない。未知mode/レガシーメッセージは従来どおり無視。
- 保護: `on_enter()`、event_q送信、Action実行経路、Operation/Memory/Belief、talk/NPC、Director HUD、save/loadは未変更。左側の色タグ・最新表示・スクロール抑制を維持。Dialogue Service、LLM接続、会話入力切替は未実装。
- 検証: 変更前847件成功。実Tk/Queueによる新規6件（追記/タグ、turn/noteとの独立、消去/順序、厳格mode、スクロール、Entry送信）を追加し、全体853 passed / 0 skipped / 0 failed。GUI起動、Action番号4による刑事→愉快犯切替、表示更新、Scene表示、左右/上下の境界ドラッグ、q終了を実画面でも確認。
- 起動環境の制約: 素の `python -m src.simulation` は既存の `from gui import start_gui` でModuleNotFoundError。過去の記録と同様、確認時だけ `PYTHONPATH=.;.\src` を設定して起動した。APIスタブ `GM_USE_STUB=1` で確認し、config.yml自体は未変更。既存import経路の修正は今回対象外。
- 次の一手: ユーザー環境でレイアウト・Action操作を確認。問題なければgui.py・新規テスト・STATE/LOGBOOKのみ手動commit/pushし、Session62-Bで会話モード/Dialogue Service接続を検討する。config.ymlと未追跡AGENTS.mdは保持。今回のcommit/pushは未実施。

### Session62 準備 — 2026-11-23

- 共通ブランチ名は `feature/session62-dialogue` に決定（ユーザー承認済み）。62-Aを含むサブセッションをこの1本で進める。62-AはGUI小規模改修、62全体はGUIへのDialogue機能追加を予定する。
- 作成元のローカルは `feature/session61-playable-case-v01` / `4f7a049`。現環境では `.git` が読み取り専用でfetch不可、リモート照会も通信エラー。新ブランチ作成・切替・commit・pushは未実施で、リモート最新状態との一致も未確認。
- commit/push対象は `docs/STATE.md`、`docs/LOGBOOK.md`、GCS学習メモ追記済みの `general_documents/study_notes/GLOSSARY.md`。`config.yml` と未追跡 `AGENTS.md` はローカルのまま保持する。
- 次の一手: Git操作が可能な環境でfetch後に共通ブランチを作成・切替し、上記3文書のみcommit/pushする。完了を確認してからSession62-Aの指示プロンプトを受け取り、実装へ進む。

### Session62: Dialogue MVP / GUI入出力経路調査 — 2026-11-21〜22（進行中）

- **開発方針**：リファクタリング優先から「遊べる体験」優先へ転換。最初は刑事として証人1人と自由会話し、証言によって刑事のMemory・Beliefが変化する体験を目指す。
- **MVP目標**：3〜5往復のLLM会話。証人の人格・知識・警戒心・会話履歴を反映し、重要証言を1件獲得した際に認識を更新する。
- **UI方針**：「GUIは物語の窓、Director HUDは世界の制御盤」。GUI単体でも遊べる構成を長期目標とする。GUIアクションは基本動詞、HUDアクションは文脈を伴う高レベル行動という既存の区別を維持する。
- **GUI入力経路確認済み**：`gui.py` の `on_enter()` → `event_q.put(cmd)` → `simulation.py` の `player_loop()` → `dispatch_action()` → `GameCommandService`。
- **GUI出力経路確認済み**：`log_q` → `gui.py` の `pump_logs()` → `_render()` → `txt`。現行は `turn_lines` / `note_lines` を全消去・再描画する方式。既存の `talk()` は主にCLIへ出力する。
- **旧会話実装**：`conversation_manager.py` は会話回数・間隔の管理。`npc_interactions.py` はテンプレート会話と旧オムニ用API実験を含む。両者は今回は原則維持し、新規Dialogue Serviceを検討する。
- **Operation接続点**：`choose_first_inquiry_target` 後の `mini_goal_take_first_testimony` は存在するが、実際の証人選択・証言取得Actionは未実装。
- **Dialogue構想**：GUIの既存「話す」を会話開始の入口とし、会話中はEntry入力を自由発言として処理。会話履歴は独立管理し、LLMの発言を直接世界の真実にしない。
- **GUIレイアウト案（未実装）**：左側をアクション選択、右下をスクロール可能なDialogue表示領域とする。ウィンドウ増設は避ける。
- **未実施**：新規コード、LLM API接続、Dialogue Session、証言イベント、Memory・Belief更新、プレイテスト。
- **次の一手**：`gui.py` の `start_gui()` 内で、`txt`・アクション選択UI・`entry` の生成と配置を調査し、Dialogue表示領域の最小追加方法を決める。既存の動作を維持する。

### Session 61: 遊べる事件1本の設計開始 — 2026-11-01

- ローカル反映確認（2026-11-01）: originをfetchし、追跡ローカルブランチへ切替済み。HEADは `4f7a049` でoriginと一致。config.yml / GLOSSARY.md / 未追跡AGENTS.mdは切替前後のハッシュ一致を確認し保持。ゲームコード実装は未着手。以下の「ローカル切替未実施」はGitHubで方針を記録した時点の状況。
- ユーザー採用方針: 事件1本の選択・結果を決める → 最小実装で遊ぶ → 同じ事件でAPI版RCを試す。次工程は追加リファクタの継続ではなく、選択による展開の違いを体感できる遊びの設計。リファクタはその体験に必要な範囲で行う。
- Session60-4完了コミット `afcb51d` を基点に `feature/session61-playable-case-v01` をGitHub上で作成。本記録は文書更新のみで、ゲームコード実装・API接続・ローカルのブランチ切替は未実施。
- 体験の目安: 5〜10分で結末まで遊べる聞き込み事件1本。証人の訪問順・聞き方が情報、時間、警戒や結末へ影響し、愉快犯側にも痕跡隠し／挑発・誘導などの選択がある案を叩き台とする。具体的な人物・選択・結果・分岐条件は未確定。完成条件は、プレイヤーが選択による展開の違いと結果を理解できること。
- 外部AI実験方針: RC本人の認識・Memory・Beliefと実行可能候補を入力に、選びたい行動と理由を提案させる。人間が採用し、既存の実行経路・実行時gateを通す。同じ事件で従来ルールと比較する。provider/model、費用・待ち時間、失敗時fallback等はAPI実験の設計時に決める。
- 状態情報の調査結果: CharacterStatusにはHP/max_hp・stamina/max_staminaがあるが、現行RCContextBundleはそれらを明示的に渡していない。actor_profileはid/label、emotionは別項目。perceived_worldはlocation・actor_mode・discoveries・Operation要約・visible_routes・interpretationsで、天気や空腹の項目はない。ゲーム全体の天気・食事関連の既存実装の有無は別途調査する。
- ユーザーの検討例: 「聞き込みが一区切りし空腹。テイクアウトしたいが悪天候なので近所の店に入る」。Operationと身体状態・環境の相互作用を設計課題として扱う。情報をAIへ渡すだけでなく、食事／入店／捜査継続などの候補、実行条件、時間や回復等の効果が必要。空腹とスタミナは同一と仮定しない。本人の状態と、本人が観測・把握している環境を区別し、未知の天気や他actorの秘密を勝手に補わない。
- 設計候補（未確定）: 本人の身体状態をBundleのself_state等、観測した天気等をperceived_worldの環境情報として渡す。Operation中でも休息等を選べるか、目標保持・中断・再開をどう扱うか、既存RC_AIのactive Operation優先方針と併せて検討する。大規模な空腹／天候シミュレーションの先行実装は決めていない。
- 次の一手: 事件の導入・プレイヤーの目的・意味の異なる選択・可視の結果・結末を一枚に整理し、その体験で必要な状態情報と最小実装範囲を決める。同じworldで同種Operationを再開始する場合は、既存合意どおり固有instance IDを先に設計・導入する。

### Session 60-4: チェックポイント2完了（Store・開始・進行への接続） — 2026-10-31

- 再開基準: 対象ブランチ `refactor/session60-4-operation-instance-v01` のHEADは `e7f91f7`。fetch後のoriginと一致し、後続コミットなし。既存のconfig.yml / GLOSSARY.md / 未追跡AGENTS.mdとDATA_OWNERSHIPの責務表追記を保持する。
- 完了: Storeに `get_active_instance` / `set_active_instance` を追加。dict正本・旧dict API・readerを維持し、開始はInstance構築後の明示保存、進行はInstance取得→条件判定→with_changes→明示保存へ接続。開始の戻り値は従来のdict/None。Runtimeの順序・例外境界は変更しない。
- 検証: 変更前の全体831件成功（初回はsandboxの一時ファイル権限制限で失敗、許可された制限外実行で成功）。実装後の関連8ファイルは201 passed、全体は847 passed / 0 skipped / 0 failed（新規16件）。保存直前の正本非変更、コピー分離、旧データ/reader互換、実際の型変換失敗と履歴記録失敗の部分成功を検証した。`git diff --check`成功。config.yml / GLOSSARY.md / AGENTS.mdのSHA256が開始時と一致し、既存編集を保持した。
- GUI手動確認済み（2026-10-31、ユーザー報告）: Operation開始・進行・save/load・actor切替を確認。チェックポイント2の実装・自動検証・手動確認が完了し、ユーザー指示によりcommit/pushする。次の一手: Contents Probの内容・範囲を検討する。固有instance IDは従来どおり同種Operationを反復する前の必須チェックポイント。

### Session 60-4: チェックポイント1完了（型と相互変換） — 2026-09-27

- Session 60-3の成果は `c3b981f` としてcommit/push済み。fetch後にローカルとoriginの60-3ブランチが一致することを確認した（下記60-3終了時の「未実施」は当時の記録）。
- `refactor/session60-4-operation-instance-v01` を同コミットから作成し、originへpush・upstream設定済み。チェックポイント1は `feat: add detached OperationInstance conversion` コミットとして保存する。リモートとの同期状態はGitで確認する。
- 今回から、調査・設計確定・実装のまとまり・検証完了など適切な区切りで、完了事項／未検証事項／次の一手を記録し、利用制限に関係なく中断・再開できるようにする。音声・文章を適宜併用する。
- 開始時からのローカル変更: `config.yml`、`general_documents/study_notes/GLOSSARY.md`、未追跡 `AGENTS.md`。既存変更を保持した。
- ユーザー確認（2026-09-27）: 前回最後にローカルでsimulationを動作確認し、問題なし。個別のsave/load・actor切替等の確認範囲までは今回の報告から断定しない。
- 合意済み範囲: 既存の保存形式・ID・進行挙動を保ってOperationInstance型を導入する。worldはdict正本、Storeで型変換、readerはdetached dictを維持。変更後Instanceを作って明示保存し、既存の部分成功契約を維持する。固有instance IDとRuntime失敗情報の構造化は今回対象外。
- 実装区切り: 型と変換 → 更新経路への接続 → 回帰検証。各区切りで完了事項・未検証事項・次の一手を記録する。
- 将来の必須チェックポイント: Contents Probで同じOperationを繰り返す内容を試す前に、固有instance IDを導入する。再開始時のtransition ID衝突・Memory重複判定を避けるため、採番・保存復元・履歴/Memoryとの関連・旧save互換をまとめて設計する。今回の型導入ではIDを変えない。
- 完了: `src/operation_instance.py` にOperationInstanceを追加。`from_dict` / `to_dict`で内容を保持してdeepcopyし、`get`もコピーを返す。`with_changes`は指定した最上位項目を置き換えた別Instanceを返す（ネストのマージはしない）。入力dict以外はTypeError、dict内部の欠落/None/不正値/未知項目は補正せず保持する。公開APIから内部の可変データを渡さず、属性の再代入も禁止する。private領域の直接操作を防ぐセキュリティ機構ではない。
- 検証: `.venv/Scripts/python.exe -m pytest tests/test_operation_instance.py tests/test_operation_store.py tests/test_operation_access_boundary.py tests/test_actor_operations.py` → 51 passed。新規19件で往復・入力/出力/変更前後の参照分離・JSON/YAML・既存開始recordとの互換を確認。全体テストとGUI再確認はこの段階では未実施。
- 次の一手（チェックポイント2）: Store境界へInstance変換を接続し、Runtime配下の開始・進行処理を変更後Instanceの明示保存へ移す。reader/旧dict API・保存形式・ID・進行判定・部分成功契約を維持する。現在はStore/Runtimeへ未接続のため、本番経路は従来どおり。

### Session 60-3: OperationStore ①②完了 — 2026-09-21

- ① `OperationStore` にOperation正本のget/set/clear/内部初期化とworld defaults適用を集約。保存先は従来の `world["actor_operations"]`。取得結果・保存入力・開始の新規/既存両戻り値をネストまでdeepcopyする。独立したOperationInstanceクラスは追加せずdict互換を維持した。
- ② HUD/Director/認知情報/transition照合は `operation_reader` の読取APIへ移行。開始・進行はRuntime統括下でStoreへ明示保存し、条件判定は既存domain関数に残す。旧actor_operations公開get/format/set/clearは互換経路、ensureはStore内部化。GCS/Runtime順序・partial success・Memory/Beliefは変更していない。
- 検証: 変更前全件成功、段階①関連142件成功、段階②関連285件成功、最終 `810 passed / 2 skipped`、`git diff --check`成功。skipはTkinter display依存の既存2件。GUI手動確認は未実施。取得/保存/初期化の参照分離（マージhelperへ渡す入力も含む）と直接アクセス・writer import再発検査を追加した。

所有ルール: [DATA_OWNERSHIP.md](../general_documents/study_notes/DATA_OWNERSHIP.md#operationアクセス境界2026-09-21実装)。AGENTS.mdにはこのルールへの参照だけを追記。共有worldはdictのままであり、動的import等を含む絶対的な書込禁止ではない。

次: WindowsでOperation開始→MiniGoal進行→save/load→actor切替の表示を手動確認し、今回の境界をレビューする。OperationInstanceの独立型導入は次回の検討候補。コミット・pushは未実施。

### Session 60-2完了 — 2026-08-22

1回のGameCommandを最後まで通すApplication境界として
GameCommandServiceを導入。

現在の黄金経路:

```text
GameCommand
→ GameCommandService
→ ActionPipeline.execute_action()
→ ActionOutcome
→ OperationRuntime
→ OperationTransition[]
→ Memory
→ Belief
→ post-action lifecycle
→ fresh RCContextBundle
→ GameCommandResult
```

重要な設計決定:

GameCommandServiceは正本を所有・直接更新せず、
1回のGameCommandについて正規Writerを正しい順序で呼ぶ
Application Serviceである。

ActionPipelineはAction executionと既存post-action compatibility処理の
二段境界になった。Session 60-1で抽出したOperationRuntimeは、
progression、transition record、Operation startの統括を引き続き所有する。

次:
Chat（設計）でSession 60-2の結果を確認し、後続Sessionを設計する。

## Temporary Pause Snapshot — 2026-08-02

当時の再開メモは [Session 60の記録](../general_documents/diary/session60_operation_runtime.md) に退避。

### legacy import-path依存
既存simulationにはlegacy import-path依存がある。Session 60-1とは別課題として記録


### Session59-C: RC Belief Update / Context Feedback v0.1 実装

- `src/rc_belief.py` を追加し、actor本人のRC Memoryだけを入力として現在認識snapshotを投影する縦切りを実装した。保存先はdirector world rootの `actor_beliefs[actor_id][belief_id]`。刑事の `rc_memory_v0.1 / operation_progress / first_inquiry_target_selected` だけをexact structured ruleで受理し、event本体、active Operation、MiniGoal、active actor fallbackは再参照しない。
- Beliefは `rc_belief_v0.1 / kind=operation_state / belief_id=first_inquiry_target_selected`、命題「最初の聞き込み先は選定済みである」、厳密boolの `value=true`、persistent floatの `confidence=1.0`、`source_memory_ids` を持つ。Memory ID整合性を検証し、同一内容・同一sourceはworld非変更、同一内容・別sourceは順序を保って一度だけ追加、内容conflictや壊れた既存Beliefは上書きせず `None` とする。
- live updateは `ActionPipeline.request_action()` のMemory projection成功直後に接続した。Belief例外はprogression／event／Memoryと別境界でログに残し、Action effects、Operation進行、event、Memory、`ActionExecutionOutcome`、後続UIを巻き戻さない。manual loadではworld正式採用後にMemory catch-up、その次にBelief catch-upを別tryで実行し、startup hookやcatch-up後の自動Saveは追加していない。
- `RCContextBundle["beliefs"]` はactor別Belief record全体のdeepcopyを返すread-only snapshotになった。刑事と愉快犯を分離し、不正root／bucket／recordは空dictへ倒す。Bundle生成、HUD refresh、advisory生成はBeliefを作らず、BeliefをOperation、discovery、Action gate、available actions、perceived worldなどauthoritative truthへ逆流させない。現行RC_AI ruleは未変更で、Memory＋Belief入りの進行後Bundleも `no_safe_action` を維持する。
- Belief subtreeはJSON-safe、deepcopy可能、YAML safe_dump/safe_load可能。コロンを含むMemory IDのlist scalarを正しくroundtripするため、repository内の軽量YAML parserは引用済みlist scalarをinline mapより先に認識する最小修正を行った。`_to_safe_value()` は変更せず、Bundle内confidenceは数値的に1.0と等価という契約に留めた。
- 構造上の認知行動ループv0.1は閉じた。Action結果がOperation transition event、RC Memory、RC Beliefへ変換され、次のRCContextBundleおよびRC_AI判断入力へ戻る配線が成立した。Beliefを利用した行動分岐は未実装。
- 自動テストは `747 passed / 2 skipped`。Session59-CのWindows手動確認も完了した。`choose_first_inquiry_target` 実行後の `director_world.yml` で、`operation_transition_history`、`actor_memories.刑事`、`actor_beliefs.刑事` が保存され、`first_inquiry_target_selected` の `value=true`、`confidence=1.0`、`source_memory_ids` に刑事Memory IDが一件あること、愉快犯bucketへ刑事Beliefが混入していないことを確認済み。次はSession59-CデブリーフをChatGPTへ持ち帰り、Session 60へは勝手に進まない。
- Session 60以降へ送る事項: Fresh／Continue world lifecycle、startup auto-load、world adoption共通境界、transition→Memory→Belief hook整理、ActionPipeline post-success hook増加、Belief revision／conflict resolution、Belief-driven RC_AI、Operation instance identity、transaction／rollback、schema／serialization boundary、`_to_safe_value()`の数値型契約、Unity／mobile連携。

### Session59-B: RC Memory Projection v0.1 実装

- `src/rc_memory.py` を追加し、Session59-Aの客観 `operation_transition_v0.1` eventをactor別の主観Memoryへ決定的に投影する縦切りを実装した。保存先はauthoritativeなdirector world rootの `actor_memories[actor_id]` で、root／actor bucketはvalid Memoryの保存直前だけ遅延生成する。
- 対応ruleは、刑事の inquiry Operationが `start → target_selected` へ進み、最初の聞き込み先選択MiniGoalを完了したstructured fieldsの完全一致だけを扱う。event ID文字列自体はrule selectorにせず、構造との整合性確認と `source_event_id` に使う。Memoryは `rc_memory_v0.1`、`kind=operation_progress`、`memory_key=first_inquiry_target_selected`、決定的summary「最初の聞き込み先を選んだ」を持つ。
- Memory IDは `memory:{memory_actor_id}:{source_event_id}`。v0.1は一source event・一actor・一Memoryとし、memory IDとactor＋source eventの線形照合で冪等化する。重複時はworldを変更せず既存Memoryのdeepcopyを返し、不正root／bucketは上書きしない。
- live projectionは `ActionPipeline.request_action()` でtransition recordがeventを返した直後に行う。Memory projection例外は専用ログに分離し、Action effects、Operation進行、客観transition event、`ActionExecutionOutcome`、後続UIを巻き戻さない。残ったeventは後のcatch-upで再投影でき、transaction／rollbackは導入していない。
- catch-upはmanual loadでloaded worldを正式採用し、`game_state`のworld参照を差し替えた直後だけ実行する。startup、HUD refresh、Bundle生成、advisory生成では実行しない。catch-up後の自動Saveも行わず、次の明示Saveでdiskへ永続化する。
- `RCContextBundle["recent_memory"]` はactor bucketから直近5件のMemory record全体を古い順→新しい順でdeepcopyして返すread-only派生viewになった。長期store側の古いMemoryは削除せず、刑事Memoryを愉快犯へ混ぜない。Memory追加後も現行RC_AIへ新ruleは加えていないため、進行後advisoryは従来どおり `no_safe_action` になる。
- Memory subtreeはJSON-safeかつYAML safe_dump/safe_load・deepcopy可能で、既存save/loadとworld defaultsに自然に保持される。pack defaults、save/load本体、world defaults、perceived_world、ActionExecutionOutcomeは変更していない。simulation clock、OS時刻、confidence／salience／emotion、observer Memory、検索／忘却、Beliefは対象外。
- 自動テストは `641 passed / 2 skipped`、`git diff --check`成功。Windows手動確認も完了し、Action後の明示Saveで `director_world.yml` の `actor_memories.刑事` に `rc_memory_v0.1` recordが保存されることを確認済み。

### Session59-A: Operation Transition Record v0.1 実装

- Operation progression成功resultを客観eventへ変換する `src/operation_transition_history.py` を追加した。eventはauthoritativeなdirector world rootの `operation_transition_history` へglobal append-only listとして遅延生成・保存し、Memory / Beliefの主観情報や人間向けsummaryは混ぜていない。
- schemaは `operation_transition_v0.1` / `kind=operation_transition` と、actor / Operation / from-to phase / completed-next MiniGoal / trigger action / world conditionを持つ。`reason` は `world_condition` へ写し、IDは `operation_transition:{actor_id}:{operation_id}:{from_phase}:{to_phase}:{completed_mini_goal_id}` の決定的文字列とした。simulation clock、OS時刻、UUIDは保存していない。
- `ActionPipeline.request_action()` のeffects成功 → Operation progression成功直後、Operation start / time advance前でrecordする。現在のactive Operation post-stateとactor/id/type/to_phase/next MiniGoalを照合し、history内のevent ID線形走査で冪等化する。重複時はworldを変更せず既存eventのdeepcopyを返し、不正historyは上書きしない。
- record例外はprogression例外と分離してログに残し、Action effects、Operation進行、`ActionExecutionOutcome.executed`、UI refreshを巻き戻さない部分成功契約とした。v0.1ではtransaction / rollbackを導入していない。
- event/history subtreeはJSON-safeかつYAML safe_dump/safe_load・deepcopy可能で、既存director world save/loadへ自然に含まれる。`world_defaults.py`、pack defaults、save/load本体、ActionExecutionOutcome、RCContextBundle、perceived_worldは変更していない。
- 同actor・同typeのOperation再開始では現在の固定Operation IDによりevent IDが衝突し得る。Operation instance identityはv0.1既知制限として、Operation完了／clear／再開始を設計するSessionへ残す。RC Memory、Belief、Bundleの `recent_memory` / beliefs反映も未実装。
- 自動テストは `586 passed / 2 skipped`、`git diff --check`成功。builder/recorder、actor・post-state照合、冪等性、serialization、Pipeline成功／拒否／effects・progression・record例外、手動advisory採用、HUD/Bundle/advisory read path、switch、save/loadを固定した。自動テスト完了、Windows手動確認待ち。次はChatGPTへSession59-Aデブリーフを持ち帰った後にSession59-Bを検討する。

### Session58-B: Operation phase / MiniGoal progression 実装

- `src/operation_progression.py` を追加し、ActionPipelineのeffects成功直後にactor別world condition `inquiry_target_chosen`を評価するpost-success hookを接続した。条件成立時だけ `phase=start` / `mini_goal_choose_first_inquiry_target` から `phase=target_selected` / `mini_goal_take_first_testimony` へ一度だけ進み、他actor・不完全state・再評価は安全なno-opになる。
- cop_trickster packの新規inquiry初期MiniGoalを「聞き込み先を一件選ぶ」へ修正した。RC_AIのschema、intent ID、preferred action、通常表示は維持し、旧 `mini_goal_first_testimony` は初期段階のlegacy aliasとしてRC_AIと進行判定の両方で受理する。次MiniGoal用ruleは追加していないため、進行後のRC advisoryは空になる。
- `ActionExecutionOutcome`、HUDCallbacks、DirectorHUDは変更せず、既存HUD cache rev / refreshでOperation phase・MiniGoal更新とRC advisory消去を反映する。Operation statusと既存metadataは保持し、履歴schema、Memory / Belief、Operation完了、中断・切替、GUI Action Compileは対象外のまま。
- 自動テストは `498 passed / 2 skipped`。Operation進行の冪等性・legacy互換・actor分離・JSON/YAML安全性、Pipeline成功／拒否／effects失敗／progression例外、58-A手動採用、実行前後HUD表示、進行後save/loadまで固定済み。Windows手動確認でも、初期MiniGoalから `target_selected` / 「最初の証言を取る」への遷移とRC advisory消去を確認した。`investigation_progress +1`は手動では未確認だが、実Pipeline自動テストで1回だけ増えることを固定している。

### Session58-A: RC advisory manual adoption / execution 実装

- Session57.5の確定HEAD `5ab44e3` を `staging/session57-5-hud-intelligence-panel` としてoriginへcheckpoint化し、同HEADから `feature/session58a-rc-advisory-manual-execution` を作成した。
- RC COGNITION本文内へ「採用して実行」buttonと非modal statusを追加した。normalの折りたたみ時はbuttonも隠れ、demo/debugの既存展開方針、水平2ペイン、AFFECT、RO/Externalの独立setterは維持している。
- 表示済みRC advisoryは、HUDCallbacks内の非永続な構造化snapshotとして保持する。手動採用時にactive actorを再確認し、fresh RCContextBundle/advisoryを再生成してschema/actor/intent/action/layer/paramsが完全一致した場合だけ、既存 `source="HUD"` のActionPipeline経路へ1件渡す。不一致・switch・例外時はworldを変更せずstatus表示とHUD再生成へ安全に倒す。
- Session58-Aの実行allowlistは `choose_first_inquiry_target` のみ。ActionPipelineへ既存戻り値を変えないopt-in `ActionExecutionOutcome` を追加し、成功と拒否を区別した。愉快犯 `change_escape_route`、RO、External Proposalは表示のみを維持する。
- 二重実行防止は、TPO candidateへactor別 `forbidden_discoveries: [inquiry_target_chosen]` を追加し、Directorの候補生成時と実行時gateの双方で評価する。1回目にdiscovery追加と`investigation_progress +1`を適用すると候補/advisoryが消え、直接2回目を要求してもgateで拒否される。
- 58-AではOperation / Operation.MiniGoal / phaseを進めない。達成条件の読取りと進行は58-Bへ分離する。Operation interruption / arbitration（suspend/resume/cancel/replace/urgent discovery競合）も将来課題であり、58-Aへ持ち込まない。
- 全475件は473 passed / 2 skipped（headless Tk widget tests）で成功し、`git diff --check`も成功した。Windows手動確認では、刑事のactive inquiry Operationから「採用して実行」が成功し、effects 2件の適用、advisory消去、二重実行拒否、愉快犯advisory実行不可、Operation / MiniGoal / phase不変を確認済み。Session58-Aの受け入れ条件は達成した。

### Session57.5: HUD Intelligence Panel / horizontal two-pane layout

- `feature/session57-5-hud-intelligence-panel` 上で、Director HUDを `tk.PanedWindow` による水平2ペインへ変更した。左はDirectorMode / Clock / ActorMode / Operation / Actions等のOperational Core、右はACTIVE RC / AFFECT / RC_AI判断 / RO / External Proposalsを分離表示する。
- Intelligence Panelはnormal / demo / debugの全モードで既定有効。`debug.hud_intelligence_panel` または `HUD_INTELLIGENCE_PANEL` で非表示にでき、設定省略時はtrueとする。
- RC_AI判断はnormalだけ初期折りたたみ、demo/debugは初期展開とした。normalでは「潜在意図あり」の状態表示から手動展開でき、新advisory到着では自動展開しない。折りたたみ状態は非永続で、timer / after / animationは追加していない。
- RC欄を「現在文脈から生成された潜在意図・継続候補」と明記し、RCの確定した本心とは扱わない。通常/demoは人間向けlabelのみ、debugは既存internal advisory fieldsを表示する。
- AFFECTは既存 `RCContextBundle["emotion"]` を再利用し、actor付き非永続cacheから表示する。通常/demoは色点のみ、debugはRGB数値も表示する。switch時はactor mismatchでRC advisoryとRGBを再生成し、Bundle失敗時はRC/AFFECTだけを安全にclearする。
- `set_ro_recommendation()` / `set_advisory_items()` / `set_rc_advisory()` は維持し、各sectionを独立更新する。Action Proposal、RC_AI rule、RO、ActionPipeline、Operation進行は変更していない。
- geometryは初期化時の1回だけ、`run_async()`と協調pumpも変更していない。全460件は458 passed / 2 skipped（headless Tk widget tests）で成功し、`git diff --check`も成功。Windows手動確認も完了し、Session57.5の受け入れ条件を達成した。

### Session57-B: Trickster FLEE reactive intent rule

- 57-A HEADから `feature/session57b-trickster-flee-intent` を分岐し、実装前のコードフロー調査を完了した。
- `generate_rc_advisory()` の共通経路を維持し、`_build_intent()` をOperation優先resolverとreactive resolverへ最小分割した。active Operationがある場合は未対応でもreactiveへfallthroughせず `no_safe_action` とする。
- active Operationがない場合のみ、愉快犯 + FLEE + `perceived_world.discoveries` の `unsafe_route_identified` から `avoid_unsafe_escape_route` / `change_escape_route` を決定的に選ぶreactive ruleを実装した。
- `get_active_operation()` はstatusを絞らないため、summary dictの `status == active` を遮断条件とする。明示的な非active文字列statusはreactive評価可、壊れたOperation構造は安全に `no_safe_action` とする。
- 57-AのHUD adapterへ日本語intent labelだけを追加し、action labelは既存ActionSpec、理由はadvisory rationaleを利用する。DirectorHUD/cache/switch経路、pack、ActionPipelineは変更していない。
- discovery消費、再推薦抑制、自動実行、HUD水平2ペイン化は対象外として将来の実行ループ設計へ残す。
- 単体・実Bundle・HUD表示・刑事→愉快犯→刑事switch統合を追加。対象149件と全回帰446件（445 passed / 1 skipped）が成功した。
- `.venv`での手動確認でも、愉快犯をFLEEにして `unsafe_route_identified` を注入すると「危険な逃走経路を避ける」intentがRC_AI判断欄へ表示された。Session57-Bの受け入れ条件は達成。
- 次候補はSession57.5としてHUD Intelligence Panel／水平ペインを検討。その後はSession58-Aでadvisory手動採用→ActionPipeline再検証→1件実行、Session58-BでOperation.MiniGoalまたはphaseの最小進行を想定する。

### Session57-A: Runtime RC_AI advisory → Director HUD read-only integration

- `HUDCallbacks.refresh_hud()` の既存HUD action cache再計算直後で、active actorの `RCContextBundle` とRC advisoryを生成するread-only経路を実装した。
- RC advisory表示cacheは永続stateへ保存せず `HUDCallbacks` インスタンス内にactor_id付きで保持し、表示反映は毎refreshでactor一致を確認する。cache revision差分に加えactor/mode不一致でも再計算し、switch時の残留を防ぐ。
- `DirectorHUD.set_rc_advisory(display_item | None)`、専用StringVar/row/formatterを既存 `set_advisory_items()` と独立して追加した。通常HUDではactor/短いintent/action label/reason、DEBUG HUDでは内部advisory fieldsも表示する。
- action labelは注入済み `get_action_spec()` を第一参照、Bundle内のHUD候補labelを第二参照とし、どちらもなければ通常HUDは空にする。
- `no_safe_action` またはRC経路の例外時はRC_AI欄だけをclearし、Action Proposal由来AI提案、Actions、Operation等のrefreshを継続する。
- 専用テストを追加し `git diff --check` は成功。ローカルPythonが未導入で、既存 `.venv` も削除済みPython 3.10を参照しているため、pytest実行はpython -m pytest -q: all passed, 0 skipped.実行環境では合計件数が表示されなかった
- 手動確認で「聞き込みを開始する」後に刑事のRC_AI判断がHUDへ表示されることを確認済み。Session57-Aの受け入れ条件は達成。
- RC_AI判断の複数行表示で縦方向が圧迫され、Actions/Operation周辺が隠れやすくなる。57-Aの機能完了とは分離し、右ペインへの水平分割などを次回以降のHUDレイアウト改善候補とする。

### Session56: RC_AI read-only advisory v0.1

- 既存 `src/rc_ai.py` に `generate_rc_advisory(bundle)` を追加した。
- 刑事の active inquiry Operation + `mini_goal_first_testimony` から、単一意図 `advance_inquiry_first_testimony` と `choose_first_inquiry_target` を返す最小縦切りを実装した。
- advisory は単一のYAML/JSON-safe dictで、`preferred_action_layer: HUD` / `confidence: 1.0` / `auto_execute: false` を返す。
- 対応する利用可能HUD候補がない場合は `no_safe_action` を返し、入力Bundleやworldを変更しない。
- RCContextBundleへactor別RGB snapshotと `active_operation.mini_goal_id` を追加した。
- actor別RGBは `emotions_by_actor` → actor object → active actorのworld emotion → default の順で解決し、0..255へ正規化する。
- 既存 `select_action()` / `pick_action()` とその呼び出し経路は変更していない。
- 自動実行 / ActionPipeline接続 / Operation進行 / RGB tie-breaker / 愉快犯FLEE rule / RO接続は未実装。
- pytest: 398 passed, 1 skipped（399 collected）。

### Session55.5: HUDウィンドウ位置リセット修正

- HUDの初期geometry指定は生成時の1回だけで、refreshやActor切替による再指定は無かった。
- 根本原因は、simulation側の協調 pump() とHUDの33ms after がともに root.update() を実行し、Tkイベントループが再入していたことだった。
- DirectorHUD.run_async() の内部タイマーを廃止し、初回描画後はsimulation側の協調 pump() だけで更新するようにした。
- HUD内容更新、Actor切替、advisory更新は既存のenqueue経路を維持した。
- GUI非依存の回帰テストで、run_async() が内部タイマーを登録しないことを固定した。
- pytest -q: 381 passed。
- Session56のRC_AI/advisory選択ロジックには着手していない。

### Session55-A: RCContextBundle v0

- `src/rc_context.py` を新規作成した。
- `build_rc_context_bundle(actor_id, game_state, director)` v0 を実装した。
- `perceived_world` / actor_mode / micro_goal / active_operation / available_actions / recent_memory placeholder を束ねるRC_AI入力用bundleを生成できるようにした。
- `available_actions` は gui / hud / meta に分類する。
- `move_to_location(destination)` は gui に分類する。
- `switch_character` / `set_emotion` は meta に分類し、`rc_ai_eligible: false` とする。
- Operation依存HUD候補は hud に含め、`required_operation_type` 等で区別する。
- RCContextBundleは保存せず、毎回生成する派生ビューとして扱う。
- rc_ai.py / LLM / 行動意図生成 / 自動実行 / Operation進行 / memory保存 / belief保存はまだ未実装。

### Session54-A: RC別 perceived_world v0

- `src/perceived_world.py` を新規作成した。
- `build_perceived_world(actor_id, director_world)` v0 を実装した。
- actor_id / location / actor_mode / discoveries / active_operation / visible_routes / interpretations を含むRC別viewを生成できるようにした。
- `visible_routes` は `location_graph` と `allowed_actors` を反映する。
- `interpretations` はルールベースで、刑事と愉快犯で異なる見え方を返す。
- HUD_DEBUG時に perceived_world の短いread-only要約を表示する。
- perceived_world は保存せず、director_world等から毎回生成する派生ビューとして扱う。
- CaseSeed / hidden_role / case_theory / clue真相役割 / arrest判定 / belief_world / memory / RC_AI / LLM / Operation進行 / GUI Action Compile はまだ未実装。

### Session53-A: GUI基礎動詞「移動する」縦切り

- Session53-A-Fix-3: `move_to_location(destination)` 成功時は通常アクションと同じ行動ログへ記録される。不正destination拒否時は成功ログを残さない。

- `location_graph` v0 を導入した。
- GUI基礎動詞 `move_to_location(destination)` を追加した。
- `move_to_location(destination)` はHUD ActionsではなくGUIアクション欄に表示されるGUI基礎動詞として接続した。
- 実行本体は `ActionPipeline` + `location_graph.py` に寄せ、GUI候補の `params.destination` を選択経路から保持して渡す。
- 移動実行時に `director_world["actor_locations"][actor_id]` を更新し、active actor viewとして `game_state["current_location"]` も同期する。
- 移動先は現在地の `location_graph.exits` と `allowed_actors` によって制限される。
- `酒場` / `情報源_夜の酒場` のlocation重複を整理し、Session53-Aでは `酒場` に統一した。
- `time_min` はedge metadataとして定義したが、まだ時計や時間stateは進めない。
- 移動してもOperation / Operation.MiniGoal / MicroGoalは勝手に変わらない。
- perceived_world本実装 / GUI Action Compile / 自動移動 / 経路探索 / 時間消費 / Operation phase進行はまだ未実装。

### Session52-C: required_operation_type によるHUD候補の最小接続

- `required_operation_type: inquiry` を導入し、inquiry Operation中だけ「聞き込み先を一件選ぶ」が出るようにした。
- 「聞き込みを始める」は既存挙動として、刑事 + PURSUE/WITNESS + camera_skew_noticed でHUD候補に出て、実行すると inquiry Operation を開始する。
- Operationが無い時、他actorのOperationしか無い時、statusがactive以外の時はOperation依存候補が出ない。
- Operation依存候補も実行時gateで再チェックされる。
- OperationはHUD候補に1条件だけ影響するが、GUI候補には影響しない。
- phase自動進行 / 自動実行 / MicroGoal上書き / GUI Action Compile / RO接続はまだ未実装。

### Session52-B: HUD actionからOperationを1本だけ開始

- 刑事HUD action「聞き込みを始める」から inquiry Operation を開始できるようにした。
- Operationは director_world["actor_operations"][actor_id]["active_operation"] に保存される。
- Operation.MiniGoalとして「最初の証言を取る」を持つ。
- 同じHUD actionを2回実行してもOperationが重複しない。
- required_discovery未達や他actorからの直接requestではOperationが開始しない。
- Operation開始後もGUI gatingには影響しないことをテストで固定した。
- OperationによるHUD候補変化、required_operation_type、MicroGoal上書き、自動phase進行、自動実行はまだ未実装。

### Session52-A: active_operation保存・表示スケルトン

- actorごとにactive_operationを0..1で持てるようにした。
- 保存先は director_world["actor_operations"]。
- OperationはYAML safe_dump / safe_load、HUD save/loadで残る。
- world_defaults適用時に actor_operations が上書きされないよう preserve対象に追加した。
- HUDにactive actorのOperation / MiniGoalをread-only表示するようにした。
- switch_characterでOperation表示がactive actorに追従する。
- OperationはGUI gatingに一切影響しないことをテストで固定した。
- HUD actionからOperation開始、starts_operation、required_operation_type、Operationによる候補変化、自動phase進行、自動実行はまだ未実装。

### Session52-0: Operation前提修理

- Fable5外部レビューで指摘された重大リスク2件を、Operation実装前に修理した。
- discovery書き込みの正本を actor_discoveries[actor_id] に寄せ、legacy affordances.discoveries はactive actor viewの互換キャッシュとして扱う方針を強化した。
- affordance_bridge / ActionPipeline 経由のdiscovery獲得がHUD refreshで消えないようにした。
- TPO HUD / pack actionの実行時ゲートを追加し、actor_id / ActorMode / discovery / interaction_scope を実行時にも再チェックするようにした。
- 他actor用HUDアクションを直接requestしても実行されず、effectsが適用されないようにした。
- active_operation / Operation manager / GUI Action Compile はまだ未実装。

### Session51-E: RC別discovery語彙 / HUD_DEBUG注入整理

* Session51-E: RC別discovery語彙 / HUD_DEBUG注入候補を整理。
* actor別discovery catalogを導入し、刑事 / 愉快犯ごとにHUD_DEBUG注入候補を切り替えるようにした。
* 愉快犯向けdiscoveryとして `face_seen_risk` / `taunt_window_open` / `false_trace_material_ready` / `escalation_impulse` 等を追加。
* PROVOKEで `taunt_window_open` から挑発系HUD候補が出るようにした。
* MISLEAD / ESCALATE の `unsafe_route_identified` 依存を減らし、FLEE側の逃走系では維持した。
* discovery inventory: 既存のHUD_DEBUG dropdownは `discovery_rules` 由来のみで、TPO HUD候補の `required_discoveries` にあるIDが出ていなかった。
* 「知ったことを知る」系のメタ認識は今回は実装せず、将来課題として残した。
* future examples: `trickster_knows_fiber_collected` / `detective_notices_false_trace` / `trickster_realizes_witness_saw_face`。
* active_operation / Operation manager / GUI Action Compile はまだ未実装。

### Session51-D: Trickster ActorMode taxonomy / HUD候補整理

* Session51-D: 愉快犯ActorMode taxonomy / HUD候補整理を実施。
* DirectorModeは従来通り FREEZE / PURSUE / WITNESS / FLEE を維持。
* 愉快犯ActorModeを FLEE / MISLEAD / PROVOKE / ESCALATE に整理。
* FLEEに集中していた愉快犯HUD候補を、逃走・撹乱・挑発・エスカレート系へ分配。
* 「偽の痕跡を残す」など重複候補を整理。
* 「目撃証言を撹乱する」はMISLEAD系候補として扱う。
* Operation本実装 / active_operation / GUI Action Compile はまだ未実装。

### Session51-C: packベースTPO HUD候補

* Session51-C: packベースTPO HUD候補を追加。
* 51-Bで消えた別location direct actionの空白に、追跡・推理・撹乱・逃走経路変更・偽痕跡系のHUD候補を追加した。
* GUI直接行動のsame-location gatingは維持。
* Operation本実装 / active_operation / GUI Action Compile はまだ未実装。

### Session51-B: GUI action target gating / same-location requirement

* GUI直接行動に `same_location` requirement を導入した。
* `talk` / combat系GUIアクションは、有効targetが存在し、かつactorとtargetが同じlocationにいる時だけ候補に出る。
* `current_target` は「目の前にいる相手」ではなく「そのRCが意識している対象」として扱う。
* active actor自身をtargetにするself-targetは常に不許可。
* `has_enemy` はcombat系の十分条件ではなくなり、有効target + same-location が必要。
* `action_layer` / `interaction_scope` の最小メタデータを導入し、将来のHUD Action Synthesis / GUI Action Compile / Operation設計の足場にした。
* `arrest` / `逮捕する` はまだGUIコマンドとして実装していない。
* HUD Action / Operation本実装、TPO HUD候補追加はまだ行っていない。Session51-C以降に回す。

### Session51-A前: TPOコンテンツ縦切りの前整理
* TPO縦切りでは、まずGUI/HUD/Operationの境界を壊さないことを優先する。

* current_targetはactor別。
* talk/combat/arrestはsame-location必須。
* 別locationのtargetに対してはGUI直接行動を出さず、HUDのremote narrative actionとして追跡・推理・撹乱・痕跡系を出す。

* HUDアクションは即時GUIアクションではなく、Operationを開始・更新するものとして扱う。
* Operationは「長い行動」ではなく「長い文脈」。
* OperationはMicroGoal(Operation.MiniGoal)、HUD候補、GUIアクションの意味づけ、RO提案に影響する。

* ROはOperationの進行・分岐・中断・再開・発展を提案する作戦参謀として活用したい。

* まずは自動実行ではなく、HUDからOperationを開始し、OperationがMicroGoalとHUD候補に影響し、ROが次の一手を提案するところまでを小さく縦切りする。


### Session50: RC別location / discovery

* `director_world["actor_locations"]` にRCごとの現在地を保存する。
* `director_world["actor_discoveries"]` にRCごとの発見を保存する。
* `game_state["current_location"]` は廃止せず、active actor location のlegacy互換キャッシュとして扱う。
* `director_world["affordances"]["discoveries"]` は廃止せず、active actor discoveries のlegacy互換ビューとして扱う。
* `switch_character` / HUD refresh時に、HUD Actions / MicroGoal / affordance gating の前提がactive actor視点へ切り替わる。
* 刑事のdiscoveryが愉快犯HUDに混ざらず、愉快犯のdiscoveryも刑事HUDに混ざらない。
* 提案候補は引き続きactor_id filter / read-onlyのまま。
* ActionPipeline接続、提案候補の実行化、RO / Recommended / Progressの本格RC別対応、HUD Action Synthesis本実装、GUI Action Compile本実装はまだ行っていない。

### Session 49-D: HUD_DEMO legibility pass

* 60秒デモ撮影用にHUD_DEMOの文字サイズと表示ラベルを調整した。
* HUD_DEMOではDirectorMode / ActorMode / MicroGoal / Actions / 提案候補を14ptで表示し、Director HUDを700x600へ広げて余白と折り返し幅を調整する。
* 「AI提案」はAction Proposal / advisoryを含む内部実装名として維持し、HUD_DEMO表示のみ「提案候補」とする。
* 通常HUD / DEBUG HUDの既存表記と表示モード優先順位、ActorMode変更、RC別MicroGoal / Actions、actor_idフィルタ、read-only動作は維持する。

### Session 49-B: 60秒デモ前のMicroGoal/Actions整合ポリッシュ

* RC別MicroGoalに `action_id` を保存し、旧saveはtext / modeから後方互換で補完する。
* active actor + ActorMode + discovery gating適用後のHUD Actionsに対応Actionが存在する場合だけ現在MicroGoalを表示する。
* 未解放・条件未達の候補は削除せず、現在選べない場合は `MicroGoal(<actor>): 未設定` と表示する。
* switch_character / ActorMode変更 / save-load後も同じ判定を行い、AI提案HUDのactor_idフィルタ/read-onlyは維持する。
* TPOコンテンツ縦切り、RC別location/discovery、ROのRC別実装は後続タスク。

### Session 49: RC別MicroGoal

* 60秒YouTubeデモの優先実装として、HUD MicroGoalをactive actor + ActorModeで切り替える。
* `director_world["actor_micro_goals"]` にRCごとのtext / mode / baseline / recent IDsを保存し、刑事と愉快犯が互いのMicroGoalを上書きしない。
* active actor不明時は既存のグローバルMicroGoal、ActorMode未設定時は `Director.mode` にフォールバックする。
* switch_character、ActorMode変更、save/load後もactive actor由来のMicroGoal表示を維持する。
* AI提案HUDのactor_idフィルタ/read-onlyは維持。TPOコンテンツ縦切りとROのRC別実装は後続タスク。

### Session 48-C: ActorMode HUD verification

* Director HUDで `DirectorMode` と `ActorMode(active actor)` を別表示する。
* `DirectorMode` dropdownは世界全体modeを変更し、MicroGoal / Recommended / AI stepに使う。
* `ActorMode` はactive actorのHUD Actions生成に使い、`HUD_DEBUG=1` のときだけdropdownから変更できる。
* ActorMode変更時は `director_world["actor_modes"][active_actor.name]` を更新し、HUD cache rev更新後にActionsを再描画する。
* actor_modes未設定actorは従来通り `Director.mode` へフォールバックする。
* RC別MicroGoalの本格実装は後続タスクのまま。

### Session 48: ActorMode by actor_id

* `Director.mode` は世界全体・演出焦点・MicroGoal/Recommended/AI step の DirectorMode として維持する。
* RCごとの現在行動方針は `director_world["actor_modes"]` に保存し、packの `world_defaults.actor_modes` から初期化する。
* HUD Actions生成時だけ `active_char.name` のActorModeを優先し、未設定・未知actorは `Director.mode` へフォールバックする。
* mode dropdownは引き続きグローバル `Director.mode` を操作する。active actorのActorMode編集UIは後続タスクとする。
* RC別MicroGoalとTPOコンテンツ縦切りは後続タスクとして残す。

### Session 47-B: 愉快犯用の基本HUDアクション

* `cop_trickster` の愉快犯FLEEに、逃走・攪乱・潜伏・観察系の基本アクション5件を追加。
* `plant_false_trace` は demo_seed と同じcanonical IDを使用するが、AI提案HUDは引き続きread-onlyで、採用・実行導線には接続していない。
* RC別MicroGoalの本格設計は未着手。現状はactor別HUD Actionsの元になるmode割当を最小構成で利用している。

### Session 45 完了: actor_id付き AI提案HUD / Demo Seed

* 2026-06-18: Session 45: Action Proposal advisory pipeline に `actor_id` を通し、AI提案HUDを current active_char に応じて出し分けられるようにした。

  * proposal → shadow record → advisory item → display item → provider → HUDCallbacks まで `actor_id` を伝播。
  * HUDCallbacks は `game_state["active_char"].name` を provider へ渡し、現在操作中RC向けのAI提案だけを表示する。
  * `src/action_proposal/demo_seed.py` を追加し、刑事向け・愉快犯向けのDemo Proposalを標準shadow logへ生成できるようにした。
  * demo_seed は冪等化済み。同一 `actor_id + proposal_id` の既知seed proposalは重複追加せず、既存重複も1件に正規化する。
  * HUD確認済み:

    * 操作RC = 刑事 → 「証言時刻を照合する」のみ表示
    * 操作RC = 愉快犯 → 「偽の痕跡を残す」のみ表示
  * AI提案は引き続き read-only 表示。ActionPipeline / action_registry / Actions listbox には未接続。



* ✅ 動くもの:

  * `python -m src.simulation` で起動し、HUDから選択→ActionPipeline経由で既存アクションを実行できる
  * 初期stateが `cop_trickster` パック準拠（刑事/愉快犯・ロケーション・関係性タグ）で立ち上がる
  * **Action Proposal DSL v0.1**: A-F validator / Shadow / Advisory / Feed / Provider / HUD read-only表示 まで実装済み

    * A: Syntax
    * B: Uniqueness
    * C: Requirements
    * D: Effects
    * E: Safety
    * F: Narrative
    * `ValidationReport` contract 固定済み
    * `reason_codes` / `to_dict()` 実装済み
    * Shadow log: `jobs/%Y%m%d_quick/action_proposal_shadow.jsonl`
    * `python -m src.action_proposal.demo_seed` で、刑事/愉快犯向け actor_id 付きPASS proposalを標準shadow logへ生成できる
    * HUDに「AI提案」欄を表示できる
    * ただし、現時点では表示のみ。クリック不可・実行不可・Actions listboxには混ぜない

* ⚠️ いまの課題:

  * HUDのAI提案欄は read-only 表示まで。提案をプレイヤーが採用・実行する導線は未実装
  * shadow log はデモseed経由で作れる段階。ゲーム本体から自然に proposal を生成する導線は未実装
  * `jobs/%Y%m%d_quick/action_proposal_shadow.jsonl` はプレイセッション監査ログとして扱う必要が出てきた
  * requirements の値検証や `RequirementsChecker` 連携は未実施
  * effects の world state 適用や `action_registry` 連携は未実施
  * ROがRC_AIの行動選択に影響を与える仕組み（policy_patch）は未実装
  * `pytest -q` はall green。

* 🎯 今やっている目的:

  * Action Proposal DSL v0.1 を、実行系へ直結させる前に「提案→検問→ログ→表示」まで安全に通す
  * 次は、HUDに見えているAI提案を、どうやって自然に生成するか、またはプレイヤーがどう採用するかを段階的に設計する

## 3. 過去の変更メモ（2026年6月）
* 2026-06-30: Session51-B: GUI直接行動のsame-location gatingを実装。talk/combat系は有効target + same-locationが必要になり、self-targetや別location targetでは表示・実行されない。`action_layer` / `interaction_scope` の最小メタデータも追加。
* 2026-06-29: Session50: RC別location/discoveryを実装。active actorごとに現在地と発見を保持し、HUD refresh時にlegacy互換の `current_location` / `affordances.discoveries` へ同期する。HUD_DEBUGで刑事/愉快犯の発見が混ざらないことを確認。
* 2026-06-21: Session 49-C: 60秒デモ撮影用に `HUD_DEMO=1` を追加。RO / Recommended / ProgressはデモHUDから隠し、ActorMode / location / discovery操作は残す。`HUD_DEBUG=1` は開発用フルHUD、両方無効なら通常HUD。

## 4. 次にやること

現在の優先タスクは第2節のSession62-B-3。以下は以前の検討メモとして残す。

### 過去の候補

1. Session56: rc_ai.py advisory v0 を検討する。
2. RCContextBundleを入力に、認識・葛藤・desired_intent・preferred_action候補をread-onlyで出す。
3. RC_AI出力は自動実行せず、必ず既存gateで検証する方針を維持する。
4. move_to_locationがログに記録されない問題を別途 Session53-A-Fix-3 として調査する。

## 5. ブロッカー（止まってる理由があれば）
以下は過去の記録。実通信の停止理由と確認方法は[運用手順](LLM_BUDGET.md)を参照。

* 既知課題: 愉快犯側で刑事と同じlocationにいても、有効な `actor_targets["愉快犯"] = "刑事"` が未設定ならtalk/combat系は出ない。これは安全側の挙動であり、actor別target導入時に整理する。

## 6. 参考（読む順番）
1. `CLAUDE.md`（前提とルール）
2. `docs/STATE.md`（このファイル）
3. `docs/LOGBOOK.md`（日誌・気づき）
4. 主要ファイル:
   - `src/simulation.py`
   - `src/game_context.py`
   - `src/ui/action_pipeline.py`
   - `src/ui/hud_callbacks.py`
   - `src/director/director.py`
   - `src/affordance_bridge.py`
   - `src/action_proposal/validator.py`

## 7. 作業ブランチ / バックアップ

### ブランチ方針

- `main`
  - Prototype Demo #1 公開時点を保持する安定ブランチ。
  - `demo-001` タグあり。
  - YouTubeデモ公開直後のため、しばらく直接更新しない。

- `staging/*` または `integration/*`
  - Demo #1 以降の開発成果を一時統合するブランチ。
  - Session50以降の実装は、まずここへ集約してからmain mergeを判断する。
  - Session50当時の作業ブランチは `staging/session50-actor-view`。

- `feature/*`
  - 個別実装用ブランチ。
  - 完了・統合済み・不要になったものは、削除候補として棚卸しする。
  - 削除は人間が確認してから行う。

### バックアップ方針

- 大きな節目ではGitHub pushに加え、zipをGoogle Driveへ退避する。
- 公開デモ、重要設計、main更新前後では、タグまたはブランチ名で復帰地点を明示する。
- 破壊的なブランチ削除は、削除候補メモを作ったあと、人間確認を挟んでから行う。
