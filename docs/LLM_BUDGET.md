# 証人会話の通信と内部予算（62-B-2a）

通常起動はローカルスタブ。◆は灰色で、台帳やSDKを開かずに証人Aとの会話を続けられる。
模擬通信時のみ表示に「Mock」が付く。青は処理中、緑は成功、黄は通信失敗または課金額不明、赤は予算上限または安全停止。警告は画面表示専用で、ゲームの会話記録には含めない。

## 設定と要求

`llm_budget_config.yml` はJSON互換YAML。旧Guardは全モードで従来の拒否を維持する。通常起動では強制スタブ、CI、マスターOFFを優先し、その他の設定でも未配線の実送信は停止する。設定を書き換えるだけで通信が始まるモードは2aにはない。

主体は `Player / HUD_AUTO / RC_AI / RO`、目的は `dialogue / memory_belief / action_selection / narrative`。すべて初期OFF。現時点で模擬送信を検証できる入口は、人間が操作する刑事の有効な会話入力だけ。起点Actionは `start_dialogue`、話者は `witness_a`、聞き手は刑事。HUDの自動実行や背景RCの旧ログ表示を通信権限に使わない。

以下は**一時テスト設定**の `matrix.Player.dialogue` の例。

```json
{"enabled": true, "include_actors": ["刑事"], "exclude_actors": ["愉快犯"], "include_actions": ["start_dialogue"], "exclude_actions": []}
```

上位OFF、未実装入口、設定不正は拒否。include省略は追加絞り込みなし、空リストは許可0件。excludeが一致すれば拒否する。2aで登録したactorは刑事・愉快犯、通信起点Actionはstart_dialogue。新しい利用機能が必要になった時に登録を増やす。

## 金額と保存

`limits_yen` は円単位。1回50円、起動200円、JST日240円、JST月1,000円、明示する初回チャージの予定額1,000円。初期化直後の残高は0円。
単価は100万トークンあたりUSD。モデル、Standard料金区分、価格表版・期限、円換算、費用係数、安全余裕、推論設定、入出力上限を設定に持つ。同梱の単価・為替はMock検証用。実際に使用する価格表・為替・入力上限は2bで再確認する。

送信前には、確定＋予約が各枠に収まり、累積残高が足りることを一括確認する。入力は通常・読取・書込の最高単価、出力は最大出力（推論込み）。精算は保存済みの予約時価格を使い、入力を通常・読取・書込に分け、出力合計を一度だけ計上する。1円＝1,000,000 microyen。Decimalで計算し、最終額は細分円単位で切り上げる。

正本は `%LOCALAPPDATA%\hybrid_gm_ai\llm\llm_budget_ledger.yml`。台帳ID・世代・ダイジェストを照合する別ファイルと、置換しないロックファイルを同じディレクトリに置く。ロック中に台帳を再読・検証し、一時ファイルをflush・fsync・closeして同一ディレクトリ内で置換する。台帳と照合情報の両方が一致するまで送らない。通信中は一件の送信を示す別ロックだけを保持する。

日付は現実のUTC記録からJST（UTC+09:00）に変換。完了が翌月でも予約月に計上する。毎分の回数は予約時刻で共通集計する。受理した一発言につき一要求。同じ要求IDを再送せず、処理中の追加質問は画面で知らせる。応答待ちも背景RCのゲーム内10分予算が働く。

## CLI

リポジトリ直下で実行する。本番のinitとchargeはユーザーが明示した場合のみ行う。

```powershell
$py = '.\.venv\Scripts\python.exe'
$trial = Join-Path $env:TEMP ("gm-ai-budget-" + [guid]::NewGuid())
& $py -m scripts.llm_budget --sandbox $trial init
& $py -m scripts.llm_budget --sandbox $trial charge --id test-001 --initial
& $py -m scripts.llm_budget --sandbox $trial status
& $py -m scripts.llm_budget --sandbox $trial pending
```

実運用では `--sandbox $trial` を外す。initは既存台帳を上書きしない。chargeは同じID・同じ額なら再加算せず、同じID・異なる額は拒否する。statusは読取専用。`summary_yen` で円建てサマリー、`launches` で各ゲーム起動の消費と予約、`requests` で要求別の情報を確認できる。CLI自身にも起動IDがあるため、ゲーム起動の金額はlaunchesで見る。

### 未精算・安全停止

- 通信の成否と課金の確定は独立している。タイムアウト、処理されたか不明、usageなしでは予約を保持する。既定の `unknown_cost_policy: "block"` で次の通信を止める。
- `reserve_and_continue` では、失敗を正常に記録できた `unknown` の額を保持したまま、残りの五条件を満たす次の要求を許可する。`reserved` が残るクラッシュ・精算書込み失敗は、処理段階が分からないため、この設定でも明示解決が必要。
- pendingで要求IDを確認する。送信中の解決はロックで拒否する。提供元利用記録で確認できた内部換算額なら `resolve <要求ID> --verified-yen 0.45`。確認できなければ `resolve <要求ID> --full-reserve` で予約全額を内部消費とし、その区別を履歴に残す。単なるフラグ削除や自動解放は行わない。
- モデル・料金区分不一致、予約超過、矛盾する重複精算、時計の逆行は台帳全体の安全停止。チャージ、未精算解決、方針変更で解除しない。台帳・照合情報の欠落、世代不一致、破損も停止する。残高の再生成や古いコピーへの自動復旧は行わない。
- 台帳と照合情報を一緒に削除・巻き戻した場合の検出、別PC・別ユーザー・他アプリの課金、電源断やストレージ故障時の完全保証は範囲外。内部チャージは提供元への入金とは独立した操作。

## 2bの初回実送信前

ユーザーの許可を得たプロジェクトで使うモデル・料金tier・対応SDKを確認し、実プロンプト全体に対する入力上限、価格表の有効期限、円換算・費用係数、出力上限、再試行禁止を確定する。実送信するアダプターは2bで初めて配線する。最初の一問で内部予約・usage精算と提供元の利用明細を照合する。証言からのMemory・Belief更新と、切替後の人物別Dialogue表示は後続工程。
