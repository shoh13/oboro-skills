/* shitate Sidecar の計算部分（DOM に触れない純粋関数）。
 * Step の適用・反転は deck_patch.py と同じ規則で、同じ事例を Python と Node の両方で試験する。 */
const SM = (() => {
  const ID_KEYS = ['slideId', 'masterId', 'layoutId', 'id', 'chromeId', 'slotId', 'itemId'];
  // 人間が変えたときに provenance.humanOverrides へ記録し、AI のパッチから守るプロパティ（本文や数値データは含めない）
  const PROTECTABLE = new Set(['transform', 'waypoints', 'zIndex', 'style', 'autoFit', 'layoutId', 'constraints',
    'layoutMode', 'padding', 'gap', 'routing', 'locked', 'visible', 'slotId', 'geometry', 'align']);
  const clone = v => (v === undefined ? undefined : JSON.parse(JSON.stringify(v)));

  // ------------------------------------------------------------ Step（Python の deck_patch と同じ規則）
  function itemId(item) {
    if (item && typeof item === 'object' && !Array.isArray(item)) {
      for (const k of ID_KEYS) if (typeof item[k] === 'string') return item[k];
    }
    return null;
  }
  function indexIn(list, seg) {
    if (typeof seg === 'number') {
      if (seg < 0 || seg >= list.length) throw new Error(`index out of range: ${seg}`);
      return seg;
    }
    const i = list.findIndex(x => itemId(x) === seg);
    if (i < 0) throw new Error(`no item with id ${seg}`);
    return i;
  }
  function getAt(root, path) {
    let cur = root;
    for (const seg of path) {
      if (Array.isArray(cur)) cur = cur[indexIn(cur, seg)];
      else if (cur && typeof cur === 'object' && seg in cur) cur = cur[seg];
      else throw new Error(`missing ${seg} in ${JSON.stringify(path)}`);
    }
    return cur;
  }
  function applyOp(root, op) {
    const { path } = op;
    if (op.op === 'insert') {
      const target = getAt(root, path);
      const value = clone(op.value);
      const id = itemId(value);
      if (id !== null && target.some(x => itemId(x) === id)) throw new Error(`duplicate id ${id}`);
      const index = op.index == null ? target.length : Math.max(0, Math.min(target.length, op.index));
      target.splice(index, 0, value);
      return { op: 'remove', path: path.concat([id !== null ? id : index]) };
    }
    const parent = getAt(root, path.slice(0, -1));
    const key = path[path.length - 1];
    if (Array.isArray(parent)) {
      const i = indexIn(parent, key);
      if (op.op === 'set') {
        const old = parent[i];
        parent[i] = clone(op.value);
        const id = itemId(parent[i]);
        return { op: 'set', path: path.slice(0, -1).concat([id !== null ? id : i]), value: old };
      }
      if (op.op === 'remove' || op.op === 'unset') {
        const [old] = parent.splice(i, 1);
        return { op: 'insert', path: path.slice(0, -1), index: i, value: old };
      }
      if (op.op === 'move') {
        const [item] = parent.splice(i, 1);
        const to = Math.max(0, Math.min(parent.length, op.index || 0));
        parent.splice(to, 0, item);
        return { op: 'move', path, index: i };
      }
    }
    if (op.op === 'set') {
      const existed = Object.prototype.hasOwnProperty.call(parent, key);
      const old = parent[key];
      parent[key] = clone(op.value);
      return existed ? { op: 'set', path, value: old } : { op: 'unset', path };
    }
    if (op.op === 'unset' || op.op === 'remove') {
      if (!Object.prototype.hasOwnProperty.call(parent, key)) throw new Error(`missing key ${key}`);
      const old = parent[key];
      delete parent[key];
      return { op: 'set', path, value: old };
    }
    throw new Error(`${op.op} needs a list item path`);
  }
  function applyOps(root, ops) {
    const inv = [];
    try {
      for (const op of ops) inv.push(applyOp(root, op));
    } catch (e) {
      for (const op of inv.slice().reverse()) applyOp(root, op);
      throw e;
    }
    return inv.reverse();
  }

  // ------------------------------------------------------------ Transaction と Undo/Redo
  function entityPathOf(root, path) {
    let cur = root;
    let found = null;
    for (let i = 0; i < path.length; i++) {
      if (Array.isArray(cur)) {
        let idx;
        try { idx = indexIn(cur, path[i]); } catch (e) { break; }
        cur = cur[idx];
        if (cur && typeof cur === 'object' && (typeof cur.id === 'string' || typeof cur.slideId === 'string') && i > 0
            && ['nodes', 'slides', 'connectors'].includes(path[i - 1])) found = i + 1;
      } else if (cur && typeof cur === 'object' && path[i] in cur) cur = cur[path[i]];
      else break;
    }
    return found;
  }
  /** 人間の編集で変わった保護対象プロパティを provenance.humanOverrides に記録する Step を作る。 */
  function overrideSteps(root, steps, txId, now) {
    const touched = new Map();
    for (const st of steps) {
      if (st.op === 'insert') continue;
      const depth = entityPathOf(root, st.path);
      if (depth === null || depth >= st.path.length) continue;
      const rel = st.path.slice(depth).map(String);
      if (!PROTECTABLE.has(rel[0])) continue;
      const key = JSON.stringify(st.path.slice(0, depth));
      if (!touched.has(key)) touched.set(key, { path: st.path.slice(0, depth), rels: new Map() });
      touched.get(key).rels.set(rel.join('.'), st.op === 'set' ? st.value : null);
    }
    const out = [];
    for (const { path, rels } of touched.values()) {
      let entity;
      try { entity = getAt(root, path); } catch (e) { continue; }
      const prov = clone(entity.provenance) || { authoredBy: 'ai', pinnedProps: [], humanOverrides: {} };
      prov.humanOverrides = prov.humanOverrides || {};
      prov.pinnedProps = prov.pinnedProps || [];
      for (const [rel, value] of rels) {
        // 親の書き換え（transform 全体など）は子のキー（transform.x）を置き換える
        for (const k of Object.keys(prov.humanOverrides)) if (k.startsWith(rel + '.')) delete prov.humanOverrides[k];
        prov.humanOverrides[rel] = { value: clone(value), updatedAt: now, txId };
      }
      out.push({ op: 'set', path: path.concat(['provenance']), value: prov });
    }
    return out;
  }
  function newDoc(ir) {
    return { ir: clone(ir), undo: [], redo: [], seq: 0 };
  }
  /** spec: {actor, intentTag, summary, steps, selectionBefore, selectionAfter, coalesceKey}. 適用後の Transaction を返す。 */
  function commit(doc, spec, nowMs) {
    const t = nowMs == null ? Date.now() : nowMs;
    const actor = spec.actor || 'human';
    const txId = `tx_${t.toString(36)}_${(doc.seq++).toString(36)}`;
    const iso = new Date(t).toISOString();
    const steps = spec.steps.concat(actor === 'human' ? overrideSteps(doc.ir, spec.steps, txId, iso) : []);
    const inverseSteps = applyOps(doc.ir, steps);
    const last = doc.undo[doc.undo.length - 1];
    doc.redo = [];
    if (spec.coalesceKey && last && last.coalesceKey === spec.coalesceKey && t - last.time < 300) {
      last.steps = last.steps.concat(steps);
      last.inverseSteps = inverseSteps.concat(last.inverseSteps);
      last.selectionAfter = spec.selectionAfter;
      last.time = t;
      return last;
    }
    const tx = {
      txId, timestamp: iso, time: t, actor, intentTag: spec.intentTag || 'node.geometry', summary: spec.summary || '',
      steps, inverseSteps, selectionBefore: spec.selectionBefore || [], selectionAfter: spec.selectionAfter || [],
      coalesceKey: spec.coalesceKey || null,
    };
    doc.undo.push(tx);
    return tx;
  }
  function undo(doc) {
    const tx = doc.undo.pop();
    if (!tx) return null;
    applyOps(doc.ir, tx.inverseSteps);
    doc.redo.push(tx);
    return tx;
  }
  function redo(doc) {
    const tx = doc.redo.pop();
    if (!tx) return null;
    applyOps(doc.ir, tx.steps);
    doc.undo.push(tx);
    return tx;
  }
  /** 保存とレッスン抽出へ渡す、JSON にできる形。 */
  function exportTx(tx) {
    const { time, ...rest } = tx;
    return clone(rest);
  }

  // ------------------------------------------------------------ IR の参照
  const slideById = (ir, id) => ir.slides.find(s => s.slideId === id);
  function walk(nodes, fn, parents = []) {
    for (const n of nodes || []) {
      fn(n, parents);
      if (Array.isArray(n.nodes)) walk(n.nodes, fn, parents.concat([n]));
    }
  }
  /** スライド内のノードの Step 用パスと親（diagram-frame / group）。 */
  function nodePath(slide, nodeId) {
    let out = null;
    walk(slide.nodes, (n, parents) => {
      if (n.id === nodeId) {
        const path = ['slides', slide.slideId, 'nodes'];
        for (const p of parents) path.push(p.id, 'nodes');
        path.push(n.id);
        out = { path, node: n, parent: parents[parents.length - 1] || null };
      }
    });
    return out;
  }
  function allIds(ir) {
    const ids = new Set();
    for (const s of ir.slides) {
      ids.add(s.slideId); ids.add(s.sectionId);
      walk(s.nodes, n => { ids.add(n.id); (n.connectors || []).forEach(c => ids.add(c.id)); });
      (s.connectors || []).forEach(c => ids.add(c.id));
      walk(s.nodes, n => (n.blocks || []).forEach(b => (b.items || []).forEach(it => ids.add(it.itemId))));
    }
    return ids;
  }
  function freshId(ir, prefix, rnd = Math.random) {
    const ids = allIds(ir);
    for (;;) {
      const id = `${prefix}_${Math.floor(rnd() * 36 ** 6).toString(36).padStart(6, '0')}`;
      if (!ids.has(id)) return id;
    }
  }

  // ------------------------------------------------------------ 座標・整列・スマートガイド
  const toScreen = (v, x, y) => ({ x: x * v.scale + v.panX, y: y * v.scale + v.panY });
  const toLogical = (v, x, y) => ({ x: Math.round(((x - v.panX) / v.scale) * 2) / 2, y: Math.round(((y - v.panY) / v.scale) * 2) / 2 });
  const bbox = rs => {
    const x = Math.min(...rs.map(r => r.x)); const y = Math.min(...rs.map(r => r.y));
    return { x, y, w: Math.max(...rs.map(r => r.x + r.w)) - x, h: Math.max(...rs.map(r => r.y + r.h)) - y };
  };
  /** 整列。1 つだけなら slide（1280x720）基準、複数なら選択の外枠基準。{id: {x, y}} を返す。 */
  function align(rects, mode, slide = { x: 0, y: 0, w: 1280, h: 720 }) {
    const ids = Object.keys(rects);
    const box = ids.length > 1 ? bbox(ids.map(i => rects[i])) : slide;
    const out = {};
    for (const id of ids) {
      const r = rects[id];
      const p = { x: r.x, y: r.y };
      if (mode === 'left') p.x = box.x;
      if (mode === 'center') p.x = box.x + (box.w - r.w) / 2;
      if (mode === 'right') p.x = box.x + box.w - r.w;
      if (mode === 'top') p.y = box.y;
      if (mode === 'middle') p.y = box.y + (box.h - r.h) / 2;
      if (mode === 'bottom') p.y = box.y + box.h - r.h;
      out[id] = { x: Math.round(p.x * 2) / 2, y: Math.round(p.y * 2) / 2 };
    }
    return out;
  }
  /** 均等配置。両端を固定して、間隔を等しくする。 */
  function distribute(rects, axis) {
    const ids = Object.keys(rects).sort((a, b) => (axis === 'h' ? rects[a].x - rects[b].x : rects[a].y - rects[b].y));
    const out = {};
    if (ids.length < 3) return out;
    const k = axis === 'h' ? 'x' : 'y'; const d = axis === 'h' ? 'w' : 'h';
    const first = rects[ids[0]]; const last = rects[ids[ids.length - 1]];
    const span = last[k] + last[d] - first[k];
    const total = ids.reduce((s, i) => s + rects[i][d], 0);
    const gap = (span - total) / (ids.length - 1);
    let cur = first[k];
    for (const id of ids) {
      out[id] = { x: rects[id].x, y: rects[id].y };
      out[id][k] = Math.round(cur * 2) / 2;
      cur += rects[id][d] + gap;
    }
    return out;
  }
  /** スマートガイド。移動中の矩形の辺・中心を、他ノード・スライド中心・セーフマージンへ threshold 以内なら吸着させる。 */
  function snap(r, others, margins, threshold = 6) {
    const xs = [0, 640, 1280]; const ys = [0, 360, 720];
    if (margins) { xs.push(margins.left, 1280 - margins.right); ys.push(margins.top, 720 - margins.bottom); }
    for (const o of others) { xs.push(o.x, o.x + o.w / 2, o.x + o.w); ys.push(o.y, o.y + o.h / 2, o.y + o.h); }
    const pick = (cands, edges) => {
      let best = null;
      for (const e of edges) for (const c of cands) {
        const d = c - e.v;
        if (Math.abs(d) <= threshold && (!best || Math.abs(d) < Math.abs(best.d))) best = { d, pos: c };
      }
      return best;
    };
    const bx = pick(xs, [{ v: r.x }, { v: r.x + r.w / 2 }, { v: r.x + r.w }]);
    const by = pick(ys, [{ v: r.y }, { v: r.y + r.h / 2 }, { v: r.y + r.h }]);
    const out = { dx: bx ? bx.d : 0, dy: by ? by.d : 0, guides: [], gaps: [] };
    if (bx) out.guides.push({ axis: 'x', pos: bx.pos });
    if (by) out.guides.push({ axis: 'y', pos: by.pos });
    const moved = { x: r.x + out.dx, y: r.y + out.dy, w: r.w, h: r.h };
    // 等間隔の距離バッジ: 水平・垂直それぞれ最も近い隣との間隔
    for (const axis of ['h', 'v']) {
      let near = null;
      for (const o of others) {
        const overlap = axis === 'h' ? Math.min(moved.y + moved.h, o.y + o.h) - Math.max(moved.y, o.y) : Math.min(moved.x + moved.w, o.x + o.w) - Math.max(moved.x, o.x);
        if (overlap <= 0) continue;
        const gap = axis === 'h' ? (o.x >= moved.x + moved.w ? o.x - (moved.x + moved.w) : moved.x - (o.x + o.w))
          : (o.y >= moved.y + moved.h ? o.y - (moved.y + moved.h) : moved.y - (o.y + o.h));
        if (gap >= 0 && (!near || gap < near.gap)) near = { axis, gap: Math.round(gap), other: o };
      }
      if (near) out.gaps.push(near);
    }
    return out;
  }

  // ------------------------------------------------------------ レイアウト切替（スロット自動対応）
  const CONTENT_ROLES = ['primary', 'visual', 'statement', 'kpis', 'secondary', 'body', 'evidence', 'takeaway', 'note', 'lead', 'meta'];
  /** geo（ノード ID → 切替前の表示矩形）を渡すと、受け皿がないノードはその位置に残す。 */
  function switchLayoutSteps(ir, slideId, layoutId, geo) {
    const slide = slideById(ir, slideId);
    const layouts = Object.fromEntries(ir.layouts.map(l => [l.layoutId, l]));
    const oldLy = layouts[slide.layoutId]; const newLy = layouts[layoutId];
    const oldRole = Object.fromEntries(oldLy.placeholders.map(p => [p.slotId, p.role]));
    const free = newLy.placeholders.slice().sort((a, b) => a.reflowOrder - b.reflowOrder);
    const used = new Set();
    const steps = [{ op: 'set', path: ['slides', slideId, 'layoutId'], value: layoutId }];
    const nodes = slide.nodes.filter(n => n.slotId && oldRole[n.slotId]);
    const assign = {};
    // 空いた受け皿を優先し、なければ Auto Layout の受け皿（複数のノードを並べられる）に入れる
    const pick = ok => free.find(p => !used.has(p.slotId) && ok(p)) || free.find(p => p.autoLayout && ok(p));
    // 1) 同じ役割を出現順に対応付ける（(role, ordinal)）
    for (const n of nodes) {
      const role = oldRole[n.slotId];
      const ph = pick(p => (p.role === role || (role === 'title' && p.role === 'coverTitle') || (role === 'coverTitle' && p.role === 'title'))
        && (p.allowedKinds || []).includes(n.kind));
      if (ph) { used.add(ph.slotId); assign[n.id] = ph; }
    }
    // 2) 残りは本文系の受け皿へ reflowOrder 順に入れる
    for (const n of nodes) {
      if (assign[n.id]) continue;
      const ph = pick(p => CONTENT_ROLES.includes(p.role) && (p.allowedKinds || []).includes(n.kind));
      if (ph) { used.add(ph.slotId); assign[n.id] = ph; }
    }
    // 1 つの受け皿に複数入るときは、並べる方向の寸法を枠の等分（gap を除く）にして、枠からはみ出さないようにする
    const members = {};
    for (const n of nodes) if (assign[n.id]) (members[assign[n.id].slotId] = members[assign[n.id].slotId] || []).push(n.id);
    const cell = (ph, id) => {
      const ids = members[ph.slotId];
      const k = ids.indexOf(id), count = ids.length;
      if (count < 2) return { ...ph.frame };
      const gap = Number((ph.autoLayout && ph.autoLayout.gap) ?? 16);
      const horizontal = ph.autoLayout && ph.autoLayout.direction === 'horizontal';
      const size = ((horizontal ? ph.frame.w : ph.frame.h) - gap * (count - 1)) / count;
      const at = (horizontal ? ph.frame.x : ph.frame.y) + k * (size + gap);
      const r2 = v => Math.round(v * 2) / 2;
      return horizontal ? { ...ph.frame, x: r2(at), w: r2(size) } : { ...ph.frame, y: r2(at), h: r2(size) };
    };
    for (const n of nodes) {
      const base = ['slides', slideId, 'nodes', n.id];
      const ph = assign[n.id];
      if (ph) {
        steps.push({ op: 'set', path: base.concat(['slotId']), value: ph.slotId });
        if (n.role !== undefined || ph.role) steps.push({ op: 'set', path: base.concat(['role']), value: ph.role === 'visual' ? (n.role || 'body') : ph.role });
        steps.push({ op: 'set', path: base.concat(['transform']), value: { ...cell(ph, n.id), rotationDeg: (n.transform && n.transform.rotationDeg) || 0 } });
      } else {
        // 受け皿がないノードは消さず、切替前に見えていた位置のまま独立ノードとして残す
        steps.push({ op: 'set', path: base.concat(['slotId']), value: null });
        const r = geo && geo[n.id];
        if (r) steps.push({ op: 'set', path: base.concat(['transform']), value: { x: r.x, y: r.y, w: r.w, h: r.h, rotationDeg: (n.transform && n.transform.rotationDeg) || 0 } });
      }
    }
    return steps;
  }

  // ------------------------------------------------------------ テキスト ⇄ 構造化ブロック
  function runsToText(runs) {
    return (runs || []).map(r => (r.bold ? `**${r.text}**` : r.text)).join('');
  }
  function textToRuns(text) {
    const runs = [];
    const re = /\*\*(.+?)\*\*/g;
    let last = 0; let m;
    while ((m = re.exec(text))) {
      if (m.index > last) runs.push({ text: text.slice(last, m.index) });
      runs.push({ text: m[1], bold: true });
      last = re.lastIndex;
    }
    if (last < text.length || !runs.length) runs.push({ text: text.slice(last) });
    return runs;
  }
  function blocksToText(blocks) {
    const lines = [];
    for (const b of blocks || []) {
      if (b.type === 'bulletList' || b.type === 'numberList') for (const it of b.items) lines.push(`${b.type === 'bulletList' ? '- ' : '1. '}${runsToText(it.runs)}`);
      else lines.push(runsToText(b.runs));
    }
    return lines.join('\n');
  }
  /** 入力ポータルの文字列を構造化ブロックへ戻す。箇条書きの itemId と段落の styleRole は位置で引き継ぐ。 */
  function textToBlocks(text, oldBlocks, newItemId) {
    const oldItems = []; const oldParas = [];
    for (const b of oldBlocks || []) {
      if (b.items) oldItems.push(...b.items.map(it => it.itemId));
      else oldParas.push(b);
    }
    const blocks = [];
    let list = null; let pi = 0; let ii = 0;
    for (const raw of text.split('\n')) {
      const m = raw.match(/^\s*(-|・|\*|1\.)\s+(.*)$/);
      if (m) {
        const type = m[1] === '1.' ? 'numberList' : 'bulletList';
        if (!list || list.type !== type) { list = { type, items: [] }; blocks.push(list); }
        list.items.push({ itemId: oldItems[ii++] || newItemId(), runs: textToRuns(m[2]) });
      } else if (raw.trim() !== '') {
        list = null;
        const prev = oldParas[pi++] || {};
        const b = { type: prev.type === 'h' ? 'h' : 'p', runs: textToRuns(raw) };
        if (prev.styleRole) b.styleRole = prev.styleRole;
        blocks.push(b);
      }
    }
    return blocks.length ? blocks : [{ type: 'p', runs: [{ text: '' }] }];
  }

  // ------------------------------------------------------------ 表データの貼り付け（TSV / CSV）
  function parseTable(text) {
    const src = text.replace(/\r\n?/g, '\n').replace(/\n+$/, '');
    const delim = src.includes('\t') ? '\t' : ',';
    const rows = []; let row = []; let cell = ''; let q = false;
    for (let i = 0; i < src.length; i++) {
      const c = src[i];
      if (q) {
        if (c === '"' && src[i + 1] === '"') { cell += '"'; i++; } else if (c === '"') q = false; else cell += c;
      } else if (c === '"' && cell === '') q = true;
      else if (c === delim) { row.push(cell); cell = ''; } else if (c === '\n') { row.push(cell); rows.push(row); row = []; cell = ''; } else cell += c;
    }
    row.push(cell); rows.push(row);
    return rows.map(r => r.map(v => v.trim()));
  }
  /** 貼り付けた表（1 行目は見出し、1 列目はカテゴリ）を ChartSpec.data と encoding.values にする。 */
  function chartDataFromTable(rows, unit) {
    const head = rows[0]; const body = rows.slice(1).filter(r => r.some(v => v !== ''));
    const keys = head.map((h, i) => (i === 0 ? 'category' : `v${i}`));
    const columns = head.map((h, i) => (i === 0 ? { key: keys[i], label: h || '区分', type: 'nominal' }
      : { key: keys[i], label: h || `系列 ${i}`, type: 'quantitative', ...(unit ? { unit } : {}) }));
    const toNum = v => { const n = Number(String(v).replace(/[,%\s]/g, '')); return v === '' || Number.isNaN(n) ? null : n; };
    return { data: { columns, rows: body.map(r => head.map((_, i) => (i === 0 ? (r[0] || '') : toNum(r[i] ?? '')))) }, values: keys.slice(1) };
  }

  // ------------------------------------------------------------ 構造操作
  function groupSteps(ir, slideId, ids, groupId) {
    const slide = slideById(ir, slideId);
    const members = slide.nodes.filter(n => ids.includes(n.id));
    if (members.length < 2) return null;
    // スライド直下のコネクタは直下のノードだけを結べるため、接続中のノードはグループに入れない
    if ((slide.connectors || []).some(c => ids.includes(c.from.nodeId) || ids.includes(c.to.nodeId))) return null;
    const box = bbox(members.map(n => n.transform));
    const index = Math.min(...members.map(n => slide.nodes.indexOf(n)));
    const children = members.map(n => ({ ...clone(n), slotId: undefined, transform: { ...n.transform, x: n.transform.x - box.x, y: n.transform.y - box.y } }));
    children.forEach(c => delete c.slotId);
    const group = { id: groupId, kind: 'group', layoutMode: 'free', transform: { ...box, rotationDeg: 0 }, zIndex: Math.max(...members.map(n => n.zIndex || 1)),
      locked: false, visible: true, nodes: children, provenance: { authoredBy: 'human', pinnedProps: [], humanOverrides: {} } };
    const steps = members.map(n => ({ op: 'remove', path: ['slides', slideId, 'nodes', n.id] }));
    steps.push({ op: 'insert', path: ['slides', slideId, 'nodes'], index, value: group });
    return steps;
  }
  function ungroupSteps(ir, slideId, groupId) {
    const slide = slideById(ir, slideId);
    const g = slide.nodes.find(n => n.id === groupId && n.kind === 'group');
    if (!g) return null;
    const index = slide.nodes.indexOf(g);
    const steps = [{ op: 'remove', path: ['slides', slideId, 'nodes', groupId] }];
    g.nodes.forEach((c, i) => steps.push({ op: 'insert', path: ['slides', slideId, 'nodes'], index: index + i,
      value: { ...clone(c), transform: { ...c.transform, x: c.transform.x + g.transform.x, y: c.transform.y + g.transform.y } } }));
    // グループを指す Fragments は子ノードを指すように置き換える
    if ((slide.fragments || []).some(f => f.targets.some(t => t.nodeId === groupId))) {
      const frags = slide.fragments.map(f => ({ ...f, targets: f.targets.flatMap(t => t.nodeId === groupId ? g.nodes.map(c => ({ ...t, nodeId: c.id })) : [t]) }));
      steps.push({ op: 'set', path: ['slides', slideId, 'fragments'], value: frags });
    }
    return steps;
  }
  function zOrderSteps(container, basePath, ids, mode) {
    const sorted = container.slice().sort((a, b) => (a.zIndex || 1) - (b.zIndex || 1));
    let order = sorted.map(n => n.id);
    const sel = order.filter(id => ids.includes(id));
    const rest = order.filter(id => !ids.includes(id));
    if (mode === 'front') order = rest.concat(sel);
    else if (mode === 'back') order = sel.concat(rest);
    else {
      const dir = mode === 'forward' ? 1 : -1;
      const idxs = sel.map(id => order.indexOf(id)).sort((a, b) => dir * (b - a));
      for (const i of idxs) {
        const j = i + dir;
        if (j >= 0 && j < order.length && !ids.includes(order[j])) [order[i], order[j]] = [order[j], order[i]];
      }
    }
    return order.map((id, i) => ({ op: 'set', path: basePath.concat([id, 'zIndex']), value: i + 1 }))
      .filter(st => (container.find(n => n.id === st.path[st.path.length - 2]).zIndex || 1) !== st.value);
  }
  /** スライドの複製。ノード・コネクタ・箇条書き・Fragments の ID を新しくする。 */
  function duplicateSlide(ir, slideId, rnd) {
    const src = clone(slideById(ir, slideId));
    const remap = {};
    const fresh = prefix => { const id = freshId({ slides: ir.slides.concat([src]) }, prefix, rnd); return id; };
    src.slideId = fresh('sl');
    let n = 2;
    while (ir.slides.some(s => s.sectionId === `${src.sectionId}-${n}`)) n++;
    src.sectionId = `${src.sectionId}-${n}`;
    walk(src.nodes, node => {
      const old = node.id; node.id = fresh('nd'); remap[old] = node.id;
      (node.blocks || []).forEach(b => (b.items || []).forEach(it => { const o = it.itemId; it.itemId = fresh('li'); remap[`item:${o}`] = `item:${it.itemId}`; }));
    });
    const fixCn = cn => { cn.id = fresh('cn'); cn.from.nodeId = remap[cn.from.nodeId] || cn.from.nodeId; cn.to.nodeId = remap[cn.to.nodeId] || cn.to.nodeId; };
    walk(src.nodes, node => (node.connectors || []).forEach(fixCn));
    (src.connectors || []).forEach(fixCn);
    (src.fragments || []).forEach(f => f.targets.forEach(t => {
      t.nodeId = remap[t.nodeId] || t.nodeId;
      if (t.subTarget) t.subTarget = remap[t.subTarget] || t.subTarget;
    }));
    return src;
  }
  function newSlide(ir, layoutId, rnd) {
    const ly = ir.layouts.find(l => l.layoutId === layoutId);
    let k = ir.slides.length + 1;
    while (ir.slides.some(s => s.sectionId === `sec-${String(k).padStart(2, '0')}`)) k++;
    const slide = { slideId: freshId(ir, 'sl', rnd), sectionId: `sec-${String(k).padStart(2, '0')}`, layoutId, hidden: false,
      footerText: '', chromeOverrides: {}, nodes: [], connectors: [], fragments: [], speakerNotes: { markdown: '', estimatedSeconds: 30 } };
    const tmp = { slides: ir.slides.concat([slide]) };
    for (const ph of ly.placeholders) {
      if (!(ph.allowedKinds || []).includes('text') || !['kicker', 'title', 'coverTitle', 'lead', 'statement'].includes(ph.role)) continue;
      const label = { kicker: 'KICKER', title: 'スライドの主張を 1 文で書く', coverTitle: '資料のタイトル', lead: '補足を 1〜2 文で書く', statement: '主張を 1 文で書く' }[ph.role];
      slide.nodes.push({ id: freshId(tmp, 'nd', rnd), kind: 'text', slotId: ph.slotId, role: ph.role, transform: { ...ph.frame, rotationDeg: 0 },
        zIndex: 1, locked: false, visible: true, autoFit: 'warn', blocks: [{ type: 'p', runs: [{ text: label }] }],
        provenance: { authoredBy: 'human', pinnedProps: [], humanOverrides: {} } });
    }
    return slide;
  }

  // ------------------------------------------------------------ コントラスト比（WCAG 2.2）
  function contrast(a, b) {
    const rgb = h => { const m = /^#?([0-9a-f]{3}|[0-9a-f]{6})$/i.exec((h || '').trim()); if (!m) return null; let s = m[1]; if (s.length === 3) s = [...s].map(c => c + c).join(''); return [0, 2, 4].map(i => parseInt(s.slice(i, i + 2), 16) / 255); };
    const lum = c => c.map(v => (v <= 0.03928 ? v / 12.92 : ((v + 0.055) / 1.055) ** 2.4)).reduce((s, v, i) => s + v * [0.2126, 0.7152, 0.0722][i], 0);
    const x = rgb(a); const y = rgb(b);
    if (!x || !y) return null;
    const [l1, l2] = [lum(x), lum(y)].sort((p, q) => q - p);
    return Math.round(((l1 + 0.05) / (l2 + 0.05)) * 100) / 100;
  }

  return {
    ID_KEYS, PROTECTABLE, clone, itemId, getAt, applyOp, applyOps, overrideSteps, newDoc, commit, undo, redo, exportTx,
    slideById, walk, nodePath, allIds, freshId, toScreen, toLogical, bbox, align, distribute, snap, switchLayoutSteps,
    blocksToText, textToBlocks, parseTable, chartDataFromTable, groupSteps, ungroupSteps, zOrderSteps, duplicateSlide, newSlide, contrast,
  };
})();
if (typeof module !== 'undefined') module.exports = SM;
