# 録画切り抜きの本番反映、バックアップ、ロールバック

この手順は今回の実装を Docker Compose 管理の本番 KonomiTV に反映するためのものです。本番作業は管理者から別途明示的な承認を受け、録画予定と視聴状況を確認してメンテナンス時間帯に行います。以下のパス・タグは実際の構成に合わせます。Phase 5ではここに記載した本番コマンドは実行していません。

## 反映候補を作る

1. 本番稼働中のイメージ ID とタグ、Compose のプロジェクト名・サービス名（現構成では `konomitv`）、適用中の Compose ファイル、設定とデータのマウント先、公開ポート、QSV デバイスを控える。イメージ ID と `custom/base` の対応を確認し、その後の本番独自変更も候補へ取り込んだことを差分で確認する。
2. 確定した開発コミットのクリーンな別 worktree で、ロックファイルを使い `client/` で `yarn install --frozen-lockfile` と `yarn build` を実行する。追跡済みの旧 `client/dist` ではなく、このビルドの成果物を用いる。
3. 実行中の本番イメージを変更せず、控えた ID を指す固定ローカルタグを別名で付けて基底にする。別のビルドコンテキストに新しい `client/dist` と機能差分のサーバーソースだけを置く。基底と `custom/base` が一致する構成では次の6ファイルを反映する。

   - `server/app/app.py`
   - `server/app/config.py`
   - `server/app/routers/VideosRouter.py`
   - `server/app/schemas.py`
   - `server/app/streams/VideoClipEncodingTask.py`
   - `server/app/streams/VideoClipJobs.py`

   イメージ内の `/code/client/dist` をビルド成果物一式で入れ替え、各サーバーファイルを `/code/server/app` 以下の同じ相対位置へ配置する。既存の起動コマンド、依存関係、FFmpeg、QSV ライブラリを継承し、リリースごとの固有タグを付ける。ビルドコンテキストには本番設定、DB、録画、JWT 署名鍵を入れない。
4. 候補イメージを隔離環境で起動する。DB は複製、録画は読み取り専用、ポートとログは専用にする。録画一覧・再生、MP4 書き出し・再ダウンロード、QSV 使用、起動時のエラー有無を確認する。候補タグとイメージ ID、ソースのコミット ID を記録する。開発専用のバックエンド制限やリレー設定は本番へ移植しない。

## バックアップ

- 保存先を本番データと別の容量に確保し、管理者のみアクセスできるようにする。Compose ファイル一式、環境ファイル、`config.yaml`、現行のイメージ ID と設定した復旧用タグを保存する。復旧用タグのイメージを `docker image save --output <専用バックアップ先の tar> <復旧用タグ>` で退避し、アーカイブのチェックサムを確認する。
- `server/data/database.sqlite` は SQLite の Backup API で整合性のあるスナップショットを作る。WAL 運用中の DB を単純にファイルコピーしない。次は本番側のパスを最初の引数、アクセス制限済みの新規保存先を2番目の引数に渡す例。

  ```bash
  python3 - "$PROD_DIR/server/data/database.sqlite" "$BACKUP_DIR/database.sqlite" <<'PY'
  import sqlite3
  import sys
  from pathlib import Path

  source = Path(sys.argv[1]).resolve(strict=True)
  destination = Path(sys.argv[2])
  destination.touch(mode=0o600, exist_ok=False)
  with sqlite3.connect(source.as_uri() + '?mode=ro', uri=True) as live:
      with sqlite3.connect(destination) as backup:
          live.backup(backup)
          assert backup.execute('PRAGMA integrity_check').fetchall() == [('ok',)]
  PY
  ```

- アカウントの継続利用に必要な JWT 署名鍵など、DB 以外の永続メタデータをアクセス制限付きで保存する。既に切り抜き機能を使っている環境では、保持が必要な完成ファイルと管理用 JSON をペアで `video-clips` から退避する。整合した組を保つため、対象の書き出しと転送が完了してから保存する。録画本体や既存キャプチャは現行の管理とバックアップ方針に従う。

## 本番切り替えと確認

