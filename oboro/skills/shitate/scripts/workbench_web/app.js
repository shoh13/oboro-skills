/* shitate Sidecar の画面。編集は Deck IR に Transaction として適用し、描画はサーバの compile_deck.py に任せる。
 * プレビュー（Layer A）は読み取り専用の iframe で、選択枠・ハンドル・ガイドなどはすべて Adorner Layer（Layer B）に描く。 */
(() => {
  const $ = s => document.querySelector(s);
  const $$ = s => [...document.querySelectorAll(s)];
  const esc = s => String(s ?? '').replace(/[&<>"']/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
  const TOKENS = ['--surface-page', '--surface-elevated', '--surface-subtle', '--surface-code', '--ink-primary', '--ink-secondary', '--ink-muted', '--ink-inverse',
    '--accent', '--accent-soft', '--status-positive', '--status-positive-soft', '--status-caution', '--status-caution-soft', '--border-subtle', '--border-strong',
    '--border-ink', '--radius', '--font-display', '--font-body', '--font-mono'];
  const COLOR_TOKENS = TOKENS.filter(t => !t.startsWith('--font') && t !== '--radius');
  const CONTRAST_PAIRS = [['--ink-primary', '--surface-elevated'], ['--ink-secondary', '--surface-elevated'], ['--ink-muted', '--surface-subtle'],
    ['--accent', '--surface-elevated'], ['--status-caution', '--surface-elevated'], ['--ink-inverse', '--accent']];
  const ROLES = ['kicker', 'title', 'coverTitle', 'lead', 'body', 'statement', 'primary', 'secondary', 'evidence', 'takeaway', 'meta', 'caption', 'note', 'labelStrong'];
  const st = {
    meta: null, mode: 'loading', doc: null, baseIr: null, baseHash: null, slideId: null, sel: [], selCn: null, view: { scale: 1, panX: 0, panY: 0 },
    fit: true, pan: { x: 0, y: 0 }, geo: {}, cnGeo: {}, step: null, tab: 'selection', savedTxIds: new Set(), saved: [], external: false, annotations: [], cnFrom: null,
    seq: 0, thumbs: {}, docTokens: {}, docTheme: null, docBase: {}, docTx: [], qa: null, schemaErrors: [], dirtyCache: false,
  };

  // ------------------------------------------------------------ 共通
  async function api(path, body) {
    const r = await fetch(path, body === undefined ? {} : { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) });
    let data = {};
    try { data = await r.json(); } catch (e) { data = {}; }
    return { ok: r.ok, status: r.status, data };
  }
  let toastTimer;
  function toast(msg) {
    const t = $('#toast');
    t.textContent = msg;
    t.classList.add('show');
    clearTimeout(toastTimer);
    toastTimer = setTimeout(() => t.classList.remove('show'), 3200);
  }
  function banner(text, action, tone) {
    const b = $('#banner');
    b.hidden = !text;
    b.classList.toggle('error', tone === 'error');
    $('#banner-text').textContent = text || '';
    const btn = $('#banner-action');
    btn.hidden = !action;
    if (action) { btn.textContent = action.label; btn.onclick = action.run; }
    layoutStage();
  }
  const ir = () => st.doc.ir;
  const slide = () => SM.slideById(ir(), st.slideId) || ir().slides[0];
  const master = () => ir().masters.find(m => m.masterId === (slide().masterId || layoutOf(slide()).masterId)) || ir().masters[0];
  const layoutOf = s => ir().layouts.find(l => l.layoutId === s.layoutId);
  const nodeInfo = id => SM.nodePath(slide(), id);
  const uid = prefix => SM.freshId(ir(), prefix);
  function updateDirty() {
    if (st.mode === 'deck') st.dirtyCache = JSON.stringify(ir()) !== JSON.stringify(st.baseIr);
    else st.dirtyCache = Object.keys(changedDocTokens()).length > 0 || (st.docTheme && st.docTheme !== st.meta.theme);
    $('#dirty-chip').hidden = !st.dirtyCache;
  }

  /** Transaction を 1 つ適用する。失敗したら何も変えずに理由を出す。 */
  function tx(spec) {
    if (spec.intentTag !== 'notes.edit') flushNotes();
    if (spec.intentTag === 'node.geometry' && spec.steps) spec = { ...spec, steps: fitGeometryToAutoLayout(spec.steps) };
    if (!spec.steps || !spec.steps.length) return null;
    try {
      const t = SM.commit(st.doc, { selectionBefore: st.sel.slice(), selectionAfter: spec.selectionAfter || st.sel.slice(), ...spec });
      if (spec.selectionAfter) st.sel = spec.selectionAfter.slice();
      changed(spec.structural);
      return t;
    } catch (e) {
      toast(`適用できません: ${e.message}`);
      return null;
    }
  }
  function changed(structural) {
    if (!SM.slideById(ir(), st.slideId)) st.slideId = ir().slides[0] && ir().slides[0].slideId;
    st.sel = st.sel.filter(id => nodeInfo(id));
    updateDirty();
    requestPreview();
    requestThumbs(structural ? ir().slides.map(s => s.slideId) : [st.slideId]);
    renderSorter();
    renderInspector();
    renderDock();
  }

  // ------------------------------------------------------------ 読み込み
  async function load(keepView) {
    const r = await api('/api/meta');
    if (!r.ok) { banner(`読み込めません: ${r.data.error || r.status}`, null, 'error'); return; }
    const m = r.data;
    st.meta = m;
    st.mode = m.mode;
    document.body.dataset.mode = m.mode;
    $('#file-name').textContent = m.fileName;
    $('#mode-chip').textContent = m.mode === 'deck' ? 'v2.0 オーサリング' : `${m.docType || '文書'} 軽量モード`;
    st.baseHash = m.fileHash;
    st.external = false;
    if (m.mode === 'deck') {
      st.schemaErrors = m.schemaErrors || [];
      st.doc = SM.newDoc(m.deckIr);
      st.baseIr = SM.clone(m.deckIr);
      if (!keepView || !SM.slideById(ir(), st.slideId)) st.slideId = ir().slides[0] && ir().slides[0].slideId;
      if (!keepView) st.tab = 'selection';
      $('#new-layout').innerHTML = ir().layouts.map(l => `<option value="${esc(l.layoutId)}">${esc(l.name)}</option>`).join('');
      st.sel = [];
      updateDirty();
      requestPreview();
      requestThumbs(ir().slides.map(s => s.slideId));
      renderSorter();
      renderDock();
      if (st.schemaErrors.length) banner(`この HTML の #deck-ir にスキーマ違反があります: ${st.schemaErrors.slice(0, 2).join(' / ')}`, null, 'error');
    } else {
      st.tab = 'theme';
      st.docBase = { ...m.tokens };
      st.docTokens = { ...m.tokens };
      st.docTheme = m.theme;
      updateDirty();
      renderDocPreview();
    }
    renderTabs();
    renderInspector();
    layoutStage();
  }

  // ------------------------------------------------------------ プレビュー（Layer A）
  let previewTimer = null;
  let previewIr = null;
  /** override を渡すとドラッグ中の仮 IR で描く（Transaction は発行しない）。 */
  function requestPreview(override) {
    previewIr = override || null;
    clearTimeout(previewTimer);
    previewTimer = setTimeout(runPreview, override ? 0 : 20);
  }
  async function runPreview() {
    if (st.mode !== 'deck') return;
    const seq = ++st.seq;
    const r = await api('/api/preview', { deckIr: previewIr || ir(), slideId: st.slideId, step: st.step });
    if (seq !== st.seq) return;
    if (!r.ok) {
      banner(`描画できません: ${(r.data.errors || [r.data.error]).slice(0, 2).join(' / ')}`, null, 'error');
      return;
    }
    if ($('#banner').classList.contains('error') && !st.schemaErrors.length) banner('');
    st.geo = r.data.geometry[st.slideId] || {};
    st.cnGeo = r.data.connectors[st.slideId] || {};
    showFrame(r.data.html);
  }
  function showFrame(html) {
    const a = $('#frame-a'); const b = $('#frame-b');
    const front = a.hidden ? b : a; const back = a.hidden ? a : b;
    back.onload = () => {
      back.hidden = false;
      front.hidden = true;
      renderAdorner();
    };
    back.srcdoc = html;
  }
  const frontDoc = () => { const f = $('#frame-a').hidden ? $('#frame-b') : $('#frame-a'); return f.contentDocument; };

  let thumbTimer = null; const thumbQueue = new Set();
  function requestThumbs(ids) {
    ids.forEach(id => thumbQueue.add(id));
    clearTimeout(thumbTimer);
    thumbTimer = setTimeout(async () => {
      const want = [...thumbQueue]; thumbQueue.clear();
      const r = await api('/api/preview', { deckIr: ir(), slideIds: want });
      if (!r.ok) return;
      Object.assign(st.thumbs, r.data.pages);
      for (const id of want) {
        const f = document.querySelector(`.sorter-list li[data-slide="${CSS.escape(id)}"] iframe`);
        if (f && st.thumbs[id]) f.srcdoc = st.thumbs[id];
      }
    }, 350);
  }

  // ------------------------------------------------------------ 表示倍率
  function layoutStage() {
    if (st.mode !== 'deck') return;
    const wrap = $('#stage-wrap');
    const W = wrap.clientWidth; const H = wrap.clientHeight;
    if (st.fit) st.view.scale = Math.max(0.1, Math.min((W - 48) / 1280, (H - 48) / 720));
    if (st.fit) st.pan = { x: 0, y: 0 };
    st.view.panX = Math.round((W - 1280 * st.view.scale) / 2 + st.pan.x);
    st.view.panY = Math.round(Math.max(16, (H - 720 * st.view.scale) / 2) + st.pan.y);
    $('#stage').style.transform = `translate(${st.view.panX}px, ${st.view.panY}px) scale(${st.view.scale})`;
    $('#zoom').value = Math.round(st.view.scale * 100);
    $('#zoom-label').textContent = `${Math.round(st.view.scale * 100)}%`;
    renderAdorner();
  }

  // ------------------------------------------------------------ Adorner Layer（Layer B）
  function flatNodes() {
    const out = [];
    SM.walk(slide().nodes, (n, parents) => {
      if (n.visible === false) return;
      out.push({ id: n.id, node: n, parent: parents[parents.length - 1] || null, depth: parents.length, rect: st.geo[n.id] });
    });
    return out.filter(e => e.rect);
  }
  const zOf = e => (e.parent ? (e.parent.zIndex || 1) * 1000 : 0) + (e.node.zIndex || 1) + (e.depth ? 1000000 : 0);
  function hitTest(p) {
    const hits = flatNodes().filter(e => p.x >= e.rect.x && p.x <= e.rect.x + e.rect.w && p.y >= e.rect.y && p.y <= e.rect.y + e.rect.h);
    hits.sort((a, b) => zOf(b) - zOf(a));
    for (const h of hits) {
      // グループは 1 回目のクリックでグループ全体、選択済みなら中の要素を選ぶ（diagram-frame の中は直接選ぶ）
      if (h.parent && h.parent.kind === 'group' && !st.sel.includes(h.parent.id) && !st.sel.some(id => h.parent.nodes.some(c => c.id === id))) return h.parent.id;
      return h.id;
    }
    return null;
  }
  const scr = r => ({ x: r.x * st.view.scale + st.view.panX, y: r.y * st.view.scale + st.view.panY, w: r.w * st.view.scale, h: r.h * st.view.scale });
  function box(cls, r, html = '') {
    const s = scr(r);
    return `<div class="${cls}" style="left:${s.x}px;top:${s.y}px;width:${s.w}px;height:${s.h}px">${html}</div>`;
  }
  let drag = null;
  function renderAdorner(ghost) {
    const ad = $('#adorner');
    if (st.mode !== 'deck' || !st.doc) { ad.innerHTML = ''; return; }
    if (!ghost && drag && drag.ghost) ghost = drag.ghost;  // ドラッグ中にプレビューの描画が終わっても仮位置を保つ
    const parts = [];
    const sv = st.view;
    if ($('#diag-safe').checked) {
      const m = master().safeMargins || { top: 40, right: 56, bottom: 56, left: 56 };
      parts.push(box('ad-safe', { x: m.left, y: m.top, w: 1280 - m.left - m.right, h: 720 - m.top - m.bottom }));
    }
    // コネクタの当たり判定（細い線を太い透明線で拾う）
    const paths = Object.entries(st.cnGeo).map(([id, g]) => {
      const frame = g.frame ? st.geo[g.frame] : null;
      const fNode = g.frame ? nodeInfo(g.frame) : null;
      const f = frame && fNode && fNode.node.viewBox ? frameFit(frame, fNode.node.viewBox) : { s: 1, x: 0, y: 0 };
      const d = g.points.map((p, i) => `${i ? 'L' : 'M'}${(f.x + p[0] * f.s) * sv.scale + sv.panX},${(f.y + p[1] * f.s) * sv.scale + sv.panY}`).join(' ');
      return `<path data-cn="${esc(id)}" class="${st.selCn === id ? 'sel' : ''}" d="${d}"/>`;
    });
    parts.push(`<svg class="ad-connector" width="100%" height="100%">${paths.join('')}</svg>`);
    const sel = new Set(st.sel);
    for (const e of flatNodes()) {
      const r = ghost && ghost[e.id] ? ghost[e.id] : e.rect;
      const cls = ['ad-box', sel.has(e.id) ? 'sel' : '', e.node.locked ? 'locked' : '', e.depth ? 'child' : ''].join(' ');
      if (sel.has(e.id)) parts.push(box(cls, r));
      if ($('#diag-order').checked && !e.depth) {
        const el = frontDoc() && frontDoc().querySelector(`[data-node-id="${CSS.escape(e.id)}"]`);
        const order = el && el.style.getPropertyValue('--order');
        if (order) parts.push(box('ad-order', { x: e.rect.x, y: e.rect.y, w: 0, h: 0 }, order));
      }
    }
    if (st.sel.length === 1 && !(drag && drag.mode === 'move')) {
      const e = flatNodes().find(x => x.id === st.sel[0]);
      if (e && !e.node.locked) {
        const r = scr(ghost && ghost[e.id] ? ghost[e.id] : e.rect);
        const hs = { nw: [0, 0], n: [0.5, 0], ne: [1, 0], e: [1, 0.5], se: [1, 1], s: [0.5, 1], sw: [0, 1], w: [0, 0.5] };
        for (const [k, [fx, fy]] of Object.entries(hs)) parts.push(`<div class="ad-handle" data-handle="${k}" style="left:${r.x + r.w * fx}px;top:${r.y + r.h * fy}px;cursor:${k}-resize"></div>`);
        if (!e.depth || e.parent.kind !== 'diagram-frame') parts.push(`<div class="ad-rotate" data-handle="rotate" style="left:${r.x + r.w / 2}px;top:${r.y - 22}px" title="回転"></div>`);
      }
    }
    if (drag && drag.guides) {
      for (const g of drag.guides) {
        parts.push(g.axis === 'x'
          ? `<div class="ad-guide" style="left:${g.pos * sv.scale + sv.panX}px;top:${sv.panY}px;width:1px;height:${720 * sv.scale}px"></div>`
          : `<div class="ad-guide" style="left:${sv.panX}px;top:${g.pos * sv.scale + sv.panY}px;width:${1280 * sv.scale}px;height:1px"></div>`);
      }
      for (const gp of drag.gaps || []) {
        const r = (ghost && ghost[st.sel[0]]) || drag.box;
        const at = gp.axis === 'h' ? { x: r.x + r.w + 4, y: r.y + r.h / 2 } : { x: r.x + r.w / 2, y: r.y + r.h + 4 };
        parts.push(`<div class="ad-gap" style="left:${at.x * sv.scale + sv.panX}px;top:${at.y * sv.scale + sv.panY}px">${gp.gap}px</div>`);
      }
    }
    if (drag && drag.mode === 'marquee') parts.push(box('ad-marquee', drag.rect));
    if ($('#diag-overset').checked) parts.push(...measureOverset().map(o => box('ad-overset', o.rect, `<span>+${o.lines}行溢れ</span>`)));
    for (const a of st.annotations.filter(x => x.nodeId && st.geo[x.nodeId])) {
      const r = st.geo[a.nodeId];
      parts.push(`<div class="ad-pin" style="left:${(r.x + r.w) * sv.scale + sv.panX}px;top:${r.y * sv.scale + sv.panY}px">${a.n}<div class="tip">${esc(a.text)}</div></div>`);
    }
    ad.innerHTML = parts.join('');
    ad.classList.toggle('connector-mode', $('#connector-tool').getAttribute('aria-pressed') === 'true');
  }
  /** 描画済みのテキスト枠を実測し、Overset（枠溢れ）を返す。 */
  function measureOverset() {
    const d = frontDoc();
    if (!d) return [];
    const out = [];
    d.querySelectorAll('div[data-node-kind="text"]').forEach(el => {
      const over = el.scrollHeight - el.clientHeight;
      const id = el.getAttribute('data-node-id');
      if (over > 2 && st.geo[id]) {
        const first = el.querySelector('.b');
        const lh = first ? parseFloat(getComputedStyle(first).lineHeight) || 24 : 24;
        out.push({ id, rect: st.geo[id], lines: Math.ceil(over / lh) });
      }
    });
    return out;
  }

  // ------------------------------------------------------------ ノードの座標変換と Step
  /** 絶対論理座標の矩形を、ノードが属する座標系（スライド・図解枠の viewBox・自由グループ）へ戻す。 */
  function toLocal(info, abs) {
    const p = info.parent;
    if (!p) return abs;
    const pr = st.geo[p.id];
    if (p.kind === 'diagram-frame') {
      const f = frameFit(pr, p.viewBox);
      return { x: (abs.x - f.x) / f.s, y: (abs.y - f.y) / f.s, w: abs.w / f.s, h: abs.h / f.s };
    }
    return { x: abs.x - pr.x, y: abs.y - pr.y, w: abs.w, h: abs.h };
  }
  /** SVG の xMidYMid meet と同じく、viewBox を枠へ縦横比を保って収める（deck_geometry.frame_fit と同じ計算）。 */
  function frameFit(rect, vb) {
    const s = Math.min(rect.w / vb.w, rect.h / vb.h);
    return { s, x: rect.x + (rect.w - vb.w * s) / 2, y: rect.y + (rect.h - vb.h * s) / 2 };
  }
  const r2 = v => Math.round(v * 2) / 2;
  function rectSteps(id, abs) {
    const info = nodeInfo(id);
    const local = toLocal(info, abs);
    const steps = [];
    for (const k of ['x', 'y', 'w', 'h']) {
      const v = r2(local[k]);
      if (Math.abs((info.node.transform[k] || 0) - v) >= 0.5) steps.push({ op: 'set', path: info.path.concat(['transform', k]), value: v });
    }
    return steps;
  }
  /** Auto Layout のスロットでは transform が効かない。ドラッグ・矢印キー・数値入力・整列・リサイズは、すべて tx() からここを通る。
   * スロットに単独のノードは、位置を変えるとスロットから外して自由配置にする。
   * ほかのノードと並んでいるときに外すと、残りのノードが広がって重なるため、効かない座標は記録せずに並び順の変更だけを案内する。 */
  function fitGeometryToAutoLayout(steps) {
    const detach = [];
    const stacked = new Set();
    const geoKey = s => { const n = s.path.length; return s.op === 'set' && s.path[n - 2] === 'transform' && ['x', 'y', 'w', 'h'].includes(s.path[n - 1]) ? s.path[n - 1] : null; };
    for (const s of steps) {
      const key = geoKey(s);
      if (!key) continue;
      const id = s.path[s.path.length - 3];
      const i = nodeInfo(id);
      const ph = i && !i.parent && i.node.slotId && layoutOf(slide()).placeholders.find(p => p.slotId === i.node.slotId);
      if (!ph || !ph.autoLayout) continue;
      if (slide().nodes.filter(m => m.slotId === i.node.slotId).length > 1) stacked.add(id);
      else if ((key === 'x' || key === 'y') && !detach.some(d => d.path[d.path.length - 2] === id)) detach.push({ op: 'unset', path: i.path.concat(['slotId']) });
    }
    if (stacked.size) toast('Auto Layout の中では並び順だけ変えられます（ドラッグか矢印キーで入れ替えます）');
    return detach.concat(steps.filter(s => !(geoKey(s) && stacked.has(s.path[s.path.length - 3]))));
  }
  /** Auto Layout の並び（スロットの autoLayout・stack グループ）に属するなら、その兄弟一覧と軸。 */
  function stackOf(id) {
    const info = nodeInfo(id);
    if (info.parent && info.parent.kind === 'group' && ['stack-v', 'stack-h'].includes(info.parent.layoutMode)) {
      return { siblings: info.parent.nodes, axis: info.parent.layoutMode === 'stack-v' ? 'y' : 'x', path: info.path.slice(0, -1) };
    }
    if (!info.parent && info.node.slotId) {
      const ph = layoutOf(slide()).placeholders.find(p => p.slotId === info.node.slotId);
      const siblings = slide().nodes.filter(n => n.slotId === info.node.slotId);
      if (ph && ph.autoLayout && siblings.length > 1) return { siblings, axis: ph.autoLayout.direction === 'horizontal' ? 'x' : 'y', path: ['slides', st.slideId, 'nodes'] };
    }
    return null;
  }

  // ------------------------------------------------------------ ポインタ操作
  const pt = ev => { const b = $('#adorner').getBoundingClientRect(); return SM.toLogical(st.view, ev.clientX - b.left, ev.clientY - b.top); };
  function containerRects(excludeIds, parent) {
    return flatNodes().filter(e => !excludeIds.includes(e.id) && (e.parent ? e.parent.id : null) === (parent ? parent.id : null)).map(e => e.rect);
  }
  function onPointerDown(ev) {
    if (ev.button !== 0 || $('.portal')) return;
    const p = pt(ev);
    const handle = ev.target.dataset && ev.target.dataset.handle;
    const cnId = ev.target.dataset && ev.target.dataset.cn;
    $('#adorner').setPointerCapture(ev.pointerId);
    if (handle) {
      const e = flatNodes().find(x => x.id === st.sel[0]);
      drag = { mode: handle === 'rotate' ? 'rotate' : 'resize', handle, start: p, rect: { ...e.rect }, id: e.id, info: nodeInfo(e.id) };
      return;
    }
    if ($('#connector-tool').getAttribute('aria-pressed') === 'true') {
      const hit = hitTest(p);
      if (!hit) return;
      if (!st.cnFrom) { st.cnFrom = hit; st.sel = [hit]; toast('接続先のノードをクリックしてください'); renderAdorner(); return; }
      createConnector(st.cnFrom, hit);
      st.cnFrom = null;
      return;
    }
    if (cnId) { st.selCn = cnId; st.sel = []; st.tab = 'selection'; renderTabs(); renderInspector(); renderAdorner(); return; }
    st.selCn = null;
    const hit = hitTest(p);
    if (hit) {
      if (ev.shiftKey) st.sel = st.sel.includes(hit) ? st.sel.filter(i => i !== hit) : st.sel.concat([hit]);
      else if (!st.sel.includes(hit)) st.sel = [hit];
      const movable = st.sel.filter(id => { const i = nodeInfo(id); return i && !i.node.locked; });
      const rects = Object.fromEntries(movable.map(id => [id, { ...st.geo[id] }]));
      drag = movable.length ? { mode: 'move', start: p, rects, box: SM.bbox(Object.values(rects)), moved: false } : null;
    } else {
      if (!ev.shiftKey) st.sel = [];
      drag = { mode: 'marquee', start: p, rect: { x: p.x, y: p.y, w: 0, h: 0 } };
    }
    if (st.tab !== 'selection') { st.tab = 'selection'; renderTabs(); }
    renderInspector();
    renderAdorner();
  }
  let livePreviewAt = 0;
  function onPointerMove(ev) {
    if (!drag) return;
    const p = pt(ev);
    const dx = p.x - drag.start.x; const dy = p.y - drag.start.y;
    if (drag.mode === 'marquee') {
      drag.rect = { x: Math.min(p.x, drag.start.x), y: Math.min(p.y, drag.start.y), w: Math.abs(dx), h: Math.abs(dy) };
      renderAdorner();
      return;
    }
    if (drag.mode === 'move') {
      if (!drag.moved && Math.abs(dx) + Math.abs(dy) < 2) return;
      drag.moved = true;
      const ids = Object.keys(drag.rects);
      const first = nodeInfo(ids[0]);
      const moved = { ...drag.box, x: drag.box.x + dx, y: drag.box.y + dy };
      const sn = ev.altKey ? { dx: 0, dy: 0, guides: [], gaps: [] } : SM.snap(moved, containerRects(ids, first.parent), master().safeMargins);
      drag.guides = sn.guides; drag.gaps = sn.gaps;
      drag.ghost = Object.fromEntries(ids.map(id => [id, { ...drag.rects[id], x: drag.rects[id].x + dx + sn.dx, y: drag.rects[id].y + dy + sn.dy }]));
    } else if (drag.mode === 'resize') {
      const r = { ...drag.rect };
      const h = drag.handle;
      if (h.includes('e')) r.w = Math.max(8, drag.rect.w + dx);
      if (h.includes('s')) r.h = Math.max(8, drag.rect.h + dy);
      if (h.includes('w')) { r.x = Math.min(drag.rect.x + drag.rect.w - 8, drag.rect.x + dx); r.w = drag.rect.w - (r.x - drag.rect.x); }
      if (h.includes('n')) { r.y = Math.min(drag.rect.y + drag.rect.h - 8, drag.rect.y + dy); r.h = drag.rect.h - (r.y - drag.rect.y); }
      if (ev.shiftKey && h.length === 2) { const k = drag.rect.w / drag.rect.h; if (r.w / r.h > k) r.w = r.h * k; else r.h = r.w / k; }
      drag.ghost = { [drag.id]: r };
    } else if (drag.mode === 'rotate') {
      const c = { x: drag.rect.x + drag.rect.w / 2, y: drag.rect.y + drag.rect.h / 2 };
      let deg = Math.atan2(p.y - c.y, p.x - c.x) * 180 / Math.PI + 90;
      deg = ev.shiftKey ? Math.round(deg / 15) * 15 : Math.round(deg);
      drag.deg = ((deg % 360) + 360) % 360;
      drag.ghost = {};
    }
    renderAdorner(drag.ghost);
    // コネクタの追従と再配線をドラッグ中も見せる（Transaction は離したときに 1 つだけ発行する）
    const now = performance.now();
    if (now - livePreviewAt > 70) {
      livePreviewAt = now;
      const steps = dragSteps(drag);
      if (steps.length) {
        const tmp = SM.clone(ir());
        try { SM.applyOps(tmp, steps); requestPreview(tmp); } catch (e) { /* 途中の形は描かない */ }
      }
    }
  }
  function dragSteps(d) {
    if (!d) return [];
    if (d.mode === 'rotate' && d.deg !== undefined) return [{ op: 'set', path: d.info.path.concat(['transform', 'rotationDeg']), value: d.deg }];
    if (!d.ghost) return [];
    return Object.entries(d.ghost).flatMap(([id, r]) => rectSteps(id, r));
  }
  function onPointerUp(ev) {
    if (!drag) return;
    const d = drag;
    drag = null;
    if (d.mode === 'marquee') {
      const m = d.rect;
      const inside = flatNodes().filter(e => !e.depth && e.rect.x >= m.x && e.rect.y >= m.y && e.rect.x + e.rect.w <= m.x + m.w && e.rect.y + e.rect.h <= m.y + m.h).map(e => e.id);
      if (m.w > 3 || m.h > 3) st.sel = ev.shiftKey ? [...new Set(st.sel.concat(inside))] : inside;
      renderInspector();
      renderAdorner();
      return;
    }
    if (d.mode === 'move' && d.moved) {
      const ids = Object.keys(d.ghost);
      const stack = ids.length === 1 ? stackOf(ids[0]) : null;
      if (stack) {
        // 制約優先: Auto Layout の中のドラッグは絶対座標にせず、並び順の変更として書き戻す
        const g = d.ghost[ids[0]];
        const center = stack.axis === 'y' ? g.y + g.h / 2 : g.x + g.w / 2;
        const others = stack.siblings.filter(n => n.id !== ids[0]);
        const index = others.filter(n => { const r = st.geo[n.id]; return r && (stack.axis === 'y' ? r.y + r.h / 2 : r.x + r.w / 2) < center; }).length;
        const container = stack.path.length === 3 ? slide().nodes : stack.siblings;
        const target = container.indexOf(others[index]) >= 0 ? container.indexOf(others[index]) - (container.indexOf(others[index]) > container.findIndex(n => n.id === ids[0]) ? 1 : 0) : container.length - 1;
        tx({ intentTag: 'node.geometry', summary: '並び順を変更', steps: [{ op: 'move', path: stack.path.concat([ids[0]]), index: Math.max(0, target) }] });
      } else {
        tx({ intentTag: 'node.geometry', summary: `${ids.length} 個を移動`, steps: dragSteps(d) });
      }
    } else if (d.mode === 'resize' || d.mode === 'rotate') {
      tx({ intentTag: 'node.geometry', summary: d.mode === 'resize' ? 'サイズを変更' : '回転', steps: dragSteps(d) });
    }
    requestPreview();
    renderAdorner();
  }
  function onDblClick(ev) {
    const id = hitTest(pt(ev));
    if (!id) return;
    const info = nodeInfo(id);
    if (['text', 'shape'].includes(info.node.kind)) openPortal(id);
    else if (info.node.kind === 'group') { const child = info.node.nodes[0]; if (child) { st.sel = [child.id]; renderAdorner(); renderInspector(); } }
  }

  // ------------------------------------------------------------ テキスト編集ポータル
  function openPortal(id) {
    const info = nodeInfo(id);
    const r = scr(st.geo[id]);
    const role = info.node.role || (info.node.kind === 'shape' ? 'labelStrong' : 'body');
    const typo = master().typography[{ title: 'slideTitle', meta: 'caption', note: 'caption', primary: 'body', secondary: 'body', takeaway: 'body', evidence: 'body', label: 'labelStrong' }[role] || role] || master().typography.body;
    const ta = document.createElement('textarea');
    ta.className = 'portal';
    ta.value = SM.blocksToText(info.node.blocks);
    Object.assign(ta.style, { left: `${r.x}px`, top: `${r.y}px`, width: `${Math.max(120, r.w)}px`, height: `${Math.max(48, r.h)}px`, fontSize: `${typo.size * st.view.scale}px`, fontWeight: typo.weight });
    ta.setAttribute('aria-label', 'テキストを編集（⌘Enter で確定、Esc で取消）');
    $('#stage-wrap').appendChild(ta);
    ta.focus();
    let done = false;
    const finish = save => {
      if (done) return;
      done = true;
      const text = ta.value;
      ta.remove();
      if (!save) return;
      const blocks = SM.textToBlocks(text, info.node.blocks, () => uid('li'));
      if (JSON.stringify(blocks) !== JSON.stringify(info.node.blocks)) {
        // 消えた箇条書きを指す Fragments は外す
        const items = new Set(blocks.flatMap(b => (b.items || []).map(it => it.itemId)));
        const frags = pruneFragments(slide().fragments, t => !(t.nodeId === id && t.subTarget && !items.has(t.subTarget.slice(5))));
        const steps = [{ op: 'set', path: info.path.concat(['blocks']), value: blocks }];
        if (JSON.stringify(frags) !== JSON.stringify(slide().fragments || [])) steps.push({ op: 'set', path: ['slides', st.slideId, 'fragments'], value: frags });
        tx({ intentTag: 'node.text', summary: 'テキストを編集', steps });
      }
      $('#adorner').focus();
    };
    ta.addEventListener('keydown', e => {
      if (e.key === 'Escape') { e.preventDefault(); finish(false); }
      if (e.key === 'Enter' && (e.metaKey || e.ctrlKey)) { e.preventDefault(); finish(true); }
      e.stopPropagation();
    });
    ta.addEventListener('blur', () => finish(true));
  }

  // ------------------------------------------------------------ 構造の操作
  function pruneFragments(frags, keep) {
    const out = [];
    for (const f of frags || []) {
      const targets = f.targets.filter(keep);
      if (targets.length) out.push({ ...f, targets });
    }
    return out.sort((a, b) => a.step - b.step).map((f, i) => ({ ...f, step: i + 1 }));
  }
  function deleteSteps(ids) {
    const s = slide();
    const gone = new Set();
    for (const id of ids) { const i = nodeInfo(id); if (i) SM.walk([i.node], n => gone.add(n.id)); }
    const steps = [];
    for (const id of ids) {
      const i = nodeInfo(id);
      if (!i || (i.parent && gone.has(i.parent.id))) continue;
      const holder = i.parent || s;
      (holder.connectors || []).filter(c => gone.has(c.from.nodeId) || gone.has(c.to.nodeId))
        .forEach(c => { if (!steps.some(x => x.path[x.path.length - 1] === c.id)) steps.push({ op: 'remove', path: (i.parent ? i.path.slice(0, -2).concat(['connectors']) : ['slides', s.slideId, 'connectors']).concat([c.id]) }); });
      steps.push({ op: 'remove', path: i.path });
    }
    const frags = pruneFragments(s.fragments, t => !gone.has(t.nodeId));
    if (JSON.stringify(frags) !== JSON.stringify(s.fragments || [])) steps.push({ op: 'set', path: ['slides', s.slideId, 'fragments'], value: frags });
    return steps;
  }
  function emptyPlaceholder(kind) {
    const used = new Set(slide().nodes.map(n => n.slotId));
    return layoutOf(slide()).placeholders.find(p => !used.has(p.slotId) && (p.allowedKinds || []).includes(kind));
  }
  function defaultNode(kind, frame) {
    const base = { id: uid('nd'), kind, transform: { ...frame, rotationDeg: 0 }, zIndex: Math.max(0, ...slide().nodes.map(n => n.zIndex || 1)) + 1, locked: false, visible: true,
      provenance: { authoredBy: 'human', pinnedProps: [], humanOverrides: {} } };
    if (kind === 'text') return { ...base, role: 'body', autoFit: 'warn', blocks: [{ type: 'p', runs: [{ text: 'テキストを入力' }] }] };
    if (kind === 'shape') return { ...base, geometry: 'rect', autoFit: 'warn', style: { fill: 'token:--surface-elevated', stroke: 'token:--border-strong', strokeWidth: 1.5 }, blocks: [{ type: 'p', styleRole: 'labelStrong', runs: [{ text: '図形' }] }] };
    if (kind === 'table') return { ...base, mobile: 'stack-cards', columns: [{ key: 'c1', label: '項目', widthRatio: 0.4 }, { key: 'c2', label: '内容', widthRatio: 0.4 }, { key: 'c3', label: '数値', widthRatio: 0.2, numeric: true }], rows: [['A', '説明', '1'], ['B', '説明', '2']] };
    if (kind === 'chart') return { ...base, spec: { chartType: 'bar', title: 'チャートの見出し', data: { columns: [{ key: 'category', label: '区分', type: 'nominal' }, { key: 'v1', label: '値', type: 'quantitative' }], rows: [['A', 30], ['B', 45], ['C', 20]] }, encoding: { category: 'category', values: ['v1'] }, annotations: [], options: { showGrid: true, showDataLabels: true, legendPosition: 'none' } } };
    if (kind === 'diagram-frame') return { ...base, viewBox: { w: frame.w, h: frame.h }, style: { fill: 'token:--surface-subtle', stroke: 'token:--border-subtle', strokeWidth: 1 }, nodes: [], connectors: [], ledgerFallback: [] };
    if (kind === 'kpi-card') return { ...base, label: 'LABEL', value: '0', delta: '', description: '', emphasisToken: 'token:--accent' };
    return base;
  }
  function insertNode(kind) {
    const s = slide();
    const selFrame = st.sel.length === 1 && nodeInfo(st.sel[0]) && nodeInfo(st.sel[0]).node.kind === 'diagram-frame' ? nodeInfo(st.sel[0]) : null;
    if (selFrame && ['shape', 'text'].includes(kind)) {
      const vb = selFrame.node.viewBox;
      const node = defaultNode(kind, { x: Math.round(vb.w / 2 - 110), y: Math.round(vb.h / 2 - 40), w: 220, h: 80 });
      delete node.locked;
      tx({ intentTag: 'slide.structure', summary: `${kind} を図解枠に追加`, steps: [{ op: 'insert', path: selFrame.path.concat(['nodes']), value: node }], selectionAfter: [node.id] });
      return;
    }
    const ph = emptyPlaceholder(kind);
    const sizes = { text: [400, 80], shape: [240, 100], table: [720, 240], chart: [640, 400], 'diagram-frame': [680, 440], 'kpi-card': [280, 220] };
    const [w, h] = sizes[kind] || [300, 200];
    const frame = ph ? { ...ph.frame } : { x: Math.round(640 - w / 2), y: Math.round(380 - h / 2), w, h };
    const node = defaultNode(kind, frame);
    if (ph) { node.slotId = ph.slotId; if (kind === 'text') node.role = ph.role === 'visual' ? 'body' : ph.role; }
    tx({ intentTag: 'slide.structure', summary: `${kind} を挿入`, steps: [{ op: 'insert', path: ['slides', s.slideId, 'nodes'], value: node }], selectionAfter: [node.id] });
  }
  function insertImage(file) {
    if (!file) return;
    if (file.size > 3 * 1024 * 1024) { toast('画像は 3MB 以下にしてください（単一 HTML に埋め込むため）'); return; }
    const reader = new FileReader();
    reader.onload = () => {
      const img = new Image();
      img.onload = () => {
        const aid = SM.freshId(ir(), 'img').replace('img_', 'img');
        const w = Math.min(640, img.naturalWidth || 640); const h = Math.round(w * (img.naturalHeight || 360) / (img.naturalWidth || 640));
        const node = { ...defaultNode('image', { x: Math.round(640 - w / 2), y: Math.round(380 - h / 2), w, h }), mediaId: aid, alt: file.name };
        tx({ intentTag: 'slide.structure', summary: '画像を挿入', steps: [
          { op: 'set', path: ['assets', aid], value: { mime: file.type, width: img.naturalWidth, height: img.naturalHeight, dataUri: reader.result } },
          { op: 'insert', path: ['slides', st.slideId, 'nodes'], value: node }], selectionAfter: [node.id] });
      };
      img.src = reader.result;
    };
    reader.readAsDataURL(file);
  }
  function createConnector(fromId, toId) {
    if (fromId === toId) return;
    const a = nodeInfo(fromId); const b = nodeInfo(toId);
    const sameFrame = a.parent && b.parent && a.parent.id === b.parent.id && a.parent.kind === 'diagram-frame';
    const top = !a.parent && !b.parent;
    if (!sameFrame && !top) { toast('コネクタは同じ図解枠の中どうし、またはスライド直下のノードどうしを結べます'); return; }
    const cn = { id: uid('cn'), from: { nodeId: fromId, anchor: { side: 'auto', t: 0.5 } }, to: { nodeId: toId, anchor: { side: 'auto', t: 0.5 } }, routing: 'orthogonal', waypoints: [],
      markerStart: 'none', markerEnd: 'arrow', style: { stroke: 'token:--border-strong', strokeWidth: 2, dash: 'solid' } };
    const holderPath = sameFrame ? a.path.slice(0, -2) : ['slides', st.slideId];
    const holder = sameFrame ? a.parent : slide();
    const steps = holder.connectors ? [] : [{ op: 'set', path: holderPath.concat(['connectors']), value: [] }];
    steps.push({ op: 'insert', path: holderPath.concat(['connectors']), value: cn });
    tx({ intentTag: 'connector.route', summary: 'コネクタを追加', steps });
    st.selCn = cn.id;
    st.sel = [];
    $('#connector-tool').setAttribute('aria-pressed', 'false');
    renderInspector();
  }
  function connectorInfo(id) {
    const s = slide();
    const top = (s.connectors || []).find(c => c.id === id);
    if (top) return { cn: top, path: ['slides', s.slideId, 'connectors', id] };
    let out = null;
    SM.walk(s.nodes, n => { const c = (n.connectors || []).find(x => x.id === id); if (c) out = { cn: c, path: nodeInfo(n.id).path.concat(['connectors', id]) }; });
    return out;
  }
  function sameContainerSel() {
    const infos = st.sel.map(nodeInfo).filter(Boolean);
    const pid = infos[0] && infos[0].parent ? infos[0].parent.id : null;
    return infos.every(i => (i.parent ? i.parent.id : null) === pid) ? infos : null;
  }
  function alignSel(mode) {
    const infos = sameContainerSel();
    if (!infos || !infos.length) return;
    const rects = Object.fromEntries(infos.map(i => [i.node.id, st.geo[i.node.id]]));
    const bound = infos[0].parent ? st.geo[infos[0].parent.id] : { x: 0, y: 0, w: 1280, h: 720 };
    const pos = mode === 'h' || mode === 'v' ? SM.distribute(rects, mode) : SM.align(rects, mode, bound);
    tx({ intentTag: 'node.geometry', summary: '整列', steps: Object.entries(pos).flatMap(([id, p]) => rectSteps(id, { ...rects[id], ...p })) });
  }
  function zSel(mode) {
    const infos = sameContainerSel();
    if (!infos || !infos.length) return;
    const container = infos[0].parent ? infos[0].parent.nodes : slide().nodes;
    tx({ intentTag: 'node.style', summary: '重なり順', steps: SM.zOrderSteps(container, infos[0].path.slice(0, -1), st.sel, mode) });
  }
  function keyNudge(dx, dy) {
    // Auto Layout の並びの中では、ドラッグと同じく主軸方向の矢印で隣と入れ替える
    const stack = st.sel.length === 1 ? stackOf(st.sel[0]) : null;
    if (stack) {
      const along = stack.axis === 'x' ? dx : dy;
      if (!along) { toast('Auto Layout の中では並び順だけ変えられます（並ぶ向きの矢印キーで入れ替えます）'); return; }
      const id = st.sel[0];
      const k = stack.siblings.findIndex(n => n.id === id);
      const neighbor = stack.siblings[k + Math.sign(along)];
      if (!neighbor) return;
      const container = stack.path.length === 3 ? slide().nodes : stack.siblings;
      tx({ intentTag: 'node.geometry', summary: '並び順を変更', steps: [{ op: 'move', path: stack.path.concat([id]), index: container.indexOf(neighbor) }] });
      return;
    }
    const steps = st.sel.map(nodeInfo).filter(i => i && !i.node.locked).flatMap(i => {
      const r = st.geo[i.node.id];
      return rectSteps(i.node.id, { ...r, x: r.x + dx, y: r.y + dy });
    });
    if (steps.length) {
      tx({ intentTag: 'node.geometry', summary: 'キーで移動', steps, coalesceKey: `nudge:${st.sel.join(',')}` });
      for (const id of st.sel) if (st.geo[id]) st.geo[id] = { ...st.geo[id], x: st.geo[id].x + dx, y: st.geo[id].y + dy };
    }
  }

  // ------------------------------------------------------------ 履歴・保存・競合
  function undo() { flushNotes(); const t = SM.undo(st.doc); if (t) { st.sel = t.selectionBefore.slice(); changed(true); toast(`元に戻しました: ${t.summary}`); } }
  function redo() { flushNotes(); const t = SM.redo(st.doc); if (t) { st.sel = t.selectionAfter.slice(); changed(true); toast(`やり直しました: ${t.summary}`); } }
  function applyRemote(merged, summary) {
    const steps = [];
    for (const k of new Set(Object.keys(ir()).concat(Object.keys(merged)))) {
      if (JSON.stringify(ir()[k]) === JSON.stringify(merged[k])) continue;
      steps.push(k in merged ? { op: 'set', path: [k], value: merged[k] } : { op: 'unset', path: [k] });
    }
    if (steps.length) tx({ actor: 'orca-sync', intentTag: 'slide.structure', summary, steps, structural: true });
  }
  async function save() {
    if (st.mode === 'document') return saveDocument();
    flushNotes();
    if (!st.dirtyCache) {
      if (st.external) { await load(true); toast('外部の更新を読み込みました'); return true; }
      toast('保存する変更はありません'); return true;
    }
    // 通信中の編集を「保存済み」にしないよう、送った内容と送った時点の履歴を基準にする
    const sent = SM.clone(ir());
    const sentTx = st.doc.undo.slice();
    const r = await api('/api/save', { baseFileHash: st.baseHash, baseIr: st.baseIr, deckIr: sent });
    if (r.status === 409) { await handleConflict(r.data, sent); return false; }
    if (!r.ok) { banner(`保存できません: ${(r.data.errors || [r.data.error]).slice(0, 3).join(' / ')}`, null, 'error'); return false; }
    st.baseIr = sent;
    st.baseHash = r.data.fileHash;
    for (const t of sentTx) if (!st.savedTxIds.has(t.txId)) { st.savedTxIds.add(t.txId); st.saved.push(SM.exportTx(t)); }
    st.external = false;
    banner(r.data.warnings && r.data.warnings.length ? `保存しました（警告 ${r.data.warnings.length} 件: ${r.data.warnings[0]}）` : '');
    updateDirty();
    toast(`保存しました（${Math.round(r.data.bytes / 1024)} KB）。QA を実行します`);
    runQa();
    return true;
  }
  /** 統合の応答を待つ間に編集があれば、現在の IR で統合し直す（送った時点の IR から作った統合結果で上書きすると、その編集が消えるため）。 */
  async function remergeIfEdited(res, sentLocal, resolutions) {
    for (let i = 0; i < 3 && JSON.stringify(sentLocal) !== JSON.stringify(ir()); i++) {
      sentLocal = SM.clone(ir());
      const r = await api('/api/merge', { baseIr: st.baseIr, localIr: sentLocal, resolutions });
      if (!r.ok) return null;
      res = r.data;
    }
    return JSON.stringify(sentLocal) === JSON.stringify(ir()) ? res : null;
  }
  async function handleConflict(data, sent) {
    st.pendingRemote = data;
    if (!data.merge) { banner('ファイルが外部で更新されました。再読み込みしてください', { label: '再読み込み', run: () => load(true) }); return; }
    const res = await remergeIfEdited({ ...data.merge, currentIr: data.currentIr, currentFileHash: data.currentFileHash }, sent, {});
    if (!res) { banner('統合中に編集が続いたため統合を止めました。もう一度保存してください', { label: '再保存', run: save }, 'error'); return; }
    const merge = res;
    if (merge.autoMerged) {
      st.baseIr = res.currentIr; st.baseHash = res.currentFileHash;
      applyRemote(merge.merged, '外部更新と自動統合');
      banner('外部更新（AI など）と編集箇所が重ならないため自動統合しました。内容を確認して再保存してください。', { label: '再保存', run: save });
      return;
    }
    if (merge.errors && merge.errors.length) { banner(`統合結果がスキーマに違反します: ${merge.errors.slice(0, 2).join(' / ')}`, null, 'error'); return; }
    showConflicts(merge.conflicts);
  }
  function showConflicts(conflicts) {
    const fmt = v => esc(JSON.stringify(v, null, 1)).slice(0, 600);
    $('#conflict-list').innerHTML = conflicts.map((c, i) => `<li class="conflict"><div class="mono">${esc(c.key)}</div>
      <div class="row"><div><b>Sidecar の編集</b><pre>${fmt(c.local)}</pre></div><div><b>外部更新（AI）</b><pre>${fmt(c.remote)}</pre></div></div>
      <div class="row"><label><input type="radio" name="cf${i}" value="local" checked> Sidecar を採用</label><label><input type="radio" name="cf${i}" value="remote"> 外部更新を採用</label>
      <label><input type="radio" name="cf${i}" value="both"${c.entity && c.entity.length ? '' : ' disabled'}> 両方残す（複製）</label></div></li>`).join('');
    st.conflicts = conflicts;
    $('#conflict-dialog').showModal();
  }
  async function applyConflicts() {
    const resolutions = Object.fromEntries(st.conflicts.map((c, i) => [c.key, (document.querySelector(`input[name="cf${i}"]:checked`) || {}).value || 'local']));
    $('#conflict-dialog').close();
    const sentLocal = SM.clone(ir());
    const r = await api('/api/merge', { baseIr: st.baseIr, localIr: sentLocal, resolutions });
    if (!r.ok) { banner(`統合できません: ${r.data.error}`, null, 'error'); return; }
    const res = await remergeIfEdited(r.data, sentLocal, resolutions);
    if (!res) { banner('統合中に編集が続いたため統合を止めました。もう一度保存してください', { label: '再保存', run: save }, 'error'); return; }
    if (!res.autoMerged) { if (res.conflicts.length) showConflicts(res.conflicts); else banner(`統合結果がスキーマに違反します: ${res.errors.slice(0, 2).join(' / ')}`, null, 'error'); return; }
    st.baseIr = res.currentIr; st.baseHash = res.currentFileHash;
    applyRemote(res.merged, '衝突を解決して統合');
    await save();
  }
  function connectEvents() {
    if (!window.EventSource) return;
    const es = new EventSource('/api/events');
    es.addEventListener('external-change', async e => {
      const d = JSON.parse(e.data);
      if (d.fileHash === st.baseHash) return;
      // 編集の途中（テキスト編集・ノート入力・ドラッグ）は読み直すと入力が失われるため、未保存と同じく保存時の 3-Way マージに回す
      const busy = $('.portal') || notesTimer || document.activeElement === $('#notes') || drag;
      if (!st.dirtyCache && !busy) { await load(true); toast('外部の更新を読み込みました'); return; }
      st.external = true;
      banner('ファイルが外部（AI など）で更新されました。保存すると 3-Way マージします。', { label: '今すぐ統合', run: save });
    });
  }

  // ------------------------------------------------------------ QA・注釈・教訓・書き出し
  async function runQa() {
    const badge = $('#qa-badge');
    badge.className = 'badge'; badge.textContent = 'QA: 実行中…';
    const r = await api('/api/qa', {});
    st.qa = r.data;
    const v = r.data.verdict || 'ERROR';
    badge.className = `badge ${v === 'PASS' ? 'pass' : v === 'FAIL' || v === 'ERROR' ? 'fail' : 'partial'}`;
    badge.textContent = `QA: ${v} (${r.data.driver || '-'})`;
    if (st.tab === 'review') renderInspector();
  }
  async function pollAnnotations() {
    if (!st.meta || !st.meta.orcaCli) return;
    const r = await api('/api/orca-annotations');
    const b = $('#orca-badge');
    // Orca CLI が無い・応答しない環境ではバッジを出さず、ほかの編集機能に影響させない
    b.hidden = !(r.ok && r.data.available);
    st.annotations = r.ok && r.data.available ? r.data.annotations : [];
    b.textContent = `Orca 注釈 ${st.annotations.length}`;
    if (st.mode === 'deck') { renderAdorner(); renderSorter(); } else renderDocPins();
  }
  async function openLessons() {
    const txs = st.mode === 'deck' ? st.saved : st.docTx;
    $('#lessons-dialog').showModal();
    $('#lessons-list').innerHTML = '<p>集計中…</p>';
    const r = await api('/api/lesson-candidates', { transactions: txs, deckIr: st.mode === 'deck' ? ir() : null });
    if (!r.ok) { $('#lessons-list').innerHTML = `<p>${esc(r.data.error)}</p>`; return; }
    const playbook = st.mode === 'deck' ? 'html-deck' : (st.meta.docType || 'all');
    const theme = st.mode === 'deck' ? ir().meta.theme : st.docTheme || 'all';
    const cands = r.data.candidates;
    $('#lessons-note').textContent = `保存済みの Transaction ${txs.length} 件から候補を作りました（登録済み ${r.data.total} 件、目安の上限 ${r.data.bloatThreshold} 件）。rule を確認してから登録してください。`;
    if (!cands.length) { $('#lessons-list').innerHTML = '<p>再利用できる編集傾向はまだ見つかっていません。保存後にもう一度開いてください。</p>'; return; }
    $('#lessons-list').innerHTML = cands.map((c, i) => `<div class="lesson" data-i="${i}"><div class="row"><b>${esc(c.pattern)}</b><span class="chip">${esc(c.evidence)}</span></div>
      <div class="field"><span>trigger</span><input type="text" data-k="trigger" value="${esc(c.trigger)}"></div>
      <div class="field"><span>before</span><input type="text" data-k="before" value="${esc(c.before)}"></div>
      <div class="field"><span>after</span><input type="text" data-k="after" value="${esc(c.after)}"></div>
      <div class="field"><span>rule（1 文）</span><textarea data-k="rule" rows="2">${esc(c.rule)}</textarea></div>
      ${c.duplicateOf ? `<label class="row"><input type="checkbox" data-k="replace" value="${esc(c.duplicateOf.id)}" checked> 似た既存教訓 ${esc(c.duplicateOf.id)}「${esc(c.duplicateOf.rule)}」を置き換える</label>` : ''}
      <div class="row"><span class="sp"></span><span class="status"></span><button type="button" class="primary" data-cmd="lesson-save">登録</button></div></div>`).join('');
    $$('#lessons-list .lesson').forEach(el => el.querySelector('[data-cmd="lesson-save"]').addEventListener('click', async () => {
      const get = k => el.querySelector(`[data-k="${k}"]`);
      const replace = get('replace');
      const res = await api('/api/lesson', { playbook, theme, trigger: get('trigger').value, before: get('before').value, after: get('after').value, rule: get('rule').value,
        ...(replace && replace.checked ? { replaceId: replace.value } : {}) });
      el.querySelector('.status').textContent = res.ok ? `登録しました: ${res.data.id}${res.data.bloatWarning ? '（30 件超: 統合を検討）' : ''}` : `登録できません: ${res.data.error}`;
      if (res.ok) el.querySelector('[data-cmd="lesson-save"]').disabled = true;
    }));
  }
  async function exportPptx() {
    flushNotes();
    if (st.dirtyCache && !(await save())) return;
    const a = document.createElement('a');
    a.href = '/api/export.pptx';
    a.download = st.meta.fileName.replace(/\.html?$/i, '.pptx');
    document.body.appendChild(a); a.click(); a.remove();
    toast('.pptx を書き出しました（片方向のエクスポートです）');
  }

  // ------------------------------------------------------------ スライドソーター
  function renderSorter() {
    if (st.mode !== 'deck') return;
    const pins = {};
    for (const a of st.annotations) { const s = ir().slides.find(x => x.sectionId === a.sectionId || SM.nodePath(x, a.nodeId || '')); if (s) pins[s.slideId] = (pins[s.slideId] || 0) + 1; }
    let n = 0;
    const list = $('#sorter-list');
    const existing = new Map([...list.children].map(li => [li.dataset.slide, li]));
    const items = ir().slides.map(s => {
      const idx = s.hidden ? '—' : String(++n).padStart(2, '0');
      let li = existing.get(s.slideId);
      if (!li) {
        li = document.createElement('li');
        li.dataset.slide = s.slideId;
        li.draggable = true;
        li.innerHTML = `<div class="thumb"><iframe sandbox="allow-same-origin" tabindex="-1" title="サムネイル"></iframe></div><div class="thumb-meta"></div>`;
        if (st.thumbs[s.slideId]) li.querySelector('iframe').srcdoc = st.thumbs[s.slideId];
      }
      li.classList.toggle('current', s.slideId === st.slideId);
      li.classList.toggle('hidden-slide', !!s.hidden);
      li.querySelector('.thumb-meta').innerHTML = `<span class="mono">${idx}</span><span class="sp"></span>
        <button type="button" data-sl="dup" title="複製">複製</button><button type="button" data-sl="hide" title="発表時にスキップ">${s.hidden ? '表示' : '非表示'}</button><button type="button" data-sl="del" title="削除">削除</button>`;
      const old = li.querySelector('.pin-count');
      if (old) old.remove();
      if (pins[s.slideId]) li.querySelector('.thumb').insertAdjacentHTML('beforeend', `<span class="pin-count">${pins[s.slideId]}</span>`);
      return li;
    });
    list.replaceChildren(...items);
  }
  function onSorterClick(ev) {
    const li = ev.target.closest('li[data-slide]');
    if (!li) return;
    const id = li.dataset.slide;
    const action = ev.target.dataset.sl;
    const idx = ir().slides.findIndex(s => s.slideId === id);
    if (action === 'dup') {
      const copy = SM.duplicateSlide(ir(), id);
      tx({ intentTag: 'slide.structure', summary: 'スライドを複製', steps: [{ op: 'insert', path: ['slides'], index: idx + 1, value: copy }], structural: true });
      st.slideId = copy.slideId;
    } else if (action === 'hide') {
      tx({ intentTag: 'slide.structure', summary: '発表時スキップを切替', steps: [{ op: 'set', path: ['slides', id, 'hidden'], value: !ir().slides[idx].hidden }], structural: true });
    } else if (action === 'del') {
      if (ir().slides.length <= 1) { toast('最後の 1 枚は削除できません'); return; }
      tx({ intentTag: 'slide.structure', summary: 'スライドを削除', steps: [{ op: 'remove', path: ['slides', id] }], structural: true });
      toast('スライドを削除しました（⌘Z で戻せます）');
    } else {
      selectSlide(id);
    }
  }
  function selectSlide(id) {
    flushNotes();
    st.slideId = id; st.sel = []; st.selCn = null; st.step = null;
    requestPreview(); renderSorter(); renderInspector(); renderDock();
  }
  let dragSlide = null;
  function onSorterDrag(ev) {
    const li = ev.target.closest && ev.target.closest('li[data-slide]');
    if (ev.type === 'dragstart' && li) { dragSlide = li.dataset.slide; ev.dataTransfer.effectAllowed = 'move'; ev.dataTransfer.setData('text/plain', dragSlide); }
    // 項目の下半分に落とすとその後ろ、一覧の余白に落とすと末尾へ入れる
    const after = !li || (ev.clientY > li.getBoundingClientRect().top + li.getBoundingClientRect().height / 2);
    if (ev.type === 'dragover' && dragSlide) {
      ev.preventDefault();
      $$('.sorter-list li').forEach(x => { x.classList.toggle('drop-before', x === li && !after); x.classList.toggle('drop-after', x === li && after); });
    }
    if (ev.type === 'drop' && dragSlide) {
      ev.preventDefault();
      const ids = ir().slides.map(s => s.slideId);
      const from = ids.indexOf(dragSlide);
      const pos = li ? ids.indexOf(li.dataset.slide) + (after ? 1 : 0) : ids.length;
      const to = pos > from ? pos - 1 : pos;
      if (to !== from) tx({ intentTag: 'slide.structure', summary: 'スライドを並べ替え', steps: [{ op: 'move', path: ['slides', dragSlide], index: to }], structural: true });
    }
    if (ev.type === 'dragend' || ev.type === 'drop') { dragSlide = null; $$('.sorter-list li').forEach(x => x.classList.remove('drop-before', 'drop-after')); }
  }

  // ------------------------------------------------------------ インスペクタ
  function renderTabs() {
    $$('.tabs button').forEach(b => b.classList.toggle('on', b.dataset.tab === st.tab));
  }
  const num = (label, key, value, step = 1) => `<label>${label}<input type="number" data-f="${key}" value="${value ?? ''}" step="${step}"></label>`;
  const tokenOptions = (value, extra = []) => ['none', ...COLOR_TOKENS.map(t => `token:${t}`), ...extra].map(v => `<option value="${v}"${v === value ? ' selected' : ''}>${v.replace('token:', '')}</option>`).join('');
  function renderInspector() {
    const p = $('#panel');
    if (!st.meta) return;
    if (st.tab === 'theme') { p.innerHTML = themePanel(); return; }
    if (st.tab === 'review') { p.innerHTML = reviewPanel(); return; }
    if (st.mode !== 'deck') return;
    if (st.tab === 'slide') { p.innerHTML = slidePanel(); return; }
    if (st.selCn) { const c = connectorInfo(st.selCn); if (c) { p.innerHTML = connectorPanel(c.cn); return; } st.selCn = null; }
    if (!st.sel.length) { p.innerHTML = '<p>ステージ上のノードをクリックして選択します。ダブルクリックでテキストを編集し、ドラッグで移動、ハンドルでサイズ変更と回転ができます。</p><p class="mono">⌘Z 元に戻す / ⇧⌘Z やり直す / ⌘D 複製 / ⌘G グループ化 / Delete 削除 / 矢印 1px（⇧ 10px）</p>'; return; }
    if (st.sel.length > 1) { p.innerHTML = `<h3>${st.sel.length} 個を選択中</h3><p>ツールバーの整列・均等配置・重なり順・グループ化を使えます。</p>`; return; }
    const info = nodeInfo(st.sel[0]);
    if (!info) { p.innerHTML = ''; return; }
    p.innerHTML = nodePanel(info);
  }
  function nodePanel(info) {
    const n = info.node; const tf = n.transform || {};
    const prov = n.provenance || { pinnedProps: [], humanOverrides: {} };
    const pins = new Set(prov.pinnedProps || []);
    const html = [`<h3>${esc(n.kind)} <span class="mono">${esc(n.id)}</span>${n.slotId ? ` <span class="chip">${esc(n.slotId)}</span>` : ''}</h3>`,
      `<div class="field four">${num('X', 'transform.x', tf.x)}${num('Y', 'transform.y', tf.y)}${num('W', 'transform.w', tf.w)}${num('H', 'transform.h', tf.h)}</div>`,
      `<div class="field"><span>回転</span><input type="number" data-f="transform.rotationDeg" value="${tf.rotationDeg || 0}" min="0" max="359"></div>`];
    if (['text', 'shape'].includes(n.kind)) {
      html.push(`<div class="field"><span>文字の役割</span><select data-f="role">${['', ...ROLES].map(r => `<option${(n.role || '') === r ? ' selected' : ''}>${r}</option>`).join('')}</select></div>`,
        `<div class="field"><span>autoFit</span><select data-f="autoFit">${['warn', 'shrink-text', 'grow-box'].map(v => `<option${(n.autoFit || 'warn') === v ? ' selected' : ''}>${v}</option>`).join('')}</select></div>`,
        `<div class="field"><span>揃え</span><select data-f="align">${['left', 'center', 'right'].map(v => `<option${(n.align || (n.kind === 'shape' ? 'center' : 'left')) === v ? ' selected' : ''}>${v}</option>`).join('')}</select></div>`);
    }
    if (['shape', 'diagram-frame'].includes(n.kind) || n.style) {
      const s = n.style || {};
      html.push(`<div class="field"><span>塗り</span><select data-f="style.fill">${tokenOptions(s.fill)}</select></div>`,
        `<div class="field"><span>線</span><select data-f="style.stroke">${tokenOptions(s.stroke)}</select></div>`,
        `<div class="field"><span>線の太さ</span><input type="number" data-f="style.strokeWidth" value="${s.strokeWidth ?? 1}" step="0.5" min="0"></div>`,
        '<p class="mono">色はテーマのトークンだけを選べます。色相を変えるときはテーマタブで :root のトークンを変更します。</p>');
    }
    if (n.kind === 'shape') html.push(`<div class="field"><span>形</span><select data-f="geometry">${['rect', 'roundRect', 'ellipse', 'diamond', 'pill'].map(v => `<option${(n.geometry || 'rect') === v ? ' selected' : ''}>${v}</option>`).join('')}</select></div>`);
    if (n.kind === 'group') {
      html.push(`<h3>Auto Layout</h3><div class="field"><span>配置</span><select data-f="layoutMode">${['free', 'stack-v', 'stack-h', 'grid'].map(v => `<option${(n.layoutMode || 'free') === v ? ' selected' : ''}>${v}</option>`).join('')}</select></div>`,
        `<div class="field four">${num('間隔', 'gap', n.gap ?? 12)}${num('余白', 'padding', n.padding ?? 0)}${num('列', 'columns', n.columns ?? 2)}</div>`);
    }
    if (info.parent && info.parent.kind === 'group' && info.parent.layoutMode !== 'free' || stackOf(n.id)) {
      const c = n.constraints || {};
      html.push(`<h3>制約（Auto Layout の子）</h3>`, ...['sizingX', 'sizingY'].map(k => `<div class="field"><span>${k}</span><select data-f="constraints.${k}">${['fixed', 'hug', 'fill'].map(v => `<option${(c[k] || 'fixed') === v ? ' selected' : ''}>${v}</option>`).join('')}</select></div>`));
    }
    if (n.kind === 'kpi-card') {
      html.push('<h3>KPI</h3>', ...['label', 'value', 'delta', 'description'].map(k => `<div class="field"><span>${k}</span><input type="text" data-f="${k}" value="${esc(n[k] || '')}"></div>`),
        `<div class="field"><span>強調色</span><select data-f="emphasisToken">${tokenOptions(n.emphasisToken)}</select></div>`);
    }
    if (n.kind === 'chart') html.push(chartPanel(n));
    if (n.kind === 'table') html.push(tablePanel(n));
    if (n.kind === 'diagram-frame') html.push(`<h3>スマホ用の読み上げ文（ledgerFallback）</h3><textarea data-f="ledgerFallback" rows="3" style="width:100%">${esc((n.ledgerFallback || []).join('\n'))}</textarea>`);
    html.push(`<h3>ロックと AI 上書き保護</h3><div class="row"><label><input type="checkbox" data-f="locked"${n.locked ? ' checked' : ''}> ロック（ドラッグしない）</label></div>`,
      `<div class="row">${['transform', 'style', 'blocks', '*'].map(k => `<label><input type="checkbox" data-pin="${k}"${pins.has(k) ? ' checked' : ''}> ${k === '*' ? 'すべて' : k}</label>`).join('')}</div>`,
      `<p class="mono">AI の IR パッチは、ピン留めと人間の調整履歴（humanOverrides）のあるプロパティを変更できません。</p>`,
      Object.keys(prov.humanOverrides || {}).length ? `<ul class="list">${Object.entries(prov.humanOverrides).map(([k, v]) => `<li class="mono">${esc(k)} = ${esc(JSON.stringify(v.value))} <button type="button" data-unoverride="${esc(k)}">解除</button></li>`).join('')}</ul>` : '');
    return html.join('');
  }
  function gridHtml(head, rows, kind) {
    return `<div class="grid-wrap"><table class="grid-table" data-grid="${kind}"><thead><tr>${head.map((h, j) => `<th><input type="text" data-cell="h,${j}" value="${esc(h)}"></th>`).join('')}</tr></thead>
      <tbody>${rows.map((r, i) => `<tr>${r.map((v, j) => `<td><input type="text" data-cell="${i},${j}" value="${esc(v ?? '')}"></td>`).join('')}</tr>`).join('')}</tbody></table></div>
      <div class="row"><button type="button" data-grid-op="add-row">行を追加</button><button type="button" data-grid-op="del-row">最終行を削除</button><button type="button" data-grid-op="add-col">列を追加</button><button type="button" data-grid-op="del-col">最終列を削除</button></div>
      <p class="mono">Excel やスプレッドシートからコピーした範囲（TSV / CSV）を表のセルに貼り付けると、表全体を置き換えます。</p>`;
  }
  function chartPanel(n) {
    const sp = n.spec; const cols = sp.data.columns;
    const th = (sp.annotations || []).find(a => a.type === 'threshold');
    const opts = sp.options || {};
    return [`<h3>チャート</h3><div class="field"><span>種類</span><select data-f="spec.chartType">${['bar', 'bar-horizontal', 'stacked-bar', 'line', 'area', 'scatter', 'waterfall'].map(v => `<option${sp.chartType === v ? ' selected' : ''}>${v}</option>`).join('')}</select></div>`,
      `<div class="field"><span>見出し</span><input type="text" data-f="spec.title" value="${esc(sp.title || '')}"></div>`,
      `<div class="row"><label><input type="checkbox" data-f="spec.options.showDataLabels"${opts.showDataLabels !== false ? ' checked' : ''}> 値ラベル</label><label><input type="checkbox" data-f="spec.options.showGrid"${opts.showGrid !== false ? ' checked' : ''}> 格子線</label></div>`,
      `<div class="field"><span>閾値</span><input type="number" data-threshold="value" value="${th ? th.value : ''}" placeholder="なし"></div>`,
      `<div class="field"><span>閾値ラベル</span><input type="text" data-threshold="label" value="${esc(th ? th.label || '' : '')}"></div>`,
      '<h3>データ（ミニ表計算）</h3>', gridHtml(cols.map(c => c.label || c.key), sp.data.rows, 'chart')].join('');
  }
  function tablePanel(n) {
    return ['<h3>表データ</h3>', `<div class="field"><span>スマホ表示</span><select data-f="mobile">${['stack-cards', 'scroll'].map(v => `<option${(n.mobile || 'stack-cards') === v ? ' selected' : ''}>${v}</option>`).join('')}</select></div>`,
      gridHtml(n.columns.map(c => c.label || c.key), n.rows, 'table')].join('');
  }
  function connectorPanel(cn) {
    const sideSel = (end) => `<select data-cf="${end}.anchor.side">${['auto', 'top', 'right', 'bottom', 'left'].map(v => `<option${((cn[end].anchor || {}).side || 'auto') === v ? ' selected' : ''}>${v}</option>`).join('')}</select>`;
    const mk = k => `<select data-cf="${k}">${['none', 'arrow', 'dot'].map(v => `<option${(cn[k] || (k === 'markerEnd' ? 'arrow' : 'none')) === v ? ' selected' : ''}>${v}</option>`).join('')}</select>`;
    return [`<h3>コネクタ <span class="mono">${esc(cn.id)}</span></h3><p class="mono">${esc(cn.from.nodeId)} → ${esc(cn.to.nodeId)}</p>`,
      `<div class="field"><span>始点の辺</span>${sideSel('from')}</div><div class="field"><span>終点の辺</span>${sideSel('to')}</div>`,
      `<div class="field"><span>配線</span><select data-cf="routing">${['orthogonal', 'straight', 'elbow'].map(v => `<option${(cn.routing || 'orthogonal') === v ? ' selected' : ''}>${v}</option>`).join('')}</select></div>`,
      `<div class="field"><span>始点マーカー</span>${mk('markerStart')}</div><div class="field"><span>終点マーカー</span>${mk('markerEnd')}</div>`,
      `<div class="field"><span>線</span><select data-cf="style.stroke">${tokenOptions((cn.style || {}).stroke)}</select></div>`,
      `<div class="field"><span>線種</span><select data-cf="style.dash">${['solid', 'dashed', 'dotted'].map(v => `<option${((cn.style || {}).dash || 'solid') === v ? ' selected' : ''}>${v}</option>`).join('')}</select></div>`,
      `<div class="field"><span>ラベル</span><input type="text" data-cf="label.text" value="${esc((cn.label || {}).text || '')}"></div>`,
      '<div class="row"><button type="button" data-cmd="cn-waypoints-clear">経由点を消して自動配線</button><button type="button" data-cmd="cn-delete">コネクタを削除</button></div>'].join('');
  }
  function slidePanel() {
    const s = slide(); const ly = layoutOf(s); const ms = master();
    const hide = new Set(ly.hideChrome || []); const ov = s.chromeOverrides || {};
    return [`<h3>レイアウト（切替時はスロットへ自動で再配置）</h3><div class="layout-grid">${ir().layouts.map(l => `<button type="button" data-layout="${esc(l.layoutId)}" class="${l.layoutId === s.layoutId ? 'on' : ''}">${esc(l.name)}</button>`).join('')}</div>`,
      `<h3>スライド</h3><div class="row"><label><input type="checkbox" data-sf="hidden"${s.hidden ? ' checked' : ''}> 発表時にスキップ（印刷・PDF からも除外）</label></div>`,
      `<div class="field"><span>フッター文言</span><input type="text" data-sf="footerText" value="${esc(s.footerText || '')}" placeholder="${esc(ir().meta.title)}"></div>`,
      '<div class="row"><button type="button" data-cmd="footer-all">この文言を全スライドへ適用</button></div>',
      `<h3>マスター装飾（このスライドだけ）</h3>${ms.chrome.map(c => { const vis = ov[c.chromeId] && ov[c.chromeId].visible !== undefined ? ov[c.chromeId].visible : !hide.has(c.chromeId); return `<label class="row"><input type="checkbox" data-chrome="${esc(c.chromeId)}"${vis ? ' checked' : ''}> ${esc(c.chromeId)}</label>`; }).join('')}`,
      `<h3>マスター編集（全スライドに効く）</h3>${['kicker', 'slideTitle', 'coverTitle', 'lead', 'body', 'caption'].map(k => `<div class="field"><span>${k}</span><input type="number" data-master-size="${k}" value="${(ms.typography[k] || {}).size || ''}" min="12" max="96"></div>`).join('')}
      <p class="mono">個別スライドで同じ調整を繰り返すより、マスターの文字サイズを変えるほうが Local Override が増えません。</p>`].join('');
  }
  function effectiveTokens() {
    if (st.mode === 'document') return st.docTokens;
    const preset = (st.meta.presets.find(p => p.name === ir().meta.theme) || { tokens: {} }).tokens;
    return { ...preset, ...(ir().meta.tokenOverrides || {}) };
  }
  function themePanel() {
    const tokens = effectiveTokens();
    const theme = st.mode === 'deck' ? ir().meta.theme : st.docTheme;
    const rows = TOKENS.map(t => {
      const v = tokens[t] || '';
      const isHex = /^#[0-9a-f]{6}$/i.test(v.trim());
      return `<div class="token-row"><code title="${t}">${t}</code><input type="text" data-token="${t}" value="${esc(v)}">${isHex ? `<input type="color" data-token-color="${t}" value="${v.trim()}">` : '<span></span>'}</div>`;
    }).join('');
    const pairs = CONTRAST_PAIRS.map(([a, b]) => { const r = SM.contrast(tokens[a], tokens[b]); return `<div class="contrast">${a} / ${b}: <span class="${r !== null && r < 4.5 ? 'ng' : ''}">${r === null ? '-' : r + ':1'}</span></div>`; }).join('');
    return [`<h3>テーマプリセット</h3><div class="row">${st.meta.presets.map(p => `<button type="button" data-preset="${esc(p.name)}" class="${p.name === theme ? 'on' : ''}">${esc(p.name)} <span class="mono">(${esc(p.source)})</span></button>`).join('')}</div>`,
      `<h3>WCAG AA コントラスト比（4.5:1 以上）</h3>${pairs}`, `<h3>:root トークン（Layer 2）</h3>${rows}`].join('');
  }
  function reviewPanel() {
    const qa = st.qa;
    const parts = ['<div class="row"><button type="button" data-cmd="qa">QA 検査を実行</button></div>'];
    if (qa) {
      parts.push(`<h3>QA: ${esc(qa.verdict)}（${esc(qa.driver || '-')}）</h3>`);
      if (qa.warning) parts.push(`<p>${esc(qa.warning)}</p>`);
      parts.push(qa.violations && qa.violations.length ? `<ul class="list violations">${qa.violations.map(v => `<li>${esc(v)}</li>`).join('')}</ul>` : '<p>違反はありません。</p>');
      if (qa.pdf && qa.pdf.pageCount) parts.push(`<p class="mono">A4 PDF: ${qa.pdf.pageCount} ページ / 向き ${qa.pdf.orientationValid ? 'OK' : 'NG'}</p>`);
    }
    parts.push('<h3>Orca 注釈</h3>');
    if (!st.meta.orcaCli || $('#orca-badge').hidden) parts.push('<p>Orca CLI を利用できないため、注釈連携は表示しません。閲覧・端末幅の切替・PDF 保存・注釈は Orca 内蔵ブラウザで行います。</p>');
    else parts.push(st.annotations.length ? `<ul class="list">${st.annotations.map(a => `<li><b>${a.n}</b> ${esc(a.text)} <span class="mono">${esc(a.nodeId || a.sectionId || a.selector || '')}</span></li>`).join('')}</ul>` : '<p>未送信の注釈はありません。</p>');
    if (st.schemaErrors.length) parts.push(`<h3>#deck-ir スキーマ違反</h3><ul class="list violations">${st.schemaErrors.map(e => `<li>${esc(e)}</li>`).join('')}</ul>`);
    return parts.join('');
  }

  // インスペクタの入力 → Transaction
  function setPathValue(path, raw, el) {
    let v = raw;
    if (el.type === 'number') { if (raw === '') return null; v = Number(raw); }
    if (el.type === 'checkbox') v = el.checked;
    if (el.dataset.f === 'ledgerFallback') v = raw.split('\n').map(x => x.trim()).filter(Boolean);
    if (el.dataset.f === 'role' && v === '') return [{ op: 'unset', path }];
    return [{ op: 'set', path, value: v }];
  }
  function ensureParents(root, path) {
    const steps = [];
    for (let i = 1; i < path.length; i++) {
      let cur;
      try { cur = SM.getAt(root, path.slice(0, i)); } catch (e) { cur = undefined; }
      if (cur === undefined) steps.push({ op: 'set', path: path.slice(0, i), value: {} });
    }
    return steps;
  }
  function onPanelChange(ev) {
    const el = ev.target;
    const s = st.mode === 'deck' ? slide() : null;
    if (el.dataset.f && st.sel.length === 1) {
      const info = nodeInfo(st.sel[0]);
      const path = info.path.concat(el.dataset.f.split('.'));
      const steps = setPathValue(path, el.value, el);
      if (steps) tx({ intentTag: el.dataset.f.startsWith('spec') ? 'chart.spec' : el.dataset.f.startsWith('transform') ? 'node.geometry' : 'node.style', summary: `${el.dataset.f} を変更`, steps: ensureParents(ir(), path).concat(steps) });
    } else if (el.dataset.cf && st.selCn) {
      const c = connectorInfo(st.selCn);
      const path = c.path.concat(el.dataset.cf.split('.'));
      if (el.dataset.cf === 'label.text' && !el.value) tx({ intentTag: 'connector.route', summary: 'ラベルを削除', steps: c.cn.label ? [{ op: 'unset', path: c.path.concat(['label']) }] : [] });
      else tx({ intentTag: 'connector.route', summary: `${el.dataset.cf} を変更`, steps: ensureParents(ir(), path).concat([{ op: 'set', path, value: el.value }]) });
    } else if (el.dataset.pin) {
      const info = nodeInfo(st.sel[0]);
      const prov = SM.clone(info.node.provenance) || { authoredBy: 'ai', pinnedProps: [], humanOverrides: {} };
      const pins = new Set(prov.pinnedProps || []);
      if (el.checked) pins.add(el.dataset.pin); else pins.delete(el.dataset.pin);
      prov.pinnedProps = [...pins];
      tx({ intentTag: 'node.style', summary: 'AI 上書き保護を変更', steps: [{ op: 'set', path: info.path.concat(['provenance']), value: prov }] });
    } else if (el.dataset.threshold) {
      const info = nodeInfo(st.sel[0]);
      const anns = (info.node.spec.annotations || []).filter(a => a.type !== 'threshold');
      const cur = (info.node.spec.annotations || []).find(a => a.type === 'threshold') || { type: 'threshold', axis: 'value', stroke: 'token:--status-caution' };
      const value = el.dataset.threshold === 'value' ? (el.value === '' ? null : Number(el.value)) : cur.value;
      const next = value === null || value === undefined ? anns : anns.concat([{ ...cur, value, ...(el.dataset.threshold === 'label' ? { label: el.value } : {}) }]);
      tx({ intentTag: 'chart.spec', summary: '閾値を変更', steps: [{ op: 'set', path: info.path.concat(['spec', 'annotations']), value: next }] });
    } else if (el.dataset.cell) {
      gridEdit(el);
    } else if (el.dataset.sf) {
      tx({ intentTag: 'slide.structure', summary: `${el.dataset.sf} を変更`, steps: [{ op: 'set', path: ['slides', s.slideId, el.dataset.sf], value: el.type === 'checkbox' ? el.checked : el.value }], structural: el.dataset.sf === 'hidden' });
    } else if (el.dataset.chrome) {
      const ov = SM.clone(s.chromeOverrides || {});
      ov[el.dataset.chrome] = { ...(ov[el.dataset.chrome] || {}), visible: el.checked };
      tx({ intentTag: 'master.edit', summary: 'マスター装飾の表示を切替', steps: [{ op: 'set', path: ['slides', s.slideId, 'chromeOverrides'], value: ov }] });
    } else if (el.dataset.masterSize) {
      const ms = master();
      tx({ intentTag: 'master.edit', summary: `マスターの ${el.dataset.masterSize} を変更`, steps: [{ op: 'set', path: ['masters', ms.masterId, 'typography', el.dataset.masterSize, 'size'], value: Number(el.value) }], structural: true });
    } else if (el.dataset.token || el.dataset.tokenColor) {
      setToken(el.dataset.token || el.dataset.tokenColor, el.value);
    }
  }
  function gridEdit(el) {
    const info = nodeInfo(st.sel[0]);
    const n = info.node;
    const [ri, ci] = el.dataset.cell.split(',');
    const j = Number(ci);
    if (n.kind === 'chart') {
      const data = SM.clone(n.spec.data);
      if (ri === 'h') data.columns[j].label = el.value;
      else { const v = el.value; data.rows[Number(ri)][j] = j === 0 ? v : (v === '' || Number.isNaN(Number(v)) ? null : Number(v)); }
      tx({ intentTag: 'chart.data', summary: 'チャートのデータを編集', steps: [{ op: 'set', path: info.path.concat(['spec', 'data']), value: data }] });
    } else {
      const steps = ri === 'h' ? [{ op: 'set', path: info.path.concat(['columns', j, 'label']), value: el.value }] : [{ op: 'set', path: info.path.concat(['rows', Number(ri), j]), value: el.value }];
      tx({ intentTag: 'chart.data', summary: '表を編集', steps });
    }
  }
  function gridOp(op) {
    const info = nodeInfo(st.sel[0]);
    const n = info.node;
    if (n.kind === 'chart') {
      const sp = SM.clone(n.spec);
      const d = sp.data;
      if (op === 'add-row') d.rows.push(d.columns.map((c, i) => (i === 0 ? `項目 ${d.rows.length + 1}` : 0)));
      if (op === 'del-row' && d.rows.length > 1) d.rows.pop();
      if (op === 'add-col') { const key = `v${Date.now().toString(36)}`; d.columns.push({ key, label: `系列 ${d.columns.length}`, type: 'quantitative' }); d.rows.forEach(r => r.push(0)); sp.encoding.values.push(key); }
      if (op === 'del-col' && d.columns.length > 2) { const c = d.columns.pop(); d.rows.forEach(r => r.pop()); sp.encoding.values = sp.encoding.values.filter(v => v !== c.key); }
      tx({ intentTag: 'chart.data', summary: '表の行・列を変更', steps: [{ op: 'set', path: info.path.concat(['spec']), value: sp }] });
    } else {
      const cols = SM.clone(n.columns); const rows = SM.clone(n.rows);
      if (op === 'add-row') rows.push(cols.map(() => ''));
      if (op === 'del-row' && rows.length > 1) rows.pop();
      if (op === 'add-col') { cols.push({ key: `c${Date.now().toString(36)}`, label: '列', widthRatio: 0.2 }); rows.forEach(r => r.push('')); }
      if (op === 'del-col' && cols.length > 1) { cols.pop(); rows.forEach(r => r.pop()); }
      tx({ intentTag: 'chart.data', summary: '表の行・列を変更', steps: [{ op: 'set', path: info.path.concat(['columns']), value: cols }, { op: 'set', path: info.path.concat(['rows']), value: rows }] });
    }
  }
  function onGridPaste(ev) {
    const el = ev.target;
    if (!el.dataset || !el.dataset.cell) return;
    const text = ev.clipboardData.getData('text/plain');
    if (!/[\t,\n]/.test(text)) return;
    ev.preventDefault();
    const rows = SM.parseTable(text);
    const info = nodeInfo(st.sel[0]);
    if (info.node.kind === 'chart') {
      const unit = ((info.node.spec.data.columns[1] || {}).unit) || '';
      const { data, values } = SM.chartDataFromTable(rows, unit);
      tx({ intentTag: 'chart.data', summary: '表を貼り付け', steps: [{ op: 'set', path: info.path.concat(['spec', 'data']), value: data }, { op: 'set', path: info.path.concat(['spec', 'encoding', 'category']), value: 'category' }, { op: 'set', path: info.path.concat(['spec', 'encoding', 'values']), value: values }] });
    } else {
      const head = rows[0]; const body = rows.slice(1);
      const cols = head.map((h, i) => ({ key: `c${i + 1}`, label: h, widthRatio: Math.round(1000 / head.length) / 1000 }));
      tx({ intentTag: 'chart.data', summary: '表を貼り付け', steps: [{ op: 'set', path: info.path.concat(['columns']), value: cols }, { op: 'set', path: info.path.concat(['rows']), value: body.map(r => head.map((_, i) => r[i] || '')) }] });
    }
    toast(`${rows.length - 1} 行 × ${rows[0].length} 列を貼り付けました`);
  }
  function setToken(name, value) {
    if (/[;{}<>]/.test(value) || /url\(|\/\//i.test(value)) { toast('この値はトークンに使えません'); return; }
    if (st.mode === 'document') {
      st.docTx.push({ intentTag: 'theme.token', actor: 'human', steps: [{ op: 'set', path: ['meta', 'tokenOverrides', name], value }], inverseSteps: [{ op: 'set', path: ['meta', 'tokenOverrides', name], value: st.docTokens[name] }] });
      st.docTokens[name] = value;
      updateDirty(); renderDocPreview(); renderInspector();
      return;
    }
    tx({ intentTag: 'theme.token', summary: `${name} を変更`, steps: [{ op: 'set', path: ['meta', 'tokenOverrides', name], value }], coalesceKey: `token:${name}`, structural: true });
  }
  function applyPreset(name) {
    if (st.mode === 'document') {
      const p = st.meta.presets.find(x => x.name === name);
      st.docTheme = name; st.docTokens = { ...st.docTokens, ...p.tokens };
      updateDirty(); renderDocPreview(); renderInspector();
      return;
    }
    tx({ intentTag: 'theme.token', summary: `テーマを ${name} に変更`, steps: [{ op: 'set', path: ['meta', 'theme'], value: name }, { op: 'set', path: ['meta', 'tokenOverrides'], value: {} }], structural: true });
  }
  function onPanelClick(ev) {
    const t = ev.target.closest('button');
    if (!t) return;
    if (t.dataset.layout) {
      if (t.dataset.layout !== slide().layoutId) tx({ intentTag: 'layout.switch', summary: `レイアウトを ${t.dataset.layout} に切替`, steps: SM.switchLayoutSteps(ir(), st.slideId, t.dataset.layout, st.geo), structural: true });
    } else if (t.dataset.preset) applyPreset(t.dataset.preset);
    else if (t.dataset.gridOp) gridOp(t.dataset.gridOp);
    else if (t.dataset.unoverride) {
      const info = nodeInfo(st.sel[0]);
      const prov = SM.clone(info.node.provenance);
      delete prov.humanOverrides[t.dataset.unoverride];
      tx({ intentTag: 'node.style', summary: '人間の調整履歴を解除', steps: [{ op: 'set', path: info.path.concat(['provenance']), value: prov }] });
    }
  }

  // ------------------------------------------------------------ ドック（発表者ノート・Fragments）
  function renderDock() {
    if (st.mode !== 'deck') return;
    const s = slide();
    const notes = s.speakerNotes || {};
    if (document.activeElement !== $('#notes')) $('#notes').value = notes.markdown || '';
    if (document.activeElement !== $('#notes-seconds')) $('#notes-seconds').value = notes.estimatedSeconds ?? '';
    const frags = (s.fragments || []).slice().sort((a, b) => a.step - b.step);
    $('#frag-list').innerHTML = frags.map((f, i) => `<li draggable="true" data-frag="${i}" class="${st.step === f.step ? 'playing' : ''}"><b class="mono">Step ${f.step}</b>
      ${f.targets.map((t, k) => `<span class="frag-target">${esc(t.nodeId)}${t.subTarget ? ` · ${esc(t.subTarget)}` : ''}
        <select data-frag-effect="${i},${k}">${['appear', 'emphasize'].map(e => `<option${(t.effect || 'appear') === e ? ' selected' : ''}>${e}</option>`).join('')}</select>
        <button type="button" data-frag-remove="${i},${k}" title="外す">×</button></span>`).join('')}
      <span class="sp"></span><button type="button" data-frag-add="${i}">選択を追加</button></li>`).join('') || '<li>ステップはありません。ノードを選んで「選択を新しいステップへ」を押します。</li>';
    $('#step-label').textContent = st.step === null ? '全表示' : `Step ${st.step} / ${frags.length}`;
  }
  function setFragments(frags, summary) {
    const norm = frags.filter(f => f.targets.length).map((f, i) => ({ ...f, step: i + 1 }));
    tx({ intentTag: 'fragment.order', summary, steps: [{ op: 'set', path: ['slides', st.slideId, 'fragments'], value: norm }] });
  }
  function selectionTargets() {
    return st.sel.map(id => ({ nodeId: id, effect: 'appear' }));
  }
  function onDockClick(ev) {
    const t = ev.target.closest('button');
    if (!t) return;
    const frags = SM.clone((slide().fragments || []).slice().sort((a, b) => a.step - b.step));
    if (t.dataset.fragAdd !== undefined) {
      if (!st.sel.length) { toast('先にノードを選択してください'); return; }
      frags[Number(t.dataset.fragAdd)].targets.push(...selectionTargets());
      setFragments(frags, 'ステップへ追加');
    } else if (t.dataset.fragRemove) {
      const [i, k] = t.dataset.fragRemove.split(',').map(Number);
      frags[i].targets.splice(k, 1);
      setFragments(frags, 'ステップから外す');
    }
  }
  let dragFrag = null;
  function onFragDrag(ev) {
    const li = ev.target.closest && ev.target.closest('li[data-frag]');
    if (ev.type === 'dragstart' && li) { dragFrag = Number(li.dataset.frag); ev.dataTransfer.setData('text/plain', String(dragFrag)); }
    if (ev.type === 'dragover' && dragFrag !== null) ev.preventDefault();
    if (ev.type === 'drop' && dragFrag !== null && li) {
      ev.preventDefault();
      const frags = SM.clone((slide().fragments || []).slice().sort((a, b) => a.step - b.step));
      const [moved] = frags.splice(dragFrag, 1);
      frags.splice(Number(li.dataset.frag), 0, moved);
      setFragments(frags, 'ステップを並べ替え');
    }
    if (ev.type === 'dragend' || ev.type === 'drop') dragFrag = null;
  }
  let notesTimer = null;
  let notesSlide = null;
  function onNotes() {
    if (!notesTimer) notesSlide = st.slideId; // 書き込み先は入力を始めた時点のスライド
    clearTimeout(notesTimer);
    notesTimer = setTimeout(flushNotes, 350);
  }
  /** 未確定のノート入力を確定する。スライド切替・保存・Undo・ほかの編集の前に呼ぶ。 */
  function flushNotes() {
    if (!notesTimer) return;
    clearTimeout(notesTimer);
    notesTimer = null;
    const s = SM.slideById(ir(), notesSlide);
    if (!s) return;
    const cur = s.speakerNotes || {};
    const next = { markdown: $('#notes').value, estimatedSeconds: Number($('#notes-seconds').value || 0) };
    if (cur.markdown !== next.markdown || cur.estimatedSeconds !== next.estimatedSeconds) {
      tx({ intentTag: 'notes.edit', summary: '発表者ノートを編集', steps: [{ op: 'set', path: ['slides', notesSlide, 'speakerNotes'], value: next }], coalesceKey: `notes:${notesSlide}` });
    }
  }

  // ------------------------------------------------------------ 文書モード
  function changedDocTokens() {
    return Object.fromEntries(Object.entries(st.docTokens).filter(([k, v]) => st.docBase[k] !== v));
  }
  let docTimer;
  function renderDocPreview() {
    clearTimeout(docTimer);
    docTimer = setTimeout(async () => {
      const r = await api('/api/preview', { tokens: changedDocTokens(), theme: st.docTheme !== st.meta.theme ? st.docTheme : null });
      if (r.ok) {
        const f = $('#doc-frame');
        f.onload = () => { renderDocPins(); f.contentWindow.addEventListener('scroll', renderDocPins); };
        f.srcdoc = r.data.html;
      }
      else banner(`描画できません: ${r.data.error}`, null, 'error');
    }, 60);
  }
  /** 文書モード: 注釈が指す要素（data-node-id / data-section-id / セレクタ）の右上に番号付きピンを置く（読み取り専用）。 */
  function renderDocPins() {
    const frame = $('#doc-frame'); const d = frame.contentDocument;
    if (!d || !d.body) return;
    const pins = st.annotations.map(a => {
      let el = null;
      try {
        el = (a.nodeId && d.querySelector(`[data-node-id="${CSS.escape(a.nodeId)}"]`)) || (a.sectionId && d.querySelector(`[data-section-id="${CSS.escape(a.sectionId)}"]`)) || (a.selector && d.querySelector(a.selector));
      } catch (e) { el = null; }
      if (!el) return '';
      const r = el.getBoundingClientRect();
      return `<div class="ad-pin" style="left:${r.right - 4}px;top:${r.top + 4}px;pointer-events:auto">${a.n}<div class="tip">${esc(a.text)}</div></div>`;
    });
    $('#doc-pins').innerHTML = pins.join('');
  }

  async function saveDocument() {
    if (!st.dirtyCache) { toast('保存する変更はありません'); return true; }
    // 通信中に変えたトークンを「保存済み」にしないよう、送った内容を基準にする
    const sentTokens = { ...st.docTokens };
    const sentTheme = st.docTheme;
    const changed = Object.fromEntries(Object.entries(sentTokens).filter(([k, v]) => st.docBase[k] !== v));
    const r = await api('/api/save', { baseFileHash: st.baseHash, tokens: changed, theme: sentTheme !== st.meta.theme ? sentTheme : null });
    if (r.status === 409) { banner('ファイルが外部で更新されました。再読み込みしてから調整し直してください。', { label: '再読み込み', run: () => load(true) }); return false; }
    if (!r.ok) { banner(`保存できません: ${r.data.error}`, null, 'error'); return false; }
    st.baseHash = r.data.fileHash;
    st.docBase = sentTokens;
    st.meta.theme = sentTheme;
    updateDirty();
    toast('保存しました。QA を実行します');
    runQa();
    return true;
  }

  // ------------------------------------------------------------ キーボードと配線
  function onKey(ev) {
    if (ev.target.closest('input, textarea, select, dialog, [contenteditable]')) return;
    const mod = ev.metaKey || ev.ctrlKey;
    const k = ev.key.toLowerCase();
    if (mod && k === 's') { ev.preventDefault(); save(); return; }
    if (st.mode !== 'deck') return;
    if (mod && k === 'z') { ev.preventDefault(); if (ev.shiftKey) redo(); else undo(); return; }
    if (mod && k === 'y') { ev.preventDefault(); redo(); return; }
    if (mod && k === 'g') { ev.preventDefault(); run(ev.shiftKey ? 'ungroup' : 'group'); return; }
    if (mod && k === 'd') { ev.preventDefault(); duplicateSel(); return; }
    if (k === 'delete' || k === 'backspace') { ev.preventDefault(); run('delete'); return; }
    if (k === 'escape') { st.sel = []; st.selCn = null; st.cnFrom = null; $('#connector-tool').setAttribute('aria-pressed', 'false'); renderAdorner(); renderInspector(); return; }
    if (k === 'enter' && st.sel.length === 1) { openPortal(st.sel[0]); ev.preventDefault(); return; }
    const d = ev.shiftKey ? 10 : 1;
    const dir = { arrowleft: [-d, 0], arrowright: [d, 0], arrowup: [0, -d], arrowdown: [0, d] }[k];
    if (dir && st.sel.length) { ev.preventDefault(); keyNudge(...dir); }
  }
  function duplicateSel() {
    const infos = sameContainerSel();
    if (!infos || !infos.length) return;
    const steps = []; const ids = [];
    for (const i of infos) {
      const copy = SM.clone(i.node);
      SM.walk([copy], n => { n.id = uid('nd'); ids.push(n.id); (n.blocks || []).forEach(b => (b.items || []).forEach(it => { it.itemId = uid('li'); })); (n.connectors || []).forEach(c => { c.id = uid('cn'); }); });
      if (copy.kind === 'diagram-frame') { toast('図解枠の複製はスライドの複製を使ってください'); return; }
      copy.transform = { ...copy.transform, x: copy.transform.x + 16, y: copy.transform.y + 16 };
      delete copy.slotId;
      copy.provenance = { authoredBy: 'human', pinnedProps: [], humanOverrides: {} };
      steps.push({ op: 'insert', path: i.path.slice(0, -1), value: copy });
    }
    tx({ intentTag: 'slide.structure', summary: '複製', steps, selectionAfter: ids.slice(0, steps.length) });
  }
  function run(cmd) {
    const s = st.mode === 'deck' ? slide() : null;
    switch (cmd) {
      case 'undo': return undo();
      case 'redo': return redo();
      case 'save': return save();
      case 'qa': return runQa();
      case 'lessons': return openLessons();
      case 'export-pptx': return exportPptx();
      case 'zoom-fit': st.fit = true; return layoutStage();
      case 'banner-close': return banner('');
      case 'show-annotations': st.tab = 'review'; renderTabs(); return renderInspector();
      case 'slide-add': {
        const ns = SM.newSlide(ir(), $('#new-layout').value);
        const idx = ir().slides.findIndex(x => x.slideId === st.slideId);
        tx({ intentTag: 'slide.structure', summary: 'スライドを追加', steps: [{ op: 'insert', path: ['slides'], index: idx + 1, value: ns }], structural: true });
        return selectSlide(ns.slideId);
      }
      case 'connector-tool': {
        const on = $('#connector-tool').getAttribute('aria-pressed') !== 'true';
        $('#connector-tool').setAttribute('aria-pressed', String(on));
        st.cnFrom = null;
        toast(on ? '接続元のノードをクリックしてください' : 'コネクタの作成をやめました');
        return renderAdorner();
      }
      case 'group': {
        const steps = SM.groupSteps(ir(), s.slideId, st.sel, uid('nd'));
        if (!steps) { toast('スライド直下の 2 つ以上のノード（コネクタ未接続）を選んでください'); return null; }
        return tx({ intentTag: 'slide.structure', summary: 'グループ化', steps, selectionAfter: [steps[steps.length - 1].value.id] });
      }
      case 'ungroup': {
        const steps = st.sel.length === 1 ? SM.ungroupSteps(ir(), s.slideId, st.sel[0]) : null;
        if (!steps) { toast('グループを 1 つ選んでください'); return null; }
        return tx({ intentTag: 'slide.structure', summary: 'グループ解除', steps, selectionAfter: steps.slice(1).map(x => x.value.id) });
      }
      case 'lock': {
        const infos = st.sel.map(nodeInfo).filter(Boolean);
        const to = !infos.every(i => i.node.locked);
        return tx({ intentTag: 'node.style', summary: to ? 'ロック' : 'ロック解除', steps: infos.map(i => ({ op: 'set', path: i.path.concat(['locked']), value: to })) });
      }
      case 'delete':
        if (st.selCn) return run('cn-delete');
        return tx({ intentTag: 'slide.structure', summary: `${st.sel.length} 個を削除`, steps: deleteSteps(st.sel), selectionAfter: [] });
      case 'cn-delete': {
        const c = connectorInfo(st.selCn);
        st.selCn = null;
        return c && tx({ intentTag: 'connector.route', summary: 'コネクタを削除', steps: [{ op: 'remove', path: c.path }] });
      }
      case 'cn-waypoints-clear': {
        const c = connectorInfo(st.selCn);
        return c && tx({ intentTag: 'connector.route', summary: '自動配線に戻す', steps: [{ op: 'set', path: c.path.concat(['waypoints']), value: [] }, { op: 'set', path: c.path.concat(['routing']), value: 'orthogonal' }] });
      }
      case 'footer-all': {
        const text = s.footerText || '';
        return tx({ intentTag: 'master.edit', summary: 'フッター文言を全スライドへ適用', steps: ir().slides.filter(x => x.footerText !== text).map(x => ({ op: 'set', path: ['slides', x.slideId, 'footerText'], value: text })), structural: true });
      }
      case 'frag-new': {
        if (!st.sel.length) { toast('先にノードを選択してください'); return null; }
        const frags = SM.clone((s.fragments || []).slice().sort((a, b) => a.step - b.step));
        frags.push({ step: frags.length + 1, trigger: 'click', targets: selectionTargets() });
        return setFragments(frags, '新しいステップ');
      }
      case 'step-prev': case 'step-next': {
        const max = (s.fragments || []).length;
        if (!max) return null;
        const cur = st.step === null ? (cmd === 'step-next' ? -1 : max + 1) : st.step;
        const next = cur + (cmd === 'step-next' ? 1 : -1);
        st.step = next < 0 || next > max ? null : next;
        renderDock();
        return requestPreview();
      }
      case 'conflict-apply': return applyConflicts();
      case 'conflict-cancel': $('#conflict-dialog').close(); return banner('衝突が未解決です。保存すると再度確認します。', { label: '保存', run: save });
      case 'lessons-close': return $('#lessons-dialog').close();
      default: return null;
    }
  }
  function wire() {
    document.addEventListener('click', ev => {
      const b = ev.target.closest('button');
      if (!b) return;
      if (b.dataset.cmd) run(b.dataset.cmd);
      else if (b.dataset.insert) insertNode(b.dataset.insert);
      else if (b.dataset.align) alignSel(b.dataset.align);
      else if (b.dataset.distribute) alignSel(b.dataset.distribute);
      else if (b.dataset.z) zSel(b.dataset.z);
      else if (b.dataset.tab) { st.tab = b.dataset.tab; renderTabs(); renderInspector(); }
    });
    const ad = $('#adorner');
    ad.addEventListener('pointerdown', onPointerDown);
    ad.addEventListener('pointermove', onPointerMove);
    ad.addEventListener('pointerup', onPointerUp);
    ad.addEventListener('dblclick', onDblClick);
    $('#panel').addEventListener('change', onPanelChange);
    $('#panel').addEventListener('click', onPanelClick);
    $('#panel').addEventListener('paste', onGridPaste);
    $('#sorter-list').addEventListener('click', onSorterClick);
    ['dragstart', 'dragover', 'drop', 'dragend'].forEach(t => { $('#sorter-list').addEventListener(t, onSorterDrag); $('#frag-list').addEventListener(t, onFragDrag); });
    $('#frag-list').addEventListener('click', onDockClick);
    $('#frag-list').addEventListener('change', ev => {
      const el = ev.target;
      if (!el.dataset.fragEffect) return;
      const [i, k] = el.dataset.fragEffect.split(',').map(Number);
      const frags = SM.clone((slide().fragments || []).slice().sort((a, b) => a.step - b.step));
      frags[i].targets[k].effect = el.value;
      setFragments(frags, '効果を変更');
    });
    $('#notes').addEventListener('input', onNotes);
    $('#notes-seconds').addEventListener('change', onNotes);
    $('#zoom').addEventListener('input', ev => { st.fit = false; st.view.scale = Number(ev.target.value) / 100; layoutStage(); });
    // ホイールでパン、⌘/Ctrl＋ホイールで拡大縮小（25%〜400%）
    $('#stage-wrap').addEventListener('wheel', ev => {
      if (st.mode !== 'deck' || $('.portal')) return;
      ev.preventDefault();
      if (ev.metaKey || ev.ctrlKey) { st.fit = false; st.view.scale = Math.max(0.25, Math.min(4, st.view.scale * (ev.deltaY < 0 ? 1.1 : 0.9))); }
      else { st.fit = false; st.pan.x -= ev.deltaX; st.pan.y -= ev.deltaY; }
      layoutStage();
    }, { passive: false });
    $('#image-input').addEventListener('change', ev => { insertImage(ev.target.files[0]); ev.target.value = ''; });
    ['#diag-safe', '#diag-order', '#diag-overset'].forEach(s => $(s).addEventListener('change', () => renderAdorner()));
    document.addEventListener('keydown', onKey);
    window.addEventListener('resize', layoutStage);
    window.addEventListener('beforeunload', ev => { if (st.dirtyCache) { ev.preventDefault(); ev.returnValue = ''; } });
  }

  // 試験から状態を読むための窓口（UI の操作は通常の DOM イベントで行う）
  window.__sidecar = { state: st, run, ir: () => st.doc && st.doc.ir, geo: () => st.geo };
  wire();
  load(false).then(() => { connectEvents(); pollAnnotations(); setInterval(pollAnnotations, 8000); });
})();
