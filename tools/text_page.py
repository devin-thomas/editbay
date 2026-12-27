#!/usr/bin/env python3
# /// script
# requires-python = ">=3.10"
# dependencies = ["playwright>=1.45"]
# ///
"""What text_check.py reads in the browser: a HyperFrames page at rest, and the same page played through its timeline.

Import: with browser() as chrome: rest(chrome, index, size, min_px); play(chrome, index, size) -> (samples, duration)
The browser is HyperFrames' cached chrome-headless-shell, which cannot open a window; else the installed Chrome,
headless. EDITBAY_CHROME names another. Compositions mounted with data-composition-src are put in their host with their styles scoped to it, so
a logo row or a caption track is measured too.
"""
import contextlib, glob, os, pathlib, re, shutil, subprocess, sys, tempfile, time

STEP = 0.05  # seconds between samples of a played timeline
PROFILE = "editbay-text-page-"

MOUNT = r"""
async ([parts, run]) => {
  for (const [src, html] of Object.entries(parts)) {
    const host = [...document.querySelectorAll('[data-composition-src]')].find(e => e.getAttribute('data-composition-src') === src);
    if (!host) continue;
    const holder = document.createElement('div'); holder.innerHTML = html;
    const from = holder.querySelector('template') ? holder.querySelector('template').content : holder;
    host.dataset.ebFile = src;
    for (const st of from.querySelectorAll('style')) st.textContent = `@scope ([data-eb-file="${src}"]) { ${st.textContent} }`;
    const scripts = [...from.querySelectorAll('script')]; scripts.forEach(s => s.remove());
    host.append(from.cloneNode(true));
    if (run) for (const s of scripts) {
      if (s.src) continue;
      const n = document.createElement('script'); n.textContent = `(function(){${s.textContent}\n})()`; document.body.append(n);
    }
  }
  await document.fonts.ready;
}
"""

SHARED = r"""
  const root = document.querySelector('[data-composition-id]') || document.body;
  const W = +root.dataset.width || innerWidth, H = +root.dataset.height || innerHeight;
  const SKIP = ['SCRIPT', 'STYLE', 'TITLE', 'NOSCRIPT', 'TEMPLATE'];
  const pathOf = (el) => {
    const p = [];
    for (let e = el; e && e !== root && p.length < 4; e = e.parentElement) {
      p.unshift(e.id ? '#' + e.id : e.tagName.toLowerCase() + [...e.classList].slice(0, 2).map(c => '.' + c).join(''));
      if (e.id) break;
    }
    return p.join(' > ');
  };
  const captionOf = (el) => {
    const c = el.closest('[data-caption], .cap-line, .cap, [data-layout-allow-caption-zone]');
    if (c) return c;
    for (let e = el; e && e !== root; e = e.parentElement) if (/^cap\d+$/.test(e.id || '')) return e;
    return null;
  };
  const rectOf = (node) => { const r = document.createRange(); r.selectNodeContents(node); return r.getBoundingClientRect(); };
  const alpha = (c) => {
    if (c === 'transparent') return 0;
    const m = c.match(/^rgba?\(([^)]+)\)/);
    if (m) { const v = m[1].split(/[,/\s]+/).filter(Boolean); return v.length > 3 ? parseFloat(v[3]) : 1; }
    const k = c.match(/\/\s*([\d.]+)\)/); return k ? parseFloat(k[1]) : 1;
  };
"""

