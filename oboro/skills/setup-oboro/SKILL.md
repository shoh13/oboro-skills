---
name: setup-oboro
description: "この端末での oboro の環境設定（org-roam のノートの置き場、capture テンプレートの正本、個人の ADR の置き場、kataribe の立ち絵の素材と成果物の置き場など）を調べ、ユーザーに確かめてから、リポジトリの外の設定ファイルに書く。秘密の値は書かない。「oboro の設定をして」「/setup-oboro」で使う。"
disable-model-invocation: true
allowed-tools: Bash(python3 "${CLAUDE_PLUGIN_ROOT}/scripts/oboro_config.py" check)
---

# setup-oboro

oboro のスキルのうち、端末ごとに違う値を使うものは、この設定ファイルを読む。今は org-file-conventions が `[org]`、adr-recorder が `[destination]`、kataribe（動画とスライド）が `[kataribe]`、shitate（単一 HTML 資料）が `[shitate]` を使う。

## 設定ファイル

- **場所。** `~/.config/oboro/config.toml`。環境変数 `OBORO_CONFIG` があれば、そのパス。`printenv OBORO_CONFIG` をこのまま実行して確かめる（変数展開を含むコマンドは Claude Code が事前に検査できない）。`OBORO_CONFIG` は、別の場所に置くときや試験のときだけ使う。
- **形式。** TOML。キーは下の表のものだけ。パスと名前だけを書き、トークン、パスワード、API キーなどの秘密の値は書かない。`~` は読む側がホームに展開する。
- **説明。** 各キーの直前の行に、表の「意味」と「使うスキル」を `# 意味。使うスキル: 名前` の形の TOML のコメントで書く。説明を値（`description` のキーなど）として持たないのは、読む側がキーの値を文字列として読めなくなり、表にないキーの確認にもかかるため。
- **dotfiles での管理。** このファイルを dotfiles に置き、home-manager なら `xdg.configFile."oboro/config.toml".source` で置ける。

| キー | 意味 | 使うスキル | 例 |
| --- | --- | --- | --- |
| `org.dir` | org-roam のノートの置き場（`org-roam-directory`） | org-file-conventions | `"~/repo/05_org"` |
| `org.memo_dir` | 手でタイトルを入れて作るメモの置き場 | org-file-conventions | `"~/repo/05_org/roam"` |
| `org.capture_config` | capture テンプレートを定義しているファイル | org-file-conventions | `"~/dotfiles/home-manager/doom.d/config.org"` |
| `org.memo_template` | `org-capture-templates` の、手でタイトルを入れて作るメモのキー | org-file-conventions | `"m"` |
| `org.node_template` | `org-roam-capture-templates` の、ノード検索から作るときのキー | org-file-conventions | `"d"` |
| `org.shell_init` | org-babel の shell ブロックで `source` するファイル（非対話シェルで PATH を通すため） | org-file-conventions | `["~/.local/share/google-cloud-sdk/path.zsh.inc"]` |
| `destination.adr_dir` | 個人の ADR（1つの Repo のコードに閉じない設計判断）の置き場。指示ファイルやルールのページが保存先を決めていないときだけ使う | adr-recorder | `"~/notes/adr"` |
| `kataribe.output_dir` | 成果物（動画、スライドなど）と立ち絵素材を置く1つのルート。成果物はこの下の `<プロジェクトのディレクトリ名>-<パスから作る8文字>` に出し、立ち絵素材はこの下の `assets/`（または直下）から読む。既定はなく、書かなければ kataribe の `build` などは `--out` なしでは止まる。コマンドの `--out` は成果物だけを変える | kataribe | `"~/Movies/kataribe"` |
| `kataribe.char_sources` | （互換用の任意上書き）立ち絵素材だけを `kataribe.output_dir` の外に置くときに書く。成果物と素材が分かれ、`kataribe assets` が警告する。環境変数 `KATARIBE_CHAR_SOURCES` があれば、そちらを優先する | kataribe | `"~/Downloads/kataribe-assets"` |
| `shitate.data_dir` | （任意上書き）shitate の追加テーマ（`themes/`）、参考資料メモ（`references/`）、教訓（`lessons.jsonl`）の置き場。書かなければ `~/.config/oboro/shitate` を使う。環境変数 `SHITATE_DATA_DIR` があれば、そちらを優先する | shitate | `"~/dotfiles/oboro/shitate"` |

書いたファイルの冒頭は次の形になる。

```toml
# setup-oboro が書く。秘密の値は書かない。

[org]
# org-roam のノートの置き場（org-roam-directory）。使うスキル: org-file-conventions
dir = "~/repo/05_org"
# 手でタイトルを入れて作るメモの置き場。使うスキル: org-file-conventions
memo_dir = "~/repo/05_org/roam"
```

## 手順

