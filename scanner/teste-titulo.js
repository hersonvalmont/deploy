// Confere o título sugerido em documentos simulados. Requer ocr/ (sh baixar-ocr.sh). Aceita imagens extras: node teste-titulo.js foto.png
const { chromium } = require('playwright'), http = require('http'), fs = require('fs'), path = require('path');
const DOCS = [
  ['Laudo Vistoria Final', [['Multi Consultoria de Imóveis Ltda', 60, 90, 18], ['Laudo Vistoria Final', 700, 110, 52, 'bold'], ['Data: ______ Folha: 01/02', 60, 200, 26]]],
  ['Contrato de Locação', [['CONTRATO DE LOCAÇÃO RESIDENCIAL', 240, 140, 44, 'bold'], ['Pelo presente instrumento, as partes abaixo qualificadas', 80, 260, 26]]],
  ['Nota Fiscal', [['PREFEITURA MUNICIPAL', 300, 90, 30, 'bold'], ['NOTA FISCAL DE SERVIÇOS ELETRÔNICA', 200, 150, 34, 'bold'], ['Número da nota: 1234', 80, 240, 24]]],
  ['Boleto', [['Banco do Brasil 001-9', 60, 90, 34, 'bold'], ['Recibo do Pagador', 800, 90, 24], ['Beneficiário: Empresa Exemplo', 60, 180, 24]]],
  ['Recibo', [['RECIBO', 520, 130, 60, 'bold'], ['Recebi a quantia de cem reais referente a serviços', 80, 260, 28]]],
  ['Orçamento', [['Oficina do Bairro', 80, 100, 30], ['Orçamento', 480, 190, 54, 'bold'], ['Troca de óleo e filtro do motor', 80, 300, 28]]],
  ['Reunião', [['Reunião de Pais', 380, 140, 60, 'bold'], ['A escola convida todos para o encontro do semestre', 80, 260, 28]]],
  [null, [['Texto corrido sem nenhum destaque, apenas frases comuns', 80, 120, 28], ['que continuam na linha de baixo com a mesma letra', 80, 170, 28]]],
];
(async () => {
  const types = { '.html': 'text/html', '.js': 'text/javascript' };
  const server = http.createServer((q, r) => { const u = q.url.split('?')[0], f = path.join(__dirname, u === '/' ? 'index.html' : path.normalize(u)); if (!fs.existsSync(f)) { r.writeHead(404); return r.end(); } r.writeHead(200, { 'content-type': types[path.extname(f)] || 'application/octet-stream' }); r.end(fs.readFileSync(f)); }).listen(0);
  const b = await chromium.launch(), p = await b.newPage({ viewport: { width: 390, height: 844 } }); p.on('pageerror', e => { console.log('FALHA', e.message); process.exitCode = 1; });
  p.on('console', m => m.text().includes('leitura') && console.log(m.text()));
  await p.goto(`http://localhost:${server.address().port}/`);
  const run = async (buffer, want) => {
    const t = Date.now(); await p.setInputFiles('#fgal', { name: 'a.png', mimeType: 'image/png', buffer });
    await p.click('#export:not([disabled])', { timeout: 20000 }); await p.waitForSelector('#reading', { state: 'hidden', timeout: 40000 }); await p.waitForTimeout(150);
    const n = await p.inputValue('#fname'), ok = want === undefined || (n.startsWith(want || 'Documento ') && /\d\dh\d\d-\d\d-\d\d-\d{4}$/.test(n)); console.log(ok ? 'ok   ' : 'FALHA', n, `(${((Date.now() - t) / 1000).toFixed(1)} s)`); if (!ok) process.exitCode = 1;
    await p.click('#pclose'); await p.click('#clear'); await p.click('#askyes'); };
  for (const f of process.argv.slice(2)) await run(fs.readFileSync(f));
  for (const [want, items] of DOCS) { const d = await p.evaluate(items => { const c = document.createElement('canvas'); c.width = 1240; c.height = 1754; const x = c.getContext('2d'); x.fillStyle = '#efece2'; x.fillRect(0, 0, 1240, 1754); x.fillStyle = '#222';
      for (const [t, X, y, s, w = ''] of items) { x.font = `${w} ${s}px sans-serif`; x.fillText(t, X, y); } x.font = '26px sans-serif'; for (let i = 0; i < 24; i++) x.fillText('Linha comum do documento com texto normal para preencher ' + i, 80, 420 + i * 50); return c.toDataURL().split(',')[1]; }, items); await run(Buffer.from(d, 'base64'), want); }
  await b.close(); server.close();
})().catch(e => { console.error(e); process.exit(1); });
