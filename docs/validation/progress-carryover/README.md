# 進行の引継ぎ (#70) の検証記録

| 項目 | 内容 |
| --- | --- |
| 日付 | 2026-12-20（JST） |
| 対象版 | Slay the Spire 2 **v0.115.0 / commit 5b7e59a8**（Windows、MegaDot 4.5.1-m.14） |
| ツール | `tools/progress/carryover.py` 1.0.0 |
| 環境 | WSL2 上の Python 3。ゲームは Windows 側 |

## 確認したこと

### 1. 静的調査

保存先の切替、公式の初回コピー、Steam Cloud の同期規則は、`sts2.dll` のILを読み取り専用で調べた。型名・メソッド名・文字列の根拠は [開発記録](../../development/progress-carryover.md) にある。DLLはロードも実行もしていない。

### 2. 自動テスト（合成データのみ）

```bash
python3 -m unittest discover -s tests/progress -p 'test_*.py' -v
```

結果は **50件すべて成功**。実プロフィールの内容は一切使っていない。

- `tests/progress/test_progress_merge.py`（21件）：形式検証（未知のschema 20/28・未知フィールド・型・重複・未知のエポック状態・壊れたJSON・別schemaの配置）、出力の書式（CRLF・末尾改行なし・BOM許容）、統合の規則。統合の規則は、どちらの側も後退しないこと、冪等であること、別schema間でIDを持ち込まないこと、flat/nested配置、`fastest_win_time`、解放数とスコアを組で扱うこと、バッジを扱う。
- `tests/progress/test_carryover.py`（29件）：`plan`/`inspect`/`--execute` なしの `apply` が何も書かないこと。IDを表示しないこと。適用後も通常側（`profile1/`・`profile.save`・`settings.save`）の内容と時刻が同じであること。バックアップの完全一致。履歴の追加。`current_run` を複製しないこと。2回目は無操作であること。再実行で通常側の新しい進行を取り込み、MOD側の進行を残すこと。`modded/` がない場合の初回コピー。拒否の条件：ゲームが同じ保存先で実行中、判定できないゲームプロセス、Steam実行中、プロセス確認の失敗、未知の版、未知・壊れた形式、クラウドと未同期、クラウドにMOD側の進行がない、クラウドキャッシュなし、`NOT MERGED` の明示なし、保存フォルダー内のバックアップ先、symlink。別の保存先を使う隔離コピーは拒否しないこと。`restore` について：完全に戻ること、`modded/` がなかった状態へ戻すこと、適用後の変更があると拒否し `--force` では退避してから戻すこと、クラウド時刻への合わせ、壊れたバックアップの拒否、版の更新後も使えること。

### 3. 実データのコピーでのリハーサル

利用者の実プロフィールとSteam Cloudのローカルキャッシュを、非公開の一時フォルダーへ**コピー**した。そのコピーに対して、プロセス確認だけを無効にして `apply --execute` → 再実行 → `restore --execute` を行った。実プロフィールには書き込んでいない。内容（ID・統計・ラン）はここに記録しない。

| 確認 | 結果 |
| --- | --- |
| 形式検証 | 通常側（schema 25）、MOD側（v0.107.1 が作った schema 21）ともに受理 |
| 計画 | `progress.save` の統合1件と、MOD側にない履歴の追加。`NOT MERGED` なし。`BLOCKED` なし。クラウドが追跡しない `modded/profile.save` は作らない |
| 適用後 | MOD側の `progress.save` が通常側の到達アセンション・エポックを持ち、MOD側の `unique_id` を保つ。更新時刻はクラウドキャッシュの `time` と一致 |
| 2回目 | `operations: none (already up to date)`。新しいバックアップは作らない |
| restore | ユーザーフォルダー全体のファイル一覧（パス・サイズ・更新時刻）のhash、MOD側の各ファイルのSHA-256が、どちらも適用前と一致 |

この過程で、ゲームがクラウドとの比較に**時刻だけ**を使う点（`SyncCloudToLocalInternal` の `DateTimeOffset` 比較）を反映した。適用後の2回目に「クラウドと未同期」と誤って止まらないよう、`local_matches_cloud` の判定を修正した。

### 4. 隔離コピーでの実ゲーム確認（合成データ）

Steamのインストールを隔離フォルダーへ複製した。`override.cfg` で専用のユーザーフォルダー `PopSpireWomenQA_Progress_20261220` を指定し、`--force-steam=off`（オフラインのアカウント `default/1`）と別の `--log-file` で起動した。起動前には毎回 `SlayTheSpire2.exe` が動いていないことを確認した。

