// Draw whole Excalidraw scenes to PNG (or SVG), to check a board's layout or put it on a page.
// Usage: node render.mjs [--out <dir>] [--scale 2] [--padding 0] [--svg] <scene.excalidraw>...
// Each scene becomes <out>/<name>.png (default: beside the scene) with its own background colour. Excalidraw is
// loaded from esm.sh, so this needs a network; it needs only playwright-core installed.
import fs from 'node:fs';
import path from 'node:path';
import {launchBrowser} from '@uppercut-labs/browser-qa-harness';

const EXCALIDRAW = 'https://esm.sh/@excalidraw/excalidraw@0.18.0?bundle';
const o = {out: null, scale: 2, padding: 0, svg: false, files: []};
const argv = process.argv.slice(2);
for (let i = 0; i < argv.length; i++) {
  if (argv[i] === '--out') o.out = argv[++i];
  else if (argv[i] === '--scale') o.scale = Number(argv[++i]);
  else if (argv[i] === '--padding') o.padding = Number(argv[++i]);
  else if (argv[i] === '--svg') o.svg = true;
  else o.files.push(argv[i]);
}
if (!o.files.length) {
  console.error('Usage: node render.mjs [--out <dir>] [--scale 2] [--padding 0] [--svg] <scene.excalidraw>...');
  process.exit(1);
}
const {browser} = await launchBrowser({envVar: 'EDITBAY_BROWSER'});
try {
  const page = await browser.newPage();
  page.on('pageerror', e => console.error('page error:', e.message));
  await page.setContent(`<!doctype html><script type="module">import * as X from "${EXCALIDRAW}"; window.X = X;</script>`);
  await page.waitForFunction(() => window.X && window.X.exportToBlob, {}, {timeout: 120000});
  for (const file of o.files) {
    const scene = JSON.parse(fs.readFileSync(file, 'utf8'));
    const result = await page.evaluate(async ({scene, scale, padding, svg}) => {
      const elements = scene.elements.filter(e => !e.isDeleted);
      const appState = {...(scene.appState || {}), exportBackground: true, exportWithDarkMode: false};
      if (svg) {
        const el = await window.X.exportToSvg({elements, files: scene.files || {}, appState, exportPadding: padding});
        return {svg: el.outerHTML};
      }
      const blob = await window.X.exportToBlob({
        elements, files: scene.files || {}, mimeType: 'image/png', exportPadding: padding, appState,
        getDimensions: (w, h) => ({width: w * scale, height: h * scale, scale}),
      });
      const bytes = new Uint8Array(await blob.arrayBuffer());
      let s = '';
      for (let i = 0; i < bytes.length; i += 0x8000) s += String.fromCharCode(...bytes.subarray(i, i + 0x8000));
      return {png: btoa(s)};
    }, {scene, scale: o.scale, padding: o.padding, svg: o.svg});
    const dir = o.out || path.dirname(file);
    fs.mkdirSync(dir, {recursive: true});
    const target = path.join(dir, path.basename(file, '.excalidraw') + (o.svg ? '.svg' : '.png'));
    fs.writeFileSync(target, o.svg ? result.svg : Buffer.from(result.png, 'base64'));
    console.log(target);
  }
} finally {
  await browser.close();
}
