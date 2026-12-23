/* model.js（Sidecar の計算部分）をブラウザなしで確かめる。
 * 結果の IR は標準出力に JSON で出し、Python 側（test_workbench_server.py）が deck_patch.py と同じ結果か、
 * deck_schema.py のスキーマに合うかを確かめる。 */
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const SM = require('./model.js');

const fixtures = path.join(__dirname, '..', 'fixtures');
const sample = JSON.parse(fs.readFileSync(path.join(fixtures, 'deck-ir-sample.json'), 'utf8'));
const cases = JSON.parse(fs.readFileSync(path.join(fixtures, 'step-cases.json'), 'utf8'));
const out = { cases: {}, irs: {} };
let seed = 1;
const rnd = () => { seed = (seed * 16807) % 2147483647; return seed / 2147483647; };

// 1) Step の適用と反転（Python の deck_patch と同じ事例）
for (const c of cases) {
  const ir = SM.clone(sample);
  const inv = SM.applyOps(ir, c.steps);
  out.cases[c.name] = SM.clone(ir);
  SM.applyOps(ir, inv);
  assert.deepEqual(ir, sample, `${c.name}: inverse restores the original`);
}
assert.throws(() => SM.applyOps(SM.clone(sample), [{ op: 'set', path: ['meta', 'title'], value: 'x' }, { op: 'remove', path: ['slides', 'nope'] }]));

// 2) Transaction・Undo/Redo・結合・humanOverrides の自動記録
{
  const doc = SM.newDoc(sample);
  const p = ['slides', 'sl_03', 'nodes', 'nd_diag03', 'nodes', 'nd_box_redis', 'transform', 'x'];
  SM.commit(doc, { intentTag: 'node.geometry', steps: [{ op: 'set', path: p, value: 41 }], coalesceKey: 'nudge', selectionBefore: [], selectionAfter: ['nd_box_redis'] }, 1000);
  SM.commit(doc, { intentTag: 'node.geometry', steps: [{ op: 'set', path: p, value: 42 }], coalesceKey: 'nudge', selectionAfter: ['nd_box_redis'] }, 1200);
  assert.equal(doc.undo.length, 1, '300ms 以内の同じ coalesceKey は 1 つの Transaction になる');
  const box = SM.getAt(doc.ir, p.slice(0, -2));
  assert.equal(box.transform.x, 42);
  assert.deepEqual(Object.keys(box.provenance.humanOverrides), ['transform.x']);
  assert.equal(box.provenance.humanOverrides['transform.x'].value, 42);
  SM.commit(doc, { intentTag: 'node.text', steps: [{ op: 'set', path: p.slice(0, -2).concat(['blocks']), value: [{ type: 'p', runs: [{ text: '本文' }] }] }] }, 5000);
  assert.deepEqual(Object.keys(SM.getAt(doc.ir, p.slice(0, -2)).provenance.humanOverrides), ['transform.x'], '本文の編集は保護対象にしない');
  assert.equal(doc.undo.length, 2);
  const t = SM.undo(doc); SM.undo(doc);
  assert.equal(t.intentTag, 'node.text');
  assert.deepEqual(doc.ir, sample, 'Undo 2 回で元の IR と provenance に戻る');
  SM.redo(doc);
  assert.equal(SM.getAt(doc.ir, p), 42);
  SM.commit(doc, { actor: 'orca-sync', steps: [{ op: 'set', path: ['meta', 'title'], value: '外部' }] }, 9000);
  assert.equal(doc.redo.length, 0, '新しい Transaction は redo を消す');
  assert.equal(SM.getAt(doc.ir, p.slice(0, -2)).provenance.humanOverrides['transform.x'].value, 42);
  out.irs.afterTx = doc.ir;
}

