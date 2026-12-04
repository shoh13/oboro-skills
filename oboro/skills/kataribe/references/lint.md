# 検査の詳細（lint）

SKILL.md の「検査の入口（lint・verify）」の詳細な規則。


```bash
uv run --project <プラグインのルート> kataribe lint <project>
```

音声は合成しない（TTS も Docker も不要）。`build` も、TTS を呼ぶ前に同じ検査をする。成功すると、標準出力に `lint: 成功（警告 N 件）` の1行を出す（警告の本文は標準エラー）。

- 失敗（終了コード1）: `title` がない（空白だけも含む）、行の `speaker` がない、行の `speaker` が許可リスト（ずんだもん、四国めたん、春日部つむぎ、雨晴はう、あんこもん）にない、3人目の話者が出る、行の `expression` が空でない文字列でない、`script.json` の構造の誤り、章が1つもない、行が1つもない章、空の `text`、シーン ID・章 ID の重複、シーン ID・章 ID が空・空白だけ（重複した ID と、その場所を示す。大文字小文字だけが違うシーン ID は通り、`shoot` だけが失敗する）、台本のシーンに対応する `<section data-scene="…">` が `scenes.html` にない、同じ `data-scene` の `section` が `scenes.html` に2つ以上ある（ID と場所を示す）、`description` が文字列でない、`sources` の構造の誤り（`title`、`url` が文字列でない、`url` が `http`・`https` で始まらない、`url` にホスト名がない（`https://`、`http:///x` など。`localhost` やポート番号つきは通る））（エラーに項目の場所が出る）。
- 警告（続行）: `scenes.html` の `section`（`data-scene` が空のものを含む）が、台本のどのシーンにも対応しない（`警告: scenes.html の◯行目: …`）、1行が60字を超える字幕、読みが未登録の英単語（英字2文字以上で、行に `reading` がなく、`readings.json` の表記にも含まれないもの）、台本で使う話者が `kataribe assets` の `素材なし`（配布元のページ、zip の名前、置き場所を示す。失敗にはしないが、そのままでは `build` が失敗する）。
- 字幕の表示速度が1秒7.5字を超える警告は、音声の長さが要るので、`lint` では出さない。`readings` が音声クエリから計算した長さで事前に出し、`build` が音声合成のあとに実測の長さで出す（`readings.md` の「字幕の表示速度」）。
