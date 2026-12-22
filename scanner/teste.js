// Teste de ponta a ponta: gera fotos tortas e com sombra, passa pelo app e confere cantos e PDF.
const { chromium } = require('playwright');
const http = require('http'), fs = require('fs'), path = require('path'), os = require('os');
const { execFileSync } = require('child_process');
const OUT = process.argv[2] || fs.mkdtempSync(path.join(os.tmpdir(), 'scan-'));
const ok = (c, m) => { console.log((c ? 'ok    ' : 'FALHA ') + m); if (!c) process.exitCode = 1; };
const CASES = [
  { bg: ['#6b4a30', '#4a3220'], q: [[420, 520], [2500, 380], [2760, 3500], [260, 3640]], n: 1 },
  { bg: ['#d9c3a0', '#c4a97f'], q: [[600, 700], [2600, 900], [2400, 3600], [380, 3380]], n: 2 },
  { bg: ['#33383d', '#1c1f22'], q: [[300, 300], [2750, 330], [2700, 3750], [340, 3700]], n: 3, table: true },
  { bg: ['#b9bcc0', '#a5a8ac'], q: [[500, 600], [2450, 500], [2650, 3300], [350, 3400]], n: 4 },
];
(async () => {
  const types = { '.html': 'text/html', '.js': 'text/javascript', '.png': 'image/png', '.json': 'application/json', '.svg': 'image/svg+xml' };
  const server = http.createServer((q, r) => { const f = path.join(__dirname, q.url === '/' ? 'index.html' : path.normalize(q.url)); if (!fs.existsSync(f)) { r.writeHead(404); return r.end(); } r.writeHead(200, { 'content-type': types[path.extname(f)] || 'text/plain' }); r.end(fs.readFileSync(f)); }).listen(0);
  const url = `http://localhost:${server.address().port}/`;
  // Câmera falsa: folha A parada, mesa vazia, folha B parada, mesa vazia, em repetição
  const VW = 720, VH = 960, FPS = 10, y4m = OUT + '/camera.y4m', frame = q => {
    const y = Buffer.alloc(VW * VH, 50); if (q) for (let Y = 0; Y < VH; Y++) for (let X = 0; X < VW; X++) if (q.every((a, i) => { const b = q[(i + 1) % 4]; return (b[0] - a[0]) * (Y - a[1]) - (b[1] - a[1]) * (X - a[0]) > 0; })) y[Y * VW + X] = Y % 40 < 6 && X > 200 && X < 500 ? 60 : 215;
    return Buffer.concat([Buffer.from('FRAME\n'), y, Buffer.alloc(VW * VH / 2, 128)]); };
  const FA = frame([[110, 120], [600, 100], [630, 850], [90, 860]]), FB = frame([[80, 160], [560, 130], [600, 880], [120, 890]]), F0 = frame(null), rep = (f, n) => Array(n).fill(f);
  fs.writeFileSync(y4m, Buffer.concat([Buffer.from(`YUV4MPEG2 W${VW} H${VH} F${FPS}:1 Ip A1:1 C420\n`), ...rep(FA, 35), ...rep(F0, 12), ...rep(FB, 35), ...rep(F0, 12)]));
  const browser = await chromium.launch({ args: [`--use-file-for-fake-video-capture=${y4m}`, '--use-fake-device-for-media-stream', '--use-fake-ui-for-media-stream'] });
  const ctx = await browser.newContext({ viewport: { width: 390, height: 844 }, hasTouch: true, isMobile: true, acceptDownloads: true });
  const page = await ctx.newPage(); page.on('pageerror', e => ok(false, 'erro na página: ' + e)); page.on('console', m => m.type() === 'error' && !/ERR_FILE_NOT_FOUND|sem memória/.test(m.text()) && ok(false, 'console: ' + m.text()));
  await page.addInitScript(() => { window.__blobs = new Map(); window.__mortos = new WeakSet(); const c = URL.createObjectURL.bind(URL); URL.createObjectURL = b => { if (window.__mortos.has(b)) return 'blob:morto'; const u = c(b); window.__blobs.set(u, b); return u; }; });

  // Fotos sintéticas 3024x4032: folha em perspectiva por faixas de homografia, sombra e ruído
  const files = [];
  for (const c of CASES) {
    const b64 = await page.evaluate(c => {
      const P = document.createElement('canvas'); P.width = 1240; P.height = 1754; const p = P.getContext('2d');
      p.fillStyle = '#f6f3ea'; p.fillRect(0, 0, 1240, 1754); p.fillStyle = '#1a1a1a'; p.font = 'bold 64px sans-serif'; p.fillText('Página ' + c.n, 120, 190);
      p.font = '30px serif'; for (let i = 0; i < 26; i++) p.fillText('Texto de teste da linha ' + (i + 1) + ' com acentos: ação, código, você e número ' + i * 37, 120, 290 + i * 48);
      p.fillStyle = '#c22'; p.fillRect(900, 120, 180, 90); if (c.table) { p.strokeStyle = '#000'; p.lineWidth = 5; p.strokeRect(90, 240, 1060, 1350); }
      const src = p.getImageData(0, 0, 1240, 1754).data, W = 3024, H = 4032, C = document.createElement('canvas'); C.width = W; C.height = H; const x = C.getContext('2d');
      const g = x.createLinearGradient(0, 0, W, H); g.addColorStop(0, c.bg[0]); g.addColorStop(1, c.bg[1]); x.fillStyle = g; x.fillRect(0, 0, W, H);
      const I = x.getImageData(0, 0, W, H), d = I.data, [a, b, e, f] = c.q;
      const sx = a[0] - b[0] + e[0] - f[0], sy = a[1] - b[1] + e[1] - f[1], a1 = b[0] - e[0], a2 = f[0] - e[0], b1 = b[1] - e[1], b2 = f[1] - e[1], D = a1 * b2 - a2 * b1, G = (sx * b2 - a2 * sy) / D, K = (a1 * sy - sx * b1) / D;
      const m = [b[0] - a[0] + G * b[0], f[0] - a[0] + K * f[0], a[0], b[1] - a[1] + G * b[1], f[1] - a[1] + K * f[1], a[1], G, K, 1];
      const [A, B, CC, DD, E, F, g1, h1, i1] = m, v = [E * i1 - F * h1, CC * h1 - B * i1, B * F - CC * E, F * g1 - DD * i1, A * i1 - CC * g1, CC * DD - A * F, DD * h1 - E * g1, B * g1 - A * h1, A * E - B * DD];
      for (let y = 0; y < H; y++) for (let X = 0; X < W; X++) { const o = (y * W + X) * 4, z = v[6] * X + v[7] * y + v[8], u = (v[0] * X + v[1] * y + v[2]) / z, w = (v[3] * X + v[4] * y + v[5]) / z;
        if (u >= 0 && u < 1 && w >= 0 && w < 1) { const s = ((w * 1754 | 0) * 1240 + (u * 1240 | 0)) * 4; d[o] = src[s]; d[o + 1] = src[s + 1]; d[o + 2] = src[s + 2]; }
        const L = (1 - .4 * (X / W) - .15 * (y / H)) * (X + y * .4 > 2900 ? .82 : 1), r = (Math.random() - .5) * 14; d[o] = d[o] * L + r; d[o + 1] = d[o + 1] * L * .97 + r; d[o + 2] = d[o + 2] * L * .88 + r; }
      x.putImageData(I, 0, 0); return C.toDataURL('image/jpeg', .9).split(',')[1];
    }, c);
    const f = path.join(OUT, `foto${c.n}.jpg`); fs.writeFileSync(f, Buffer.from(b64, 'base64')); files.push(f);
  }
  await page.goto(url); await page.screenshot({ path: OUT + '/1-inicio.png' });
  const cdp = await ctx.newCDPSession(page); await page.evaluate(() => navigator.serviceWorker.ready);
  const man = await cdp.send('Page.getAppManifest'), inst = await cdp.send('Page.getInstallabilityErrors');
  ok(!man.errors.length && !inst.installabilityErrors.filter(e => e.errorId !== 'in-incognito').length, 'instalável como app ' + JSON.stringify([man.errors, inst.installabilityErrors]));
  const t0 = Date.now(); await page.setInputFiles('#fgal', files);
  await page.waitForFunction(() => document.querySelectorAll('#grid img').length === 4, null, { timeout: 60000 });
  console.log(`      ${((Date.now() - t0) / 4000).toFixed(1)} s por página`);
  await page.screenshot({ path: OUT + '/2-paginas.png' });
  const saved = () => page.evaluate(() => new Promise(r => { const o = indexedDB.open('scanner'); o.onsuccess = () => { const q = o.result.transaction('p').objectStore('p').getAll(); q.onsuccess = () => r(q.result.sort((a, b) => a.pos - b.pos).map(({ quad, found, rot, filter, w, h }) => ({ quad, found, rot, filter, w, h }))); }; }));
  (await saved()).forEach((p, i) => { const e = Math.max(...p.quad.map((c, k) => Math.hypot(c[0] * 3024 - CASES[i].q[k][0], c[1] * 4032 - CASES[i].q[k][1]))); ok(p.found && e < 30, `página ${i + 1}: canto com erro máximo de ${e.toFixed(0)} px em 4032`); });

  await page.click('#grid li:nth-child(2) button'); ok((await page.getAttribute('#filters button:first-child', 'aria-pressed')) === 'true' && (await page.textContent('#filters button:first-child')) === 'P&B', 'P&B é o padrão');
  const fit = await page.evaluate(() => { const i = document.getElementById('shown').getBoundingClientRect(), s = document.querySelector('#edit .stage').getBoundingClientRect(); return i.top >= s.top && i.bottom <= s.bottom && i.right <= s.right; }); ok(fit, 'folha inteira visível no editor');
  { const tf = () => page.evaluate(() => { const t = new DOMMatrix(getComputedStyle(document.getElementById('shown')).transform); return t.a; }), box = await page.locator('#shown').boundingBox(), cx = box.x + box.width / 2, cy = box.y + box.height / 2;
    await page.touchscreen.tap(cx, cy); await page.touchscreen.tap(cx, cy); const dois = await tf(); await page.waitForTimeout(400);
    await page.touchscreen.tap(cx, cy); await page.touchscreen.tap(cx, cy); const volta = await tf();
    const c = await page.context().newCDPSession(page), pt = d => [{ x: cx - d, y: cy, id: 1 }, { x: cx + d, y: cy, id: 2 }];
    await c.send('Input.dispatchTouchEvent', { type: 'touchStart', touchPoints: pt(40) }); for (const d of [60, 80, 100]) await c.send('Input.dispatchTouchEvent', { type: 'touchMove', touchPoints: pt(d) });
    await c.send('Input.dispatchTouchEvent', { type: 'touchEnd', touchPoints: [] }); const pinca = await tf(), tela = await page.evaluate(() => visualViewport.scale);
    ok(dois === 3 && volta === 1 && pinca > 2.2 && pinca < 2.8 && tela === 1, `zoom só na folha: toque duplo ${dois}, volta ${volta}, pinça ${pinca.toFixed(2)}, tela ${tela}`);
    await page.screenshot({ path: path.join(OUT, 'zoom.png') }); }
  await page.screenshot({ path: OUT + '/3-em-pe.png' }); await page.click('#rot');
  await page.waitForFunction(() => { const i = document.getElementById('shown'); return i.naturalWidth > i.naturalHeight; }); await page.screenshot({ path: OUT + '/3-editor.png' });
  await page.click('#left'); ok((await page.textContent('#where')) === 'Página 1 de 4', 'mover página');
  { // iPhone: ao ir para o fundo, todo Blob criado antes deixa de funcionar. Trocar filtro, recortar e exportar têm de continuar.
    await page.evaluate(() => { for (const [u, b] of window.__blobs) { URL.revokeObjectURL(u); window.__mortos.add(b); } document.dispatchEvent(new Event('visibilitychange')); });
    const troca = async (nome, chave) => { await page.click(`#filters button:text-is("${nome}")`); for (let i = 0; i < 60 && (await saved())[0].filter !== chave; i++) await page.waitForTimeout(250); await page.waitForTimeout(300);
      return (await saved())[0].filter === chave && await page.evaluate(() => { const i = document.getElementById('shown'); return i.complete && i.naturalWidth > 0; }); };
    ok(await troca('Cinza', 'cinza'), 'troca de filtro depois de voltar do fundo');
    ok(await page.evaluate(() => [...document.querySelectorAll('#grid img')].every(i => i.naturalWidth > 0)), 'miniaturas depois de voltar do fundo');
    // Falta de memória na foto grande: refaz menor em vez de desistir. Sem memória nenhuma: avisa e mantém o filtro anterior
    const limite = n => page.evaluate(n => { const P = CanvasRenderingContext2D.prototype; window.__g ??= P.getImageData; P.getImageData = function (x, y, w, h) { if (Math.max(w, h) > n) throw Error('sem memória'); return window.__g.call(this, x, y, w, h); }; }, n);
    await limite(3000); ok(await troca('Mágico', 'magico'), 'sem memória: refaz com foto menor');
    await limite(100); await page.click('#filters button:text-is("Cinza")'); await page.waitForFunction(() => /ficou como estava/.test(document.getElementById('toast').textContent), null, { timeout: 15000 });
    ok((await page.textContent('#filters [aria-pressed=true]')) === 'Mágico', 'falha total mantém o filtro que está na tela');
    await limite(1e9); ok(await troca('P&B', 'pb'), 'volta a funcionar depois da falha'); }
  await page.click('#crop'); await page.waitForSelector('#cropper:not([hidden])');
  const c = await page.locator('#cropbox circle').first().boundingBox(); await page.mouse.move(c.x + 15, c.y + 15); await page.mouse.down(); await page.mouse.move(c.x + 45, c.y + 45, { steps: 4 }); await page.screenshot({ path: OUT + '/4-recorte.png' }); await page.mouse.up();
  const before = (await saved())[0].quad[0][0]; await page.click('#cok'); for (let i = 0; i < 40 && !((await saved())[0].quad[0][0] > before + .03); i++) await page.waitForTimeout(500); ok((await saved())[0].quad[0][0] > before + .03, 'recorte manual');
  await page.click('#back');

  await page.reload(); await page.waitForFunction(() => document.querySelectorAll('#grid img').length === 4); ok(true, 'páginas continuam depois de recarregar');
  const review = () => page.waitForFunction(() => { const i = document.getElementById('rimg'); return !document.getElementById('review').hidden && !i.hidden && i.naturalWidth; }, null, { timeout: 25000 });
  const count = () => page.evaluate(() => document.querySelectorAll('#grid li').length);
  await page.click('#shoot'); await review(); ok((await count()) === 5, 'disparo automático com a folha parada'); await page.screenshot({ path: OUT + '/5-previa.png' });
  await page.click('#rno'); ok((await count()) === 4, 'descartar tira a foto');
  await review(); ok(true, 'dispara de novo depois de descartar');
  { const [d] = await Promise.all([page.waitForEvent('download'), page.click('#rsave')]); ok(/^Documento p5 .*\.jpg$/.test(d.suggestedFilename()), 'salvar imagem na prévia: ' + d.suggestedFilename()); }
  await page.click('#rcrop'); await page.waitForSelector('#cropper:not([hidden])'); await page.click('#cok'); await page.waitForTimeout(1500); ok(await page.isVisible('#review'), 'recortar volta para a prévia');
  await page.click('#rok'); await review(); ok((await count()) === 6, 'OK guarda e a próxima folha dispara sozinha');
  await page.click('#rno'); await page.click('#auto'); await page.waitForTimeout(4500); ok(await page.isHidden('#review'), 'Auto desligado não dispara'); await page.screenshot({ path: OUT + '/5-camera.png' });
  await page.click('#snap'); await review(); await page.click('#rdone'); ok(await page.isHidden('#cam') && (await count()) === 6, 'botão manual, OK e concluir');
  await page.waitForFunction(() => document.querySelectorAll('#grid img').length === 6);

  await page.click('#export'); await page.waitForSelector('#save:not([disabled])'); await page.screenshot({ path: OUT + '/6-pdf.png' });
  ok(/^Documento \d\dh\d\d-\d\d-\d\d-\d{4}$/.test(await page.inputValue('#fname')), 'nome padrão: ' + await page.inputValue('#fname'));
  for (const [q, s] of [['hi', 'a4'], ['lo', 'fit']]) {
    await page.selectOption('#fqual', q); await page.selectOption('#fsize', s); await page.waitForTimeout(100); await page.waitForSelector('#save:not([disabled])');
    const [d] = await Promise.all([page.waitForEvent('download'), page.click('#save')]); const f = `${OUT}/${q}.pdf`; await d.saveAs(f);
    const info = execFileSync('pdfinfo', [f], { encoding: 'utf8' }); ok(/Pages:\s+6/.test(info), `PDF ${q}/${s} com 6 páginas, ${(fs.statSync(f).size / 1e6).toFixed(1)} MB, ${d.suggestedFilename()}`);
  }
  execFileSync('pdftoppm', ['-r', '50', '-png', OUT + '/hi.pdf', OUT + '/pdf']);
  await page.click('#pclose'); await page.click('#clear'); await page.click('#askyes'); await page.waitForSelector('#empty:not([hidden])'); ok((await saved()).length === 0, 'limpar tudo');
  await page.evaluate(() => navigator.serviceWorker.ready); await ctx.setOffline(true); await page.reload(); ok(await page.isVisible('#shoot'), 'abre sem internet');
  console.log('Arquivos em ' + OUT); await browser.close(); server.close();
})().catch(e => { console.error(e); process.exit(1); });