// 3) レイアウト切替（スロット自動対応）と 1 回の Undo での復元
{
  const doc = SM.newDoc(sample);
  SM.commit(doc, { intentTag: 'layout.switch', steps: SM.switchLayoutSteps(doc.ir, 'sl_06', 'ly_visual_split') });
  const s = SM.slideById(doc.ir, 'sl_06');
  const slot = id => s.nodes.find(n => n.id === id).slotId;
  assert.equal(s.layoutId, 'ly_visual_split');
  assert.equal(slot('nd_title06'), 'title');
  assert.equal(slot('nd_prim06'), 'body', '受け皿のある本文は body へ');
  assert.equal(slot('nd_sec06'), 'body', 'Auto Layout の body には 2 つ目の本文も入る');
  out.irs.layoutSwitched = SM.clone(doc.ir);
  SM.undo(doc);
  assert.deepEqual(doc.ir, sample);
  const d2 = SM.newDoc(sample);
  SM.commit(d2, { steps: SM.switchLayoutSteps(d2.ir, 'sl_03', 'ly_two_column') });
  out.irs.layoutSwitched2 = d2.ir;
  // Auto Layout の受け皿には複数のノードが入る（KPI 3 枚 → evidence）
  const d3 = SM.newDoc(sample);
  SM.commit(d3, { steps: SM.switchLayoutSteps(d3.ir, 'sl_02', 'ly_statement') });
  const s3 = SM.slideById(d3.ir, 'sl_02');
  assert.deepEqual(s3.nodes.filter(n => n.kind === 'kpi-card').map(n => n.slotId), ['evidence', 'evidence', 'evidence']);
  out.irs.layoutSwitchedKpi = d3.ir;
  // 受け皿がないノードは、渡した表示位置（解決済みの矩形）に残す
  const d4 = SM.newDoc(sample);
  const seen = { nd_kpi_edge: { x: 460, y: 160, w: 360, h: 280 } };
  SM.commit(d4, { steps: SM.switchLayoutSteps(d4.ir, 'sl_02', 'ly_cover', seen) });
  const edge = SM.slideById(d4.ir, 'sl_02').nodes.find(n => n.id === 'nd_kpi_edge');
  assert.equal(edge.slotId, null, '受け皿がないノードは消さずに独立ノードとして残す');
  assert.deepEqual(edge.transform, { x: 460, y: 160, w: 360, h: 280, rotationDeg: 0 });
  const p95 = SM.slideById(d4.ir, 'sl_02').nodes.find(n => n.id === 'nd_kpi_p95');
  assert.deepEqual(p95.transform, SM.slideById(sample, 'sl_02').nodes.find(n => n.id === 'nd_kpi_p95').transform, 'geo がなければ transform のまま');
}

// 4) 整列・均等配置・スマートガイド・座標変換
{
  const rects = { a: { x: 10, y: 10, w: 100, h: 50 }, b: { x: 300, y: 80, w: 60, h: 20 }, c: { x: 150, y: 200, w: 40, h: 40 } };
  assert.deepEqual(SM.align(rects, 'left').b, { x: 10, y: 80 });
  assert.deepEqual(SM.align(rects, 'bottom').a, { x: 10, y: 190 });
  assert.deepEqual(SM.align({ a: rects.a }, 'center').a, { x: 590, y: 10 }, '1 つだけならスライド中央');
  const dist = SM.distribute(rects, 'h');
  assert.equal(dist.c.x, 10 + 100 + (360 - 10 - 200) / 2);
  const sn = SM.snap({ x: 636, y: 300, w: 10, h: 10 }, [{ x: 0, y: 296, w: 100, h: 20 }], { top: 40, right: 56, bottom: 56, left: 56 });
  assert.equal(sn.dx, -1, '中心 641 がスライド中央 640 に吸着する');
  assert.equal(sn.dy, 1, '中心 305 が隣の中心 306 に吸着する');
  assert.ok(sn.guides.some(g => g.axis === 'x' && g.pos === 640));
  assert.equal(sn.gaps[0].gap, 535, "吸着後の左端 635 と隣の右端 100 の間隔");
  const v = { scale: 0.5, panX: 20, panY: 10 };
  assert.deepEqual(SM.toLogical(v, ...Object.values(SM.toScreen(v, 101, 33))), { x: 101, y: 33 });
}

// 5) テキスト編集ポータル ⇄ 構造化ブロック
{
  const blocks = SM.slideById(sample, 'sl_03').nodes.find(n => n.id === 'nd_bullets03').blocks;
  const text = SM.blocksToText(blocks);
  assert.equal(text.split('\n')[0], '- **Edge 層**: 200KB 以下の頻繁な応答を 30 秒間返す。');
  let k = 0;
  const back = SM.textToBlocks(`${text}\n- 追加の行`, blocks, () => `li_new${k++}`);
  assert.deepEqual(back[0].items.slice(0, 3), blocks[0].items, '既存の itemId と太字は位置で引き継ぐ');
  assert.equal(back[0].items[3].itemId, 'li_new0');
  assert.deepEqual(SM.textToBlocks('見出し\n本文', [{ type: 'h', styleRole: 'labelStrong', runs: [] }], () => 'x')[0], { type: 'h', styleRole: 'labelStrong', runs: [{ text: '見出し' }] });
}

