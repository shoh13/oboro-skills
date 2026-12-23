(() => {
  const vw = document.documentElement.clientWidth;
  const sw = document.documentElement.scrollWidth;
  const horizontalOverflow = sw > vw + 1;
  const mediaType = (window.matchMedia && window.matchMedia('print').matches) ? 'print' : 'screen';

  // Returns nearest horizontal scroll container (overflow-x: auto|scroll), excluding html/body.
  function findHorizontalScrollContainer(el) {
    let cur = el.parentElement;
    while (cur && cur !== document.body && cur !== document.documentElement) {
      const ox = getComputedStyle(cur).overflowX;
      if (ox === 'auto' || ox === 'scroll') {
        return cur;
      }
      cur = cur.parentElement;
    }
    return null;
  }

  function describeEl(el) {
    const cls = el.className && typeof el.className === 'string' && el.className.trim()
      ? '.' + el.className.trim().split(/\s+/)[0]
      : '';
    return el.tagName.toLowerCase() + cls;
  }

  // 1. Offline self-containment: disallow external http(s) / protocol-relative resources
  const externalUrls = [];
  document.querySelectorAll('link[href], script[src], img[src], source[src]').forEach(el => {
    const u = (el.getAttribute('href') || el.getAttribute('src') || '').trim();
    if (/^(https?:)?\/\//i.test(u)) externalUrls.push(u);
  });
  document.querySelectorAll('style').forEach(st => {
    const matches = (st.textContent || '').match(/url\(\s*['"]?(https?:)?\/\/[^)'"]+['"]?\s*\)|@import\s+['"]?(https?:)?\/\/[^;'"]+/gi);
    if (matches) externalUrls.push(...matches);
  });

  // 2. Semantic DOM & Sidecar Workbench contract
  const article = document.querySelector('article[data-doc-type][data-theme]');
  const docType = article ? article.getAttribute('data-doc-type') : null;
  const theme = article ? article.getAttribute('data-theme') : null;
  const sections = [...document.querySelectorAll('[data-section-id]')];
  const seenIds = new Set();
  const duplicateSectionIds = [];
  sections.forEach(s => {
    const id = s.getAttribute('data-section-id');
    if (seenIds.has(id)) duplicateSectionIds.push(id);
    seenIds.add(id);
  });

  const manifestEl = document.querySelector('script#doc-manifest[type="application/json"]');
  let manifestValid = false;
  if (manifestEl) {
    try {
      const parsed = JSON.parse(manifestEl.textContent || '');
      manifestValid = Boolean(
        parsed &&
        typeof parsed === 'object' &&
        parsed.schemaVersion &&
        parsed.docType &&
        parsed.theme &&
        Array.isArray(parsed.sections)
      );
    } catch {
      manifestValid = false;
    }
  }

  // 3. Required Layer 2 :root semantic tokens
  const rootStyle = getComputedStyle(document.documentElement);
  const requiredTokens = [
    '--surface-page',
    '--surface-elevated',
    '--surface-subtle',
    '--ink-primary',
    '--ink-muted',
    '--accent',
    '--status-positive',
    '--status-caution',
    '--border-subtle',
    '--border-strong',
    '--radius',
    '--font-display',
    '--font-body',
    '--font-mono',
  ];
  const missingTokens = requiredTokens.filter(t => !rootStyle.getPropertyValue(t).trim());

  // 4. Minimum readable font size
  const tinyText = [];
  document.querySelectorAll('p, li, td, th, dd, dt, blockquote, pre').forEach(el => {
    const style = getComputedStyle(el);
    if (style.display === 'none' || style.visibility === 'hidden') return;
    const rect = el.getBoundingClientRect();
    if (rect.width === 0 || rect.height === 0) return;
    const fs = parseFloat(style.fontSize);
    if (fs && fs < 12) {
      tinyText.push({ tag: el.tagName, fontSize: fs, text: (el.textContent || '').trim().slice(0, 30) });
    }
  });

  // 5. Inline SVG layout invariants (bounds, viewBox, text overlap, and <text> vs parent <rect> contact)
  const svgIssues = [];
  document.querySelectorAll('svg').forEach((svg, idx) => {
    const style = getComputedStyle(svg);
    if (style.display === 'none' || style.visibility === 'hidden') return;
    const sRect = svg.getBoundingClientRect();
    if (sRect.width === 0 || sRect.height === 0) {
      svgIssues.push({ svg: idx, issue: 'zero-size' });
      return;
    }
    const scrollBox = mediaType === 'screen' ? findHorizontalScrollContainer(svg) : null;
    const boundRect = scrollBox ? scrollBox.getBoundingClientRect() : sRect;
    if (boundRect.right > vw + 2 || boundRect.left < -2) {
      svgIssues.push({
        svg: idx,
        issue: 'svg-overflow-viewport',
        right: Math.round(boundRect.right),
        viewportWidth: vw,
      });
    }
    if (!svg.getAttribute('viewBox') && (sRect.width > 48 || svg.querySelectorAll('text').length > 0)) {
      svgIssues.push({ svg: idx, issue: 'missing-viewbox' });
    }

    const texts = [...svg.querySelectorAll('text')].map(t => ({
      el: t,
      text: (t.textContent || '').trim().slice(0, 28),
      rect: t.getBoundingClientRect(),
    })).filter(t => t.rect.width > 0 && t.rect.height > 0);

    for (const t of texts) {
      if (
        t.rect.left < sRect.left - 2 ||
        t.rect.right > sRect.right + 2 ||
        t.rect.top < sRect.top - 2 ||
        t.rect.bottom > sRect.bottom + 2
      ) {
        svgIssues.push({ svg: idx, issue: 'text-outside-svg', text: t.text });
      }
    }

    for (let i = 0; i < texts.length; i++) {
      for (let j = i + 1; j < texts.length; j++) {
        const a = texts[i].rect;
        const b = texts[j].rect;
        const ox = Math.min(a.right, b.right) - Math.max(a.left, b.left);
        const oy = Math.min(a.bottom, b.bottom) - Math.max(a.top, b.top);
        if (ox > 2 && oy > 2) {
          svgIssues.push({ svg: idx, issue: 'text-overlap', a: texts[i].text, b: texts[j].text });
        }
      }
    }

    // Verify every direct <text> inside a <g> stays inside that <g>'s outer <rect>
    svg.querySelectorAll('g').forEach((g, gi) => {
      const rects = [...g.querySelectorAll(':scope > rect')]
        .map(r => r.getBoundingClientRect())
        .filter(r => r.width > 0 && r.height > 0);
      if (!rects.length) return;
      const outer = rects.sort((a, b) => (b.width * b.height) - (a.width * a.height))[0];
      g.querySelectorAll(':scope > text').forEach(t => {
        const tr = t.getBoundingClientRect();
        if (tr.width === 0 || tr.height === 0) return;
        if (
          tr.right > outer.right - 4 ||
          tr.left < outer.left + 2 ||
          tr.bottom > outer.bottom - 1 ||
          tr.top < outer.top + 1
        ) {
          svgIssues.push({
            svg: idx,
            group: gi,
            issue: 'text-rect-contact',
            text: (t.textContent || '').trim().slice(0, 28),
            marginRight: Math.round(outer.right - tr.right),
          });
        }
      });
    });
  });

  // 6. Element-level overflow and print clipping (tables, code blocks, frames, media)
  // On screen, children inside a non-html/body horizontal scroll container (.table-wrap etc.)
  // are judged by the container's bounds; on print, no scrolling is possible so all overflow fails.
  const overflowElements = [];
  const reportedOverflowEls = new Set();
  function recordOverflow(el, payload) {
    if (reportedOverflowEls.has(el)) return;
    reportedOverflowEls.add(el);
    overflowElements.push(payload);
  }

  document.querySelectorAll('table, pre, .table-wrap, .diagram-frame, img, svg').forEach(el => {
    const style = getComputedStyle(el);
    if (style.display === 'none' || style.visibility === 'hidden') return;
    const rect = el.getBoundingClientRect();
    if (rect.width === 0 || rect.height === 0) return;

    const scrollBox = mediaType === 'screen' ? findHorizontalScrollContainer(el) : null;
    const targetEl = scrollBox || el;
    const targetRect = scrollBox ? scrollBox.getBoundingClientRect() : rect;
    if (targetRect.right > vw + 2 || targetRect.left < -2) {
      recordOverflow(targetEl, {
        element: describeEl(targetEl),
        issue: 'exceeds-viewport',
        right: Math.round(targetRect.right),
        viewportWidth: vw,
      });
    }
    if (mediaType === 'print' && el.matches('pre, table, .table-wrap') && el.scrollWidth > el.clientWidth + 2) {
      overflowElements.push({
        element: describeEl(el),
        issue: 'clipped-in-print',
        scrollWidth: el.scrollWidth,
        clientWidth: el.clientWidth,
      });
    }
  });

  // 7. Non-SVG text/block overlap detection & clipped block overflow detection
  // Also catches elements clipped by `html, body { overflow-x: hidden; }`.
  const textOverlaps = [];
  const blockNodes = [];
  document.querySelectorAll('h1, h2, h3, h4, p, li, .kpi-cell, .caution-item, .conclusion-box, td, th, pre').forEach(el => {
    if (el.closest('.deck-controls, svg')) return;
    const style = getComputedStyle(el);
    if (style.display === 'none' || style.visibility === 'hidden') return;
    const rect = el.getBoundingClientRect();
    if (rect.width <= 1 || rect.height <= 1) return;
    const text = (el.textContent || '').trim().replace(/\s+/g, ' ').slice(0, 28);
    if (!text) return;
    blockNodes.push({ el, rect, text });

    const scrollBox = mediaType === 'screen' && el.matches('td, th, pre') ? findHorizontalScrollContainer(el) : null;
    if (!scrollBox && (rect.right > vw + 2 || rect.left < -2)) {
      recordOverflow(el, {
        element: describeEl(el),
        issue: 'exceeds-viewport',
        right: Math.round(rect.right),
        viewportWidth: vw,
        text,
      });
    }
  });
  for (let i = 0; i < blockNodes.length && textOverlaps.length < 12; i++) {
    for (let j = i + 1; j < blockNodes.length && textOverlaps.length < 12; j++) {
      const a = blockNodes[i];
      const b = blockNodes[j];
      if (a.el.contains(b.el) || b.el.contains(a.el)) continue;
      const ox = Math.min(a.rect.right, b.rect.right) - Math.max(a.rect.left, b.rect.left);
      const oy = Math.min(a.rect.bottom, b.rect.bottom) - Math.max(a.rect.top, b.rect.top);
      if (ox > 4 && oy > 4) {
        textOverlaps.push({
          a: a.text,
          b: b.text,
          ox: Math.round(ox),
          oy: Math.round(oy),
        });
      }
    }
  }

  // 8. Slide overflow & print visibility checks for html-deck and print controls
  const deckOverflowSlides = [];
  const hiddenSlidesInPrint = [];
  const slides = docType === 'html-deck'
    ? [...document.querySelectorAll('.slide, section[data-slide-index]')]
    : [];
  const slideCount = slides.length;
  if (docType === 'html-deck') {
    slides.forEach((slide, idx) => {
      const slideId = slide.getAttribute('data-section-id') || `slide-${idx + 1}`;
      const style = getComputedStyle(slide);
      const rect = slide.getBoundingClientRect();
      if (style.display === 'none' || style.visibility === 'hidden' || rect.width === 0 || rect.height === 0) {
        if (mediaType === 'print') {
          hiddenSlidesInPrint.push(slideId);
        }
        return;
      }
      if (slide.scrollHeight > slide.clientHeight + 2 || slide.scrollWidth > slide.clientWidth + 2) {
        deckOverflowSlides.push({
          slide: slideId,
          scrollHeight: slide.scrollHeight,
          clientHeight: slide.clientHeight,
          scrollWidth: slide.scrollWidth,
          clientWidth: slide.clientWidth,
        });
      }
    });
  }

  const printVisibleControls = [];
  if (mediaType === 'print') {
    document.querySelectorAll('.toc, .deck-controls, .filter-bar, .no-print').forEach(el => {
      const style = getComputedStyle(el);
      const rect = el.getBoundingClientRect();
      if (style.display !== 'none' && style.visibility !== 'hidden' && rect.width > 0 && rect.height > 0) {
        printVisibleControls.push(describeEl(el));
      }
    });
  }

  // 8b. html-deck v2.0: node-level Overset, print-time Fragments visibility, connector labels over nodes.
  // Desktop/print font sizes are read from getComputedStyle, which reports the logical (pre-scale) size of .slide-stage.
  const nodeOverset = [];
  // Tables clip inside .table-wrap, so measure that box; KPI cards overflow their .kpi child into the node box.
  document.querySelectorAll('div[data-node-id]:is([data-node-kind="text"], [data-node-kind="table"], [data-node-kind="kpi-card"])').forEach(node => {
    const style = getComputedStyle(node);
    if (style.display === 'none' || style.position === 'static') return;
    const el = node.querySelector(':scope > .table-wrap') || node;
    const dy = el.scrollHeight - el.clientHeight;
    const dx = el.scrollWidth - el.clientWidth;
    if (dy > 2 || dx > 2) {
      const slide = node.closest('[data-slide-id]');
      nodeOverset.push({
        node: node.getAttribute('data-node-id'),
        kind: node.getAttribute('data-node-kind'),
        slide: slide ? slide.getAttribute('data-slide-id') : null,
        overflowY: dy,
        overflowX: dx,
      });
    }
  });
  const printHiddenSteps = [];
  if (mediaType === 'print') {
    document.querySelectorAll('[data-step]').forEach(el => {
      const style = getComputedStyle(el);
      if (style.visibility === 'hidden' || parseFloat(style.opacity) < 1) {
        printHiddenSteps.push(el.getAttribute('data-node-id') || el.getAttribute('data-item-id') || describeEl(el));
      }
    });
  }
  const connectorLabelIssues = [];
  document.querySelectorAll('g.cn-label').forEach(label => {
    const svg = label.ownerSVGElement;
    const lr = label.querySelector('text') ? label.querySelector('text').getBoundingClientRect() : null;
    if (!svg || !lr || lr.width === 0) return;
    svg.querySelectorAll('g[data-node-id] > rect, g[data-node-id] > ellipse, g[data-node-id] > polygon').forEach(shape => {
      const r = shape.getBoundingClientRect();
      const ox = Math.min(lr.right, r.right) - Math.max(lr.left, r.left);
      const oy = Math.min(lr.bottom, r.bottom) - Math.max(lr.top, r.top);
      if (ox > 1 && oy > 1) {
        connectorLabelIssues.push({
          label: (label.textContent || '').trim().slice(0, 28),
          node: shape.parentElement.getAttribute('data-node-id'),
        });
      }
    });
  });

  // 9. WCAG 2.2 body contrast ratio (ignore fully transparent backgrounds)
  function parseRgb(str) {
    const m = (str || '').match(/rgba?\(\s*(\d+)\s*,\s*(\d+)\s*,\s*(\d+)(?:\s*[,/]\s*([0-9.]+))?\s*\)/);
    if (!m) return null;
    if (m[4] !== undefined && parseFloat(m[4]) === 0) return null;
    return [+m[1], +m[2], +m[3]];
  }
  function lum([r, g, b]) {
    return [r, g, b]
      .map(v => {
        v /= 255;
        return v <= 0.03928 ? v / 12.92 : Math.pow((v + 0.055) / 1.055, 2.4);
      })
      .reduce((acc, v, i) => acc + v * [0.2126, 0.7152, 0.0722][i], 0);
  }
  function ratio(c1, c2) {
    if (!c1 || !c2) return null;
    const l1 = lum(c1);
    const l2 = lum(c2);
    return +((Math.max(l1, l2) + 0.05) / (Math.min(l1, l2) + 0.05)).toFixed(2);
  }
  const bodyBg = parseRgb(getComputedStyle(document.body).backgroundColor) ||
    parseRgb(getComputedStyle(document.documentElement).backgroundColor) ||
    [255, 255, 255];
  const bodyInk = parseRgb(getComputedStyle(document.body).color);
  const bodyContrast = ratio(bodyInk, bodyBg);

  return {
    mediaType,
    viewportWidth: vw,
    scrollWidth: sw,
    horizontalOverflow,
    externalUrls,
    hasArticleContract: Boolean(article),
    docType,
    theme,
    sectionCount: sections.length,
    slideCount,
    duplicateSectionIds,
    manifestValid,
    missingTokens,
    tinyTextCount: tinyText.length,
    tinyText: tinyText.slice(0, 10),
    svgIssueCount: svgIssues.length,
    svgIssues: svgIssues.slice(0, 12),
    overflowElementCount: overflowElements.length,
    overflowElements: overflowElements.slice(0, 12),
    textOverlapCount: textOverlaps.length,
    textOverlaps: textOverlaps.slice(0, 12),
    deckOverflowSlides,
    hiddenSlidesInPrint,
    printVisibleControls,
    bodyContrast,
    nodeOversetCount: nodeOverset.length,
    nodeOverset: nodeOverset.slice(0, 12),
    printHiddenSteps: printHiddenSteps.slice(0, 12),
    connectorLabelIssues: connectorLabelIssues.slice(0, 12),
  };
})();
