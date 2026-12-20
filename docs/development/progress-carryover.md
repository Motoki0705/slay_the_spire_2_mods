# MOD用保存領域への進行の引継ぎ (#70)

MODを有効にすると、アセンション・キャラ解放・タイムライン（エポック）が初期化されたように見える。原因は、ゲームがMOD用に別の保存領域を使うこと。この文書では、その仕組みを対象版の根拠付きで記録する。あわせて、通常側を変えずにMOD側へ進行を引き継ぐ `tools/progress/carryover.py` の方式・制約・戻し方を記録する。利用者向けの手順は [導入手順の引継ぎ節](../usage/installation.md#mod用の保存領域と進行の引継ぎ) にある。

## 対象版と調べ方

| 項目 | 値 |
| --- | --- |
| ゲーム | Windows版 **v0.115.0 / commit 5b7e59a8**（2026-12-10、MegaDot 4.5.1-m.14）。`release_info.json` で確認 |
| `release_info.json` SHA-256 | `6f51c48db6707250fccc0f7021dbd9b8175e2a4e80f298cb21b98f6549f08cf9` |
| `data_sts2_windows_x86_64/sts2.dll` SHA-256 | `395dc11003ea6abed934d9ce13cec62c151715b30399a0d7805978a4e3bdbbf0` |
| 調査日 | 2026-12-20（JST） |
| 方法 | dnfile 0.18.0 / dncil 1.0.2 でILを読み取り専用で逆アセンブルした（[既存の手順](../research/motion/evidence/README.md)と同じ）。DLLはロードも実行もしていない。逆アセンブル結果と抽出物はコミットしない。以下では型名・メソッド名・文字列だけを根拠として示す |

`tools/pck_mod/game-version.json` と `mod/README.md` が固定している **v0.107.1 / 59260271** は、このPCにはもう残っていない。v0.107.1 の保存の挙動は、旧記録（[v0.1 QA](../validation/runtime-v01.md#対象版の保存通信契約)）から引用したものとして扱う。今回の静的調査では再確認していない。

## 保存先が切り替わる条件

1. `NGame.GameStartup` は最初に `OneTimeInitialization.ExecuteVeryEarly` を呼ぶ。その中で `ModManager.Initialize` が終わったあと、`UserDataPathProvider.IsRunningModded = ModManager.IsRunningModded()` が設定される。
2. `ModManager.IsRunningModded()` は、`Mod.state` が 1 または 2 のMODが1つでもあれば true を返す（ラムダ `<IsRunningModded>b__56_0`）。MODを読み込もうとした結果で決まり、`affects_gameplay` は参照されない。`affects_gameplay` を見るのは `GetGameplayRelevantModNameList` だけで、これはマルチプレイの照合用。
3. `UserDataPathProvider.GetAccountDir` は modded のとき `"modded"`、それ以外では `""` を返す。`GetProfileDir` はその下に `profile<N>` を連結する。保存先は `user://<platform>/<id>/[modded/]profile<N>/saves/...` になる。`<platform>` は Steam のとき `steam`、`--force-steam=off` のときは `default`。
4. ゲーム内のMOD設定で全MODを無効にして再起動すると、条件が false に戻り通常側を使う。外観MOD側の `Enabled:false` のような設定では切り替わらない。
5. 通常側とMOD側を共有する設定や、引継ぎを選ぶメニューは見つからなかった（`modded`/`unmodded` を含む文字列とローカライズを確認）。

Windowsでの実体は `%APPDATA%\SlayTheSpire2\steam\<SteamID64>\` で、構成は次のとおり。

| ファイル | 通常 | MOD使用時 | 内容 |
| --- | --- | --- | --- |
| `settings.save` | アカウント直下 | **共有**（同じファイル） | 画面・音・キー・MOD一覧（`mod_settings.mod_list`、`mods_enabled`）。`SaveManager.DeleteSettingsFromCloud` によりクラウドには置かれない |
| `profile.save` | アカウント直下 | `modded/profile.save` | 最後に選んだプロフィール番号。`ProfileSaveManager.GetProfileSavePath` は `GetAccountDir` を通るので、v0.115.0 ではMOD用が分かれる。v0.1 の記録にある「アカウント階層で共通」とは異なる |
| `profileN/saves/progress.save` | 通常 | `modded/profileN/saves/` | メタ進行。キャラ別の到達アセンション（`max_ascension`）・勝敗、エポック（タイムライン、キャラ解放の元）、発見済みカード・レリック等、統計 |
| `profileN/saves/prefs.save` | 〃 | 〃 | 早送り・画面揺れ等のプロフィール単位の設定 |
| `profileN/saves/current_run.save`、`current_run_mp.save` | 〃 | 〃 | 進行中のラン（ソロ・マルチ） |
| `profileN/saves/history/*.run` | 〃 | 〃 | ラン履歴 |
| `profileN/replays/latest.mcr` | 〃 | 〃 | リプレイ |

キャラの解放は、`ProgressState`/`UnlockState` がエポックから導く（`Silent1Epoch.QueueUnlocks` などが `PendingCharacterUnlock` を設定する）。アセンションの到達はキャラ別の `max_ascension` に入る。どちらも `progress.save` にある。

## v0.115.0 の公式の初回コピーと、それが働かない理由

v0.115.0 には `ModManager.CopyUnmoddedSaveFilesIfNeeded` がある。これは v0.1 の記録の「自動複製しない」とは異なる。

- 呼ばれる条件（`ModManager.<Initialize>d__31`）は、MODを読み込む同意（`mods_enabled`）があり、`IsRunningModded()` が真で、**起動前の `settings.save` の `mod_list` が空**であること。ログには `Player is playing modded for the first time...` が出る。
- `modded/` が既にあれば `Modded saves exist. Skipping first-time save copy` で終わる。`modded/profile.save` だけがなければ、それだけはコピーする。
- `modded/` がなければ `profile.save` をコピーし、profile1〜3 の `progress.save`・`current_run.save`・`current_run_mp.save`・`prefs.save`・`history/` の全ファイルもコピーする。そのあと `UnmoddedSavesWereCopied=true` となり、`NGame.CheckShowModdedSaveFilePopup` が案内を出す（日本語：「セーブデータをコピーしました … MODを無効にしてプレイする場合、MOD環境で進めた進行状況は通常のセーブデータには反映されません。」）。

v0.107.1 で Pop Spire Women を使った人は、すでに `mod_list` にMODが入っていて、`modded/` も v0.107.1 が作った初期状態の進行になっている。そのため、更新後もこのコピーは起きず、ほぼ空のMOD側進行が表示される。今回の利用環境も、`mod_list` に PopSpireWomen があり `modded/profile1` が存在する状態だった（中身は記録しない）。

公式コピーを再び起こすには、共有の `settings.save` の `mod_list` を空にし、`modded/` を退避する必要がある。これは通常側の共有設定を書き換えることになり、MODの有効化状態も失われる。さらに、次節の Steam Cloud の同期で、コピーした直後のファイルが消える可能性が静的に読める。このため、この方法は採らない。

## Steam Cloud の扱い

`CloudSaveStore` はローカルに書いたあと、`.backup`/`.pre-repair` 以外を ISteamRemoteStorage にも書く（`ShouldSyncFileToCloud`）。Steam 側のローカルキャッシュは `<Steam>\userdata\<AccountID>\2868840\remotecache.vdf`（`time`・`size`・`sha`=SHA-1）と `remote\` で、MOD側のパスも `modded/profile1/saves/progress.save` などとして同期対象になっている（今回の利用環境で存在を確認）。

起動順は `ExecuteVeryEarly`（MOD初期化・公式コピー）→ `DoCloudSync` の順。`DoCloudSync` は `ShouldOverwriteCloudWithLocal` を確認する。クラウド同期が有効で、ローカルの `profile.save` があり、クラウドにファイルがあるときは `SyncCloudToLocal` を選ぶ。このとき **今のモード（MOD使用時は modded）のパス** について、`CloudSaveStore.SyncCloudToLocalInternal` が次のように動く。

- クラウドにあり、ローカルのファイル更新時刻がクラウドの時刻と**異なる**とき：クラウドの内容をダウンロードしてローカルを上書きし、ローカルの時刻をクラウドに合わせる（`SyncLocalTimestamp`）。比較は時刻だけで、内容（size/sha）は見ない。
- クラウドになく、ローカルにあるとき：ローカルのファイルと `.backup` を**削除する**（`Deleting ... because it does not exist on remote`）。
- 履歴フォルダは `SyncCloudToLocalDirectory` で処理する。クラウドの進行とローカルの進行の `unique_id` が同じとき（`CloudProfileMatch.IsSameProfile`）だけ、ローカルにしかないファイルを残す。

そのため、MOD側のファイルを外部から書き換えて時刻が変わると、次の起動でクラウドの旧版に戻る。新しく作ったファイルは消える。今回の利用環境では、ローカルの各ファイルの更新時刻とキャッシュの `time` が一致していた（同期済み）。ツールはこの規則に沿って次のように振る舞う。

1. クラウドが追跡していて、ローカルの時刻がクラウドの時刻と一致している `modded/profileN/saves/progress.save` だけを書き換える。書き換えたあとも元の更新時刻を保つので、ゲームは同期済みとみなしてローカルを使う。その後ゲームが進行を保存すると、統合後の内容がクラウドへ送られる。
2. `unique_id` はMOD側の値を残す。追加した履歴ファイルは、上の `IsSameProfile` の条件で残る。
3. クラウドにない `modded/profile.save` と `prefs.save` は作らない（起動時に消えるため）。`modded/profile.save` がなければ、ゲームは profile1 を開く。
4. ローカルの時刻がクラウドと違う、またはクラウドにMOD側の進行がない場合は、適用を拒否する。案内は「MODを有効にして一度起動・終了してから再実行」。別のPCから新しい進行が届いている可能性があるため、拒否する。
5. Steam アカウントでキャッシュが見つからない場合も拒否する。Steam Cloud を使っていないことを `--no-steam-cloud` で明示すれば進められる。

アセンションの欄は、キャラ別の到達値に加えて、そのキャラのアセンション用エポックが revealed のときだけ表示される（`StartRunLobby.IsAscensionEpochRevealed`）。統合ではエポックも進んでいる方へ揃えるので、通常側でアセンションが使えていればMOD側でも使える。

このツールは Steam のフォルダへは書き込まない。上のクラウド同期の挙動は静的な読み取りに基づく。**実際の Steam Cloud を有効にした起動では確認していない**（隔離検証は `--force-steam=off` のため、クラウドが働かない）。公式の初回コピーがクラウド同期で消える可能性も、静的な読み取りであり未確認。

## 方式と理由

| 候補 | 判断 |
| --- | --- |
| 公式の初回コピーを起こす | 共有 `settings.save` の書き換えと `modded/` の退避が要り、MOD一覧を失う。クラウドとの衝突もある。不採用 |
| 保存先の決定を変更する（Harmony/DLL） | PCK-only方針・DLL禁止に反する。不採用 |
| **通常側を読み取り専用にし、MOD側へ統合するツール** | 採用。ゲームの公式コピーと同じ範囲を基準に、既存のMOD側の進行を後退させずに統合する |

### 何をコピーし、何をしないか

| 対象 | 扱い | 理由 |
| --- | --- | --- |
| `progress.save` | 通常側を基準に、MOD側にしかない進行を統合して書く（下表） | アセンション・解放・エポックの本体 |
| `history/*.run` | MOD側に同名がないものだけを追加する。既存は上書きも削除もしない。`.run.backup` は対象外 | 公式コピーと同じく履歴を見られるようにする。ゲームが履歴として読むのは `.run` だけ（`RunHistorySaveManager.IsRunHistoryFile`） |
| `prefs.save` | MOD側にないときだけコピーする（クラウドが追跡しない場合は作らない） | MOD側で選んだ設定を変えない |
| `modded/profile.save` | ないときだけコピーする（クラウドが追跡しない場合は作らない） | 公式コピーと同じ |
| `current_run.save` / `current_run_mp.save` | **コピーしない** | 同じランを通常側とMOD側で二重に続けられ、結果が二重に記録されるため。マルチの保存はMOD一覧・Model IDのhashとも結び付く。公式コピーは複製するが、ここでは意図して異ならせる |
| `replays/` | コピーしない | 公式コピーも対象外 |
| `settings.save` | 触らない | 通常側と共有。MOD一覧もここにある |
| 通常側すべて | 読むだけ | 本Issueの前提 |

### `progress.save` の統合規則

基準は通常側の文書である。統合後の `schema_version` は通常側の値で、ゲームが読み込み時に移行する（V20→V27 のmigrationがある）。MOD側にしかない進行は、値が減らない向き（max・和集合）で残す。同じ入力で何度実行しても結果は同じになる。

| 区分 | フィールド | 規則 |
| --- | --- | --- |
| 識別 | `unique_id` | MOD側の値を残す（クラウドの同一プロフィール判定のため） |
| 解放 | `epochs` | idごとに状態の高い方。順位は `EpochState` 定数 none0 < no_slot1 < not_obtained2 < obtained_no_slot3 < obtained4 < revealed5 |
| 到達 | キャラ別 `max_ascension`・`highest_ascension_won`、`max_multiplayer_ascension`、`max_blitz_ascension` | 大きい方 |
| 済み一覧 | `ftue_completed`、`unlocked_achievements`、`discovered_*` | 和集合 |
| 解放の計数 | `total_unlocks` と `current_score` | 組で比較して大きい方。`current_score` は次の解放までのゲージ（`NGameOverScreen.AnimateScoreBar`）なので、単独でmaxを取らない |
| 統計 | キャラ別の勝敗・最長連勝・プレイ時間・バッジ、`card_stats`、`encounter_stats`、`enemy_stats`、`ancient_stats`、`floors_climbed` など | 項目ごとに大きい方。`fastest_win_time` は 0 以上で小さい方（-1 は記録なし）。両側の増分は合算しない（再実行で二重に数えないため） |
| 状態・好み | `current_streak`、`preferred_*`、`pending_*`、`enable_ftues`、Dread の連勝記録 | 通常側の値。変わったものは計画にnoteとして出す |

両側の `schema_version` が異なるときは、移行でModel IDが改名される（V22→V23、V24→V25 の `ReplaceModelIds`）。また V26→V27 でキャラ統計の配置が変わる（`standard_stats` などへの分割）。そのため次のように扱う。

- MOD側にしかないid（カード・レリック・エポック・キャラ等）は持ち込まない。
- 配置の異なる統計は統合しない。

これらで失われる値があると「NOT MERGED」と表示し、`--accept-regressions` なしでは適用しない。値はバックアップに残る。

未知の `schema_version`（21〜27以外）、未知のフィールド、型の不一致（schema 27のキャラ統計モードの `null` を含む。ゲームが `ClampCharacterModeStatsFields` で例外を出すため）、重複id、壊れたJSONは、その場で停止する。prefs/profile も既知のフィールドだけを受け付ける。

## 安全策

- 既定は dry-run。`apply`/`restore` は `--execute` を付けたときだけ書く。
- 書く直前に `SlayTheSpire2.exe` を確認する。そのexeの横の `override.cfg` から使用中の保存フォルダを判定し、対象と同じなら拒否する。判定できないときも拒否する。Steam アカウントでは `steam.exe` の実行中も拒否する。確認できないとき（PowerShell 不可など）も拒否する。
- `release_info.json` が調査済みの版（v0.115.0 / 5b7e59a8）でなければ `plan`/`apply` を拒否する。`inspect`/`restore` は更新後も使える。
- 書く前に `modded/` 全体を日時付きの別フォルダへコピーする（更新時刻を保持）。複製とSHA-256の一致を確かめてから書く。バックアップ先は保存フォルダの外に限る。
- 計画時と適用直前で `modded/` が変わっていたら書かない。書いたあとにSHA-256を照合し、通常側（`profileN`、`profile.save`、`settings.save`）の内容と時刻が変わっていないことも確認する。
- symlink を含む保存ツリーは拒否する。一時ファイルに書いてから置き換える。
- `restore` は manifest とスナップショットの一致を確認する。適用後にMOD側が変わっていれば（新しいランなど）拒否し、`--force` のときは現状を別に退避してから戻す。クラウドの時刻が進んでいれば、戻したファイルの時刻をクラウドに合わせる。こうすると、ゲームが戻した内容を残す。

## 使い方（開発者・検証用）

```bash
# 読むだけ: 両側の要約と計画（IDは表示しない）
python3 tools/progress/carryover.py plan --user-dir '/path/to/AppData/Roaming/SlayTheSpire2'

# 適用（ゲームとSteamを終了してから）
python3 tools/progress/carryover.py apply --user-dir '/path/to/AppData/Roaming/SlayTheSpire2' \
  --backup-root '/path/to/SlayTheSpire2-progress-backups' --execute

# 戻す（apply が表示したバックアップを指定）
python3 tools/progress/carryover.py restore --user-dir '/path/to/AppData/Roaming/SlayTheSpire2' \
  --backup '/path/to/SlayTheSpire2-progress-backups/sts2-progress-apply-<日時>' --execute
```

`--game-dir`・`--steam-dir` は既定でSteam標準の場所を探す。隔離コピーやオフラインのアカウント（`default/1`）には `--account-dir` を使う。テストは次のとおり。

```bash
python3 -m unittest discover -s tests/progress -p 'test_*.py' -v
```

合成データだけを使う。通常側が一切変わらないこと、バックアップから完全に戻ること、MOD側の進行が後退しないこと、不正・未知形式で止まること、二重実行で変わらないこと、クラウド時刻の扱い、プロセス判定を確認する。

## 制約と未確認

- 実際の Steam Cloud 有効時の起動は未確認（静的根拠のみ）。2台以上のPCでMOD側を遊ぶ場合、ゲームが統合後の進行を保存するまでの間、別のPCはクラウドの旧版を受け取る。
- 統合はMOD側への一方向。MOD側で進めた分は通常側へ戻さない（ゲームの案内と同じ。逆方向は #70 の対象外）。MODを入れたまま遊んだあとにツールを再実行すると、通常側の新しい進行は取り込まれ、MOD側の進行は保たれる。
- 統計は max であり、両側の増分の合計ではない。
- 新しいゲーム版では、保存の規則を再調査して `KNOWN_GAME_VERSIONS` を更新するまで `plan`/`apply` は止まる。
- 実ゲームでの確認範囲は [検証記録](../validation/progress-carryover/README.md) を参照。