REST = "async (minPx) => {" + SHARED + r"""
  const scaleOf = (el) => {
    if (el instanceof SVGElement) {
      const m = el.getScreenCTM && el.getScreenCTM();
      return m ? Math.sqrt(Math.abs(m.a * m.d - m.b * m.c)) : 1;
    }
    const r = el.getBoundingClientRect();
    const k = (el.offsetWidth > 0 && r.width > 0) ? r.width / el.offsetWidth : 1;
    return Math.abs(k - 1) < 0.02 ? 1 : k;  // offsetWidth is a whole number
  };
  const wordRects = (node) => {
    const out = []; const re = /\S+/g; let m;
    while ((m = re.exec(node.textContent))) {
      const r = document.createRange(); r.setStart(node, m.index); r.setEnd(node, m.index + m[0].length);
      const rects = [...r.getClientRects()].filter(x => x.width > 0.5 && x.height > 0.5);
      out.push({ word: m[0], tops: [...new Set(rects.map(x => Math.round(x.top)))] });
    }
    return out;
  };
  const shownBox = (node) => {  // the part of the text no ancestor clips, on the canvas
    const r = rectOf(node); let b = [r.left, r.top, r.right, r.bottom];
    for (let e = node.parentElement; e && e !== root; e = e.parentElement) {
      const cs = getComputedStyle(e);
      if (cs.overflowX === 'visible' && cs.overflowY === 'visible') continue;
      const c = e.getBoundingClientRect(); b = [Math.max(b[0], c.left), Math.max(b[1], c.top), Math.min(b[2], c.right), Math.min(b[3], c.bottom)];
    }
    return b[2] - b[0] > 1 && b[3] - b[1] > 1 && b[2] > 0 && b[3] > 0 && b[0] < W && b[1] < H ? b.map(Math.round) : null;
  };
  const RTL = /[\u0590-\u08FF\uFB1D-\uFDFF\uFE70-\uFEFF]/, JOINS = /[\u0620-\u064A\u066E-\u06D3\u0750-\u077F]/;
  const pen = document.createElement('canvas').getContext('2d', { willReadFrequently: true }); pen.canvas.width = pen.canvas.height = 40;
  const drawn = (ch, font) => { pen.clearRect(0, 0, 40, 40); pen.font = font; pen.fillText(ch, 6, 30); return pen.getImageData(0, 0, 40, 40).data.join(); };
  const blank = {};
  const lacks = (ch, family) => {  // the box a font draws for a character it does not have, or nothing at all
    const f = `24px ${family}`; blank[f] = blank[f] || [...'\u{10FFFD}\u0378 '].map(c => drawn(c, f)); return blank[f].includes(drawn(ch, f));
  };
  const items = []; const walker = document.createTreeWalker(root, NodeFilter.SHOW_TEXT); let n;
  while ((n = walker.nextNode())) {
    const text = n.textContent.replace(/\s+/g, ' ').trim(); const el = n.parentElement;
    if (!text || !el || SKIP.includes(el.tagName)) continue;
    const cs = getComputedStyle(el);
    if (cs.display === 'none') continue;
    const broken = wordRects(n).filter(w => w.word.length >= 3 && w.tops.length > 1).map(w => w.word);
    const size = parseFloat(cs.fontSize) * scaleOf(el), clip = el.closest('[data-start]');
    const ids = []; for (let e = el; e && e !== root; e = e.parentElement) if (e.id) ids.push(e.id);
    items.push({ text: text.slice(0, 200), size: Math.round(size * 10) / 10, decorative: !!el.closest('[data-decorative]'), path: pathOf(el), broken,
                 box: shownBox(n), caption: !!captionOf(el), ids, clip: clip && clip !== root ? pathOf(clip) : '',
                 upper: cs.textTransform === 'uppercase' || (/[A-Z]{2}/.test(text) && text === text.toUpperCase()),
                 tracking: (parseFloat(cs.letterSpacing) || 0) / parseFloat(cs.fontSize), family: cs.fontFamily,
                 rtl: RTL.test(text), direction: cs.direction,
                 split: text.length === 1 && JOINS.test(text) && !!el.nextElementSibling && JOINS.test(el.nextElementSibling.textContent),
                 lacks: [...new Set(text)].filter(c => c > '\u024F' && !/\p{M}|\p{Emoji}|\s/u.test(c) && lacks(c, cs.fontFamily)) });
  }
  const colours = [];
  const paint = (el, value, what) => {
    for (const c of value.match(/rgba?\([^)]+\)|color\([^)]+\)/g) || []) if (alpha(c) > 0.05) colours.push({ colour: c, what, path: pathOf(el) });
  };
  for (const el of [root, ...root.querySelectorAll('*')]) {
    if (SKIP.includes(el.tagName) || el.closest('[data-logo]')) continue;
    const cs = getComputedStyle(el);
    if (cs.display === 'none') continue;
    if ([...el.childNodes].some(c => c.nodeType === 3 && c.textContent.trim())) paint(el, cs.color, 'text');
    paint(el, cs.backgroundColor, 'background'); paint(el, cs.backgroundImage, 'gradient');
    for (const side of ['Top', 'Right', 'Bottom', 'Left']) if (parseFloat(cs[`border${side}Width`]) > 0) paint(el, cs[`border${side}Color`], 'border');
    if (el instanceof SVGGeometryElement) { if (cs.fill !== 'none') paint(el, cs.fill, 'fill'); if (cs.stroke !== 'none') paint(el, cs.stroke, 'stroke'); }
  }
  const widows = [], headings = [];
  // Headings: the scaffold's title classes and h1-h3, plus any leaf block set at 1.5x the minimum or larger.
  const heads = new Set(root.querySelectorAll('.t-title, .hero, h1, h2, h3'));
  for (const el of root.querySelectorAll('*')) {
    const cs = getComputedStyle(el);
    if (parseFloat(cs.fontSize) < 1.5 * minPx || cs.display.startsWith('inline') || cs.display === 'none' || captionOf(el)) continue;
    if ([...el.children].some(c => !getComputedStyle(c).display.startsWith('inline'))) continue;
    if (!el.closest('[data-decorative]') && el.textContent.trim().split(/\s+/).length > 1) heads.add(el);
  }
  for (const h of heads) {
    const text = [...h.children].some(c => c.classList.contains('w')) ? [...h.children].map(c => c.textContent).join(' ') : h.textContent;
    headings.push({ path: pathOf(h), text: text.replace(/\s+/g, ' ').trim().slice(0, 120) });
    const words = []; const w2 = document.createTreeWalker(h, NodeFilter.SHOW_TEXT); let t;
    while ((t = w2.nextNode())) for (const w of wordRects(t)) if (w.tops.length) words.push({ word: w.word, top: w.tops[0] });
    const lines = [...new Set(words.map(w => w.top))].sort((a, b) => a - b);
    if (lines.length > 1 && words.filter(w => w.top === lines[lines.length - 1]).length === 1)
      widows.push({ path: pathOf(h), text: h.textContent.replace(/\s+/g, ' ').trim().slice(0, 80) });
  }
  return { items, widows, headings, colours };
}
"""

