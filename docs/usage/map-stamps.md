# Pop Spire Stamps の導入・使い方・削除

[検証した範囲と実録](../validation/map-stamps/README.md) / [設計と制約](../development/map-stamps.md)

マップを開いて **Alt を押している間だけ** 6つのスタンプのホイールが出ます。マウスの方向に選んで Alt を離すと、そのスタンプがゲーム本来のマップ描画として描かれます。**MODを入れていない協力プレイの相手にも**、あなたの色の線として見えます。

[<img src="../validation/map-stamps/wheel-knob.gif" width="540" alt="Altを押すとホイールが出て、マウスの方向の区画が黄色く光り、離すとハートのスタンプが赤い線で描かれる実ゲームの録画">](../validation/map-stamps/wheel-knob.mp4)

対象は **Windows版 Slay the Spire 2 v0.115.0（2026-12-10、commit 5b7e59a8）** です。buildは別の版を拒否します。カード・能力・乱数・保存の内容は変えません（`affects_gameplay: false`、DLLなし、PCKのみ）。

## 使い方

1. マップを開きます（部屋の間でも、戦闘・休憩所などで上部バーの地図ボタンから開いても使えます）。
2. 押したい場所にマウスを置き、**Alt を押し続けます**。押した位置を中心にホイールが出ます。
3. マウスを動かすと、オレンジの「重心」がばねのように追いかけ、その方向の区画が光ります。下に名前が出ます。クリックは不要です。
4. **Alt を離すと**、光っている区画のスタンプがホイールの中心に押されます。
5. 中心の小さな円の中で離すと、何も描かずに閉じます。

| 方向 | スタンプ | 方向 | スタンプ |
| --- | --- | --- | --- |
| 上 | まる | 下 | はてな |
| 右上 | 鬼 | 左下 | おこ |
| 右下 | ボス | 左上 | ハート |

- 同じスタンプを何度でも押せます。短い間隔で続けて押した分も順に描かれます（描画待ちは4個まで）。
- マップをスクロールしても、スタンプは部屋に対して同じ位置に残ります。
- 消すときは、ゲーム本来の **描き込みの消去**（マップ左下の3つ目のボタン）を使います。スタンプも手描きの線と一緒に消えます。協力プレイでは相手の画面からも消えます。
- 羽ペン（描画モード）中でも使えます。手描きの線を引いている最中の Alt では開きません。
- 次の場合は **何も描かずに閉じます**：Alt 以外のキーを押した、Alt+Tab などでウィンドウのフォーカスが外れた、マップが閉じた。文字入力欄にフォーカスがあるときは開きません。

### 協力プレイ

