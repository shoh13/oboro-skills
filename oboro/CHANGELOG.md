# 変更履歴

oboro プラグインの版ごとの変更です。版は `.claude-plugin/plugin.json` と `.codex-plugin/plugin.json` の `version` で、0.15.0 から記録します。

## 0.15.0

### 互換性のない変更

- **kataribe の成果物の既定の出力先。** 設定（`kataribe.output_dir`）がない端末の出力先を、`<project>/out` から `~/Movies/kataribe/<プロジェクトのディレクトリ名>-<パスから作る8文字>` に変えました。立ち絵素材の既定（`~/Movies/kataribe/assets`）と同じルートの下にそろえるためです。設定がある端末の出力先は変わりません。
- **`kataribe assets` の最後の行。** `出力先の既定: …` をやめ、成果物と立ち絵素材の置き場を両方示す `置き場: …` にしました。素材だけを `KATARIBE_CHAR_SOURCES` か `kataribe.char_sources` で別の場所にしていると、`警告: 成果物と立ち絵素材の置き場が分かれています。…` になります。
- **`出力先: …` の行。** `--out` を付けないときは、設定の有無にかかわらず、標準エラーに出します。

### 移行

ツールは、既存の成果物と立ち絵素材を移しません。

1. 以前の既定の `<project>/out` に `video.html` か `slides.pptx` があると、`--out` を付けない `build`・`slides`・`shoot`・`verify`・`layout`・`mp4` が警告します。警告には、新しい出力先と、移すコマンド（`mkdir -p <ルート> && mv <project>/out <新しい出力先>`）が入ります。新しい出力先がまだないうちに、そのコマンドで移します。
2. 移さずに使い続けるときは、各コマンドに `--out <project>/out` を付けます。
3. 立ち絵素材を `KATARIBE_CHAR_SOURCES` や `kataribe.char_sources` でルートの外に置いているときは、`kataribe assets` の最後の行の警告で場所を確かめます。そろえるなら、ZIP か PSD を `<ルート>/assets/` に移し、上書きを外します。
4. `/setup-oboro` を実行すると、ルートを根拠つきで提案し、確かめてから `kataribe.output_dir` に書きます。

### そのほか

- kataribe：成果物と立ち絵素材の置き場を、1 つの関数（`kataribe.output.places`）で決めるようにしました。`build`・`slides`・`shoot`・`verify`・`layout`・`mp4`・`assets` が同じ結果を使います。
- setup-oboro：`kataribe.output_dir` を常に候補にします。成果物と素材が分かれている端末では、分かれていることとそれぞれの場所を根拠として示します。
