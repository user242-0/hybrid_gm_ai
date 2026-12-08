# 証人会話の通信と内部予算

[現在地](STATE.md)・[試験実績](LOGBOOK.md)と併せて使う。コマンドはWindows PowerShellでリポジトリ直下から実行する。台帳・設定の変更と実送信は本人が明示的に判断する。別セッションへは必要な集計値だけを共有し、キー、台帳ID、個別の要求ID、CLIの出力全文を貼らない。

**通常運用許可（`normal`）は台帳に残る。実通信は開発終了時に毎回OFFに戻す。** 再開時はまず第1〜3節を確認する。実通信が必要なときだけ第4節へ進む。すでに通常運用なら初期化、再チャージ、試験のやり直しは不要。

## 1. 従来のスタブ起動

ゲームを閉じて `config.yml` の `llm.mode` が `off`、`llm_budget_config.yml` の `matrix.Player.dialogue.enabled` が `false`、`llm_live.yml` の `confirmed_version` が `null` であることを確認する。**起動前に保存先を確認する。** 既存世界なら第2節へ進む。新しい世界でも、以前の `datalab.job_dir` 指定や同日分のJobが残っていると、Saveで既存世界を上書きし得る。新規プレイは未使用のJob名を指定する。

```powershell
Set-Location E:\hybrid_gm_ai
.\.venv\Scripts\Activate.ps1
$env:PYTHONPATH = ".;.\src"
python -m src.simulation
```

この設定ではローカルスタブで動く。◆は灰色で、台帳やSDKを開かずに証人Aとの会話を続けられる。
模擬通信時のみ表示に「Mock」が付く。青は処理中、緑は成功、黄は通信失敗または課金額不明、赤は予算上限または安全停止。警告は画面表示専用で、ゲームの会話記録には含めない。

新しい世界で試す場合は、刑事を警察署_控室へ。HUDでActorModeをWITNESSにし、`camera_skew_noticed` をInject。「聞き込みを始める」「聞き込み先を一件選ぶ」を実行。GUIで「証人に話しかける」を番号で選ぶ。灰色の◆、メールの固定証言、背景の時間進行、`/end`、Save/Loadを確認する。

## 2. 日付をまたいで同じ世界に戻る

1. ゲームを終了し、保存済みJobを丸ごと別に保全する。原本を残すなら別名の作業コピーで続ける。バックアップ自体を保存先にしない。複数起動で同じJobを使わない。
2. `config.yml` の既存の `datalab` 内に `job_dir: "jobs/作業コピー名"` を指定する。実在するフォルダー名に置き換え、重複キーを作らない。リポジトリ直下で `Test-Path -LiteralPath '.\jobs\作業コピー名\director_world.yml' -PathType Leaf` が `True` になることを確認。起動引数によるJob選択は不要。
3. 上記の手順で起動し、**Director HUDにフォーカスして最初に L（Load）。復元確認前の S（Save）は禁止。** 指定しただけでは復元されない。ファイル欠落・読込失敗時は起動時などの現在の世界が残り得る。`[LOAD]` 表示だけで判断せず、以前のDialogue、世界時計、刑事の所在や聞き込みの進行を確認する。違えば保存せず終了し、パスと読込エラーを確認する。
4. 会話待ちは復元されない。条件を満たす刑事で「証人に話しかける」を選び直す。復元済みの進行を再注入する必要はない。続きの保存は同じHUDの **S**。同じJobの `director_world.yml` を上書きするため、エラーの有無・更新日時・保存内容も確認する。

`src/utility/config_loader.py` の `job_root_from_cfg()` は明示した `job_dir` を優先する。日付別に戻すときだけ指定を外して再起動する。通常の `job_dir_pattern: "jobs/%Y%m%d_quick"` はPCの現地日付で決まる。同日は同じ名前、翌日は別名になる。パターン未指定・無効時は最新Job探索などの代替処理がある。`src/simulation.py` はSave/Load時にもパスを求め、必要ならディレクトリを作る。起動時に出力先を保持する処理もあるため、深夜をまたぐ継続プレイは明示指定が安全。