1. 設定ファイルのパスを確かめ、あれば読む。ある値は今の値として扱う。
2. 足りない値を、この端末から調べる。推測で書かず、見つけた根拠（ファイルと行）を添えて候補にする。
   - `org.dir`：Emacs の設定（`config.org`、`config.el`、`init.el` など）の `org-roam-directory` と `org-directory`。
   - `org.capture_config`：`org-capture-templates` を定義しているファイル。
   - `org.memo_template`・`org.node_template`：そのファイルにあるテンプレートのキーと説明。
   - `org.memo_dir`：メモのテンプレートがファイルを作る先。
   - `org.shell_init`：`.zshrc` などでだけ PATH を通しているコマンドの初期化ファイル（gcloud の `path.zsh.inc` など）。
   - `destination.adr_dir`：個人の ADR をすでに置いているディレクトリ（Repo の `docs/adr/` ではないもの）をユーザーに尋ね、中の ADR のファイルを根拠にする。ディレクトリは作らない。指示ファイルやそれが参照するルールのページが保存先を決めている端末では、そちらが先に使われ、この値は使われないと添える。
   - `kataribe.output_dir`：成果物と立ち絵素材を置く1つのルート。常に候補にし、利用者が設定するのは原則このキーだけにする。次の 2 つを調べて根拠にする。
     - 立ち絵素材：`printenv KATARIBE_CHAR_SOURCES`、今の設定の `kataribe.char_sources`、以前の既定の置き場の ZIP と PSD（`find ~/Movies/kataribe -maxdepth 2 \( -name '*.zip' -o -name '*.psd' \)`）。
     - 成果物：`video.html` と `slides.pptx` の場所（`mdfind -onlyin ~ -name video.html` と `mdfind -onlyin ~ -name slides.pptx`。何も返らなければ `find ~ -maxdepth 6 -path ~/Library -prune -o -name video.html -print -o -name slides.pptx -print`）。親が `out` で、その隣に `script.json` があれば以前の既定（`<project>/out`）。親の名前が `<名前>-<8文字>` なら、その上のディレクトリをルートとして使っている。
     提案するルートは、ユーザーが指定した場所、なければいま使っているルート（`assets/` に ZIP・PSD があるディレクトリか、`<名前>-<8文字>` の成果物があるディレクトリ）。根拠がない端末（素材も成果物も見つからない）では、既定を書かない。値を空のままにして、候補（`~/Movies/kataribe` など）を示し、ルートをユーザーに尋ねる。答えがなければ書かない。
     成果物と素材が分かれている端末（成果物が `<project>/out` にあり、素材が `~/Movies/kataribe/assets` にある、など）では、分かれていることと、見つけたそれぞれのパスを根拠として示す。既存の成果物と素材は移さない。移す手順を示す。成果物は、設定を書いたあとの `kataribe build` が、`<project>/out` に成果物があると新しい出力先と `mv` のコマンドを警告に出すので、それに従う。素材は、ZIP か PSD を `<ルート>/assets/` に移す。
   - `kataribe.char_sources`：互換用の任意上書き。立ち絵素材をルートの外のディレクトリに分けておきたいと、ユーザーが言ったときだけ候補にし、通常は書かない。`printenv KATARIBE_CHAR_SOURCES` に値があれば、そちらが優先され、成果物と素材が分かれていると添える。
   - `shitate.data_dir`：任意上書き。shitate の追加テーマや教訓を `~/.config/oboro/shitate` 以外の場所（dotfiles 配下など）に置きたいとユーザーが言ったときだけ書く。`printenv SHITATE_DATA_DIR` に値があれば、そちらが優先されると添える。
   見つからない値は空のままにして、ユーザーに聞く。使わない値は書かない。値のない節（`[destination]` など）は書かない。`org.dir` は `[org]` を書くときに必須で、決まらなければ `[org]` を書かない。ほかの値は欠けてもよい。欠けたときの動き方は、使うスキルが決める。
   - `[org]` の値：org-file-conventions の手順 0 の表。
   - `destination.adr_dir`：adr-recorder が、これまでどおり保存先を尋ねる。
   - `kataribe.output_dir`：既定のルートはない。kataribe の `build`・`slides`・`shoot`・`verify`・`layout`・`mp4` は、`--out` がなければ出力せずに終了コード 1 で止まり、`/setup-oboro` と `--out` を案内する。`kataribe assets` は止まらず、最後の行で未設定であることを示す。素材は、`KATARIBE_CHAR_SOURCES` か `kataribe.char_sources` があればそこから読む。
   - `kataribe.char_sources`：書かなければ、素材も `kataribe.output_dir` の `assets/` と直下から読む（`kataribe.output_dir` もなければ未設定）。
   - `shitate.data_dir`：書かなければ `~/.config/oboro/shitate` を既定として使う。
3. すべての値と根拠を表で示し、そのまま書くか、直すかを確かめる。
4. 確かめた値だけで、ファイル全体を書き直す（何度実行しても同じ結果になる）。冒頭に「setup-oboro が書く。秘密の値は書かない。」とコメントを書き、書くキーの直前にだけ、表から作った説明のコメントを書く（書かないキーの説明は書かない）。コメントも毎回表から作り直すので、手で足したコメントは残らない。表にないキーは足さない。書いたら `python3 "${CLAUDE_PLUGIN_ROOT}/scripts/oboro_config.py" check` で確かめる。`検査: OK` が出れば、TOML として読め、表にないキーと型の違いがない（コメントは値にならないので影響しない）。エラーが出たら直して、もう一度 check する。
5. 書いたパスと、次のセッションから使われることを伝える。dotfiles で管理するときの置き方も 1 行で示す。

## 禁止事項

- 秘密の値を書かない。また聞き出さない（設定ファイルは共有される可能性があるため）。
- 設定ファイル以外のファイル（Emacs の設定、dotfiles など）を書き換えない。

