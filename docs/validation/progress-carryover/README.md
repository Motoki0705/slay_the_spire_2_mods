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

### 4. 隔離コピーでのゲーム起動

Steamのインストールを隔離フォルダーへ複製し、`override.cfg` で専用のユーザーフォルダー `PopSpireWomenQA_Progress_20261220` を指定した。`--force-steam=off` と別の `--log-file` で起動し、v0.115.0 がタイトル画面まで起動することを確認した。この版が新規に作る `default/1/profile1/saves/progress.save`（schema 27）を、ツールの形式検証が受理することも確認した。

## 未確認

- **MODを有効にした隔離コピーで引継ぎ後のキャラ選択画面を撮影すること。** 期限を優先したため行っていない。ゲームが統合後の `progress.save` を読み込み、アセンション・解放を表示することは、実ゲームでは確認していない。根拠は、形式がゲームの書式と一致すること（通常側のファイルをバイト単位で再現できる）と、静的調査だけ。
- Steam Cloud を有効にした実起動での挙動（時刻が同じならローカルを残し、統合後の内容を次の保存でアップロードすること）。隔離検証はオフラインのため、クラウドが働かない。
- Windows上のPythonでの直接実行（WSLでのみ確認）。
- Pop Spire Women 0.2.0（v0.107.1 向け）の v0.115.0 での動作。ユーザーの判断で確認不要とされた。