HUDの `on_load()`（`src/ui/hud_callbacks.py`）で世界を差し替え、履歴を再表示する。次の実通信では `src/dialogue_context.py` の `_pairs()` と `build()` が、復元した `dialogue_history` から話者・聞き手・順序の合う同じ二人の確定済みの組を、新しい順に最大5往復選び、時系列順に質問へ添える。過去セッションも対象。入力枠に収まらない古い組は送らない。画面に残る他人物の履歴は入力元にならず、全文は世界側に残る。日付・プロセスの変更はこの選別に影響しない。スタブは話題別の固定応答を使う。Loadで予算や許可は戻らない。

## 3. 起動前後に読むもの

第1節の最初の3行で環境を準備する。次のCLIは外部送信しない。

```powershell
python -m scripts.llm_budget status
python -m scripts.llm_budget pending
python -m scripts.llm_budget quote
```

| 操作 | 読み方 |
| --- | --- |
| `status` | `summary_yen` の charged / settled / pending / available は円。`limits_yen` は各上限。ゲーム起動別は `launches` を見る。CLI自身も別の起動IDを持つ。`requests` は個別記録。 |
| `pending` | `reserved` と `unknown` の一覧。該当なしは `{}`。statusとともに台帳の作成・修復は行わない。 |
| `quote` | 台帳を開かず本番設定の形式、確認版、期限、計測有効などを検査し `maximum_yen` を表示する。未確認・期限切れなら拒否が正常。認証・実料金・許可・残高まで検証する機能はない。 |

`trial.stage` が段階、`trial.used` と `trial.remaining` は直近の許可枠の消費数と残数。`trial_stop` は未許可・使い切りを示す。`stop` は予算・未精算・安全停止などを示す。両方が `null` でも次の予約額が各枠に収まるかは別途判定される。`generation` は台帳全体の更新世代で、予約・精算・許可等の更新ごとに進む。試験の進め方は第7節を参照。

## 4. 本人が実通信を使うときだけ

### 料金とプロジェクトを確認する