スタンプはゲーム本来の描画の通信で送られます。相手がMODを入れていなくても見えます。ゲームは「ゲーム内容に影響しないMODの差」として参加を許可します。[2台のローカル接続での実録](../validation/map-stamps/README.md#実録)。Steam経由の接続は未確認です。

### 見え方

- 線の太さはゲーム本来の手描きと同じ（1920×1080で約8px）で、変えられません。既定の直径は140pxです。
- 部屋のアイコンは線より手前に描かれます。部屋の真上に押すと、スタンプの顔がアイコンに隠れて縁取りのように見えます。顔まで見せたいときは、部屋と部屋の間の道に押してください。
- 戦闘中にマップを開いて押したスタンプは、戦闘の途中で「セーブして終了」するとゲーム本来の仕様で消えます（戦闘前の状態から再開するため。手描きの線も同じ）。部屋に入る前に押したものは、続きから再開しても残ります。

## MODの進行について

**MODを1つでも有効にすると、ゲームは通常とは別の進行領域（`modded/profile1`）を使います。** これはゲーム本来の仕様で、このMODが進行を消したわけではありません。ゲームは初めてMODを有効にしたとき、通常側の保存をMOD側へ写す処理を持っています（MOD側に保存が既にあれば写しません）。全MODを無効にして再起動すると通常側へ戻ります。進行の引き継ぎは別のIssue（#70）で扱っています。

## 導入する

ゲームを終了してから行います。PCKは所有ゲームからローカル生成するもので、**生成したPCK・ローカルZIPを他の人へ再配布しないでください**。

### 1. 必要なもの

| 用意するもの | 確認すること |
| --- | --- |
| 所有するWindows版ゲーム | v0.115.0。Steamの **管理 → ローカルファイルを閲覧** で `SlayTheSpire2.exe` の場所を控える |
| [Python 3.11以降のWindows版](https://www.python.org/downloads/windows/) | PowerShellで `py -3 --version` が通ること |
| [通常版Godot 4.5.1 stable](https://godotengine.org/download/archive/4.5.1-stable/) | Windowsの Standard。展開した `Godot_v4.5.1-stable_win64_console.exe` の場所を控える |
| このMODのソース | 公開ソースZIP `PopSpireStamps-0.1.0-source.zip` を展開するか、[リポジトリ](https://github.com/Motoki0705/slay_the_spire_2_mods)を取得 |

Pop Spire Women 0.2.0 と同時に読み込めます（2つのPCKが上書きするゲームの資源は重なりません）。ただしPop Spire Women 0.2.0は v0.107.1 向けに作られたもので、v0.115.0 での動作範囲はそちらの確認に従ってください。

### 2. 所有ゲームから生成する

ソースのルート（`map_stamps` と `tools` がある場所）で PowerShell を開き、3つのパスを自分の環境に合わせます。`$pssBuild` はまだ存在しない場所にします。

```powershell
$pssGame  = 'C:\Program Files (x86)\Steam\steamapps\common\Slay the Spire 2'
$pssGodot = 'C:\Tools\Godot_v4.5.1-stable_win64\Godot_v4.5.1-stable_win64_console.exe'
$pssBuild = "$env:USERPROFILE\PopSpireStamps-build-0.1.0"

py -3 map_stamps\tools\build_pck.py build  --game-dir $pssGame --godot $pssGodot --output $pssBuild
py -3 map_stamps\tools\build_pck.py verify --build-dir $pssBuild --game-dir $pssGame
```

`build` はゲームの版（exe・PCK・`sts2.dll`・`release_info.json` のhash）とマップ画面のsceneのhashを確かめてから、スタンプ・設定・GDScriptを検査して `PopSpireStamps.pck` を作ります。ゲームのファイルは読むだけで、変更しません。

### 3. ゲームの mods へ置く

```powershell
py -3 map_stamps\tools\build_pck.py install --build-dir $pssBuild --game-dir $pssGame --mods-dir "$pssGame\mods"
```

`mods\PopSpireStamps\` に4つのファイル（`PopSpireStamps.json`、`PopSpireStamps.pck`、`LOCAL_ONLY.txt`、受領書 `pss-install.receipt`）ができます。受領書には置いたファイルのsha256とゲームの版が入ります。同じ名前のフォルダーが受領書なしで既にある場合、installは何も変えずに止まります。

### 4. ゲーム内で有効にする

1. ゲームを起動し、**設定 → 一般 → MOD設定** を開きます。
2. **Pop Spire Stamps** を有効にします。
3. ゲームを再起動します。右上の版表示の下に `MODDED` が出て、マップで Alt を押すとホイールが出れば完了です。

## 更新する

新しい `$pssBuild` へ `build` し直し、同じ `install` を実行します。受領書と一致する前の版だけを入れ替えます。

## 止める・取り除く

- 止める：MOD設定で Pop Spire Stamps を無効にして再起動します。描いた線は普通のマップ描画として残り、描き込みの消去で消えます。
- 取り除く（ゲームを終了してから）：

  ```powershell
  py -3 map_stamps\tools\build_pck.py uninstall --mods-dir "$pssGame\mods"
  ```

  受領書と一致するファイルだけを消します。別のファイルが混ざっていれば止まります。セーブと設定には触れません。

## ローカルZIP（このPC用）

制作環境には `dist/PopSpireStamps-0.1.0-local.zip`（このPCのゲームから生成したPCK入り、**再配布不可**）があります。中の `PopSpireStamps\` フォルダーを `mods\` へ展開しても動きますが、その場合は受領書がないので、`install`/`uninstall` はそのフォルダーを変更しません（手動で削除します）。可能なら上の `install` を使ってください。

## 設定を変える（任意）

`map_stamps\config\settings.example.json` を写して編集し、`build` に `--settings <ファイル>` を付けます。設定はPCKに封入されます。

| キー | 既定 | 範囲 | 意味 |
| --- | --- | --- | --- |
| `Enabled` | true | | false でホイールを出さない |
| `TriggerKey` | `"Alt"` | Alt / LeftAlt / RightAlt / Q E R T F G Z X C B | ホイールのキー |
| `StampSize` | 140 | 60〜400 | スタンプの直径（1920×1080基準px） |
| `WheelRadius` | 132 | 80〜260 | ホイールの半径 |
| `DeadZone` | 26 | 8〜80（半径の半分未満） | 離してもキャンセルになる中心の半径 |
| `StrokesPerFrame` | 3 | 1〜24 | 1フレームに描く線の数 |
| `MaxQueuedStamps` | 4 | 1〜8 | 描画待ちの上限 |
| `MinPointStep` | 1.5 | 0.5〜4 | これより近い点を間引く（px） |

不明なキー・範囲外の値は `build` が止めます。

## うまく動かないとき

| 症状 | 確認すること |
| --- | --- |
| `build` が版の不一致で止まる | ゲームが v0.115.0 か。別の版には対応していません |
| ホイールが出ない | MOD設定で有効か、再起動したか。ゲームのログに `[PopSpireStamps] ready enabled=true` が出ているか |
| 一部のスタンプが × になる | そのスタンプのデータが壊れているか、別の版で欠けている。ほかのスタンプは使えます |
| 協力プレイで相手に見えない | 相手が同じゲームの版か。通信が不安定なときは線の一部が欠けることがあります（ゲーム本来の手描きと同じ） |
