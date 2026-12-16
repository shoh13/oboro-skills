import json

import pytest
from conftest import SCRIPT, make_project, out_of, run_build
from fake_art import ART_TERMS_URL

VOICEVOX_TERMS = "https://voicevox.hiroshiba.jp/term/"
ZUNKO_TERMS = "https://zunko.jp/con_ongen_kiyaku.html"


def open_page(browser, project):
    assert run_build(project).returncode == 0
    page = browser.new_page()
    page.set_default_timeout(5000)
    page.goto((out_of(project) / "video.html").as_uri())
    return page


def about_part(page, name: str):
    return page.query_selector(f"#kataribe-about [data-about='{name}']")


def test_概要欄は_プレーヤーの下に常時表示され_使った声のクレジットだけが出る(browser, project):
    page = open_page(browser, project)

    about = page.query_selector("#kataribe-about")
    assert about and about.is_visible()
    controls = page.query_selector("#kataribe-controls")
    assert controls
    assert about.bounding_box()["y"] >= controls.bounding_box()["y"] + controls.bounding_box()["height"]
    credits = about_part(page, "credits")
    assert credits
    assert "VOICEVOX:ずんだもん" in credits.inner_text()
    assert "立ち絵: テスト（ずんだもん）" in credits.inner_text()
    assert "四国めたん" not in credits.inner_text()
    page.close()


def test_声が四国めたんなら_四国めたんのクレジットだけが出る(browser, tmp_path):
    project = make_project(tmp_path / "metan", script=json.loads(json.dumps(SCRIPT, ensure_ascii=False).replace("ずんだもん", "四国めたん")))
    page = open_page(browser, project)

    credits = about_part(page, "credits")
    assert credits
    assert "VOICEVOX:四国めたん" in credits.inner_text()
    assert "立ち絵: テスト（四国めたん）" in credits.inner_text()
    assert "ずんだもん" not in credits.inner_text()
    page.close()


def test_利用条件は_声と立ち絵の規約へのリンクを別タブで安全に開く形で示す(browser, project):
    page = open_page(browser, project)

    links = page.eval_on_selector_all(
        "#kataribe-about [data-about='terms'] a",
        "els => els.map(e => ({href: e.href, target: e.target, rel: e.rel}))",
    )
    assert [link["href"] for link in links] == [VOICEVOX_TERMS, ZUNKO_TERMS, ART_TERMS_URL]
    for link in links:
        assert link["target"] == "_blank"
        assert "noopener" in link["rel"] and "noreferrer" in link["rel"]
    page.close()


def test_説明文は_HTMLとして解釈されず_改行を保って表示される(browser, tmp_path):
    description = "1行目です。\n<b>2行目</b>と&amp;です。\n<script>window.injected = true</script>"
    project = make_project(tmp_path / "desc", script={**SCRIPT, "description": description})
    page = open_page(browser, project)

    part = about_part(page, "description")
    assert part
    assert "1行目です。\n<b>2行目</b>と&amp;です。\n<script>window.injected = true</script>" in part.inner_text()
    assert page.query_selector("#kataribe-about b") is None
    assert page.evaluate("window.injected") is None
    page.close()


def test_出典は_タイトルをリンクの文字にして別タブで安全に開く形で順に並ぶ(browser, tmp_path):
    sources = [
        {"title": "公式ドキュメント", "url": "https://example.com/docs?a=1&b=2"},
        {"title": "解説記事 <1>", "url": "http://example.org/article"},
    ]
    project = make_project(tmp_path / "src", script={**SCRIPT, "sources": sources})
    page = open_page(browser, project)

    links = page.eval_on_selector_all(
        "#kataribe-about [data-about='sources'] a",
        "els => els.map(e => ({text: e.textContent, href: e.href, target: e.target, rel: e.rel}))",
    )
    assert [(link["text"], link["href"]) for link in links] == [
        ("公式ドキュメント", "https://example.com/docs?a=1&b=2"),
        ("解説記事 <1>", "http://example.org/article"),
    ]
    for link in links:
        assert link["target"] == "_blank"
        assert "noopener" in link["rel"] and "noreferrer" in link["rel"]
    page.close()


def test_説明文も出典もないとき_その部分は出さず_クレジットと利用条件は出る(browser, project):
    page = open_page(browser, project)

    assert about_part(page, "description") is None
    assert about_part(page, "sources") is None
    assert about_part(page, "credits") is not None
    assert about_part(page, "terms") is not None
    page.close()


@pytest.mark.parametrize("description", ["   ", "\n\n", "\t", "　　", " \n\t　 "], ids=["スペース", "改行", "タブ", "全角スペース", "混在"])
def test_descriptionが空白だけのとき_説明の部分は出ず_エラーも警告も出ない(browser, tmp_path, description):
    from conftest import run_lint

    project = make_project(tmp_path / "blank", script={**SCRIPT, "description": description})
    lint = run_lint(project)
    assert lint.returncode == 0, lint.stderr
    assert lint.stderr == ""
    built = run_build(project)
    assert built.returncode == 0, built.stderr
    assert "description" not in built.stderr
    page = browser.new_page()
    page.goto((out_of(project) / "video.html").as_uri())

    assert about_part(page, "description") is None
    assert "説明" not in (page.inner_text("#kataribe-about"))
    assert about_part(page, "credits") is not None
    page.close()


def test_descriptionが空文字のときも_説明の部分は出ない(browser, tmp_path):
    project = make_project(tmp_path / "empty", script={**SCRIPT, "description": ""})
    page = open_page(browser, project)

    assert about_part(page, "description") is None
    page.close()


def test_中身のあるdescriptionは_前後の空白も含めて加工せずに表示される(browser, tmp_path):
    project = make_project(tmp_path / "pad", script={**SCRIPT, "description": "\n  本文です  \n"})
    page = open_page(browser, project)

    part = about_part(page, "description")
    assert part
    assert "本文です" in part.inner_text()
    assert page.evaluate("document.querySelector(\"#kataribe-about [data-about='description'] p\").textContent") == "\n  本文です  \n"
    page.close()


def test_概要欄HTMLには声と立ち絵のクレジットと更新後の規約URLが含まれる(tmp_path, monkeypatch):
    from kataribe.project import load_project
    from kataribe.render import render_about

    monkeypatch.delenv("KATARIBE_CHAR_DEFS", raising=False)
    script = {
        "title": "規約確認",
        "chapters": [
            {
                "id": "c1",
                "title": "章",
                "scenes": [
                    {
                        "id": "s1",
                        "lines": [
                            {"speaker": "春日部つむぎ", "text": "あーしだよ"},
                            {"speaker": "雨晴はう", "text": "僕です"},
                        ],
                    }
                ],
            }
        ],
    }
    project = load_project(make_project(tmp_path / "p", script=script, scenes='<section data-scene="s1"></section>'))
    html = render_about(project)

    assert "VOICEVOX:春日部つむぎ" in html
    assert "VOICEVOX:雨晴はう" in html
    assert "立ち絵: 坂本アヒル" in html  # どの版の素材もなければ、priority の大きい 3.0 の定義を使う
    assert "https://tachie.net/w/z7PAuEP0Pi" in html
    assert "立ち絵: 雨晴はう公式立ち絵 v2.0" in html
    assert "https://tsumugi-official.studio.site/rule" in html
    assert "https://amehau.com/rules/amehare-hau-rule" in html
    assert "wixsite.com" not in html