1. OpenAIのGM-AI専用プロジェクトでSolの利用権限、支出制限、自動チャージOFFを確認。専用のRestrictedプロジェクトキーを使う。未発行の場合のみ本人が作る。Responsesの入力計測・生成に必要な権限だけを許可する。キーはチャット、会話欄、設定、Git、コマンド本文に貼らない。
2. ゲームを閉じ、マスターOFFのまま、リポジトリ直下の `llm_live.yml` を確認する。変更前に `confirmed_version` を `null` に戻す。`llm_budget_config.yml` と `llm_live.yml` はJSON互換YAML。二重引用符、数値と文字列、真偽値、キーの一意性を守る。
3. [モデル](https://developers.openai.com/api/docs/models/gpt-6.2-sol)、[Standard料金](https://developers.openai.com/api/docs/pricing)、[キャッシュ条件](https://developers.openai.com/api/docs/guides/prompt-caching)、[税](https://help.openai.com/ja-jp/articles/10242647-the-japanese-consumption-tax-on-your-openai-invoices)、購入明細、データ保持条件を再確認する。現実装は `gpt-6.2-sol`、短い入力・通常地域、tier `default` を想定。`pricing.rates` 内のモデル別の input / cached / written / output は通常入力・読取・30分書込・出力のUSD単価（100万トークン当たり）。同じ `pricing` 配下の `yen_per_usd`、`cost_factor`（税・手数料の二重算入に注意）、`margin`（予約余裕）も含めて文字列で更新する。12時間書込など未対応の条件や不明点があればOFFを維持する。
4. `source` は上記Standard料金のURL。`checked_on` に実際の確認日（YYYY-MM-DD）、`pricing.version` に `live-` とその日付を連結した文字列、`pricing.valid_until` に確認日から7日以内の期限を設定する。JSTで確認日から期限当日まで有効。期限の延長だけで済ませない。本人が全条件を確認したときだけ `confirmed_version` を `pricing.version` と同じ文字列にする。これは本人の確認印で、実際の料金・換算条件の正しさは自動検証されない。
5. 第3節のコマンドを再実行する。見積額・余力・停止理由・未精算・段階を確認し、異常なら先に第6節で対処する。`normal` なら以下の起動へ進む。試験段階は第7節に従う。

### 対象を限定して起動する

旧Guardは全モードで拒否する。新Gatewayも強制スタブ、CI、マスターOFFを優先する。実通信には有効なGUI会話、明示許可、本番価格の確認、専用認証、永続予約がすべて必要。OFFからの変更はゲームを閉じて行う。起動時のマスター設定に加え、計測・生成の各送信前に最新設定、予約、セッションの有効性を再確認する。

主体は `Player / HUD_AUTO / RC_AI / RO`、目的は `dialogue / memory_belief / action_selection / narrative`。すべて初期OFF。実通信の入口は刑事がGUIの `start_dialogue` 候補を選んだ後の入力だけ。話者は `witness_a`、聞き手は刑事。HUD Auto、背景RC、RO、他目的は引き続き拒否する。

`llm_budget_config.yml` の既存 `matrix.Player.dialogue` だけを次の範囲で有効にする。他セルはOFFを維持する。

```json
{"enabled": true, "include_actors": ["刑事"], "exclude_actors": ["愉快犯"], "include_actions": ["start_dialogue"], "exclude_actions": []}
```

上位OFF、未実装入口、設定不正は拒否。include省略は追加絞り込みなし、空リストは許可0件。excludeが一致すれば拒否する。上のJSONは該当セルだけの例。既存の刑事・`start_dialogue` の限定を残し、通常は `enabled` だけを変更すればよい。

最後に `config.yml` の既存 `llm.mode` を `dialogue_only` にする。`llm.rate_limit.calls_per_turn` は1、`calls_per_minute` は正整数で実効上限は6。元のブロック形式と字下げを維持する。`GM_USE_STUB=1` やCIでは実通信できない。テストの遮断は解除しない。

第1節と同じPowerShell環境で、専用プロジェクトIDとキーを一時的に渡す。キーは非表示入力でも実行中のプロセス環境では平文になる。不要な子プロセスを起動せず、`setx` や `.env` への保存は避ける。

```powershell
$secret = $null
try {
    $env:GM_AI_OPENAI_PROJECT = Read-Host 'GM-AI project ID (proj_...)'
    $secret = Read-Host 'GM-AI dedicated project key' -AsSecureString
    $env:GM_AI_OPENAI_API_KEY = [Net.NetworkCredential]::new('', $secret).Password
    python -m src.simulation
} finally {
    Remove-Item Env:GM_AI_OPENAI_API_KEY, Env:GM_AI_OPENAI_PROJECT -ErrorAction SilentlyContinue
    if ($secret) { $secret.Dispose() }
}
```

SDKの接続先は `https://api.openai.com/v1` に固定。環境プロキシの自動利用、リダイレクト、再試行は行わない。専用キー欠落時も `OPENAI_KEY` や `OPENAI_API_KEY` で代用しない。漏えいの疑いがあれば提供元で失効させる。`OPENAI_CUSTOM_HEADERS`、`OPENAI_LOG`、SDKのデバッグ出力が有効なら実通信を見送る。通信できなくても会話はスタブで続けられる。

実通信のために起動し直した場合も、既存世界なら**発言・Saveの前に毎回HUDでLを押し、復元を確認する**。GUIで証人Aとの会話を開き、有効な質問を送った時点で通信の判定が始まる。

[入力計測](https://developers.openai.com/api/docs/guides/token-counting)は[無料](https://help.openai.com/en/articles/4936856-understanding-and-counting-tokens)だが本文を送信する。OpenAI Adapterだけで、同じ固定入力を計測・生成の順に最大各1回送る。本番には `llm_live.yml` の `"measure_input": true` が必要。計測OFFでは保証済みの代替手段がなく、本番を停止する。文脈のローカル整理は概算。上限超過なら同一発言で再計測せずスタブに戻る。

生成は低負荷推論（`low`）、入力最大4,000、出力最大1,024（推論込み）、ツールなし、`store=false`、履歴を毎回明示、暗黙の切り詰めなし。明示的なキャッシュ書込位置は指定しない。

日付は現実のUTC記録からJST（UTC+09:00）に変換。完了が翌月でも予約月に計上する。計測と生成の間に日が変われば生成を止める。一発言につき論理要求1件。同じ台帳を使う全プロセスで同時1件、計測と生成を合わせて毎分最大6回（設定が低ければその値）。予約時に2回分の空きが必要。送信直前に回数を記録し、完了から60秒間は両方を数えるため、実送信数より保守的になることがある。自動再送なし。応答待ちも背景RCのゲーム内10分予算が働く。

## 5. 明細を照合し、OFFに戻して終了する

1. 追加質問を止め、可能なら処理完了を待つ。`/end` で終了し、復元を確認した作業JobへHUDのSで確定済み会話を保存する。`q`、`quit` または `exit` で終了してバックアップを分ける。途中のLoadや会話終了で失効した返答も、発生した費用は独立して精算する。
2. `llm.mode` を `off`、`matrix.Player.dialogue.enabled` を `false`、`confirmed_version` を `null` に戻す。中断などで上の `finally` による削除が不確かな場合は、ゲームを起動した同じPowerShellで次を実行し、不要なシェルを閉じる。親の環境を消しても起動済みの子には反映されない。

```powershell
Remove-Item Env:GM_AI_OPENAI_API_KEY, Env:GM_AI_OPENAI_PROJECT -ErrorAction SilentlyContinue
```

3. `status` と `pending` を読み直す。`requests` で予約日時、`http`（到達の証明にはならない送信直前記録）、`measured`、`reserved`、結果のモデル・tier・usage、`state`、`amount` を確認する。[Usage](https://platform.openai.com/usage)で専用プロジェクト・モデル・期間を絞り、UTCとJSTを合わせて有料生成数、入力・出力、費用を照合する。反映遅延や画面の丸めがある。確認のために再送しない。
4. 要求ごとの `quote` に残る予約時単価を使う。通常入力は入力合計から読取と書込を引く。区分別トークン数に単価を掛け、出力を一度だけ加算し、100万で割ったUSDを提供元と比較する。内部精算はこのUSDに予約時の円換算と費用係数を掛け、要求単位で0.000001円に切り上げて合計する。予約余裕は精算に掛けない。`reserved` と `amount` は100万で割ると円。差が説明できなければOFFを維持する。
5. 次回用にJobの作業先とバックアップを区別して控える。共有・コミット前にOFF設定と秘密情報の不在を確認する。再開時は現行ファイル・台帳を読み直す。許可は環境変数を消しても残る。

## 6. 異常時は追加送信を止める

緊急時は照合や保存を待たず入力を止め、まずマスターをOFFに戻す。`/end`、終了、第5節の後片付けを行う。送信済みの処理や費用は取り消せない。灰色のスタブで再開できる。警告や返答の見た目だけで課金を判断しない。

| 状態 | 対処 |
| --- | --- |
| `trial_exhausted` / `not_authorized` | 試験枠の状態。本人の判断までスタブを使う。 |
| 頻度・上限・期限で拒否 | 連打せず条件を確認。予算の日月枠はJST、価格更新は第4節、上限確認は第8節へ。 |
| `in_flight` | 他プロセスも含めて処理完了を待ち再確認。送信中は手動解決できない。 |
| `interrupted_reservation` / `unknown_cost` | 異常終了、タイムアウト、usage欠落など。予約は保持される。提供元で確認し、下記のどちらか一方だけを選ぶ。 |
| モデル・料金・計測値の不一致、予約超過、矛盾する精算、時計逆行、書込失敗・破損 | OFFのまま時計、明細、台帳一式を保全して調査。永続的な安全停止をチャージや手動精算で解除できない。直接編集、再初期化、古い台帳への差し戻しは禁止。 |

本番は `unknown_cost_policy: "block"` が必須。未精算があれば次の実通信は止まる。`reserve_and_continue` はオフライン検証用。無料計測だけで有料生成の未送信が確定した場合は `cancelled`（0円）になり得る。失効・クラッシュだけを根拠に返金しない。失敗しても消費済みの試験枠は戻らない。

**提供元で金額を確認できた場合**は、第5節の計算による内部円額を入力する。小数6桁以内。0円は未課金を確認できた場合に限る。

```powershell
$rid = Read-Host 'pending の対象 request_id'
$verified = Read-Host '確認した内部換算額（円）'
python -m scripts.llm_budget resolve $rid --verified-yen $verified
```

**確認できず予約全額を内部消費として引き受ける場合**は次を選べる。提供元の請求額は引き続き不明。判断を保留してOFFのままでもよい。

```powershell
$rid = Read-Host 'pending の対象 request_id'
python -m scripts.llm_budget resolve $rid --full-reserve
```

手動解決は `resolved` と方法が残る。再度 `status` と `pending` を確認する。停止が残れば通信は再開しない。

## 7. 初回・限定試験の許可（通常運用に移行済みなら不要）

各段階でゲームを閉じ、OFFで台帳を確認する。以下のコマンドは**段階ごとに一つだけ**使う。許可操作自体は台帳だけを更新する。

### 未許可から初回へ

`trial.stage=disabled` のときだけ初回の1問答を許可する。

```powershell
python -m scripts.llm_budget authorize first
```

第4節の手順で起動し、証人Aに「お時間をいただいてありがとうございます。事件当日のことを、覚えている範囲で話していただけますか？」など一問だけ送る。追加送信せず第5節の手順で終了し、発言・通信記録・精算・提供元明細を本人が照合する。

### 初回を確認して限定試験へ

`--reviewed-generation` は本人が内容を確認した最新 `status.generation` を渡す。台帳がその後に変化していれば拒否される。番号を固定・自動転記せず、変わっていたら再確認する。以降の許可には直前枠の消化、未精算なし、台帳の安全停止なし、世代一致が必要。次段階へ進むには直前枠で最低1件の自動精算（`settled`）も必要。会話の品質や明細照合まではCLIで判定しない。

追加3〜5問答から選ぶ。例は3問。4または5に変更できる。

```powershell
$reviewed = Read-Host 'Reviewed generation after first trial'
python -m scripts.llm_budget authorize limited --count 3 --reviewed-generation $reviewed
```

第4節の手順で再開し、会話の連続性や知識の逸脱も観察する。残数0でスタブに戻る。第5節の手順で終了し全件を照合する。同段階を再試験するときも使い切り後の明示操作に限る。初回の再発行は `authorize first --reviewed-generation $reviewed`、限定の再発行は上記と同じ形式で、それぞれ確認し直した世代を指定する。

### 限定試験を確認して通常運用へ

本人が継続を認めたときだけ実行する。

```powershell
$reviewed = Read-Host 'Reviewed generation after limited trial'
python -m scripts.llm_budget authorize normal --reviewed-generation $reviewed
```

`trial.stage=normal`、`remaining=null` を確認する。試験回数の制限だけが外れる。対象・許可設定、料金確認、全予算枠、頻度、同時1件、未精算停止は継続する。自動移行や降格コマンドはない。停止は第5節のOFF操作で行う。

v1台帳はそのまま読める。初回許可時に既存残高・履歴・IDを保ってv2へ移る。旧版はv2を読めない。`grants` と各要求の `grant` から残数を求める。試験許可は入力計測前の永続予約と一緒に消費する。通信失敗・再接触・再起動・Loadで復活しない。

## 8. 内部予算と台帳の管理

正本は `%LOCALAPPDATA%\hybrid_gm_ai\llm\llm_budget_ledger.yml`。台帳ID・世代・ダイジェストを照合する別ファイルと、置換しないロックファイルを同じディレクトリに置く。ロック中に台帳を再読・検証し、一時ファイルをflush・fsync・closeして同一ディレクトリ内で置換する。台帳と照合情報の両方が一致するまで送らない。通信中は一件の送信を示す別ロックだけを保持する。

内部チャージは提供元の入金や実請求を制御しない。利用可能額は累積チャージから確定額と未精算予約を引いた額。日付変更、起動、Save/Load、Git操作ではチャージされない。起動枠はプロセスごと、日・月の精算は完了日が変わっても予約日基準。同じWindowsユーザーの台帳を共有する。台帳と照合情報をまとめて削除・巻き戻した場合の検出、電源断・媒体故障、別PC・別ユーザー・他アプリを含む提供元の請求総額保証は範囲外。

送信前には、確定＋予約が各枠に収まり、累積残高が足りることを一括確認する。入力は通常・読取・書込の最高単価、出力は最大出力（推論込み）。精算は保存済みの予約時価格を使い、入力を通常・読取・書込に分け、出力合計を一度だけ計上する。円換算と費用係数は予約・精算の両方に掛ける。予約にだけ安全余裕も掛ける。1円＝1,000,000 microyen。Decimalで計算し、最終額は細分円単位で切り上げる。

### 上限だけを変える

ゲームをすべて閉じてOFFにし、`llm_budget_config.yml` の `limits_yen` の該当項目を非負の整数円で変更する。`request`（1要求）、`launch`（1起動）、`day`（日）、`month`（月）の初期設定は順に50、200、240、1,000円。`initial_charge` は明示操作で使う予定額。変更だけで残高は増えない。`status` の `limits_yen` と残高を確認して再起動する。共通設定内の `pricing` と `request` はMock用。実通信の料金は第4節で管理する。

### 内部利用許可額を明示的に追加する

提供元への入金は別管理。初めて使う環境で過去に台帳がなかったと確認できるときだけ `python -m scripts.llm_budget init` で残高0から作る。既存環境で見つからないときは停止し、ユーザー・保存先・照合情報を調べる。

本人が追加を決めたとき、`status` で追加前の値を確認する。新しいチャージごとに一度だけIDを作る。先に次の2行を実行し、IDを手元に控える。

```powershell
$chargeId = [guid]::NewGuid().ToString('N')
$chargeId
```

追加方法を一つ選ぶ。設定の予定額を使うときは次のブロックを飛ばし、`python -m scripts.llm_budget charge --id $chargeId --initial` を一度だけ実行する。任意額なら金額も控えて次を実行する。

```powershell
$yen = Read-Host '今回追加する内部予算（正の円額、小数6桁以内）'
python -m scripts.llm_budget charge --id $chargeId --yen $yen
python -m scripts.llm_budget status
```

両方は実行しない。別IDなら毎回加算される。結果不明ならまず `status` を確認し、再実行には元のIDと同額を使う。新しいIDを生成し直さない。同ID・同額は再加算せず、異額は拒否する。

### 開発用の隔離例

以下はTEMP内の専用台帳のみを使う。開発時はすべての台帳操作でサブコマンドの前の `--sandbox $trial` を省略しない。ゲーム本体の保存先は切り替わらないので、実通信はOFFのままにする。

```powershell
$py = '.\.venv\Scripts\python.exe'
$trial = Join-Path $env:TEMP ("gm-ai-budget-" + [guid]::NewGuid())
& $py -m scripts.llm_budget --sandbox $trial init
& $py -m scripts.llm_budget --sandbox $trial charge --id test-001 --initial
& $py -m scripts.llm_budget --sandbox $trial status
& $py -m scripts.llm_budget --sandbox $trial pending
```

## 実装を再確認する場所

- `scripts/llm_budget.py` がCLI。`src/utility/llm_budget.py` が台帳と段階移行、`llm_policy.py` が料金検証・計算、`llm_gateway.py` が送信前確認、`llm_adapters.py` が専用認証・計測・生成を担当する。
- `src/dialogue_service.py` が返答を確定する。パックの情報は `known_by` で絞る。返答の `reply_origin` は stub / mock / openai。古い記録で欠落していれば不明。生成時の `request_id` はローカルで照合に使える。自由応答に固定証言IDは自動付与されず、発言だけで世界の真実や刑事のMemory・Beliefは更新されない。
