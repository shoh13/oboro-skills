#!/usr/bin/env python3
"""Deck IR v2.0（スキーマ・決定的コンパイラ・IR パッチ・3-Way マージ・ルーター・チャート）の単体試験。"""

from __future__ import annotations

import copy
import importlib.util
import io
import json
import os
import subprocess
import sys
import tempfile
import unittest
import xml.etree.ElementTree as ET
import zipfile
from pathlib import Path

SCRIPTS_DIR = Path(__file__).resolve().parent
sys.path.insert(0, str(SCRIPTS_DIR))

import compile_deck  # noqa: E402
import deck_chart  # noqa: E402
import deck_lessons  # noqa: E402
import export_pptx  # noqa: E402
import import_deck_v1  # noqa: E402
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
        for text in ("PR #128 と #abc の件", "修正 (#128)", "Issue: #123", "#128"):
            node(ir, "sl_01", "nd_lead01")["blocks"][0]["runs"][0]["text"] = text
            ir["slides"][0]["speakerNotes"]["markdown"] = text
            self.assertEqual(S.validate(ir), [], text)
        node(ir, "sl_01", "nd_lead01")["style"] = {**node(ir, "sl_01", "nd_lead01").get("style", {}), "fill": "#128"}
        self.assertTrue(any("raw hex" in e or "fill" in e for e in S.validate(ir)))

    def test_script_json_escapes_closing_script_and_line_separators(self):
        out = S.script_json("deck-ir", {"t": "</script><b>\u2028"})
        self.assertNotIn("</script><b>", out[: out.rindex("</script>")])
        self.assertIn("\\u2028", out)
        html = f"<html><body>{out}</body></html>"
        self.assertEqual(S.extract_ir(html), {"t": "</script><b>\u2028"})
        self.assertNotIn("<", out[out.index(">") + 1: out.rindex("</script>")])

    def test_markup_in_role_align_weight_and_asset_size_is_rejected(self):
        bad = 'x"><img src=x onerror=alert(1)>'
        cases = [
            lambda ir: node(ir, "sl_01", "nd_lead01").__setitem__("role", bad),
            lambda ir: node(ir, "sl_01", "nd_lead01").__setitem__("align", bad),
            lambda ir: ir["masters"][0]["chrome"][1].__setitem__("align", bad),
            lambda ir: ir["masters"][0]["typography"]["body"].__setitem__("weight", "700;color:red"),
            lambda ir: ir["assets"].__setitem__("img_x", {"mime": "image/png", "dataUri": "data:image/png;base64,AA", "width": bad, "height": 1}),
        ]
        for i, mutate in enumerate(cases):
            ir = sample_ir()
            mutate(ir)
            self.assertTrue(S.validate(ir), f"case {i} must be rejected")
        ir = sample_ir()
        node(ir, "sl_01", "nd_lead01")["role"] = bad
        with self.assertRaises(S.DeckIrError):
            compile_deck.compile_deck(ir, compile_deck.load_theme_tokens("swiss-technical", data_dir=Path(tempfile.mkdtemp())))

    def test_align_change_recorded_in_human_overrides_stays_valid(self):
        ir = sample_ir()
        lead = node(ir, "sl_01", "nd_lead01")
        lead["align"] = "center"
        # Sidecar（model.js）が文字揃えの変更を記録する形
        lead["provenance"]["humanOverrides"]["align"] = {"value": "center", "updatedAt": "2026-12-24T10:00:00+09:00", "txId": "tx_1"}
        lead["provenance"]["humanOverrides"]["role"] = {"value": "lead", "updatedAt": "2026-12-24T10:00:00+09:00", "txId": "tx_2"}
        self.assertEqual(S.validate(ir), [])
        compile_deck.compile_deck(ir, compile_deck.load_theme_tokens("swiss-technical", data_dir=Path(tempfile.mkdtemp())))

    def test_notes_with_html_comment_survive_in_browser_and_qa(self):
        ir = sample_ir()
        ir["slides"][0]["speakerNotes"]["markdown"] = "<!-- <script> の話"
        node(ir, "sl_01", "nd_lead01")["blocks"][0]["runs"][0]["text"] = '<div contenteditable="true">'
        html = compile_deck.compile_deck(ir, compile_deck.load_theme_tokens("swiss-technical", data_dir=Path(tempfile.mkdtemp())))["html"]
        self.assertEqual(S.extract_ir(html), ir)
        self.assertEqual(qa_check.EDITING_RESIDUE_RE.findall(html), [])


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

    def test_both_on_list_node_and_slide_renews_item_ids_and_sub_targets(self):
        base = sample_ir()
        local = copy.deepcopy(base)
        remote = copy.deepcopy(base)
        node(local, "sl_03", "nd_bullets03")["transform"]["y"] = 150
        node(remote, "sl_03", "nd_bullets03")["transform"]["y"] = 160
        res = deck_merge.merge3(base, local, remote)
        both = deck_merge.merge3(base, local, remote, {c["key"]: "both" for c in res["conflicts"]})
        self.assertEqual(both["errors"], [])
        self.assertTrue(both["autoMerged"])
        slide = next(s for s in base["slides"] if s["slideId"] == "sl_03")
        clone = deck_merge._fresh_ids(slide, deck_merge._all_ids(base))
        merged = copy.deepcopy(base)
        merged["slides"].append(clone)
        self.assertEqual(S.validate(merged), [])
        subs = [t["subTarget"] for f in clone["fragments"] for t in f["targets"] if "subTarget" in t]
        self.assertTrue(subs and all(sub.endswith("_l1") for sub in subs), subs)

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


