#!/usr/bin/env python3
"""Deck IR v2.0（スキーマ・決定的コンパイラ・IR パッチ・3-Way マージ・ルーター・チャート）の単体試験。"""

from __future__ import annotations

import copy
import importlib.util
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

SCRIPTS_DIR = Path(__file__).resolve().parent
sys.path.insert(0, str(SCRIPTS_DIR))

import compile_deck  # noqa: E402
import deck_chart  # noqa: E402
import deck_geometry as G  # noqa: E402
import deck_merge  # noqa: E402
import deck_patch  # noqa: E402
import deck_schema as S  # noqa: E402
import qa_check  # noqa: E402

FIXTURES = SCRIPTS_DIR / "fixtures"
SAMPLE_IR = FIXTURES / "deck-ir-sample.json"
SAMPLE_HTML = FIXTURES / "html-deck-v2-sample.html"


def _has_playwright() -> bool:
    try:
        return importlib.util.find_spec("playwright") is not None and importlib.util.find_spec("playwright.sync_api") is not None
    except ModuleNotFoundError:
        return False


def sample_ir() -> dict:
    return json.loads(SAMPLE_IR.read_text(encoding="utf-8"))


def node(ir: dict, slide_id: str, node_id: str) -> dict:
    slide = next(s for s in ir["slides"] if s["slideId"] == slide_id)
    return next(n for n, _ in S.iter_nodes(slide["nodes"]) if n["id"] == node_id)


class SchemaTest(unittest.TestCase):
    def test_sample_is_valid(self):
        self.assertEqual(S.validate(sample_ir()), [])

    def test_rejects_raw_hex_external_url_duplicate_ids_and_unknown_refs(self):
        ir = sample_ir()
        node(ir, "sl_03", "nd_box_redis")["style"]["fill"] = "#FF0000"
        ir["assets"]["img_x"] = {"mime": "image/png", "dataUri": "https://example.com/a.png"}
        node(ir, "sl_03", "nd_box_db")["id"] = "nd_box_edge"
        ir["slides"][0]["layoutId"] = "ly_missing"
        ir["slides"][2]["fragments"][0]["targets"][0]["subTarget"] = "item:li_nope"
        errors = "\n".join(S.validate(ir))
        self.assertIn("token:--name", errors)
        self.assertIn("data: URI", errors)
        self.assertIn("duplicate id 'nd_box_edge'", errors)
        self.assertIn("unknown layout", errors)
        self.assertIn("subTarget", errors)

    def test_token_overrides_may_hold_hex_but_not_css_injection(self):
        ir = sample_ir()
        ir["meta"]["tokenOverrides"] = {"--accent": "#C41E16"}
        self.assertEqual(S.validate(ir), [])
        ir["meta"]["tokenOverrides"] = {"--accent": "red; } body { display:none"}
        self.assertTrue(any("unsafe value" in e for e in S.validate(ir)))
        ir["meta"]["tokenOverrides"] = {"--container-max": "10rem"}
        self.assertTrue(any("not a swappable" in e for e in S.validate(ir)))

    def test_body_text_with_issue_number_is_not_a_color(self):
        ir = sample_ir()
        node(ir, "sl_01", "nd_lead01")["blocks"][0]["runs"][0]["text"] = "PR #128 と #abc の件"
        self.assertEqual(S.validate(ir), [])

    def test_script_json_escapes_closing_script_and_line_separators(self):
        out = S.script_json("deck-ir", {"t": "</script><b>\u2028"})
        self.assertNotIn("</script><b>", out[: out.rindex("</script>")])
        self.assertIn("\\u2028", out)
        html = f"<html><body>{out}</body></html>"
        self.assertEqual(S.extract_ir(html), {"t": "</script><b>\u2028"})


