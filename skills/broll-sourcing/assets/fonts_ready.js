// Run in the page before every screenshot or recording of a website:
//   const fonts = await page.evaluate(fontsReady);   // Playwright, Puppeteer, or paste into a CDP evaluate
//   if (!fonts.ok) throw new Error(`fallback font: ${fonts.fallback.join(', ')}`);
// It waits for document.fonts.ready, then names every family that visible text asks for first and cannot get: a web
// font that did not load, or a family no stylesheet declares and the machine does not have (a stylesheet that failed).
// A capture that falls back is a failed capture: take it again, and confirm a layout fault in a second browser before
// anyone edits the site.
async function fontsReady() {
  await document.fonts.ready;
  const declared = new Map();
  for (const face of document.fonts) {
    const family = face.family.replace(/["']/g, '').toLowerCase();
    declared.set(family, [...(declared.get(family) || []), face.status]);
  }
  const used = new Set();
  for (const el of document.querySelectorAll('body, body *')) {
    const hasText = [...el.childNodes].some(n => n.nodeType === 3 && n.textContent.trim());
    if (hasText && el.getClientRects().length) {
      used.add(getComputedStyle(el).fontFamily.split(',')[0].trim().replace(/["']/g, '').toLowerCase());
    }
  }
  const generic = ['serif', 'sans-serif', 'monospace', 'cursive', 'fantasy', 'system-ui', 'ui-serif', 'ui-sans-serif',
    'ui-monospace', 'ui-rounded', 'math', 'emoji', '-apple-system', 'blinkmacsystemfont'];
  const context = document.createElement('canvas').getContext('2d');
  const width = font => {
    context.font = font;
    return context.measureText('mmmmmmmmmmlli0O1').width;
  };
  // installed: naming the family changes the width against at least one generic base
  const installed = family => ['monospace', 'serif'].some(
    base => width(`72px "${family}", ${base}`) !== width(`72px ${base}`));
  const fallback = [...used].filter(family => {
    if (generic.includes(family)) return false;
    if (declared.has(family)) return !declared.get(family).includes('loaded');
    return !installed(family);
  });
  return {ok: fallback.length === 0, fallback, used: [...used]};
}
if (typeof module !== 'undefined') module.exports = fontsReady;