def _tx(steps, inverse, actor="human"):
    return {"actor": actor, "intentTag": "x", "steps": steps, "inverseSteps": inverse}


class LessonExtractorTest(unittest.TestCase):
    def test_patterns_from_transactions(self):
        ir = sample_ir()
        chart2 = copy.deepcopy(node(ir, "sl_04", "nd_chart_latency"))
        chart2["id"] = "nd_chart2"
        ir["slides"][3]["nodes"].append(chart2)
        ct = lambda nid: _tx([{"op": "set", "path": ["slides", "sl_04", "nodes", nid, "spec", "chartType"], "value": "bar-horizontal"}],  # noqa: E731
                             [{"op": "set", "path": ["slides", "sl_04", "nodes", nid, "spec", "chartType"], "value": "bar"}])
        blocks6 = [{"type": "bulletList", "items": [{"itemId": f"li_x{i}", "runs": [{"text": "x"}]} for i in range(6)]}]
        blocks4 = [{"type": "bulletList", "items": blocks6[0]["items"][:4]}]
        trim = lambda sid, nid: _tx([{"op": "set", "path": ["slides", sid, "nodes", nid, "blocks"], "value": blocks4}],  # noqa: E731
                                    [{"op": "set", "path": ["slides", sid, "nodes", nid, "blocks"], "value": blocks6}])
        txs = [
            ct("nd_chart_latency"), ct("nd_chart2"),
            trim("sl_03", "nd_bullets03"), trim("sl_06", "nd_prim06"),
            _tx([{"op": "set", "path": ["slides", "sl_06", "layoutId"], "value": "ly_visual_split"}], [{"op": "set", "path": ["slides", "sl_06", "layoutId"], "value": "ly_two_column"}]),
            _tx([{"op": "set", "path": ["meta", "tokenOverrides", "--ink-muted"], "value": "#3F434A"}], [{"op": "unset", "path": ["meta", "tokenOverrides", "--ink-muted"]}]),
            _tx([{"op": "set", "path": ["slides", "sl_01", "layoutId"], "value": "ly_visual_split"}], [{"op": "set", "path": ["slides", "sl_01", "layoutId"], "value": "ly_statement"}], actor="ai"),
        ]
        cands = {c["pattern"]: c for c in deck_lessons.extract_candidates(txs, ir)}
        self.assertEqual(sorted(cands), ["chart-horizontal", "overset-trim", "token-contrast", "visual-split"])
        self.assertIn("最長 13 文字", cands["chart-horizontal"]["before"])
        self.assertEqual(cands["overset-trim"]["before"], "1 スライドの箇条書き 6 項目（枠溢れ）")
        self.assertIn("ly_two_column・ly_visual_split", cands["overset-trim"]["trigger"])
        self.assertEqual(cands["visual-split"]["evidence"], "1 枚のスライド", "AI の Transaction は数えない")
        self.assertIn("(8.62:1)", cands["token-contrast"]["after"])
        self.assertEqual(deck_lessons.extract_candidates(txs[:1], ir), [], "チャート 1 枚だけでは傾向にしない")

    def test_duplicate_detection_suggests_replacement(self):
        cands = [{"rule": "日本語ラベルが 5 文字以上の棒グラフは、最初から水平棒グラフを選ぶ。"}]
        existing = [{"id": "les-1", "rule": "日本語ラベルが長い棒グラフは、最初から水平棒グラフを選ぶ。"}, {"id": "les-2", "rule": "表は 6 列までにする。"}]
        out = deck_lessons.attach_duplicates(cands, existing)
        self.assertEqual(out[0]["duplicateOf"]["id"], "les-1")
        self.assertNotIn("duplicateOf", deck_lessons.attach_duplicates(cands, existing[1:])[0])