// 6) 表の貼り付け（TSV / CSV）とチャートのデータ
{
  assert.deepEqual(SM.parseTable('層\tp95\nEdge\t14\nRedis\t38\n'), [['層', 'p95'], ['Edge', '14'], ['Redis', '38']]);
  assert.deepEqual(SM.parseTable('a,"b, c",d\n1,"say ""hi""",3'), [['a', 'b, c', 'd'], ['1', 'say "hi"', '3']]);
  const { data, values } = SM.chartDataFromTable([['層', 'p95', 'p99'], ['Edge', '14', '1,200'], ['DB', '', 'x']], 'ms');
  assert.deepEqual(values, ['v1', 'v2']);
  assert.deepEqual(data.rows, [['Edge', 14, 1200], ['DB', null, null]]);
  assert.equal(data.columns[1].unit, 'ms');
  const doc = SM.newDoc(sample);
  const chart = ['slides', 'sl_04', 'nodes', 'nd_chart_latency', 'spec'];
  SM.commit(doc, { steps: [{ op: 'set', path: chart.concat(['data']), value: data }, { op: 'set', path: chart.concat(['encoding', 'category']), value: 'category' }, { op: 'set', path: chart.concat(['encoding', 'values']), value: values }] });
  out.irs.chartPasted = doc.ir;
}

// 7) 構造操作（グループ化・解除・重なり順・スライド複製・新規スライド）
{
  const doc = SM.newDoc(sample);
  const steps = SM.groupSteps(doc.ir, 'sl_02', ['nd_kpi_p95', 'nd_kpi_edge'], 'nd_group1');
  SM.commit(doc, { steps });
  const g = SM.slideById(doc.ir, 'sl_02').nodes.find(n => n.id === 'nd_group1');
  assert.deepEqual(g.transform, { x: 56, y: 150, w: 770, h: 290, rotationDeg: 0 });
  assert.deepEqual(g.nodes[1].transform, { x: 397, y: 0, w: 373, h: 290, rotationDeg: 0 });
  out.irs.grouped = SM.clone(doc.ir);
  SM.commit(doc, { steps: [{ op: 'set', path: ['slides', 'sl_02', 'fragments'], value: [{ step: 1, trigger: 'click', targets: [{ nodeId: 'nd_group1', effect: 'appear' }] }] }] });
  SM.commit(doc, { steps: SM.ungroupSteps(doc.ir, 'sl_02', 'nd_group1') });
  assert.deepEqual(SM.slideById(doc.ir, 'sl_02').fragments[0].targets.map(t => t.nodeId), ['nd_kpi_p95', 'nd_kpi_edge'], 'グループを指すステップは子ノードへ置き換わる');
  out.irs.ungroupedWithFragments = SM.clone(doc.ir);
  const kp = SM.slideById(doc.ir, 'sl_02').nodes.find(n => n.id === 'nd_kpi_edge');
  assert.deepEqual(kp.transform, { x: 453, y: 150, w: 373, h: 290, rotationDeg: 0 });
  const s2 = SM.slideById(doc.ir, 'sl_02');
  const zs = SM.zOrderSteps(s2.nodes, ['slides', 'sl_02', 'nodes'], ['nd_note02'], 'back');
  const zdoc = SM.newDoc(doc.ir);
  SM.commit(zdoc, { steps: zs });
  const zn = SM.slideById(zdoc.ir, 'sl_02').nodes;
  const zOf = id => zn.find(n => n.id === id).zIndex;
  assert.ok(zn.filter(n => n.id !== 'nd_note02').every(n => n.zIndex > zOf('nd_note02')), '最背面へ送ったノードが一番下になる');
  const copy = SM.duplicateSlide(doc.ir, 'sl_03', rnd);
  SM.commit(doc, { steps: [{ op: 'insert', path: ['slides'], index: 3, value: copy }] });
  assert.notEqual(copy.slideId, 'sl_03');
  assert.equal(copy.sectionId, 'sec-03-2');
  assert.equal(copy.fragments[1].targets.length, 2);
  assert.notEqual(copy.fragments[0].targets[0].subTarget, 'item:li_01');
  const ns = SM.newSlide(doc.ir, 'ly_statement', rnd);
  SM.commit(doc, { steps: [{ op: 'insert', path: ['slides'], value: ns }] });
  assert.deepEqual(ns.nodes.map(n => n.slotId), ['kicker', 'title', 'statement']);
  out.irs.structural = doc.ir;
  assert.equal(SM.groupSteps(sample, 'sl_03', ['nd_title03'], 'g'), null, '1 つだけではグループにしない');
}

// 8) コントラスト比（WCAG 2.2）
assert.equal(SM.contrast('#000000', '#FFFFFF'), 21);
assert.equal(SM.contrast('#52565E', '#EFEFEB'), 6.39);
assert.equal(SM.contrast('var(--x)', '#FFFFFF'), null);

// 9) 全スライド × 全レイアウトの切替結果（Python 側で解決後の矩形がスライド内に収まるかを確かめる）
out.switches = {};
for (const s of sample.slides) {
  for (const l of sample.layouts) {
    if (l.layoutId === s.layoutId) continue;
    const d = SM.newDoc(sample);
    SM.commit(d, { steps: SM.switchLayoutSteps(d.ir, s.slideId, l.layoutId) });
    out.switches[`${s.slideId}>${l.layoutId}`] = SM.slideById(d.ir, s.slideId);
  }
}

process.stdout.write(JSON.stringify(out));
