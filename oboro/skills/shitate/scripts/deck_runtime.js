(() => {
  const root = document.documentElement;
  const slides = [...document.querySelectorAll('.deck-shell > .slide')];
  if (!slides.length) return;
  root.classList.add('deck-js');
  // 長さ同士の割り算（100cqi / 1280px）に未対応のブラウザだけ、ステージ倍率を実測で与える
  if (!(window.CSS && CSS.supports('transform', 'scale(calc(100cqi / 1280px))')) && window.ResizeObserver) {
    const ro = new ResizeObserver(es => es.forEach(e => e.target.style.setProperty('--stage-scale', String(e.contentRect.width / 1280))));
    document.querySelectorAll('.slide-viewport').forEach(v => ro.observe(v));
  }
  const counter = document.querySelector('.deck-counter');
  const bar = document.querySelector('.deck-progress > span');
  let idx = Math.max(0, slides.findIndex(s => '#' + s.id === location.hash));
  let step = 0;
  let presenter = null;
  let channel = null;
  if (location.protocol.startsWith('http') && window.BroadcastChannel) {
    channel = new BroadcastChannel('shitate-deck');
    channel.onmessage = e => onNav(e.data);
  }
  const presenting = () => root.classList.contains('is-presenting');
  const stepsOf = s => Math.max(0, ...[...s.querySelectorAll('[data-step]')].map(e => Number(e.dataset.step) || 0));
  let notes = null;
  function notesOf(slide) {
    if (!notes) {
      try {
        const ir = JSON.parse(document.getElementById('deck-ir').textContent);
        notes = Object.fromEntries(ir.slides.map(s => [s.slideId, (s.speakerNotes && s.speakerNotes.markdown) || '']));
      } catch (e) { notes = {}; }
    }
    return notes[slide.dataset.slideId] || '';
  }
  function state() {
    const cur = slides[idx];
    const nxt = slides[idx + 1];
    return {
      type: 'shitate-deck', index: idx, total: slides.length, step, steps: stepsOf(cur),
      current: cur.outerHTML, next: nxt ? nxt.outerHTML : '', notes: notesOf(cur),
    };
  }
  function render() {
    slides.forEach((s, i) => s.classList.toggle('is-current', i === idx));
    const on = presenting() ? step : Infinity;
    slides[idx].querySelectorAll('[data-step]').forEach(e => e.classList.toggle('step-on', Number(e.dataset.step) <= on));
    if (counter) counter.textContent = `${String(idx + 1).padStart(2, '0')} / ${String(slides.length).padStart(2, '0')}`;
    if (bar) bar.style.width = `${((idx + 1) / slides.length) * 100}%`;
    if (history.replaceState) history.replaceState(null, '', '#' + slides[idx].id);
    const msg = state();
    if (presenter && !presenter.closed) presenter.postMessage(msg, '*');
    if (channel) channel.postMessage(msg);
  }
  function go(i, s) {
    idx = Math.max(0, Math.min(slides.length - 1, i));
    step = s === 'end' ? stepsOf(slides[idx]) : 0;
    render();
    if (!presenting()) slides[idx].scrollIntoView({ block: 'start' });
  }
  function next() {
    if (presenting() && step < stepsOf(slides[idx])) { step += 1; render(); return; }
    if (idx < slides.length - 1) go(idx + 1);
  }
  function prev() {
    if (presenting() && step > 0) { step -= 1; render(); return; }
    if (idx > 0) go(idx - 1, presenting() ? 'end' : 0);
  }
  function togglePresent() {
    root.classList.toggle('is-presenting');
    step = 0;
    render();
  }
  function openPresenter() {
    presenter = window.open('', 'shitate-presenter', 'width=1180,height=760');
    if (!presenter) return;
    const css = [...document.querySelectorAll('style')].map(s => s.textContent).join('\n');
    presenter.document.open();
    presenter.document.write(`<!doctype html><html lang="ja" class="presenter-view"><head><meta charset="utf-8"><title>発表者ビュー</title><style>${css}</style></head><body>
<div class="pv-grid"><div class="pv-cur"></div><div class="pv-side"><p class="pv-meta"><span class="pv-count"></span> <span class="pv-step"></span> <span class="pv-timer">00:00</span></p><div class="pv-next"></div><div class="pv-notes"></div></div></div>
<script>(() => { const t0 = Date.now(); const $ = s => document.querySelector(s);
setInterval(() => { const s = Math.floor((Date.now() - t0) / 1000); $('.pv-timer').textContent = String(Math.floor(s / 60)).padStart(2, '0') + ':' + String(s % 60).padStart(2, '0'); }, 1000);
addEventListener('message', e => { const d = e.data; if (!d || d.type !== 'shitate-deck') return;
  $('.pv-cur').innerHTML = d.current; $('.pv-next').innerHTML = d.next; $('.pv-notes').textContent = d.notes;
  $('.pv-count').textContent = (d.index + 1) + ' / ' + d.total; $('.pv-step').textContent = 'Step ' + d.step + ' / ' + d.steps;
  document.querySelectorAll('.pv-cur [data-step]').forEach(el => el.classList.toggle('step-on', Number(el.dataset.step) <= d.step)); });
addEventListener('keydown', e => { const dir = ['ArrowRight', ' ', 'PageDown'].includes(e.key) ? 1 : ['ArrowLeft', 'PageUp'].includes(e.key) ? -1 : 0;
  if (dir && window.opener) { e.preventDefault(); window.opener.postMessage({ type: 'shitate-deck-nav', dir }, '*'); } }); })();<\/script></body></html>`);
    presenter.document.close();
    setTimeout(render, 50);
  }
  function onNav(d) {
    if (!d || d.type !== 'shitate-deck-nav') return;
    if (d.dir > 0) next(); else prev();
  }
  window.addEventListener('message', e => { if (presenter && e.source === presenter) onNav(e.data); });
  document.addEventListener('keydown', e => {
    if (e.target.closest && e.target.closest('input, textarea, [contenteditable]')) return;
    const k = e.key;
    if (['ArrowRight', ' ', 'PageDown'].includes(k)) { e.preventDefault(); next(); }
    else if (['ArrowLeft', 'PageUp'].includes(k)) { e.preventDefault(); prev(); }
    else if (k === 'Home') { e.preventDefault(); go(0); }
    else if (k === 'End') { e.preventDefault(); go(slides.length - 1); }
    else if (k === 'g' || k === 'G') togglePresent();
    else if (k === 's' || k === 'S') openPresenter();
  });
  document.querySelectorAll('[data-deck-action]').forEach(b => b.addEventListener('click', () => {
    ({ prev, next, overview: togglePresent, presenter: openPresenter })[b.dataset.deckAction]();
  }));
  render();
})();