class PptxExportTest(unittest.TestCase):
    def setUp(self):
        self.tokens = compile_deck.load_theme_tokens("swiss-technical", data_dir=Path(tempfile.mkdtemp()))

    def test_control_characters_do_not_break_xml(self):
        ir = sample_ir()
        node(ir, "sl_01", "nd_lead01")["blocks"][0]["runs"][0]["text"] = "前\u000b後\u0001"
        ir["slides"][0]["speakerNotes"]["markdown"] = "ノート\u000c"
        ir["meta"]["title"] = "題\u000b名"
        with zipfile.ZipFile(io.BytesIO(export_pptx.export_pptx_bytes(ir, self.tokens))) as z:
            for name in z.namelist():
                if name.endswith(".xml") or name.endswith(".rels"):
                    ET.fromstring(z.read(name))
            self.assertIn("前後", z.read("ppt/slides/slide1.xml").decode("utf-8"))

    def test_package_is_well_formed_and_complete(self):
        ir = sample_ir()
        png = "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8BQDwAEhQGAhKmMIQAAAABJRU5ErkJggg=="
        ir["assets"]["img_logo"] = {"mime": "image/png", "width": 1, "height": 1, "dataUri": "data:image/png;base64," + png}
        ir["slides"][0]["nodes"].append({"id": "nd_logo", "kind": "image", "mediaId": "img_logo", "alt": "ロゴ", "transform": {"x": 1100, "y": 40, "w": 120, "h": 40}})
        data = export_pptx.export_pptx_bytes(ir, self.tokens)
        self.assertEqual(data, export_pptx.export_pptx_bytes(ir, self.tokens), "同じ入力から同じバイト列")
        with zipfile.ZipFile(io.BytesIO(data)) as z:
            names = set(z.namelist())
            types = ET.fromstring(z.read("[Content_Types].xml"))
            overrides = {o.get("PartName") for o in types if o.tag.endswith("Override")}
            defaults = {d.get("Extension") for d in types if d.tag.endswith("Default")}
            for name in names:
                if name.endswith((".xml", ".rels")):
                    root = ET.fromstring(z.read(name))
                    if name.endswith(".xml") and name != "[Content_Types].xml":
                        self.assertIn("/" + name, overrides, name)
                    if name.endswith(".rels"):
                        base = name.replace("_rels/", "").replace(".rels", "")
                        folder = base.rsplit("/", 1)[0] if "/" in base else ""
                        for rel in root:
                            target = os.path.normpath(os.path.join(folder, rel.get("Target"))).replace(os.sep, "/")
                            self.assertIn(target, names, f"{name} -> {rel.get('Target')}")
                else:
                    self.assertIn(name.rsplit(".", 1)[1], defaults)
            self.assertIn("ppt/media/image1.png", names)
            pres = z.read("ppt/presentation.xml").decode()
            self.assertIn('<p:sldSz cx="12192000" cy="6858000"/>', pres)
            self.assertEqual(pres.count("<p:sldId "), 7)
            self.assertIn('show="0"', z.read("ppt/slides/slide7.xml").decode(), "hidden: true は発表時に表示しないスライドにする")
            s3 = z.read("ppt/slides/slide3.xml").decode()
            self.assertIn("<a:chExt", s3)
            self.assertIn('<a:tailEnd type="triangle"/>', s3)
            self.assertIn("cache miss", s3)
            s4 = z.read("ppt/slides/slide4.xml").decode()
            self.assertIn("目標上限 120ms", s4)
            self.assertIn('<a:srgbClr val="C41E16"/>', s4)
            self.assertIn("<a:tbl>", z.read("ppt/slides/slide5.xml").decode())
            self.assertIn("まず Edge 層で", z.read("ppt/notesSlides/notesSlide3.xml").decode())

    def test_cli_exports_from_html(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "deck.pptx"
            r = subprocess.run([sys.executable, str(SCRIPTS_DIR / "export_pptx.py"), str(SAMPLE_HTML), "-o", str(out)], capture_output=True, text=True)
            self.assertEqual(r.returncode, 0, r.stderr)
            self.assertTrue(zipfile.is_zipfile(out))
            r = subprocess.run([sys.executable, str(SCRIPTS_DIR / "export_pptx.py"), str(FIXTURES / "html-deck-sample.html"), "-o", str(out)], capture_output=True, text=True)
            self.assertEqual(r.returncode, 1)
            self.assertIn("import_deck_v1.py", r.stderr)

    @unittest.skipUnless(importlib.util.find_spec("pptx") is not None, "python-pptx not installed")
    def test_python_pptx_reads_shapes_and_notes(self):
        from pptx import Presentation

        prs = Presentation(io.BytesIO(export_pptx.export_pptx_bytes(sample_ir(), self.tokens)))
        self.assertEqual((prs.slide_width, prs.slide_height, len(prs.slides)), (12192000, 6858000, 7))
        texts = [sh.text_frame.text for sh in prs.slides[0].shapes if sh.has_text_frame]
        self.assertIn("読取キャッシュ基盤の 3 段階設計", texts)
        self.assertTrue(prs.slides[2].notes_slide.notes_text_frame.text.startswith("まず Edge 層"))


class ImportV1Test(unittest.TestCase):
    def test_blockquote_once_pre_lines_and_loose_div_text(self):
        page = """<html><body><article data-doc-type="html-deck" data-theme="swiss-technical">
<section class="slide"><h2>本文</h2><div class="slide-body"><blockquote><p>引用の文</p></blockquote><pre>a = 1
b = 2</pre><div class="conclusion">結論: 採用する</div></div></section></article></body></html>"""
        ir, warnings = import_deck_v1.import_v1(page, Path(tempfile.mkdtemp()))
        texts = [r["text"] for n in ir["slides"][0]["nodes"] for b in n["blocks"] for r in b.get("runs", [])]
        self.assertEqual(texts.count("引用の文"), 1)
        self.assertIn("a = 1", texts)
        self.assertIn("b = 2", texts)
        self.assertTrue(any("結論: 採用する" in w for w in warnings), warnings)

    def test_lossy_content_is_reported_and_svg_stays_valid_xml(self):
        kpi = "".join(f'<div class="kpi-card"><span class="kpi-label">K{i}</span><span class="kpi-num">{i}</span></div>' for i in range(1, 6))
        cols = "".join(f"<div><h3>列{i}</h3><p>本文{i}</p></div>" for i in range(1, 4))
        svg = ('<svg viewBox="0 0 200 100" role="img" aria-label="A &amp; B"><defs><marker id="m" markerWidth="8" markerHeight="8" refX="4" refY="4">'
               '<path d="M0,0 L8,4 L0,8 z"/></marker></defs><circle cx="50" cy="50" r="20" fill="var(--accent)"/>'
               '<path d="M70,50 L150,50" stroke="var(--accent)" marker-end="url(#m)"/><text x="10" y="90">R&amp;D &nbsp;</text></svg>')
        page = f"""<html><head><title>t</title></head><body><article data-doc-type="html-deck" data-theme="swiss-technical">
<section class="slide" data-section-id="sec-01"><h2>KPI</h2><div class="slide-kpis">{kpi}</div></section>
<section class="slide" data-section-id="sec-02"><h2>列</h2><div class="slide-cols">{cols}</div></section>
<section class="slide" data-section-id="sec-03"><h2>本文</h2><div class="slide-body"><h3>見出し</h3><p>詳細は <a href="https://example.com/x">こちら</a></p><pre>a = 1
b = 2</pre></div></section>
<section class="slide" data-section-id="sec-04"><h2>図</h2>{svg}<table><tr><th>x</th></tr><tr><td>1</td></tr></table></section>
</article></body></html>"""
        ir, warnings = import_deck_v1.import_v1(page, Path(tempfile.mkdtemp()))
        joined = "\n".join(warnings)
        self.assertIn("sl_01: <div> を取り込めませんでした（K5", joined)  # 5 枚目の KPI
        self.assertIn("列3", joined)
        self.assertIn("sl_04: <table>", joined)
        texts = json.dumps(ir["slides"][2], ensure_ascii=False)
        for needed in ("見出し", "https://example.com/x", "a = 1"):
            self.assertIn(needed, texts)
        asset = next(iter(ir["assets"].values()))
        import base64

        src = base64.b64decode(asset["dataUri"].split(",", 1)[1]).decode("utf-8")
        root = ET.fromstring(src)
        self.assertEqual(root.get("aria-label"), "A & B")
        self.assertIn("markerWidth", src)
        self.assertIn("refX", src)

    def test_v1_fixture_becomes_editable_v2_deck(self):
        ir, warnings = import_deck_v1.import_v1((FIXTURES / "html-deck-sample.html").read_text(encoding="utf-8"), Path(tempfile.mkdtemp()))
        self.assertEqual(S.validate(ir), [])
        self.assertEqual([s["layoutId"] for s in ir["slides"]], ["ly_cover", "ly_kpi_strip", "ly_visual_split", "ly_two_column"])
        self.assertEqual(warnings, [])
        kpis = [n for n in ir["slides"][1]["nodes"] if n["kind"] == "kpi-card"]
        self.assertEqual([(k["label"], k["value"]) for k in kpis], [("API P95 BUDGET", "120ms"), ("EDGE PAYLOAD", "200KB"), ("TTL JITTER", "±10%")])
        frame = next(n for n in ir["slides"][2]["nodes"] if n["kind"] == "diagram-frame")
        self.assertEqual(len(frame["nodes"]), 3)
        self.assertEqual([(c["from"]["anchor"]["side"], c["to"]["anchor"]["side"]) for c in frame["connectors"]], [("bottom", "top")] * 2)
        self.assertEqual(frame["nodes"][1]["style"]["stroke"], "token:--accent")
        self.assertEqual(frame["nodes"][0]["blocks"][0]["styleRole"], "labelStrong")
        body = next(n for n in ir["slides"][2]["nodes"] if n.get("slotId") == "body")
        self.assertEqual(body["blocks"][0]["items"][0]["runs"][0], {"text": "Edge 層", "bold": True})
        cols = [n for n in ir["slides"][3]["nodes"] if n.get("slotId") in ("primary", "secondary")]
        self.assertEqual(cols[0]["blocks"][0], {"type": "h", "styleRole": "labelStrong", "runs": [{"text": "運用上の留保事項"}]})
        self.assertEqual(ir["slides"][0]["nodes"][-1]["blocks"][0]["runs"][0]["text"], "バックエンド基盤チーム · 2026-12-22")
        self.assertEqual(ir["slides"][1]["footerText"], "数値制約の要約")

    def test_unknown_svg_falls_back_to_image_and_cli_guards(self):
        html = (FIXTURES / "html-deck-sample.html").read_text(encoding="utf-8").replace("<line ", '<circle cx="1" cy="1" r="1" fill="var(--accent)"/><line ', 1)
        ir, warnings = import_deck_v1.import_v1(html, Path(tempfile.mkdtemp()))
        img = next(n for n in ir["slides"][2]["nodes"] if n.get("slotId") == "visual")
        self.assertEqual(img["kind"], "image")
        self.assertTrue(any("画像" in w for w in warnings))
        self.assertTrue(ir["assets"][img["mediaId"]]["dataUri"].startswith("data:image/svg+xml;base64,"))
        with tempfile.TemporaryDirectory() as tmp:
            src = Path(tmp) / "v1.html"
            src.write_text(html, encoding="utf-8")
            r = subprocess.run([sys.executable, str(SCRIPTS_DIR / "import_deck_v1.py"), str(src), "-o", str(src)], capture_output=True, text=True)
            self.assertEqual(r.returncode, 1)
            out = Path(tmp) / "v2.html"
            r = subprocess.run([sys.executable, str(SCRIPTS_DIR / "import_deck_v1.py"), str(src), "-o", str(out)], capture_output=True, text=True)
            self.assertEqual(r.returncode, 0, r.stderr)
            self.assertEqual(qa_check.run_qa(out, driver="static")[1]["violations"], [])
            r = subprocess.run([sys.executable, str(SCRIPTS_DIR / "import_deck_v1.py"), str(out), "-o", str(Path(tmp) / "again.html")], capture_output=True, text=True)
            self.assertEqual(r.returncode, 1)
            self.assertIn("v2.0", r.stderr)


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

    def test_imported_v1_deck_passes_playwright_qa(self):
        ir, _ = import_deck_v1.import_v1((FIXTURES / "html-deck-sample.html").read_text(encoding="utf-8"), Path(tempfile.mkdtemp()))
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "imported.html"
            compile_deck.compile_to_file(ir, out, data_dir=Path(tmp))
            code, report = qa_check.run_qa(out, driver="playwright")
            self.assertEqual(code, 0, report["violations"])
            self.assertEqual(report["pdf"]["pageCount"], 4)

    def test_table_and_kpi_overflow_fail_qa_and_html_comment_in_notes_parses(self):
        ir = sample_ir()
        table = node(ir, "sl_05", "nd_table05")
        table["rows"] = (table["rows"] * 4)[:12]
        node(ir, "sl_02", "nd_kpi_p95")["description"] = "読取 API 応答の上限目標。キャッシュ層の失効が集中すると DB への読取が増え、上限を超えるおそれがあるため、ジッタで分散させる。" * 3
        ir["slides"][0]["speakerNotes"]["markdown"] = "<!-- <script> の話"
        tokens = compile_deck.load_theme_tokens("swiss-technical", data_dir=Path(tempfile.mkdtemp()))
        res = compile_deck.compile_deck(ir, tokens)
        self.assertTrue(any("nd_table05" in w for w in res["warnings"]), res["warnings"])
        self.assertTrue(any("nd_kpi_p95" in w for w in res["warnings"]), res["warnings"])
        with tempfile.TemporaryDirectory() as tmp:
            bad = Path(tmp) / "overflow.html"
            bad.write_text(res["html"], encoding="utf-8")
            code, report = qa_check.run_qa(bad, driver="playwright")
            self.assertEqual(code, 1)
            desktop = next(r for r in report["browser"] if r["viewportLabel"] == "desktop-1280")
            self.assertEqual({o["node"] for o in desktop["nodeOverset"]}, {"nd_table05", "nd_kpi_p95"})
            from playwright.sync_api import sync_playwright

            with sync_playwright() as p:
                browser = p.chromium.launch()
                page = browser.new_page()
                page.goto(bad.resolve().as_uri())
                notes = page.evaluate("JSON.parse(document.getElementById('deck-ir').textContent).slides[0].speakerNotes.markdown")
                self.assertEqual(notes, "<!-- <script> の話")
                browser.close()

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
