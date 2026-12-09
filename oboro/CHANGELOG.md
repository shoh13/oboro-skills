# 変更履歴

oboro プラグインの版ごとの変更です。版は `.claude-plugin/plugin.json` と `.codex-plugin/plugin.json` の `version` で、0.15.0 から記録します。

## 0.15.0

### 互換性のない変更

- **kataribe の既定の置き場をなくしました。** 成果物と立ち絵素材は、oboro の設定ファイルの `kataribe.output_dir`（ルート）の下だけに置きます。成果物は `<ルート>/<プロジェクトのディレクトリ名>-<パスから作る8文字>`、素材は `<ルート>/assets/`（と直下）です。
  - これまでは、設定がない端末の成果物は `<project>/out`、素材は `~/Movies/kataribe/assets` と `~/Movies/kataribe` の直下で、置き場が分かれていました。どちらの既定もなくしました。
  - 設定もコマンドの `--out` もなければ、`build`・`slides`・`shoot`・`verify`・`layout`・`mp4` は推測で出力せず、終了コード 1 で止まります。止まるときは、`/setup-oboro` で `kataribe.output_dir` を書く方法と、`--out` を付ける方法を示します。
  - `kataribe assets` は止まりません。最後の行が `置き場: 未設定です。…` になり、設定の方法を示します。
  - 素材だけを変える上書き（`KATARIBE_CHAR_SOURCES`、`kataribe.char_sources`）は、これまでどおり使えます。成果物と素材が分かれると、`kataribe assets` の最後の行が警告します。
- **以前の既定 `<project>/out` は使いません。** 読みも変えもしません。`<project>/out` に `video.html` か `slides.pptx` があると、次の案内を出します。
  - 設定があるとき：新しい出力先に出し、新しい出力先と、移す `mv` のコマンドを警告します。
  - 設定がなく止まるとき：止まる理由に続けて、`<project>/out` に成果物があることと、`--out <project>/out` で使い続けられることを示します。
- **`kataribe assets` の最後の行。** `出力先の既定: …` をやめました。成果物と素材の置き場を両方示す `置き場: …` か、分かれているときの `警告: 成果物と立ち絵素材の置き場が分かれています。…` か、未設定のときの `置き場: 未設定です。…` のどれかになります。
- **`出力先: …` の行。** `--out` を付けないときは、標準エラーに毎回出します。

### 移行の手順

ツールは、既存の成果物と立ち絵素材を移しません。

1. `/setup-oboro` を実行して、ルートを決めて `kataribe.output_dir` に書きます。setup-oboro は、今ある素材（`~/Movies/kataribe` など）と成果物（`<project>/out` など）を探して根拠に示します。根拠がなければ既定を書かず、候補を示して尋ねます。
2. 立ち絵素材を、ZIP か PSD のまま `<ルート>/assets/` に置きます。これまでの既定の `~/Movies/kataribe/assets` に置いていて、ルートを `~/Movies/kataribe` にしたなら、そのままで読めます。
3. 成果物は、設定を書いたあとに `--out` を付けずに `build` などを実行すると、警告に新しい出力先と `mv` のコマンドが出ます。新しい出力先がまだないうちに、そのコマンドで移します。
4. 移さずに使い続けるときは、各コマンドに `--out <project>/out` を付けます。設定を書かなくても、この方法で作れます。
5. 素材を `KATARIBE_CHAR_SOURCES` や `kataribe.char_sources` でルートの外に置いているときは、`kataribe assets` の最後の行の警告で場所を確かめます。そろえるなら、素材を `<ルート>/assets/` に移して上書きを外します。

### そのほか

- kataribe：成果物と立ち絵素材の置き場を、1 つの関数（`kataribe.output.places`）で決めるようにしました。`build`・`slides`・`shoot`・`verify`・`layout`・`mp4`・`assets` が同じ結果を使います。
- kataribe：素材から書き出した画像のキャッシュ（`~/.cache/kataribe/characters`）の置き場は変えていません。
- setup-oboro：`kataribe.output_dir` を常に候補にします。成果物と素材が分かれている端末では、分かれていることとそれぞれの場所を根拠として示します。根拠のない端末では既定を書かず、尋ねます。
- eval `kataribe--pptx`：setup.sh が、隔離した HOME の設定ファイルに作業ディレクトリの下の `kataribe.output_dir` を書きます。採点は `sky/out/` と `kataribe/sky-<8文字>/` の両方の `*.pptx` を受け付けます。