1. メンテナンス開始直前に、バックアップが読み取れ、現行イメージの ID と復旧用タグが一致することを確認する。今回の差分には DB マイグレーションがなく、現行設定のまま保存期限24時間を使用できる。
2. 既存の本番 Compose ファイル一式を指定し、最後に `services.konomitv.image` だけを候補イメージへ変更するリリース用 Compose ファイルを重ねる。既存のプロジェクト名と作業ディレクトリを維持し、同一サービス・同一マウント・同一ポート・同一デバイスであることを確認する。例えば `docker compose -p "$PROD_PROJECT" -f "$PROD_DIR/docker-compose.yaml" -f "$PROD_DIR/docker-compose.override.yaml" -f "$RELEASE_OVERRIDE" config --images` で参照イメージを確認する。設定に秘密が含まれる場合は展開結果を共有しない。
3. 検証したファイルの組み合わせで `docker compose -p "$PROD_PROJECT" -f "$PROD_DIR/docker-compose.yaml" -f "$PROD_DIR/docker-compose.override.yaml" -f "$RELEASE_OVERRIDE" up -d --no-deps --no-build --pull never konomitv` を実行する。KonomiTV サービスの再作成による短い停止が発生する。
4. 既存 URL のバージョン API、ログインと録画一覧、実録画再生、短い MP4 書き出し・再ダウンロードを確認する。起動エラー、DB エラー、既存再生の不調、または切り抜きの繰り返し失敗があればロールバックする。

## ロールバック

1. 管理者が現行候補のログとエラーを保存する。旧イメージを復旧用タグから用意する。イメージをローカルに保存できていない場合はバックアップ tar を `docker image load --input <tar>` で読み込み、控えた ID を照合する。
2. 前節と同じ Compose プロジェクト・既存ファイルを使い、末尾のリリース用ファイルで参照するイメージを復旧用タグへ切り替え、同じ `up -d --no-deps --no-build --pull never konomitv` で旧版を起動する。今回のスキーマは同一なので、通常は稼働中に更新された DB を維持する。切り替えに際して機能固有の設定を追加していた場合は、旧版に対応する設定へ戻す。
3. DB 復元が必要な障害に限り、承認された停止時間に KonomiTV サービスだけを止める。現 DB と対応する WAL・SHM を復旧調査用の別名へ一緒に移し、整合性を確認したバックアップ DB と必要な永続メタデータを元のパス・所有権・権限で戻す。復元により取得後の更新が失われることを確認し、旧版を起動する。生成クリップは旧版で表示できない場合も保存ディレクトリに保持し、個別に扱う。
4. 元の URL でログイン、録画一覧、再生と既存設定を確認する。EDCB や Mirakurun はこの復旧の対象外。

## Phase 5 の確認記録

- `custom/base` からの機能差分とその呼び出し元を確認した。既存の録画・プレイヤー・認証・保存処理に沿った実装であること、依存関係やマイグレーションに変更がないことを確認した。デバッグ出力の残留は見つからず、検証で生成した MP4 とバックアップの試作ファイルを整理した。再現用のログと画面記録は開発環境内に保持した。
- Linux の隔離開発環境（HTTPS 17200、QSV は17210）で実録画を使用した。再生、タイムライン、範囲プレビューの停止と書き出し、Chromium で共有 API を模擬した1回の操作、ダウンロード・再取得・個別削除を確認した。FFmpeg の3画質、QSV、録画先頭と副音声の修正区間、処理中キャンセルと部分ファイルの回収も再確認した。PC・タブレット・スマートフォン相当の7画面幅を確認した。
- ESLint、TypeScript、ビルド、Ruff、Pyright、サーバーテスト55件が通過した。SQLite Backup API の手順を開発 DB で試し、読み取り専用で作ったスナップショットの整合性を確認した。
- iOS Safari の実機共有、Windows、本番反映・ロールバックの実行は未確認。公開中の開発環境7100と本番構成を維持し、最終検証で起動した2つの隔離コンテナは停止した。本番コンテナの ID、起動時刻、イメージ ID は作業前後で一致した。
