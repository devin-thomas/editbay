// Usage: node export_layers.mjs <out dir> <board.steps.json>...   (board_build.py export runs this)
// For each steps file writes <out>/<slug>/NN.png (one transparent layer per step, sized like the backdrop),
// <out>/<slug>/steps.json (with size and background) and <out>/<slug>.png (the finished board).
import fs from 'node:fs';
import path from 'node:path';
import {fileURLToPath} from 'node:url';
import {createServer} from 'vite';
import {launchBrowser} from '@uppercut-labs/browser-qa-harness';

const [out, ...stepsFiles] = process.argv.slice(2);
if (!out || !stepsFiles.length) throw Error('Usage: node export_layers.mjs <out dir> <board.steps.json>...');
const root = path.dirname(fileURLToPath(import.meta.url));
const server = await createServer({root, server: {host: '127.0.0.1', port: 0}, logLevel: 'error'});
await server.listen();
let browser;
let code = 0;
try {
  ({browser} = await launchBrowser({envVar: 'EDITBAY_BROWSER'}));
  const page = await browser.newPage({viewport: {width: 1440, height: 900}});
  page.on('pageerror', e => console.error(e.message));
  await page.goto(server.resolvedUrls.local[0]);
  await page.waitForFunction(() => window.sceneAPI && window.layer, {}, {timeout: 120000});
  const draw = async (raw, ids, size) => {
    const r = await page.evaluate(([raw, ids]) => window.layer(raw, ids), [raw, ids]);
    if (r.width !== size[0] || r.height !== size[1]) throw Error(`Exported ${r.width}x${r.height}, board is ${size}`);
    return Buffer.from(r.png, 'base64');
  };
  for (const stepsFile of stepsFiles) {
    const spec = JSON.parse(fs.readFileSync(stepsFile, 'utf8'));
    const raw = fs.readFileSync(path.resolve(path.dirname(stepsFile), spec.board), 'utf8');
    const board = JSON.parse(raw);
    const size = [Math.round(board.elements[0].width), Math.round(board.elements[0].height)];
    const slug = board.elements[0].id.replace(/-0$/, '');
    const dir = path.join(out, slug);
    fs.mkdirSync(dir, {recursive: true});
    for (const [i, step] of spec.steps.entries()) {
      const png = await draw(raw, step.elements.map(n => `${slug}-${n}`), size);
      fs.writeFileSync(path.join(dir, String(i + 1).padStart(2, '0') + '.png'), png);
    }
    fs.writeFileSync(path.join(out, slug + '.png'), await draw(raw, null, size));
    const record = {...spec, background: board.appState?.viewBackgroundColor || '#ffffff', size};
    fs.writeFileSync(path.join(dir, 'steps.json'), JSON.stringify(record, null, 2));
    console.log(`${slug}: ${spec.steps.length} steps`);
  }
} catch (e) {
  console.error(e.message || e);
  code = 1;
} finally {
  // one export hung after writing every file: give the closes 10 s, then leave
  setTimeout(() => process.exit(code), 10000).unref();
  if (browser) await browser.close();
  await server.close();
}
process.exit(code);