PLAY = "async ([duration, step]) => {" + SHARED + r"""
  const css = document.createElement('style'); css.textContent = '* { pointer-events: auto !important; }'; document.head.append(css);
  const timed = (e) => e.dataset && e.dataset.start !== undefined;
  const hostStart = (el) => { let t = 0; for (let e = el.parentElement; e; e = e.parentElement) if (e.dataset && e.dataset.ebFile) t += +e.dataset.start || 0; return t; };
  const windows = (el) => {
    const w = [];
    for (let e = el; e && e !== root; e = e.parentElement) if (timed(e)) { const s = hostStart(e) + +e.dataset.start; w.push([s, e.dataset.duration ? s + +e.dataset.duration : Infinity, e]); }
    return w;
  };
  const selector = (el) => {
    const p = [];
    for (let e = el; e && e !== root; e = e.parentElement) { if (e.id) { p.unshift('#' + CSS.escape(e.id)); break; } p.unshift(`:nth-child(${[...e.parentElement.children].indexOf(e) + 1})`); }
    return p.join(' > ');
  };
  const clipInfo = (el) => {
    const w = windows(el)[0]; if (!w) return null;
    const f = w[2].parentElement && w[2].parentElement.closest('[data-eb-file]');
    return { id: w[2].id, start: w[0], end: Math.min(w[1], duration), offset: hostStart(w[2]), file: f ? f.dataset.ebFile : '' };
  };
  const on = (ws, t) => ws.every(([s, e]) => t >= s - 1e-4 && t < e - 1e-4);
  let styles = new Map();
  const styleOf = (e) => { let s = styles.get(e); if (!s) { const cs = getComputedStyle(e); s = { o: cs.display === 'none' || cs.visibility === 'hidden' ? 0 : parseFloat(cs.opacity) }; styles.set(e, s); } return s; };
  const chain = (el) => { let o = 1; for (let e = el; e && e !== root.parentElement; e = e.parentElement) { o *= styleOf(e).o; if (o < 0.05) return 0; } return o; };
  // units of text: the nearest block around each run of text; a caption is one unit
  const units = new Map(); const walker = document.createTreeWalker(root, NodeFilter.SHOW_TEXT); let n;
  while ((n = walker.nextNode())) {
    const el = n.parentElement;
    if (!n.textContent.trim() || !el || SKIP.includes(el.tagName) || el.closest('[data-decorative]')) continue;
    let b = captionOf(el);
    if (!b) { b = el.closest('text') || el; while (b !== root && !(b instanceof SVGElement) && /^(inline|contents)/.test(getComputedStyle(b).display)) b = b.parentElement; }
    if (!units.has(b)) units.set(b, { el: b, caption: !!captionOf(el), flash: !!el.closest('[data-flash]'), code: !!el.closest('pre, code, .code, [data-code]'), nodes: [], share: [], lit: [], boxes: [], inks: [], words: new Map() });
    units.get(b).nodes.push({ node: n, el, size: n.textContent.trim().length, line: parseFloat(getComputedStyle(el).fontSize), windows: windows(el) });
  }
  const list = [...units.values()];
  for (const u of list) u.total = u.nodes.reduce((a, x) => a + x.size, 0);
  // things that paint: they can hide text or pass over it
  const media = (e) => ['IMG', 'VIDEO', 'CANVAS'].includes(e.tagName) || (e.tagName || '').toLowerCase() === 'svg';
  const solidFile = (e) => /\.(jpe?g|mp4)([?#]|$)/i.test(e.currentSrc || e.src || '');
  const paints = (e) => {
    if (media(e)) return true;
    if (e instanceof SVGElement) return false;
    const cs = getComputedStyle(e); return alpha(cs.backgroundColor) >= 0.3 || cs.backgroundImage !== 'none';
  };
  const hides = (e) => { const r = e.getBoundingClientRect(); return !media(e) || solidFile(e) || r.width * r.height < 0.9 * W * H; };
  const clips = [...root.querySelectorAll('[data-start]')].map(e => ({ el: e, windows: windows(e) }));
  const painters = [...root.querySelectorAll('*')].filter(e => !SKIP.includes(e.tagName) && !(e instanceof SVGElement && e.tagName.toLowerCase() !== 'svg'))
      .map(e => ({ el: e, windows: windows(e) }));
  const covered = (u, el, x, y) => {
    if (x < 0 || y < 0 || x >= W || y >= H) return true;
    const stack = document.elementsFromPoint(x, y);
    const at = stack.findIndex(e => e === el || el.contains(e) || (el instanceof SVGElement && e.contains(el)));
    return at < 0 || stack.slice(0, at).some(e => !u.el.contains(e) && !e.contains(el) && paints(e) && hides(e) && chain(e) >= 0.5);
  };
  const holds = (o, i) => o[0] <= i[0] + 1 && o[1] <= i[1] + 1 && o[2] >= i[2] - 1 && o[3] >= i[3] - 1;
  const crossings = new Map(); let before = new Map();
  const timelines = Object.entries(window.__timelines || {});
  const steps = Math.round(duration / step);
  for (let k = 0; k < steps; k++) {
    const t = (k + 0.5) * step; styles = new Map();
    for (const [id, tl] of timelines) {
      const own = [...document.querySelectorAll('[data-composition-id]')].filter(e => e.dataset.compositionId === id).pop();
      tl.seek(Math.max(0, t - (own && own !== root ? hostStart(own) + (own.dataset.ebFile ? +own.dataset.start || 0 : 0) : 0)), false);
    }
    for (const c of clips) c.el.style.visibility = on(c.windows, t) ? '' : 'hidden';  // the renderer's own rule for timed elements
    const now = new Map(), readable = [];
    for (const u of list) {
      let seen = 0, lit = 0, box = null;
      for (const x of u.nodes) {
        if (u.caption && on(x.windows, t) && chain(x.el) > 0.1) {  // each word of a caption: where it is, and every colour it is held in
          const r = rectOf(x.node), w = u.words.get(x) || { box: null, inks: {} }, ink = getComputedStyle(x.el).color + '|' + chain(x.el).toFixed(2);
          if (r.width >= 1) { w.box = [r.left, r.top, r.right, r.bottom].map(Math.round); w.inks[ink] = (w.inks[ink] || 0) + 1; u.words.set(x, w); }
        }
        if (!on(x.windows, t) || chain(x.el) < 0.7) continue;
        const r = rectOf(x.node); if (r.width < 1 || r.height < 1) continue;
        if (r.right < 0 || r.bottom < 0 || r.left > W || r.top > H) continue;
        lit += x.size;
        box = box ? [Math.min(box[0], r.left), Math.min(box[1], r.top), Math.max(box[2], r.right), Math.max(box[3], r.bottom)] : [r.left, r.top, r.right, r.bottom];
        // hidden means both the upper and the lower part of the line: a strike-through or an underline hides neither
        const rows = r.height > 1.9 * x.line, mid = rows ? r.top + 0.6 * x.line : (r.top + r.bottom) / 2, off = 0.25 * x.line;
        const xs = [r.left + Math.min(3, r.width / 4), (r.left + r.right) / 2, r.right - Math.min(3, r.width / 4)];
        if (xs.filter(px => covered(u, x.el, px, mid - off) && covered(u, x.el, px, mid + off)).length > (rows ? 1 : 0)) continue;
        seen += x.size;
      }
      u.share.push(Math.round(1000 * seen / u.total) / 1000); u.lit.push(lit > 0 ? 1 : 0); u.boxes.push(box && box.map(Math.round));
      u.inks.push(box && getComputedStyle(u.nodes.reduce((a, x) => (x.size > a.size ? x : a)).el).color);
      if (box) { now.set(u.el, box); if (lit >= u.total / 2) readable.push([u, box]); }
    }
    for (const p of readable.length ? painters : []) {
      if (!on(p.windows, t)) continue;
      const r = p.el.getBoundingClientRect(); if (r.width * r.height < 400) continue;
      const b = units.has(p.el) ? now.get(p.el) : [r.left, r.top, r.right, r.bottom], old = before.get(p.el);
      if (!b) continue;
      now.set(p.el, b);
      if (!old) continue;
      for (const [u, tb] of readable) {
        const was = before.get(u.el);
        if (!was || p.el === u.el || p.el.contains(u.el) || u.el.contains(p.el)) continue;
        const w = Math.min(b[2], tb[2]) - Math.max(b[0], tb[0]), h = Math.min(b[3], tb[3]) - Math.max(b[1], tb[1]);
        if (w < 3 || h < 3 || w * h < 0.03 * (tb[2] - tb[0]) * (tb[3] - tb[1])) continue;
        // one moving edge is a highlight or a bar growing in place, not a thing passing
        if (b.filter((v, i) => Math.abs((v - old[i]) - (tb[i] - was[i])) > 2).length < 2) continue;
        if (holds(b, tb) && holds(old, was)) continue;
        if (!(paints(p.el) || units.has(p.el)) || chain(p.el) < 0.3) continue;
        const key = list.indexOf(u) + '|' + selector(p.el);
        if (!crossings.has(key)) crossings.set(key, { unit: list.indexOf(u), path: pathOf(p.el), selector: selector(p.el), at: [] });
        crossings.get(key).at.push(k);
      }
    }
    before = now;
  }
  // spans of single letters read as their element's text; spans of words may have no space between them in the source
  const words = (u) => (u.nodes.length > 1 && u.nodes.every(x => x.size === 1) ? u.el.textContent : u.nodes.map(x => x.node.textContent).join(' ')).replace(/\s+/g, ' ').trim();
  return { timelines: timelines.length, crossings: [...crossings.values()],
           units: list.map(u => ({ text: words(u).slice(0, 200), path: pathOf(u.el), selector: selector(u.el), caption: u.caption, flash: u.flash, code: u.code,
                                   clip: clipInfo(u.el), share: u.share, lit: u.lit, boxes: u.boxes, inks: u.inks,
                                   words: [...u.words].map(([x, w]) => ({ text: x.node.textContent.trim(), box: w.box,
                                     inks: Object.entries(w.inks).filter(([, n], _, all) => n > 3 || all.length === 1).map(([k]) => k) })) })) };
}
"""


