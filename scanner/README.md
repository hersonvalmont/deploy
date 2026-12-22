# Scanner de páginas

Web app para fotografar páginas em sequência no celular, recortar e limpar cada folha e exportar tudo em um PDF.
Sem servidor: as fotos são processadas e guardadas só no aparelho.

- `index.html`: o app inteiro (detecção da folha, perspectiva, filtros, PDF)
- `manifest.json`, `sw.js`, ícones: instalação na tela inicial e uso sem internet
Cada foto passa por uma prévia (OK ou Descartar). Com **Auto** ligado, a câmera ao vivo dispara sozinha quando a folha fica parada, com os quatro cantos à vista, por cerca de 1 segundo.

- `baixar-ocr.sh`: baixa para `ocr/` o leitor de texto que sugere o título do PDF (Tesseract, motor clássico, sem IA). Sem ele, o nome sai como Documento
- `teste-titulo.js`: teste do título sugerido
- `teste.js`: teste de ponta a ponta com fotos sintéticas (`node scanner/teste.js`, requer Playwright e `pdfinfo`/`pdftoppm`)

## Publicar

Sirva esta pasta em um endereço **HTTPS** (a câmera ao vivo do navegador exige). Sem câmera ao vivo, o app usa a câmera do próprio aparelho, uma foto por toque.

No ar em https://links.valmontschneider.com/scanner/ (VPS, pasta `/var/www/links/scanner`, sem mudança no nginx).
Atualizar: copiar `index.html`, `manifest.json`, `sw.js` e os ícones para essa pasta e rodar `sh baixar-ocr.sh /var/www/links/scanner` uma vez. Reverter: remover a pasta.

A detecção da folha usa brilho e cor (papel colorido em mesa clara). O P&B mantém meio-tom na borda do traço, para letra pequena não entupir. `Salvar imagem` grava a página em JPG (no iPhone, pela tela de compartilhar).

## Limites

- A folha precisa contrastar com a mesa; se as bordas não forem achadas, ajuste em Recortar.
- Páginas curvas (livro aberto) não são planificadas.
- O PDF é de imagem, sem texto pesquisável. A leitura serve só para sugerir o título, e só de letra impressa.
