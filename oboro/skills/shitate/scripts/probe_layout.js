(() => {
  const vw = document.documentElement.clientWidth;
  const sw = document.documentElement.scrollWidth;
  const horizontalOverflow = sw > vw + 1;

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
  document.querySelectorAll('p, li, td, th, dd, dt, blockquote').forEach(el => {
    const style = getComputedStyle(el);
    if (style.display === 'none' || style.visibility === 'hidden') return;
    const rect = el.getBoundingClientRect();
    if (rect.width === 0 || rect.height === 0) return;
    const fs = parseFloat(style.fontSize);
    if (fs && fs < 12) {
      tinyText.push({ tag: el.tagName, fontSize: fs, text: (el.textContent || '').trim().slice(0, 30) });
    }
  });

  // 5. Inline SVG layout invariants (bounds, text overlap, and <text> vs parent <rect> contact)
  const svgIssues = [];
  document.querySelectorAll('svg').forEach((svg, idx) => {
    const style = getComputedStyle(svg);
    if (style.display === 'none' || style.visibility === 'hidden') return;
    const sRect = svg.getBoundingClientRect();
    if (sRect.width === 0 || sRect.height === 0) {
      svgIssues.push({ svg: idx, issue: 'zero-size' });
      return;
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

  // 6. Slide overflow check for html-deck
  const deckOverflowSlides = [];
  if (docType === 'html-deck') {
    document.querySelectorAll('.slide, section[data-slide-index]').forEach((slide, idx) => {
      const style = getComputedStyle(slide);
      if (style.display === 'none') return;
      if (slide.scrollHeight > slide.clientHeight + 2 || slide.scrollWidth > slide.clientWidth + 2) {
        deckOverflowSlides.push({
          slide: slide.getAttribute('data-section-id') || `slide-${idx + 1}`,
          scrollHeight: slide.scrollHeight,
          clientHeight: slide.clientHeight,
          scrollWidth: slide.scrollWidth,
          clientWidth: slide.clientWidth,
        });
      }
    });
  }

  // 7. WCAG 2.2 body contrast ratio
  function parseRgb(str) {
    const m = (str || '').match(/rgba?\((\d+),\s*(\d+),\s*(\d+)/);
    return m ? [+m[1], +m[2], +m[3]] : null;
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
    parseRgb(getComputedStyle(document.documentElement).backgroundColor);
  const bodyInk = parseRgb(getComputedStyle(document.body).color);
  const bodyContrast = ratio(bodyInk, bodyBg);

  return {
    viewportWidth: vw,
    scrollWidth: sw,
    horizontalOverflow,
    externalUrls,
    hasArticleContract: Boolean(article),
    docType,
    theme,
    sectionCount: sections.length,
    duplicateSectionIds,
    manifestValid,
    missingTokens,
    tinyTextCount: tinyText.length,
    tinyText: tinyText.slice(0, 10),
    svgIssueCount: svgIssues.length,
    svgIssues: svgIssues.slice(0, 12),
    deckOverflowSlides,
    bodyContrast,
  };
})();
