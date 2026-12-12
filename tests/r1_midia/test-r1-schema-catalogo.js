'use strict';
// 12/12/2026 (#2535): conformidade do catálogo MCP com o JSON Schema 2020-12 (dialeto do ChatGPT).
// Causa do incidente: z.tuple gerava "items" em forma de lista em agenda_criar_evento/agenda_editar_evento; o ChatGPT
// parou de aceitar a lista de ferramentas do conector principal e ficou no catálogo de 01/12, sem aprovacao_id.
// Teste offline: carrega o módulo com servidor simulado e converte cada inputSchema com o MESMO conversor do SDK (tools/list).
// Nada é enviado; execFile e fetch não são chamados.
const assert = require('node:assert/strict');
const test = require('node:test');
const path = require('node:path');
const M = path.join(__dirname, '..', 'node_modules') + '/';
const { normalizeObjectSchema } = require(M + '@modelcontextprotocol/sdk/dist/cjs/server/zod-compat.js');
const { toJsonSchemaCompat } = require(M + '@modelcontextprotocol/sdk/dist/cjs/server/zod-json-schema-compat.js');
const Ajv2020 = require(M + 'ajv/dist/2020').default;
const meta = new Ajv2020({ strict: false, validateSchema: false }).getSchema('https://json-schema.org/draft/2020-12/schema');

const ALVO = process.env.R1_MODULE || '../isis-poderes.js';
const tools = {}, metas = {};
// Espião instalado ANTES de carregar o módulo (ele desestrutura execFile na carga): nenhuma execução real é permitida.
const cp = require('node:child_process');
const execOriginal = cp.execFile; let chamadasExec = 0;
cp.execFile = (...a) => { chamadasExec++; const cb = a[a.length - 1]; if (typeof cb === 'function') cb(new Error('execução bloqueada no teste'), '', ''); };
test.after(() => { cp.execFile = execOriginal; });
require(ALVO)({ registerTool: (n, m, f) => { tools[n] = f; metas[n] = m; return { disable() {}, enable() {} }; } });

const json = (n) => toJsonSchemaCompat(normalizeObjectSchema(metas[n].inputSchema), { strictUnions: true, pipeStrategy: 'input' });
function tuplas(s, p, out) {
  if (!s || typeof s !== 'object') return out;
  if (Array.isArray(s.items)) out.push(p);
  if (s.properties) for (const [k, v] of Object.entries(s.properties)) tuplas(v, p + '.' + k, out);
  if (s.items && !Array.isArray(s.items)) tuplas(s.items, p + '[]', out);
  for (const k of ['anyOf', 'oneOf', 'allOf']) if (Array.isArray(s[k])) s[k].forEach((x, i) => tuplas(x, p + '.' + k + i, out));
  return out;
}

test('catálogo isis-poderes: todo inputSchema é JSON Schema 2020-12 válido e sem tupla', () => {
  const nomes = Object.keys(metas);
  assert.ok(nomes.length >= 15, 'módulo carregou poucas ferramentas: ' + nomes.length);
  const ruins = [];
  for (const n of nomes) {
    if (!metas[n].inputSchema) continue;
    const s = { ...json(n) }; delete s.$schema;
    if (!meta(s)) ruins.push(n + ' meta2020: ' + JSON.stringify(meta.errors.slice(0, 2).map((e) => e.instancePath + ' ' + e.message)));
    const t = tuplas(s, n, []); if (t.length) ruins.push(n + ' tupla em ' + t.join(','));
  }
  assert.deepEqual(ruins, []);
});

test('agenda: assinatura continua exigindo exatamente 4 strings (contrato preservado)', () => {
  for (const [ferr, campo] of [['agenda_criar_evento', 'vizinhos_aprovados'], ['agenda_editar_evento', 'vizinhos_aprovados'], ['agenda_editar_evento', 'assinatura_original']]) {
    const sh = metas[ferr].inputSchema[campo];
    const v = (assinatura) => campo === 'assinatura_original' ? sh.safeParse(assinatura).success
      : sh.safeParse([{ id: 'evt1', assinatura, transicao_interna_confirmada: true }]).success;
    assert.equal(v(['a', 'b', 'c', 'd']), true, ferr + '.' + campo + ' 4 strings');
    assert.equal(v(['a', 'b', 'c']), false, ferr + '.' + campo + ' 3 itens');
    assert.equal(v(['a', 'b', 'c', 'd', 'e']), false, ferr + '.' + campo + ' 5 itens');
    assert.equal(v(['a', 'b', 'c', 4]), false, ferr + '.' + campo + ' item não string');
    assert.equal(v('abcd'), false, ferr + '.' + campo + ' não lista');
  }
  const s = json('agenda_editar_evento').properties.assinatura_original;
  assert.deepEqual({ type: s.type, items: s.items, minItems: s.minItems, maxItems: s.maxItems }, { type: 'array', items: { type: 'string' }, minItems: 4, maxItems: 4 });
});

test('R1 mídia: aprovacao_id exposto nas duas versões, opcional no schema e com regex de 32 hex', () => {
  for (const n of ['enviar_arquivo_whatsapp', 'enviar_arquivo_whatsapp_v2']) {
    const s = json(n);
    assert.deepEqual(s.properties.aprovacao_id, { description: 'ID da prévia R1 nativa, obrigatório na confirmação.', type: 'string', pattern: '^[a-f0-9]{32}$' }, n);
    assert.deepEqual(s.required, ['destino', 'legenda', 'confirmado'], n);
    assert.deepEqual(metas[n]._meta, { 'openai/fileParams': ['arquivo'] }, n);
    assert.equal(tools[n], tools.enviar_arquivo_whatsapp, n + ' usa o mesmo executor');
  }
});

test('R1 mídia: confirmação sem ID segue bloqueada antes de baixar arquivo ou chamar o executor, com diagnóstico', async () => {
  const antes = chamadasExec;
  const f0 = global.fetch; let baixou = 0;
  global.fetch = async () => { baixou++; throw new Error('não deveria baixar'); };
  try {
    for (const aprovacao_id of [undefined, '', 'x'.repeat(32), 'A'.repeat(32)]) {
      const r = await tools.enviar_arquivo_whatsapp({ destino: '55XXXXXXXXXXX', legenda: 'Legenda de teste.', task_id: 1, attachment_id: 2, confirmado: true, aprovacao_id });
      assert.equal(r.isError, true);
      const d = JSON.parse(r.content[0].text);
      assert.equal(d.codigo, 'R1_PREVIA_NATIVA'); assert.equal(d.enviado, false); assert.match(d.diagnostico, /catálogo antigo/);
    }
    assert.equal(chamadasExec - antes, 0); assert.equal(baixou, 0);
  } finally { global.fetch = f0; }
});
