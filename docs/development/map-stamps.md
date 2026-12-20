# Pop Spire Stamps：マップ上のスタンプ（設計・調査・制約・戻し方）

[使い方](../usage/map-stamps.md) / [検証記録とデモ](../validation/map-stamps/README.md) / [図柄の設計記録](../design/map-stamps/README.md) / Issue [#68](https://github.com/Motoki0705/slay_the_spire_2_mods/issues/68)

マップを開いた状態でAltを押している間だけ、カーソル位置を中心に６分割のホイールが出る。マウスを動かすと「重心」（ノブ）がばねのように追従し、ノブのある区画が光る。Altを離した時点のマウス方向の区画が確定し、Altを押した位置へスタンプを描く。描画は**ゲーム本来のマップ描画**なので、MODを入れていない協力プレイの相手にも自分のプレイヤー色の線として届く。

Pop Spire Women（`PopSpireWomen`）とは独立した別MOD（id `PopSpireStamps`、表示名 "Pop Spire Stamps"、`res://PopSpireStamps/`）。PCKのみ、DLL/C#なし。

## 対象のゲーム版

**v0.115.0 / commit 5b7e59a8（2026-12-10）、MegaDot 4.5.1-m.14。** 調査時点でインストール済みのゲームはv0.107.1から更新されていた。Pop Spire Womenのpin（`tools/pck_mod/game-version.json`、v0.107.1）とは別に、[`map_stamps/tools/game-version.json`](../../map_stamps/tools/game-version.json) で次をpinする。

| ファイル | SHA-256 |
| --- | --- |
| release_info.json | `6f51c48d…f08cf9` |
| SlayTheSpire2.exe | `8602c26b…62be231` |
| SlayTheSpire2.pck | `ece1c4fc…2d6b8c` |
| data_sts2_windows_x86_64/sts2.dll | `395dc110…bbf0` |
| PCK内 `scenes/screens/map/map_screen.tscn` | `ed507504…38fb71` |

版が変われば `build` は止まる。更新後は互換性（下の「依存しているゲーム内部」）を見直してからpinを更新する。

## 方式の決定

### 描画：ゲーム本来の `NMapDrawings` をGDScriptから使う

調査はゲームDLLのIL（dnfile/dncilでメタデータとILを読むだけ。実行・改変なし）と、隔離コピーでの実行時プローブで行った。

- マップの線は `TheMap/Drawings`（`NMapDrawings`、1920×3240）がプレイヤーごとに持つ半解像度SubViewport内の `Line2D`。色は `player.Character.MapDrawingColor`、幅は半解像度で4（画面上で約8px）。
- GDScriptから呼べる（Godotへ公開された）メソッド：`UpdateCurrentLinePositionLocal(Vector2)`、`StopLineLocal()`、`SetDrawingModeLocal(int)`、`GetLocalDrawingMode(bool)`、`IsLocalDrawing()`、`ClearDrawnLinesLocal()` ほか。
- **線を始める `BeginLineLocal(Vector2, DrawingMode?)` は公開されていない**（nullable引数がVariant非互換）。代わりに、ゲーム自身のマウス描画入力 `NMouseModeMapDrawingInput` をツリー外で生成し（`load(".../NMouseModeMapDrawingInput.cs").new()`）、`_drawings` を設定して、公開メソッド `ProcessMouseDrawingEvent(左ボタン押下)` を呼ぶ。中で `BeginLineLocal(pos, null)` が走る。
- 1ストロークは**同一フレーム内で同期的に**「開始→点の追加→`StopLineLocal`」まで行う。`NMapScreen._GuiInput` は線が開いている間の実マウス移動を線へ足すため、フレームをまたいで線を開けたままにしない。
- 開始前に描画モードを Drawing(1) にし（`BeginLine` はモードNoneで例外）、終わったら元のモードへ戻す。ただし**送信待ちのイベントが送られるまで戻さない**。相手側は「こちらがDrawingモードに見えている間」だけ線を受け付けるため、`_lastMessageMsec` の更新（最大300ms）を待つ。
- ネイティブの描画ツール（羽ペン）や消しゴムを使っている最中に押しても、そのモードを保存・復元する。手描きの線を引いている最中（`IsLocalDrawing()`）はホイールを開かない。スタンプ描画中に手描きが始まった場合は、その線が終わるまで次のストロークを待つ。

実行時プローブ（MODなし、隔離コピー）で、上の手順により `IsLocalDrawing()` がtrueになり、`Line2D` がプレイヤー色で増え、`SetDrawingModeLocal` の復元後もモード0に戻ることを確認した。DLL・C#・ゲームファイルの変更は使っていない。

### 入口：`map_screen.tscn` の末尾に子を足すローカル生成scene

PCK-onlyのMODローダーはGDScriptの入口を持たないため、所有ゲームのPCKから `scenes/screens/map/map_screen.tscn`（uid `uid://sm6dqs1oybao`）を読み、**最後の子** `PopSpireStampsOverlay`（`stamp_overlay.gd` をつけたControl、`mouse_filter=IGNORE`）だけを追加したsceneを生成してPCKへ入れる。既存のノード順・script・uid・接続はそのまま。生成物はゲーム由来なので**再配布不可**（Pop Spire Womenのscaffoldと同じ扱い）。Pop Spire Womenはこのsceneを上書きしないので衝突しない。

### 入力

- 開く条件：マップが開いていて表示中、`_isInputDisabled` でない、Act切替演出中でない、描画が初期化済み、手描き中でない、LineEdit/TextEditにフォーカスがない、ポインタが別の画面（デッキ一覧・設定等）の上にない、Altの単独押下（Ctrl/Shift/Metaなし、echoでない）。
- 開いている間：Altの押下・echo・解放、マウスのボタン・ホイール・移動を消費する（クリックでの移動やスクロールがマップへ漏れない）。**ほかのキーが押されたら何も描かずに閉じ、そのキーは消費しない**（Alt+F4・Alt+Enter・Alt+Tabの意味を奪わない）。
- アプリのフォーカス喪失（Alt+Tab等）、マップが閉じる、入力無効化、Altの解放を取りこぼした（`Input.is_key_pressed` が偽）場合は、何も描かずに閉じる。
- 確定はAltを離した時点の**マウス方向**、ハイライトはノブ位置。中心から `DeadZone` 未満で離すとキャンセル。
- ゲームの入力マップにAltの割当てはない（実行時の `InputMap` で確認。Alt付きはmacOS用の文字編集系とエディタ系のみ）。`application/run/enable_alt_space_menu` は未設定（既定false）なので、Windowsでの単独Altのシステムメニュー化はGodotが抑止する。

### 角度と区画

画面座標（y下向き）で、区画0が真上、時計回りに60°ずつ：0=まる、1=おに（右上）、2=ボス（右下）、3=はてな（下）、4=おこ（左下）、5=ハート（左上）。`slot = floor(fposmod(atan2(x, -y) + 30°, 360°) / 60°)`。

### 座標とスクロール

中心はAlt押下時に `Drawings` のローカル座標で保存し、毎フレーム変換してホイールを置く。線も `Drawings` ローカルで描くので、マップをスクロールしても部屋・道からずれない（線は `Drawings` の子なので地図と一緒に動く）。描画面（1920×3240）からはみ出す場合は中心を内側へ寄せる。

## データと予算（親への報告値を含む）

スタンプは schema 1（[`map_stamps/assets/stamps/`](../../map_stamps/assets/stamps/)、stamp-art担当）。読込みは `stamp_library.gd`。manifest・各JSON・アイコンが欠損/不正なら**その区画だけ無効**にし、例外にしない（buildも同じ規則で除外し、receiptの `skipped` に理由を残す）。アイコンが無い区画は線データを縮小表示する。

ゲーム本来の描画の送信（IL）：

| 項目 | 値 |
| --- | --- |
| メッセージ | `MapDrawingMessage`（Unreliable）。1通に最大15イベント。満杯で即送信、それ以外は約50msごとにまとめて送信 |
| イベント | 線の開始・点の追加は各1、線の終了1。**1スタンプ ≒ 点数 + ストローク数** |
| 位置の量子化 | X 16bit（[-3,3]）、Y 24bit（[-2,2]）。実測の復元誤差は最大0.09px |
| モード変更 | `MapDrawingModeChangedMessage`（Unreliable）、即送信 |
| 全消去 | `ClearMapDrawingsMessage`（Reliable） |
| ローカルの点の間引き | 2px未満の点を捨てる判定があるが、半解像度と全解像度の比較になっており実質ほぼ働かない |

現行の６スタンプ（140px）の費用：

| id | ストローク | 点 | イベント | メッセージ(15/通) |
| --- | --- | --- | --- | --- |
| maru | 17 | 203 | 220 | 15 |
| oni | 19 | 180 | 199 | 14 |
| boss | 15 | 165 | 180 | 12 |
| hatena | 11 | 110 | 121 | 9 |
| oko | 17 | 183 | 200 | 14 |
| heart | 17 | 170（177から間引き） | 187 | 13 |

既定では１フレーム３ストロークずつ描くので、1スタンプは約6〜7フレーム（60fpsで約0.1秒）、送信は数フレームに分かれる。ローカル2台の協力プレイ（ENet）で、５個連続の短時間押下を含む8スタンプ・128本・1494点が欠けずに相手へ届いた。**現行の予算（24ストローク・400点）を変える必要は見つかっていない。** ただしUnreliable送信なので、実回線（Steam P2P）での損失時は線の一部が欠けうる（ゲーム本来の手描きと同じ性質）。

線幅：ゲーム本来の線は画面上で約8px（1920×1080基準）で変えられない。既定の表示径140pxで顔の目・口が判別できる。小さくすると線が太く見えて潰れる。**部屋アイコン（約56px）は線より手前に描かれる**ため、部屋の真上で押すと図柄の中心（顔）が部屋アイコンに隠れ、縁取りとして見える。

## 設定（build時にPCKへ封入）

[`map_stamps/config/settings.example.json`](../../map_stamps/config/settings.example.json)。省略時は既定値。型・範囲・未知キーが不正なら build が止まる（実行時に壊れていればMOD全体を無効化）。

| キー | 既定 | 範囲 | 意味 |
| --- | --- | --- | --- |
| `TriggerKey` | `"Alt"` | Alt / LeftAlt / RightAlt / Q E R T F G Z X C B | ホイールのキー |
| `StampSize` | 140 | 60〜400 | スタンプの直径（1920×1080基準px） |
| `WheelRadius` | 132 | 80〜260 | ホイール半径 |
| `DeadZone` | 26 | 8〜80（半径の半分未満） | キャンセル域 |
| `StrokesPerFrame` | 3 | 1〜24 | 1フレームに描くストローク数 |
| `MaxQueuedStamps` | 4 | 1〜8 | 描画待ちの上限（超えた分は捨てて数える） |
| `MinPointStep` | 1.5 | 0.5〜4 | これ未満の点間隔は間引く（px） |

## 依存しているゲーム内部（版更新時に見直す）

`NMapScreen` の公開プロパティ `IsOpen`・`Drawings`・`_isInputDisabled`・`_actAnimTween`、`NMapDrawings` の上記メソッドと `_initialized`・`_lastMessageMsec`、`NMouseModeMapDrawingInput` の `_drawings`・`DrawingMode`・`ProcessMouseDrawingEvent`、`map_screen.tscn` の構造（root `MapScreen`、`Drawings`）。いずれかが変われば、overlayは該当機能を止めてログに理由を出す（例外で落とさない）。buildはsceneのhash不一致で止まる。

## 構成

```text
map_stamps/
  PopSpireStamps.json          ローダー用manifest（has_pck=true, has_dll=false, affects_gameplay=false）
  runtime/                     PCKの res://PopSpireStamps/runtime/ に入るGDScript
    stamp_overlay.gd           ホイールUI・入力・描画キュー
    native_map_drawing.gd      ゲーム本来の描画へのアダプタ
    wheel_math.gd              角度→区画、デッドゾーン、ばね、座標
    stamp_library.gd           schema 1 の読込みと検証
    settings.gd                設定の検証
  config/settings.example.json
  assets/stamps/               図柄（stamp-art担当）
  tools/build_pck.py           build / verify / install / uninstall / bundle / local-zip
  tools/pss_check.gd           build時のGodot検査（構文・読込み・費用）
  tools/game-version.json      pin
  tools/qa/stamp_qa_harness.gd 隔離コピー専用のQAハーネス（配布物に入れない）
  tools/qa/os_input.py         隔離コピーの窓へOSの実キー入力を送るWindows用スクリプト（配布物に入れない）
  tests/                       Python unittest と Godot headless テスト
```

PCKの中身：`PopSpireStamps/runtime/*.gd`、`PopSpireStamps/config/{settings,pck-build}.json`、`PopSpireStamps/stamps/{manifest.json,<id>.json,icons/<id>.png}`、`scenes/screens/map/map_screen.tscn`（生成）。

## 実ゲームでの検証の方法

結果は[検証記録](../validation/map-stamps/README.md)。ここでは再現の手順と、方法上の制約を残す。

- **隔離コピー**：Steamのゲームフォルダーを丸ごと別の場所へ写し、`override.cfg` に `config/use_custom_user_dir=true` と専用の `config/custom_user_dir_name` を書く。保存・設定は `%APPDATA%\<その名前>` へ行き、ユーザーの `%APPDATA%\SlayTheSpire2` には触れない。MODは `build_pck.py install --mods-dir <コピー>\mods` で入れる。
- **QAハーネス**：[`tools/qa/stamp_qa_harness.gd`](../../map_stamps/tools/qa/stamp_qa_harness.gd) を `SlayTheSpire2.exe --force-steam=off --rendering-method gl_compatibility --log-file <log> --script <harness>` で読ませる。環境変数 `PSS_QA_USERDIR` が実際のuser dirと一致し、名前に `popspirestampsqa` を含むときだけ動く（実プロファイルでは自動で止まる）。命令は制御フォルダーへ置いたJSON（`tools/runtime/send_command.py` で送る）。入力イベントの合成、viewportの撮影・連番録画、`Drawings` の線の一覧、overlayの `debug_state()`、限られたデバッグコンソール命令（`act`・`room`・`kill` など）を持つ。**配布物には入れない。**
- **OSの実入力**：[`tools/qa/os_input.py`](../../map_stamps/tools/qa/os_input.py) を Windows版Python で実行する（ctypesの `SendInput`、コンパイル不要）。指定したPIDの窓を前面に出せたときだけキーを送る。`stamp`（Altを押して動かして離す）、`alttab`（ホイールを開いたままAlt+Tab）、`dragalt`（左ドラッグの手描き中にAlt）。
- **協力プレイ（Steamなし）**：ゲームの `--scenario`/`--mp-peer` による自動接続は `!NGame.IsReleaseGame()` の条件付きで、配布版では動かない。代わりに `--force-steam=off` の2つのコピーを起動し、一方で **マルチプレイ → ホスト → スタンダード**（`NetHostGameService.StartENetHost(33771)`）、もう一方で **マルチプレイ → 参加**（`NJoinFriendScreen.FastMpJoin`、localhostへENet）を選ぶ。2つは別のフォルダー（MODありとMODなし）・別のuser dirにする。接続時、ゲームは `Mismatch in non-gameplay relevant mods. This is allowed` と記録して参加を許可した。
- Steam P2Pは輸送層が違う（`MapDrawingMessage` 自体は同じ）。2台のSteamアカウントがないため未確認。
- 同じPCで別の担当が隔離コピーを起動することがあるため、起動前に `tasklist.exe` で `SlayTheSpire2.exe` を確かめ、終了時は自分のPIDだけを閉じる。

## 戻し方

- MODを止める：ゲームのMOD設定で Pop Spire Stamps を無効にして再起動。描いた線は普通のマップ描画として残り、ゲーム本来の「描画を消す」で消える。
- 取り除く：`python3 map_stamps/tools/build_pck.py uninstall --mods-dir <mods>`。receiptと一致するファイルだけを消す（別のファイルがあれば止まる）。セーブ・設定は触らない。
- MODを入れると、ゲームはMOD用の別進行（`modded/profile1`）を使う（ゲーム本来の仕様）。全MODを無効にすれば通常側へ戻る。
