# 録画切り抜きの本番反映、バックアップ、ロールバック

Docker Compose 管理の KonomiTV を対象とする。録画、直近の予約、視聴、書き出し、ダウンロードの状況を確認してから切り替える。環境固有の値は非公開の作業記録に保存する。

## 反映候補を作る

1. 本番稼働中のイメージ ID とタグ、Compose のプロジェクト名・サービス名（現構成では `konomitv`）、適用中の Compose ファイル、設定とデータのマウント先、公開ポート、QSV デバイスを控える。OCI revision と Git タグを照合し、稼働コミットを含む既存の本番用ブランチに統合する。
2. 確定した開発コミットのクリーンな別 worktree で、ロックファイルを使い `client/` で `yarn install --frozen-lockfile` と `yarn build` を実行する。追跡済みの旧 `client/dist` ではなく、このビルドの成果物を用いる。
3. 実行中の本番イメージを変更せず、控えた ID を指す固定ローカルタグを別名で付けて基底にする。別のビルドコンテキストに新しい `client/dist` と機能差分のサーバーソースだけを置く。稼働コミットからのサーバー差分を照合し、変更・追加・削除に対応する。OCI revision に統合済みコミットを指定する。


   イメージ内の `/code/client/dist` をビルド成果物一式で入れ替え、各サーバーファイルを `/code/server/app` 以下の同じ相対位置へ配置する。既存の起動コマンド、依存関係、FFmpeg、QSV ライブラリを継承し、リリースごとの固有タグを付ける。ビルドコンテキストには本番設定、DB、録画、JWT 署名鍵を入れない。
4. 候補イメージを TCP 7100 の隔離環境で起動する。DB は複製、録画は読み取り専用、ポートとログは専用にする。録画一覧・再生、MP4 書き出し・再ダウンロード、QSV 使用、起動時のエラー有無を確認する。候補タグとイメージ ID、ソースのコミット ID を記録する。開発専用のバックエンド制限やリレー設定は本番へ移植しない。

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

1. メンテナンス開始直前に、バックアップが読み取れ、現行イメージの ID と復旧用タグが一致することを確認する。DB マイグレーションの有無と既存設定の互換性を確認する。
2. 既存の本番 Compose ファイル一式を指定し、最後に `services.konomitv.image` だけを候補イメージへ変更するリリース用 Compose ファイルを重ねる。既存のプロジェクト名と作業ディレクトリを維持し、同一サービス・同一マウント・同一ポート・同一デバイスであることを確認する。例えば `docker compose -p "$PROD_PROJECT" -f "$PROD_DIR/docker-compose.yaml" -f "$PROD_DIR/docker-compose.override.yaml" -f "$RELEASE_OVERRIDE" config --images` で参照イメージを確認する。設定に秘密が含まれる場合は展開結果を共有しない。
3. 検証したファイルの組み合わせで `docker compose -p "$PROD_PROJECT" -f "$PROD_DIR/docker-compose.yaml" -f "$PROD_DIR/docker-compose.override.yaml" -f "$RELEASE_OVERRIDE" up -d --no-deps --no-build --pull never konomitv` を実行する。KonomiTV サービスの再作成による短い停止が発生する。
4. 既存 URL のバージョン API、ログインと録画一覧、実録画再生、短い MP4 書き出し・再ダウンロードを確認する。起動エラー、DB エラー、既存再生の不調、または切り抜きの繰り返し失敗があればロールバックする。

## ロールバック

1. 管理者が現行候補のログとエラーを保存する。旧イメージを復旧用タグから用意する。イメージをローカルに保存できていない場合はバックアップ tar を `docker image load --input <tar>` で読み込み、控えた ID を照合する。
2. 前節と同じ Compose プロジェクト・既存ファイルを使い、末尾のリリース用ファイルで参照するイメージを復旧用タグへ切り替え、同じ `up -d --no-deps --no-build --pull never konomitv` で旧版を起動する。スキーマに互換性がある場合は、稼働中に更新された DB を維持する。切り替えに際して機能固有の設定を追加していた場合は、旧版に対応する設定へ戻す。
3. DB 復元が必要な障害に限り、承認された停止時間に KonomiTV サービスだけを止める。現 DB と対応する WAL・SHM を復旧調査用の別名へ一緒に移し、整合性を確認したバックアップ DB と必要な永続メタデータを元のパス・所有権・権限で戻す。復元により取得後の更新が失われることを確認し、旧版を起動する。生成クリップは旧版で表示できない場合も保存ディレクトリに保持し、個別に扱う。
4. 元の URL でログイン、録画一覧、再生と既存設定を確認する。EDCB や Mirakurun はこの復旧の対象外。

## 開発環境とリリース管理

- 開発環境専用の Compose ファイルとプロジェクト名を使用し、`docker compose -f "$STAGING_COMPOSE" up -d` で起動する。同じ構成の対象サービスを `stop` で停止し、専用のリレーがあればそれも停止する。永続データは保持する。
- 本番の動作確認後に、実際にビルドしたコミットへ既存の `v0.15.0-dev-clip.N` の形式で注釈付きタグを付ける。コミット・タグ・OCI イメージ ID の対応を記録する。配備結果だけの更新は実際にビルドしたコミットと区別する。
- 過去の切り替えは [Phase 6 の記録](archive/RECORDED_VIDEO_CLIP_PHASE6.md) を参照。

## v0.15.0-dev-clip.3 の配備

統合済みソース `3259e7e26a21ab237a4852b3294389e57bf14777` から、固定した旧本番イメージを基に、クリーンな worktree でビルドしたクライアント成果物とサーバーの対象差分を反映した。イメージ ID は `sha256:b7b1ec90cc48696bc6f5d713233412da9f1669fb92c3b4dcbcfd26eac48be623`。本番用ブランチは `feature/recorded-video-clip-export`。配備後の記録の更新は Docker イメージのソースに含まれない。

開発環境の候補では開発専用のバックエンド分離設定を使い、本番と同じ QSV の書き出しを確認した。本番では旧タグを保持し、Compose オーバーライドのイメージだけを差し替えた。起動時のデータベース移行はなかった。旧版へ戻す場合は退避したオーバーライドを復元し、KonomiTV のサービスだけを再作成する。バックアップの実パスと切り替えログは管理者用の非公開作業記録に保存する。 [Phase 7.4 の記録](archive/RECORDED_VIDEO_CLIP_PHASE74.md)