def chrome_binary():
    exe = os.environ.get("EDITBAY_CHROME")
    homes = ["~/.cache/puppeteer/chrome-headless-shell/*/*/", "~/.cache/ms-playwright/chromium_headless_shell-*/*/",
             "~/Library/Caches/ms-playwright/chromium_headless_shell-*/*/", "~/AppData/Local/ms-playwright/chromium_headless_shell-*/*/",
             os.path.join(os.environ.get("PLAYWRIGHT_BROWSERS_PATH") or "~/.cache/ms-playwright", "chromium_headless_shell-*/*/")]
    shells = [h for home in homes for name in ("chrome-headless-shell", "chrome-headless-shell.exe", "headless_shell")
              for h in glob.glob(os.path.expanduser(home + name))]
    installed = ["C:/Program Files/Google/Chrome/Application/chrome.exe", "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
                 shutil.which("google-chrome"), shutil.which("chromium")]
    found = exe or (max(shells, key=os.path.getmtime) if shells else next((c for c in installed if c and os.path.isfile(c)), None))
    if not found:
        sys.exit("text_check: no Chrome found. Install one with: npx puppeteer browsers install chrome-headless-shell, or set EDITBAY_CHROME")
    return found


@contextlib.contextmanager
def browser():
    """A headless Chrome this process owns and ends without waiting. On one Windows machine the process took 35 to 60 s to
    leave after a kill, and as long through the browser's own close (2026-12-26); its profile folder is removed then or,
    when it is still held, by a later run."""
    from playwright.sync_api import sync_playwright
    profile = tempfile.mkdtemp(prefix=PROFILE)
    process = subprocess.Popen([chrome_binary(), "--headless", "--remote-debugging-port=0", f"--user-data-dir={profile}", "--no-first-run",
                                "--disable-gpu", "--hide-scrollbars", "--mute-audio", "--force-color-profile=srgb",
                                *(["--no-sandbox"] if hasattr(os, "geteuid") and os.geteuid() == 0 else []), "about:blank"],
                               stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    port_file, waited = os.path.join(profile, "DevToolsActivePort"), 0.0
    try:
        while not (os.path.isfile(port_file) and os.path.getsize(port_file)):
            if process.poll() is not None or waited > 60:
                sys.exit(f"text_check: {chrome_binary()} did not start; set EDITBAY_CHROME to another Chrome")
            time.sleep(0.05)
            waited += 0.05
        with sync_playwright() as pw:
            yield pw.chromium.connect_over_cdp("http://127.0.0.1:" + read(port_file).split()[0])
    finally:
        process.kill()
        with contextlib.suppress(subprocess.TimeoutExpired):
            process.wait(1)
        shutil.rmtree(profile, ignore_errors=True)
        for left in glob.glob(os.path.join(tempfile.gettempdir(), PROFILE + "*")):
            if time.time() - os.path.getmtime(left) > 600:
                shutil.rmtree(left, ignore_errors=True)


def read(path):
    with open(path, encoding="utf-8") as f:
        return f.read()


def open_page(chrome, index, size, run, errors=None):
    errors = [] if errors is None else errors
    page = chrome.new_page(viewport={"width": size[0], "height": size[1]}, device_scale_factor=1)
    if not run:
        page.route(re.compile(r".*gsap.*\.js.*"), lambda route: route.abort())
    page.add_init_script("window.__timelines = window.__timelines || {};")  # HyperFrames' runtime makes it before the page's own scripts
    page.on("pageerror", lambda e: errors.append(str(e).splitlines()[0]))
    page.goto(pathlib.Path(index).resolve().as_uri(), wait_until="load")
    here = os.path.dirname(os.path.abspath(index))
    mounted = {src: read(os.path.join(here, src)) for src in re.findall(r'data-composition-src=["\']([^"\']+)', read(index))
               if os.path.isfile(os.path.join(here, src))}
    page.evaluate(MOUNT, [mounted, run])
    return page


def rest(chrome, index, size, min_px):
    page = open_page(chrome, index, size, False)
    try:
        return page.evaluate(REST, min_px)
    finally:
        page.close()


def play(chrome, index, size):
    root = re.search(r"<[^>]*\bdata-composition-id=[^>]*>", read(index))
    length = re.search(r'data-duration=["\']([\d.]+)', root.group(0) if root else "")
    if not length:
        sys.exit("text_check: the root element needs data-composition-id and data-duration, so there is a length to play")
    errors = []
    page = open_page(chrome, index, size, True, errors)
    try:
        measured = page.evaluate(PLAY, [float(length.group(1)), STEP])
    finally:
        page.close()
    if not measured["timelines"]:
        sys.exit("text_check: the page registered no timeline in window.__timelines, so nothing plays" + (f" ({errors[0]})" if errors else "")
                 + ". When GSAP comes from a CDN this machine cannot reach, put gsap.min.js in the project and point the script tag at it")
    return measured, float(length.group(1))