1. MODなしで起動し、ゲームに初期の進行（schema 27）を作らせて終了した。
2. その通常側の `progress.save` を**合成データ**に書き換えた。内容は、Silent・Regent・Necrobinder の解放、Ironclad A5・Silent A3・Regent A1、各キャラのエポック。
3. 隔離コピーの `mods/` に、manifestだけの検証用MOD `ProgressProbe`（PCK・DLLなし）を置いた。`settings.save` の `mod_list` で有効にして起動すると、ログは `--- RUNNING MODDED! --- Loaded 1 mods`。MOD一覧が空ではないので公式の初回コピーは起きず、ゲームは新しい `modded/profile1` を作った。利用者と同じ「既にMOD側がある」状態である。
4. `carryover.py apply --account-dir … --execute` を実行し、MODを有効のまま起動した。

| 引継ぎ前（MOD有効） | 引継ぎ後（MOD有効） | 引継ぎ後（MOD有効） |
| --- | --- | --- |
| ![引継ぎ前：Ironcladのみ解放、アセンション表示なし](before-modded-character-select.jpg) | ![引継ぎ後：Ironclad A5、Silent・Regent・Necrobinder解放](after-ironclad-a5.jpg) | ![引継ぎ後：Silent A3](after-silent-a3.jpg) |
| Ironcladのみ解放。アセンションの欄なし。メニューに「年代記」「コレクション」なし | 3キャラの解放とIronclad **A5** が表示された | Silent **A3** |

画像は1920×1080の撮影を1280幅のJPEGへ縮小した。データは合成のため、個人の統計やIDは写っていない。表示版は v0.115.0。

この確認で見つかったことと、修正したこと。

- **null のキャラ統計モードで起動時に例外が出る。** 最初の合成データには `standard_stats_multiplayer: null` があった。ゲームは `ProgressState.ClampCharacterModeStatsFields` で `NullReferenceException` を出し、起動エラーになった（ファイルは壊されず、終了後に元の状態を確認した）。検証は null を受け付けていたので、**nested配置のモード値に null を許さない**よう変更し、テストを追加した。統合は null を新しく作らない。ゲームが自分で書いたファイルには null が入らないと考えられる（入っていればゲーム自身がこの例外で起動できない）。
- **アセンションの表示には、キャラ別のアセンション用エポックが必要。** エポックが足りない合成データでは、ログに `CHARACTER.IRONCLAD has not revealed the Ascension Epoch, disabling Ascension.` が出て、欄が出なかった。これはゲームの仕様で、ツールの統合（エポックも通常側の状態へ揃える）とは矛盾しない。実データでは、通常側でアセンションが使えていれば必要なエポックも通常側にある。
- **実行中のゲームを検出して拒否した。** 隔離コピーが同じ保存先で動いている間に `apply --execute` を実行すると、`error: not safe to write now` で止まった。
- **restore。** 適用後にゲームがMOD側へ書いていたので、`restore --execute` は拒否した。`--force` を付けると、現状を `pre-restore` として退避してから戻し、MOD側の全ファイルがバックアップのスナップショットとSHA-256で一致した。

### 5. 実データの統合結果を隔離コピーで読み込む（画像は非公開）

3. の非公開コピーで得た統合結果の `progress.save`（schema 25）を、隔離コピーのMOD側へ一時的に置いた。そのうえで、`ProgressProbe` を有効にして起動した。

- ログ：`Migrating SerializableProgress from v25 to v26` → `v26 to v27` → `Successfully migrated SerializableProgress from v25 to v27`。`[ERROR]` と例外は0件。未知のカード・遭遇IDの警告が出たが、これは通常側のデータに含まれる旧IDで、致命的ではない（`IsFatal = False`）。
- キャラ選択：通常側で解放済みのキャラがすべて選べ、アセンションの欄も表示された（到達値までの選択矢印あり）。
- 個人の進行が写るため、撮影した画像はコミットせず、確認後に削除した。隔離ユーザーフォルダーからも、実データ由来のファイルを削除した。

## 未確認

- Steam Cloud を有効にした実起動での挙動。時刻が同じならローカルを残し、統合後の内容を次の保存でアップロードする、という点は静的根拠だけで確認している。隔離検証はオフラインのため、クラウドが働かない。
- 実プロフィールへの適用そのもの（親が手順に従って行う）。
- Windows上のPythonでの直接実行（WSLでのみ確認）。
- Pop Spire Women 0.2.0（v0.107.1 向け）の v0.115.0 での動作。ユーザーの判断で確認不要とされた。検証では、manifestだけのMODでMOD用の保存領域へ切り替えた。
