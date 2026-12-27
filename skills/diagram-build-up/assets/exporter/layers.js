import React from 'react';
import {createRoot} from 'react-dom/client';
import {Excalidraw, exportToCanvas, loadFromBlob} from '@excalidraw/excalidraw';
import '@excalidraw/excalidraw/index.css';

createRoot(document.querySelector('#root')).render(
  React.createElement(Excalidraw, {excalidrawAPI: api => (window.sceneAPI = api)}));

// With ids: only those elements, on a transparent canvas framed by the board's first element (the backdrop).
// Without ids: the whole board with its background, as the finished still.
window.layer = async (raw, ids) => {
  const s = await loadFromBlob(new Blob([raw], {type: 'application/vnd.excalidraw+json'}), null, null);
  window.sceneAPI.addFiles(Object.values(s.files || {}));
  let els = s.elements;
  if (ids) {
    const byId = new Map(s.elements.map(e => [e.id, e]));
    const missing = ids.filter(id => !byId.has(id));
    if (missing.length) throw Error('Unknown element ids: ' + missing.join(', '));
    const frame = {...s.elements[0], id: 'frame', strokeColor: 'transparent', backgroundColor: 'transparent'};
    els = [frame, ...ids.map(id => byId.get(id))];
  }
  window.sceneAPI.updateScene({elements: els, appState: s.appState});
  await new Promise(r => setTimeout(r, 300));
  const c = await exportToCanvas({
    elements: window.sceneAPI.getSceneElements(),
    appState: {...s.appState, exportBackground: !ids},
    files: s.files || {},
    exportPadding: 0,
  });
  return {png: c.toDataURL('image/png').split(',')[1], width: c.width, height: c.height};
};
