# Pop Spire Stamps 0.1.0 の検証（2026-12-20）

[使い方と導入](../../usage/map-stamps.md) / [設計と制約](../../development/map-stamps.md) / Issue [#68](https://github.com/Motoki0705/slay_the_spire_2_mods/issues/68)

## 環境と方法

| 項目 | 内容 |
| --- | --- |
| ゲーム | Windows版 v0.115.0 / commit 5b7e59a8（2026-12-10）/ MegaDot 4.5.1-m.14。exe・PCK・`sts2.dll`・`release_info.json` のhashは [`game-version.json`](../../../map_stamps/tools/game-version.json) |
| 実行場所 | Steamのゲームフォルダーを写した **隔離コピー**（`%USERPROFILE%\tmp\sts2-stamps-qa\game`、協力プレイ用にもう1つ `game-client`）。Steamの原本・実際の `mods`・ユーザーの `%APPDATA%\SlayTheSpire2` には書いていない |
| 保存先 | `override.cfg` の custom user dir で `%APPDATA%\PopSpireStampsQA_20261220`（協力プレイは `PopSpireStampsQA_coop\{host,client}`）。中身はQA用の試験データ |
| 起動 | `--force-steam=off --rendering-method gl_compatibility`。通常の既定レンダラーとは違う |
| 入力 | 隔離コピーにだけ `--script` で読ませるQAハーネス（[`stamp_qa_harness.gd`](../../../map_stamps/tools/qa/stamp_qa_harness.gd)）が Godot の入力イベントを送る（以下「合成入力」）。加えて Windows の `SendInput` で **OSの実キー入力** を3件確認した（Altで押す・Alt+Tab・手描き中のAlt） |
| 録画 | ハーネスがゲームのviewportを20fps（協力プレイは15fps）で連番保存し、ffmpegでmp4/GIF化。OSの画面録画ではない |
| PCK | 単独・協力プレイ・保存の確認は build1（PCK sha256 `97df603b…`）、Pop Spire Women併用・Act 2・休憩所・デモ録画は build2（`4c575444…`）。2つの差はホイールの配色と図柄アイコンの大きさだけ（`stamp_overlay.gd` の描画部分） |

## 確認の水準（(1)〜(6)）

水準は「静的」＜「自動テスト」＜「隔離コピーで実操作」。実操作のうち、OSの実キー入力を使ったものは明記する。

| 要件 | 水準 | 確認したこと | 確認していないこと |
| --- | --- | --- | --- |
| (1) 通常の進行で動く | 隔離コピーで実操作 | 新しいラン → ネオー → マップで押す。部屋に入る。戦闘中に上部バーから開いたマップで押す（閉じたマップではAltが反応しない）。Act 2 のマップで押す。休憩所で上部バーから開いて押す | Act 2・休憩所へはデバッグコンソール（`act 2`・`room RestSite`）で移動した。ボスを倒した自然なAct移行と、商人の部屋からのマップは未確認 |
| (2) 保存・続きから・消去 | 隔離コピーで実操作 | 部屋に入る前に押したスタンプは、セーブして終了 → プロセス再起動 → 続きから で同じ17本が残った。ゲーム本来の「描き込みの消去」でスタンプも消える（協力プレイでは相手側も） | 戦闘中に押したものは、戦闘途中のセーブ終了で消える。手描きの線も同じく消えるゲーム本来の仕様（36本 → 17本で確認） |
| (3) 連打・フォーカス・誤作動 | 隔離コピーで実操作（一部OS入力） | 1フレーム間隔の5連続を含む8回：確定8・描画8・捨て0。**OS入力のAlt+Tab** でホイールが「focus lost」で閉じ、線は増えない（43本のまま）。Alt以外のキーで取り消し、その後のAltの離しで描かない。羽ペン（描画モード）中も押せて、モードは1のまま戻る。**OS入力で手描きの線を引いている途中のAlt** では開かない（手描きの線は1本増える）。文字入力欄にフォーカスがあるとAltで開かない | 文字入力は、ゲーム内のチャット欄の代わりにハーネスが置いたLineEditで確認した |
| (4) Pop Spire Women 0.2.0 と併用 | 隔離コピーで実操作 | 2つのMODが読み込まれ（`Loaded 2 mods`）、PSWの女性Ironcladが戦闘・休憩所に出た状態でスタンプが描ける。2つのPCKが上書きする資源は重ならない（PSWは364件、Stampsは21件、共通0件） | PSW 0.2.0 は v0.107.1 向け。v0.115.0 では `NIroncladVfx.OnClearVfx` などのNullReferenceExceptionが114回ログに出た（Stamps単独のログでは0回）。PSW側の互換確認が別に必要 |
| (5) 協力プレイ（片側だけMOD） | 隔離コピー2つで実操作（ENetローカル） | ホストだけMODあり。参加時に「ゲーム内容に影響しないMODの差」として許可された。ホストの3スタンプ → クライアントに53本・606点が同一に届き、色はホストの色（Silentの緑 `2f6729`）、座標の差は最大0.09px。連続8スタンプでも128本・1494点が欠けずに届いた。ホストの消去でクライアント側も消えた | **Steam経由（P2P）の接続は未確認。** 2つのコピーは同じPCのlocalhostで、遅延・損失のある回線ではない |
| (6) 配布 | 自動テスト＋隔離コピーで導入 | `dist/PopSpireStamps-0.1.0-source.zip`（42ファイル、ゲームの資源なし）と `dist/PopSpireStamps-0.1.0-local.zip`（再配布不可）を生成。隔離コピーの `mods` へ `install` → 起動 → 有効化で動作。受領書のないフォルダーには触れない | Windows版PythonとGodotでのソースZIPからのbuildは、本文末の「未確認」を参照。ユーザーの実ゲームの `mods` へは入れていない |

## 自動テスト

| テスト | 結果 |
| --- | --- |
| Godot 4.5.1 stable（Linux）headless：[`tests/godot/run_tests.gd`](../../../map_stamps/tests/godot/run_tests.gd) | 90件成功・0件失敗。区画の境界、デッドゾーン、ばね、配置と間引き、実データと壊れたデータの読込み、設定15例、トリガー判定、ゲーム外のノードを拒むこと |
| Python unittest：[`tests/test_build_pck.py`](../../../map_stamps/tests/test_build_pck.py) | 14件成功（`PSS_GODOT` 指定でGodot一式を含む）。設定の規則がGDScriptと一致、sceneへの差し込み（`[connection` の前、二重適用の拒否）、実データと壊れたデータ、PNG検査、ソースZIPにゲーム資源を含まないこと、受領書のないフォルダーを消さないこと |
| build時の検査 | 6スタンプすべて採用（skipped なし）。140pxでの点数・送信イベント数を記録（[設計](../../development/map-stamps.md#データと予算親への報告値を含む)） |

## 実録

| 内容 | 媒体 |
| --- | --- |
| Altでホイール → 重心が動いて区画が光る → 離すとハートが描かれる（build2） | [<img src="wheel-knob.png" width="420" alt="ホイールの上の区画まるが光り、オレンジの重心が乗っている">](wheel-knob.mp4) [GIF](wheel-knob.gif) |
| 6種を部屋と道に押す（build2、1600×900の窓） | [<img src="stamp-all-six.png" width="420" alt="マップ上に赤い線で6種のスタンプ">](stamp-all-six.mp4) |
| スクロールしても部屋に対して同じ位置（build2） | [<img src="scroll-invariance.png" width="420" alt="スクロール前後で部屋とスタンプの位置関係が同じ">](scroll-invariance.mp4) |
| 線幅（1600×900の窓の等倍切り抜き。1920×1080では約8px） | <img src="line-width-1600x900.png" width="320" alt="鬼とハートのスタンプの線の太さ"> |
| 協力プレイ：左がMODありのホスト、右がMODなしのクライアント（build1） | [<img src="coop-side-by-side.gif" width="640" alt="ホストがホイールで押すと、MODなしのクライアントにも緑の線で同じスタンプが出る">](coop-side-by-side.mp4) |
| 連続押下の後の両画面（build1） | <img src="coop-rapid-host-client.png" width="640" alt="ホストとクライアントの両方に同じ6種のスタンプ"> |
| 羽ペン中に押したスタンプ（左）と、ゲーム本来の消去の後（右）（build1） | <img src="native-mode-and-clear.png" width="640" alt="左：羽ペン有効でスタンプと手描きの線、右：消去後に何もない"> |
| セーブして終了 → 続きから の後も残ったまる（build1） | <img src="save-quit-continue.png" width="480" alt="再開後のマップに赤いまるのスタンプ"> |
| Pop Spire Women 0.2.0 と併用：戦闘画面と、その戦闘中に開いたマップ（build2） | <img src="with-pop-spire-women.png" width="640" alt="左：女性のIroncladの戦闘、右：同じランのマップにボスのスタンプ"> |
| Act 2 のマップ（左）と休憩所から開いたマップ（右）（build2＋PSW） | <img src="act2-and-rest-site.png" width="640" alt="Act 2の緑のマップに赤いまると鬼のスタンプ"> |

協力プレイの横並びは、2つの録画を最初のスタンプが現れるフレームで揃えた（クライアント側を4フレーム遅らせた）。遅延の測定ではない。ホイールの見た目は build1 の配色。

## 観察したこと

- 1つのスタンプは約6〜7フレーム（70〜200ms）で描き終わり、描画モードは元の値へ戻る。
- 部屋のアイコンは線より手前に描かれるので、部屋の真上ではスタンプの中心が隠れる（[設計](../../development/map-stamps.md#データと予算親への報告値を含む)）。
- メインメニューの `ERROR: Invalid Task ID (worker_thread_pool.cpp:418)` は、MODなしのクライアントでも出る。このMODの原因ではない。

## 未確認

- Steam P2Pでの協力プレイ、回線の損失・遅延がある環境。
- ボス撃破による自然なAct移行、商人の部屋からのマップ。
- ユーザーの実ゲームフォルダーの `mods` への導入と、そこからの起動（親の判断で行う）。
- Windows版Python＋Windows版Godotでの、ソースZIPからの `build`（WSLのLinux版Godotでは成功。Windowsの実行は、検証中にWSLからWindowsプログラムを起動できなくなったため未完了）。
- 通常の既定レンダラーでの表示（検証は `gl_compatibility`）。
- 他のMOD（Pop Spire Women以外）が `scenes/screens/map/map_screen.tscn` を上書きする場合は、後に読まれた側だけが効く。