class CompileTest(unittest.TestCase):
    def setUp(self):
        self.tokens = compile_deck.load_theme_tokens("swiss-technical", data_dir=Path(tempfile.mkdtemp()))

    def test_committed_fixture_is_fresh_and_byte_identical(self):
        """コミット済みの v2 サンプルは、サンプル IR から再生成した結果とバイト単位で一致する（決定性と鮮度）。"""
        out = compile_deck.compile_deck(sample_ir(), self.tokens)["html"]
        self.assertEqual(out, SAMPLE_HTML.read_text(encoding="utf-8"))

    def test_recompile_from_embedded_ir_is_identical(self):
        html = SAMPLE_HTML.read_text(encoding="utf-8")
        ir = S.extract_ir(html)
        self.assertEqual(compile_deck.compile_deck(ir, self.tokens)["html"], html)
        manifest = S.extract_manifest(html)
        self.assertEqual(manifest["irSha256"], S.ir_sha256(ir))
        self.assertEqual(manifest["schemaVersion"], "2.0")

    def test_output_contract(self):
        html = SAMPLE_HTML.read_text(encoding="utf-8")
        self.assertIn('data-doc-type="html-deck"', html)
        self.assertNotIn("contenteditable=", html)
        self.assertNotIn("data-wb-", html)
        self.assertNotIn('data-section-id="sec-07"', html, "hidden slides are excluded from the compiled DOM")
        self.assertIn('data-step="2" data-effect="emphasize"', html)
        self.assertIn("@page { size: A4 landscape; margin: 0; }", html)
        self.assertIn("{{", S.default_master()["chrome"][2]["template"])
        self.assertNotIn("{{", html.split('<script type="application/json"')[0])
        runtime = compile_deck.RUNTIME_JS_PATH.read_text(encoding="utf-8")
        self.assertLessEqual(len(runtime.splitlines()), 150)

    def test_static_qa_v2_passes_and_detects_tampering(self):
        code, report = qa_check.run_qa(SAMPLE_HTML, driver="static")
        self.assertEqual(code, 2, report["violations"])
        self.assertTrue(report["static"]["deckV2"]["irSha256Match"])
        with tempfile.TemporaryDirectory() as tmp:
            bad = Path(tmp) / "bad.html"
            text = SAMPLE_HTML.read_text(encoding="utf-8")
            bad.write_text(text.replace("READ FLOW · 03", "READ FLOW · 99", 1).replace('<p class="b"', '<p contenteditable="true" class="b"', 1), encoding="utf-8")
            # 描画側だけでなく IR 側を書き換えると irSha256 が一致しなくなる
            ir_start = text.index('id="deck-ir"')
            bad2 = Path(tmp) / "bad2.html"
            bad2.write_text(text[:ir_start] + text[ir_start:].replace("READ FLOW · 03", "READ FLOW · 99", 1), encoding="utf-8")
            code, report = qa_check.run_qa(bad, driver="static")
            self.assertEqual(code, 1)
            self.assertTrue(any("編集用の属性" in v for v in report["violations"]))
            code, report = qa_check.run_qa(bad2, driver="static")
            self.assertEqual(code, 1)
            self.assertTrue(any("irSha256" in v for v in report["violations"]))

    def test_preview_mode_renders_one_slide_with_step_state_and_geometry(self):
        res = compile_deck.compile_deck(sample_ir(), self.tokens, mode="preview", slide_id="sl_03", preview_step=1)
        self.assertIn('class="sidecar-preview"', res["html"])
        self.assertEqual(res["html"].count('class="slide"'), 1)
        self.assertNotIn("deck-ir", res["html"])
        self.assertIn('data-item-id="li_02" data-step="2" data-effect="appear" class="step-hidden"', res["html"])
        geo = res["geometry"]["sl_03"]
        self.assertEqual(geo["nd_diag03"], {"x": 56.0, "y": 140.0, "w": 680.0, "h": 492.0})
        self.assertIn("nd_box_redis", geo)
        self.assertIn("cn_edge_redis", res["connectors"]["sl_03"])
        hidden = compile_deck.compile_deck(sample_ir(), self.tokens, mode="preview", slide_id="sl_07")
        self.assertIn('data-slide-id="sl_07"', hidden["html"])

    def test_mobile_reading_order_follows_reflow_order_and_inserts_free_nodes(self):
        ir = sample_ir()
        slide = ir["slides"][2]
        slide["nodes"].append({"id": "nd_free", "kind": "text", "transform": {"x": 760, "y": 120, "w": 200, "h": 20}, "blocks": [{"type": "p", "runs": [{"text": "補足"}]}]})
        ctx = compile_deck.SlideCtx(ir, slide, 3, 6, None)
        order = compile_deck.reading_order(ctx, slide["nodes"])
        ranked = sorted(order, key=order.get)
        self.assertEqual(ranked[:2], ["nd_kicker03", "nd_title03"])
        self.assertLess(order["nd_free"], order["nd_diag03"])
        self.assertLess(order["nd_diag03"], order["nd_bullets03"])

    def test_cli_compiles_ir_json_and_reports_schema_errors(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "out.html"
            r = subprocess.run([sys.executable, str(SCRIPTS_DIR / "compile_deck.py"), str(SAMPLE_IR), "-o", str(out)], capture_output=True, text=True)
            self.assertEqual(r.returncode, 0, r.stderr)
            self.assertTrue(out.is_file())
            broken = Path(tmp) / "broken.json"
            ir = sample_ir()
            ir["slides"][0]["nodes"][0]["kind"] = "blob"
            broken.write_text(json.dumps(ir), encoding="utf-8")
            r = subprocess.run([sys.executable, str(SCRIPTS_DIR / "compile_deck.py"), str(broken), "-o", str(out)], capture_output=True, text=True)
            self.assertEqual(r.returncode, 1)
            self.assertIn("kind", r.stderr)


class PatchTest(unittest.TestCase):
    def test_ops_and_inverses_round_trip(self):
        ir = sample_ir()
        original = copy.deepcopy(ir)
        ops = [
            {"op": "set", "path": ["slides", "sl_03", "nodes", "nd_diag03", "nodes", "nd_box_redis", "transform", "y"], "value": 200},
            {"op": "insert", "path": ["slides"], "index": 1, "value": {**copy.deepcopy(ir["slides"][5]), "slideId": "sl_new", "sectionId": "sec-new",
                                                                       "nodes": [], "fragments": []}},
            {"op": "move", "path": ["slides", "sl_06"], "index": 0},
            {"op": "remove", "path": ["slides", "sl_02", "nodes", "nd_note02"]},
            {"op": "unset", "path": ["slides", "sl_01", "speakerNotes"]},
            {"op": "set", "path": ["meta", "tokenOverrides", "--accent"], "value": "#0B5CAD"},
        ]
        inverse = deck_patch.apply_ops(ir, ops)
        self.assertEqual(ir["slides"][0]["slideId"], "sl_06")
        self.assertEqual(S.validate(ir), [])
        deck_patch.apply_ops(ir, inverse)
        self.assertEqual(ir, original)

    def test_failed_batch_is_rolled_back(self):
        ir = sample_ir()
        before = copy.deepcopy(ir)
        with self.assertRaises(deck_patch.PatchError):
            deck_patch.apply_ops(ir, [
                {"op": "set", "path": ["meta", "title"], "value": "x"},
                {"op": "remove", "path": ["slides", "sl_nope"]},
            ])
        self.assertEqual(ir, before)

    def test_ai_patch_keeps_human_overrides_and_allows_content(self):
        ir = sample_ir()
        text_path = ["slides", "sl_03", "nodes", "nd_diag03", "nodes", "nd_box_edge", "blocks", 1, "runs", 0, "text"]
        new_ir, _ = deck_patch.apply_patch(ir, [{"op": "set", "path": text_path, "value": "ホットキーを 30 秒吸収"}])
        self.assertEqual(deck_patch.get_at(new_ir, text_path), "ホットキーを 30 秒吸収")
        move = {"op": "set", "path": ["slides", "sl_03", "nodes", "nd_diag03", "nodes", "nd_box_edge", "transform", "x"], "value": 90}
        with self.assertRaises(deck_patch.OverrideProtectedError) as cm:
            deck_patch.apply_patch(ir, [move])
        conflict = next(c for c in cm.exception.conflicts if c["prop"] == "transform.x")
        self.assertEqual((conflict["entityId"], conflict["human"], conflict["ai"]), ("nd_box_edge", 40, 90))
        for blocked in (
            {"op": "remove", "path": ["slides", "sl_03", "nodes", "nd_diag03", "nodes", "nd_box_edge"]},
            {"op": "remove", "path": ["slides", "sl_03"]},
            {"op": "set", "path": ["slides", "sl_03", "nodes", "nd_diag03", "nodes", "nd_box_edge", "provenance", "pinnedProps"], "value": []},
        ):
            with self.assertRaises(deck_patch.OverrideProtectedError):
                deck_patch.apply_patch(ir, [blocked])
        allowed, _ = deck_patch.apply_patch(ir, [move], allow_override=("nd_box_edge",))
        self.assertEqual(node(allowed, "sl_03", "nd_box_edge")["transform"]["x"], 90)
        human, _ = deck_patch.apply_patch(ir, [move], actor="human")
        self.assertEqual(node(human, "sl_03", "nd_box_edge")["transform"]["x"], 90)

    def test_cli_applies_patch_recompiles_and_returns_exit_3_when_protected(self):
        with tempfile.TemporaryDirectory() as tmp:
            target = Path(tmp) / "deck.html"
            target.write_bytes(SAMPLE_HTML.read_bytes())
            patch = Path(tmp) / "patch.json"
            patch.write_text(json.dumps({"steps": [{"op": "set", "path": ["slides", "sl_01", "nodes", "nd_title01", "blocks", 0, "runs", 0, "text"], "value": "読取キャッシュ基盤 改訂版"}]}), encoding="utf-8")
            r = subprocess.run([sys.executable, str(SCRIPTS_DIR / "deck_patch.py"), str(target), str(patch)], capture_output=True, text=True)
            self.assertEqual(r.returncode, 0, r.stderr)
            self.assertIn("読取キャッシュ基盤 改訂版", target.read_text(encoding="utf-8"))
            code, report = qa_check.run_qa(target, driver="static")
            self.assertEqual(code, 2, report["violations"])
            patch.write_text(json.dumps([{"op": "set", "path": ["slides", "sl_03", "nodes", "nd_diag03", "nodes", "nd_box_edge", "transform", "y"], "value": 300}]), encoding="utf-8")
            before = target.read_bytes()
            r = subprocess.run([sys.executable, str(SCRIPTS_DIR / "deck_patch.py"), str(target), str(patch)], capture_output=True, text=True)
            self.assertEqual(r.returncode, 3)
            self.assertIn("OverrideProtectedError", r.stderr)
            self.assertEqual(target.read_bytes(), before)
            r = subprocess.run([sys.executable, str(SCRIPTS_DIR / "deck_patch.py"), str(target), str(patch), "--base-ir-sha", "0" * 64], capture_output=True, text=True)
            self.assertEqual(r.returncode, 4)


class MergeTest(unittest.TestCase):
    def test_independent_changes_auto_merge(self):
        base = sample_ir()
        local = copy.deepcopy(base)
        remote = copy.deepcopy(base)
        node(local, "sl_01", "nd_title01")["transform"]["y"] = 240
        local["meta"]["tokenOverrides"]["--accent"] = "#0B5CAD"
        local["slides"].insert(1, {**copy.deepcopy(base["slides"][6]), "slideId": "sl_local", "sectionId": "sec-local", "nodes": []})
        node(remote, "sl_03", "nd_bullets03")["blocks"][0]["items"][0]["runs"][1]["text"] = ": 30 秒だけ返す。"
        remote["slides"].append({**copy.deepcopy(base["slides"][6]), "slideId": "sl_remote", "sectionId": "sec-remote", "nodes": []})
        del remote["slides"][4]
        res = deck_merge.merge3(base, local, remote)
        self.assertTrue(res["autoMerged"], res["conflicts"])
        merged = res["merged"]
        self.assertEqual(node(merged, "sl_01", "nd_title01")["transform"]["y"], 240)
        self.assertEqual(merged["meta"]["tokenOverrides"]["--accent"], "#0B5CAD")
        self.assertEqual(node(merged, "sl_03", "nd_bullets03")["blocks"][0]["items"][0]["runs"][1]["text"], ": 30 秒だけ返す。")
        ids = [s["slideId"] for s in merged["slides"]]
        self.assertEqual(ids, ["sl_01", "sl_local", "sl_02", "sl_03", "sl_04", "sl_06", "sl_07", "sl_remote"])
        self.assertEqual(res["errors"], [])

    def test_same_property_conflict_and_resolutions(self):
        base = sample_ir()
        local = copy.deepcopy(base)
        remote = copy.deepcopy(base)
        node(local, "sl_03", "nd_box_redis")["transform"]["y"] = 210
        node(remote, "sl_03", "nd_box_redis")["transform"]["y"] = 180
        res = deck_merge.merge3(base, local, remote)
        self.assertFalse(res["autoMerged"])
        key = res["conflicts"][0]["key"]
        self.assertEqual(key, "slides/sl_03/nodes/nd_diag03/nodes/nd_box_redis/transform/y")
        self.assertEqual(res["conflicts"][0]["entity"], ["slides", "sl_03", "nodes", "nd_diag03", "nodes", "nd_box_redis"])
        self.assertEqual(node(deck_merge.merge3(base, local, remote, {key: "remote"})["merged"], "sl_03", "nd_box_redis")["transform"]["y"], 180)
        self.assertEqual(node(deck_merge.merge3(base, local, remote, {key: "local"})["merged"], "sl_03", "nd_box_redis")["transform"]["y"], 210)
        both = deck_merge.merge3(base, local, remote, {key: "both"})
        self.assertTrue(both["autoMerged"])
        self.assertEqual(node(both["merged"], "sl_03", "nd_box_redis")["transform"]["y"], 180)
        self.assertEqual(node(both["merged"], "sl_03", "nd_box_redis_l1")["transform"]["y"], 210)
        self.assertEqual(S.validate(both["merged"]), [])

    def test_delete_versus_modify_is_a_conflict(self):
        base = sample_ir()
        local = copy.deepcopy(base)
        remote = copy.deepcopy(base)
        local["slides"] = [s for s in local["slides"] if s["slideId"] != "sl_06"]
        node(remote, "sl_06", "nd_title06")["blocks"][0]["runs"][0]["text"] = "変更"
        res = deck_merge.merge3(base, local, remote)
        self.assertEqual([c["key"] for c in res["conflicts"]], ["slides/sl_06"])
        kept = deck_merge.merge3(base, local, remote, {"slides/sl_06": "remote"})["merged"]
        self.assertIn("sl_06", [s["slideId"] for s in kept["slides"]])


class GeometryTest(unittest.TestCase):
    def test_orthogonal_route_avoids_obstacles_and_is_deterministic(self):
        a = G.Rect(0, 0, 100, 60)
        b = G.Rect(400, 300, 100, 60)
        wall = G.Rect(150, -50, 60, 400)
        pts = G.route_orthogonal((100, 30), "right", (400, 330), "left", [wall])
        self.assertEqual(pts, G.route_orthogonal((100, 30), "right", (400, 330), "left", [wall]))
        self.assertEqual(pts[0], (100, 30))
        self.assertEqual(pts[-1], (400, 330))
        for p, q in zip(pts, pts[1:]):
            self.assertTrue(p[0] == q[0] or p[1] == q[1], "segments are axis-aligned")
            self.assertFalse(G._seg_hits(p, q, wall), f"segment {p}->{q} crosses the wall")
        self.assertLessEqual(len(pts), 6)
        del a, b

    def test_connector_follows_moved_box(self):
        ir = sample_ir()
        tokens = compile_deck.load_theme_tokens("swiss-technical", data_dir=Path(tempfile.mkdtemp()))
        first = compile_deck.compile_deck(ir, tokens, mode="preview", slide_id="sl_03")["connectors"]["sl_03"]["cn_redis_db"]["points"]
        node(ir, "sl_03", "nd_box_db")["transform"]["x"] = 0
        node(ir, "sl_03", "nd_box_db")["transform"]["y"] = 380
        moved = compile_deck.compile_deck(ir, tokens, mode="preview", slide_id="sl_03")["connectors"]["sl_03"]["cn_redis_db"]["points"]
        self.assertNotEqual(first, moved)
        self.assertEqual(moved[-1], (300.0, 380.0))

    def test_stack_layout_fill_hug_and_center(self):
        master = S.default_master()
        kids = [
            {"id": "a", "transform": {"w": 100, "h": 40}},
            {"id": "b", "transform": {"w": 100, "h": 10}, "constraints": {"sizingY": "fill"}},
        ]
        out = G.stack(G.Rect(0, 0, 200, 200), kids, master, "stack-v", 10, 5)
        self.assertEqual(out["a"], G.Rect(5, 5, 190, 40))
        self.assertEqual(out["b"], G.Rect(5, 55, 190, 140))
        centered = G.stack(G.Rect(0, 0, 200, 200), kids[:1], master, "vertical", 10, 0, "center")
        self.assertEqual(centered["a"].y, 80)

    def test_shrink_text_steps_and_lower_bound(self):
        master = S.default_master()
        long = {"kind": "text", "role": "body", "autoFit": "shrink-text", "blocks": [{"type": "p", "runs": [{"text": "あ" * 120}]}]}
        scale, overset = G.fit_scale(long, master, G.Rect(0, 0, 400, 140))
        self.assertIn(scale, (0.92, 0.85))
        warn = {**long, "autoFit": "warn"}
        self.assertEqual(G.fit_scale(warn, master, G.Rect(0, 0, 400, 60)), (1.0, True))


class ChartTest(unittest.TestCase):
    def _spec(self, ctype: str, values: list[str], rows: list) -> dict:
        cols = [{"key": "c", "label": "区分"}] + [{"key": v, "label": v, "unit": "ms"} for v in values]
        return {"chartType": ctype, "data": {"columns": cols, "rows": rows}, "encoding": {"category": "c", "values": values},
                "annotations": [{"type": "threshold", "value": 50, "label": "上限"}], "options": {"showGrid": True}}

    def test_every_chart_type_produces_primitives_within_bounds(self):
        rows2 = [["A", 10, 20], ["B", -5, 30], ["C", 40, 10]]
        for ctype in S.CHART_TYPES:
            vals = ["v1", "v2"] if ctype in ("bar", "stacked-bar", "line", "area", "scatter") else ["v1"]
            rows = [r[: 1 + len(vals)] for r in rows2]
            res = deck_chart.chart_primitives(self._spec(ctype, vals, rows), 600, 360)
            self.assertFalse(res["warnings"], ctype)
            texts = [p for p in res["prims"] if p["t"] == "text"]
            self.assertTrue(texts, ctype)
            for p in res["prims"]:
                if p["t"] == "rect":
                    self.assertGreaterEqual(p["x"], -0.01, ctype)
                    self.assertLessEqual(p["x"] + p["w"], 600.01, ctype)
                if p["t"] == "text":
                    self.assertGreaterEqual(p["size"], 12, ctype)
        multi = deck_chart.chart_primitives(self._spec("bar", ["v1", "v2"], [r[:3] for r in rows2]), 600, 360)
        self.assertIn(("hatch", "token:--border-strong"), multi["patterns"], "2 系列目はモノクロでも区別できる塗りパターンを使う")


@unittest.skipUnless(_has_playwright(), "playwright not installed")
class DeckPlaywrightTest(unittest.TestCase):
    def test_v2_fixture_passes_playwright_qa_with_a4_landscape_pdf(self):
        with tempfile.TemporaryDirectory() as tmp:
            code, report = qa_check.run_qa(SAMPLE_HTML, driver="playwright", pdf_dir=Path(tmp))
            self.assertEqual(code, 0, report["violations"])
            pdf = report["pdf"]
            self.assertEqual(pdf["pageCount"], 6)
            self.assertTrue(pdf["orientationValid"])
            self.assertTrue(all(abs(b["widthPt"] - 841.89) <= 4 and abs(b["heightPt"] - 595.28) <= 4 for b in pdf["mediaBoxes"]))
            labels = {r["viewportLabel"]: r for r in report["browser"]}
            self.assertEqual(labels["print-a4-landscape"]["printHiddenSteps"], [])
            self.assertEqual(labels["desktop-1280"]["nodeOversetCount"], 0)

    def test_node_overset_and_runtime_fragments(self):
        from playwright.sync_api import sync_playwright

        ir = sample_ir()
        node(ir, "sl_06", "nd_prim06")["transform"]["h"] = 60
        tokens = compile_deck.load_theme_tokens("swiss-technical", data_dir=Path(tempfile.mkdtemp()))
        with tempfile.TemporaryDirectory() as tmp:
            bad = Path(tmp) / "overset.html"
            bad.write_text(compile_deck.compile_deck(ir, tokens)["html"], encoding="utf-8")
            code, report = qa_check.run_qa(bad, driver="playwright")
            self.assertEqual(code, 1)
            self.assertTrue(any("Overset" in v and "nd_prim06" in v for v in report["violations"]), report["violations"])
        with sync_playwright() as p:
            browser = p.chromium.launch()
            page = browser.new_page(viewport={"width": 1280, "height": 800})
            page.goto(SAMPLE_HTML.resolve().as_uri() + "#sec-03")
            page.keyboard.press("g")
            hidden = "[...document.querySelectorAll('.slide.is-current [data-step]')].filter(e => getComputedStyle(e).visibility === 'hidden').length"
            self.assertEqual(page.evaluate(hidden), 3)
            page.keyboard.press("ArrowRight")
            self.assertEqual(page.evaluate(hidden), 2)
            for _ in range(3):
                page.keyboard.press("ArrowRight")
            self.assertEqual(page.evaluate("document.querySelector('.slide.is-current').dataset.slideId"), "sl_04")
            self.assertEqual(page.evaluate("location.hash"), "#sec-04")
            scale = page.evaluate("getComputedStyle(document.querySelector('.slide.is-current .slide-stage')).transform")
            self.assertNotEqual(scale, "none")
            browser.close()


if __name__ == "__main__":
    unittest.main()
