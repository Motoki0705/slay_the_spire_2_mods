# Pop Spire Women の導入・更新・削除

[外観と動きのプレビュー](../../README.md) / [検証した範囲](../validation/motion-v02.md)

**0.2.0は、今回の制作環境のSteam版 `mods/PopSpireWomen/` へ配置済みです。** このPCでは再ビルドせず、[ゲーム内で有効にする](#ゲーム内で有効にする)から進めます。別のPCへ導入する場合は、下の「初めて導入する」を使って所有ゲームから生成してください。

対象は **Windows版 Slay the Spire 2 v0.107.1 / build 59260271**。５人の画像・動画は同梱され、遊ぶためのAPIキーや動画生成サービスの契約は不要です。

```mermaid
flowchart LR
    A[このPC：配置済み] --> D[設定 → 一般 → MOD設定]
    B[別のPC：ソースを取得] --> C[所有ゲームから生成・検証・配置]
    C --> D
    D --> E[Pop Spire Womenを有効化]
    E --> F[ゲームを再起動]
    F --> G[選択画面の動画を確認]
```

## ゲーム内で有効にする

1. ゲームを起動し、メインメニューの **設定 → 一般** を開きます。
2. 下へスクロールし、**MOD設定** を開きます。
3. **Pop Spire Women** のチェックを有効にします。ゲームが確認を表示した場合は内容を読んで進みます。
4. ゲームを終了して再起動します。新しいプレイの選択画面で、解放済みキャラの絵と動きを確認します。

| MOD設定の場所 | 適用後の選択画面 |
| --- | --- |
| [<img src="../validation/media/install-v02/settings-mods-button.png" width="480" alt="設定の一般タブを下へスクロールした実画面。右側にMOD設定ボタン">](../validation/media/install-v02/settings-mods-button.png) | [<img src="../validation/media/motion-v02-runtime/select-silent-candidate01.jpg" width="480" alt="MOD適用後のSilent選択画面。クリックすると実ゲームの動画を開く">](../validation/media/motion-v02-runtime/select-silent-candidate01.mp4) |

左は0.2.0・対象ゲーム版の分離した検証環境で撮影した操作案内、右は同版の選択動画の実録です。[操作画面の記録](../validation/media/install-v02/README.md) / [５人の画像・実録](../validation/media/motion-v02-runtime/README.md)。元のSteamディレクトリへの配置は確認済みですが、そのディレクトリからの起動確認とは分けています。

**MODを使うと、通常プレイとは別の進行領域になります。** キャラが未解放・アセンション0に見えても、元データは消えていません。通常側の進行をMOD側へ移すには、下の[MOD用の保存領域と進行の引継ぎ](#mod用の保存領域と進行の引継ぎ)を使います。ゲームのMOD設定で全MODを無効にして再起動すると、通常側へ戻ります。このMODの外観設定だけをオフにしても、保存先は切り替わりません。

## 初めて導入する

この節は、別のPCへ導入する人、またはソースから作り直す人向けです。生成と配置はゲームを終了してから行います。

### 1. 必要なものを用意する

| 用意するもの | 確認すること |
| --- | --- |
| 所有するWindows版ゲーム | v0.107.1 / build 59260271。別の版は未対応 |
| [Python 3.11以降のWindows版](https://www.python.org/downloads/windows/) | PowerShellで `py -3 --version` が通ること |
| [通常版Godot 4.5.1 stable](https://godotengine.org/download/archive/4.5.1-stable/) | WindowsのStandardを取得し、展開した `.exe` の場所を控える。エディターでの作業は不要 |
| このMODのソース | [リポジトリ](https://github.com/Motoki0705/slay_the_spire_2_mods)をcloneするか、Code → Download ZIPで取得して展開 |

Spine Professional、RitsuLib、Harmonyの導入は不要です。今回の制作環境には `dist/PopSpireWomen-0.2.0-source.zip` もあります。公開リポジトリに完成PCKは含まれません。PCKは所有ゲームからローカル生成し、別の人へ再配布しないでください。

Steamのライブラリでゲームの **管理 → ローカルファイルを閲覧** を使い、`SlayTheSpire2.exe` があるフォルダーを確認します。通常の配置例は次のとおりです。

```text
C:\Program Files (x86)\Steam\steamapps\common\Slay the Spire 2
```

### 2. 所有ゲームから生成する

展開したMODソースのルート（`scripts` と `mod` がある場所）でPowerShellを開きます。次の３つのパスを自分の環境に合わせて設定してください。`$pswBuild` はまだ存在しない出力先にします。

```powershell
$pswGame = 'C:\Program Files (x86)\Steam\steamapps\common\Slay the Spire 2'
$pswGodot = 'C:\Tools\Godot\Godot_v4.5.1-stable_win64.exe'
$pswBuild = Join-Path $env:TEMP ('PopSpireWomen-0.2.0-' + (Get-Date -Format 'yyyyMMdd-HHmmss'))

py -3 scripts/build_pck_mod.py build --game-dir $pswGame --godot $pswGodot --output $pswBuild
```

画像・動画の取り込みに数分かかる場合があります。エラーが出たら次へ進まず、表示された原因を確認します。出力先が既にある場合は、別の未使用パスへ変更してください。

### 3. 検証して配置する

同じPowerShellで実行します。

```powershell
py -3 scripts/build_pck_mod.py verify --game-dir $pswGame --build-dir $pswBuild

$pswReceipt = Get-Content (Join-Path $pswBuild 'build-receipt.json') -Raw | ConvertFrom-Json
$pswReceipt.skipped.Count
```

`verify` が成功し、最後の数字が **0** なら、５人分の必要な素材を省略せず生成できています。数字が0以外なら、`build-receipt.json` の `skipped` の内容を確認してください。

```powershell
py -3 scripts/build_pck_mod.py install --game-dir $pswGame --build-dir $pswBuild --mods-dir (Join-Path $pswGame 'mods')
```

配置後は次の形になります。既存の別MODはそのまま残ります。

```text
Slay the Spire 2/
  mods/
    PopSpireWomen/
      PopSpireWomen.pck
      PopSpireWomen.json
      LOCAL_ONLY.txt
      psw-install.receipt
```

最後に [ゲーム内で有効にする](#ゲーム内で有効にする)へ進みます。Linux/WSLで生成する場合のコマンドは [開発用PCK手順](../development/pck-only.md#入力とコマンド)を参照してください。

## 更新する・動きを控えめにする

ゲームを終了し、更新したソースと新しい出力先を使って **build → verify → install → 再起動** を行います。installerが既存の管理済み0.1.0／0.2.0を確認して更新します。

選択画面を静止画にし、場面の周期的な動きを抑えるには、ソースの [settings.example.json](../../mod/settings.example.json) を別の名前でコピーし、`ReducedMotion` を `true` にします。上のbuildコマンドに `--settings 'C:\path\to\settings.json'` を追加してください。キャラ単位の切替も同じファイルの `EnabledCharacters` で指定できます。[設定項目の説明](../../mod/README.md#設定変更は再生成する)。

設定は生成物に入るため、JSONを編集するだけでは反映されません。新しい出力先へ再生成・再導入してからゲームを再起動します。

## MOD用の保存領域と進行の引継ぎ

この節はPop Spire Women専用ではありません。Pop Spire Stampsなど、どのMODを有効にした場合も同じです。

**なぜ初期化されたように見えるのか。** ゲーム（v0.115.0で確認）は、MODを1つでも読み込むと `%APPDATA%\SlayTheSpire2\steam\<SteamID>\modded\` 以下の別の進行を使います。アセンション・キャラ解放・タイムライン・履歴はこちらに入ります。初めてMODを使う起動ではゲームが通常側の進行を1回だけコピーしますが、以前の版でMODを使ったことがあり、`modded` が既にある場合はコピーされません。MODの外観設定だけをオフにしても、保存先は戻りません。

**引継ぎの手順。** リポジトリの `tools/progress/carryover.py` を使います（Python 3）。通常側の進行は読むだけで、書き換えません。動作確認はWSLの `python3` で行いました（WSLでは `--user-dir /mnt/c/Users/<Windowsユーザー名>/AppData/Roaming/SlayTheSpire2`）。下のWindowsの `py -3` の例は同じ引数の書き方ですが、Windows上での直接実行は未確認です。

1. ゲームを終了し、Steamも終了します（Steam Cloudの同期中に書き換えないため。実行中なら拒否します）。
2. 確認だけを行います。何も書きません。

   ```powershell
   py -3 tools/progress/carryover.py plan --user-dir "$env:APPDATA\SlayTheSpire2"
   ```

   `normal` と `modded` の要約（キャラ別の到達アセンション・解放済みエポック数など）と、予定の操作が表示されます。`BLOCKED:` が出た場合は書き込めません。表示された理由に従います（例：MODを有効にして一度起動・終了してから再実行する）。`NOT MERGED:` は、版の違いでMOD側から持ち込めない値です。内容を確認し、受け入れる場合だけ `--accept-regressions` を付けます。
3. 適用します。バックアップ先は保存フォルダーの外を指定します。

   ```powershell
   py -3 tools/progress/carryover.py apply --user-dir "$env:APPDATA\SlayTheSpire2" --backup-root "$env:USERPROFILE\Documents\SlayTheSpire2-progress-backups" --execute
   ```

   先に `modded` 全体を日時付きのフォルダーへ複製し、照合してから書きます。表示された `backup:` の場所を控えてください。
4. MODを有効にしてゲームを起動し、キャラ選択でアセンションと解放状態を確認します。

**何が変わるか。** MOD側の `progress.save` を、通常側の進行とMOD側の進行のうち進んでいる方へ揃えます。通常側の履歴（`history/*.run`）のうち、MOD側にないものを追加します。MOD側で進めたぶんは減らしません。進行中のラン（`current_run*.save`）・共有の設定（`settings.save`）・通常側は変更しません。もう一度実行しても、変化がなければ何もしません。MODを入れたまま遊んだあとに通常側も遊んだ場合は、再実行するとその差分を取り込みます。MOD側の進行は通常側へは戻りません。

**元に戻す。** ゲームとSteamを終了し、適用時に表示されたバックアップを指定します。

```powershell
py -3 tools/progress/carryover.py restore --user-dir "$env:APPDATA\SlayTheSpire2" --backup "<表示された backup: のフォルダー>" --execute
```

適用後にMOD側でさらに遊んでいた場合、`restore` は止まります。その場合は `--force` を付けると、現状を別のバックアップへ退避したうえで戻します。仕組みと制約は [開発者向けの記録](../development/progress-carryover.md) にあります。

## 削除する・通常プレイへ戻る

ゲームを終了してから、ソースのルートで実行します。

```powershell
$pswGame = 'C:\Program Files (x86)\Steam\steamapps\common\Slay the Spire 2'
py -3 scripts/build_pck_mod.py uninstall --mods-dir (Join-Path $pswGame 'mods')
```

このMODの管理済みファイルだけが削除され、ゲーム原本・他のMOD・保存データは削除されません。他のMODも入っている場合は、ゲームのMOD設定でそれらも無効にして再起動すると通常側の進行へ戻ります。

ゲーム本体が更新された場合も、対応版が確認できるまで無効化または上記の削除を行ってください。削除には元ゲームの版照合は不要です。

## 困ったとき

| 症状 | 確認すること |
| --- | --- |
| MOD一覧に出ない | 実際に起動するゲームの `mods/PopSpireWomen/` にPCKとmanifestがあるか。フォルダーが二重になっていないか |
| チェックを入れても元の姿 | ゲームを完全に終了して再起動したか。他の外観MODとの競合がないか |
| 選択画面が静止画 | `ReducedMotion` 設定を確認。動画が読めない場合も静止画に戻る設計 |
| キャラや進行が消えたように見える | MOD用と通常用の保存先が別。[進行の引継ぎ](#mod用の保存領域と進行の引継ぎ)を使うか、全MODを無効化して再起動し通常側を確認 |
| ゲームのhash／版が一致しない | 対象版と異なるため生成・導入を停止した状態。版のpinだけを書き換えず、対応版を待つ |
| installerが既存ファイルを拒否する | 編集済み・未管理の同名MODを上書きしないための確認。`psw-install.receipt` を消して回避せず、旧版の手順とフォルダー内容を確認 |

５人の選択・場面別姿勢・代表カードは対象版の分離した検証環境で確認済みです。協力プレイ・再接続・全Act通し・他MODとの組合せは未確認です。[検証結果と残課題](../validation/motion-v02.md)。
