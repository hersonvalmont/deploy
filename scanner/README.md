# Scanner de páginas

Web app para fotografar páginas em sequência no celular, recortar e limpar cada folha e exportar tudo em um PDF.
Sem dependências e sem servidor: as fotos são processadas e guardadas só no aparelho.

- `index.html`: o app inteiro (detecção da folha, perspectiva, filtros, PDF)
- `manifest.webmanifest`, `sw.js`, ícones: instalação na tela inicial e uso sem internet
Cada foto passa por uma prévia (OK ou Descartar). Com **Auto** ligado, a câmera ao vivo dispara sozinha quando a folha fica parada, com os quatro cantos à vista, por cerca de 1 segundo.

- `teste.js`: teste de ponta a ponta com fotos sintéticas (`node scanner/teste.js`, requer Playwright e `pdfinfo`/`pdftoppm`)

## Publicar

Sirva esta pasta em um endereço **HTTPS** (a câmera ao vivo do navegador exige). Sem câmera ao vivo, o app usa a câmera do próprio aparelho, uma foto por toque.

No ar em https://links.valmontschneider.com/scanner/ (VPS, pasta `/var/www/links/scanner`, sem mudança no nginx).
Atualizar: copiar `index.html`, `manifest.webmanifest`, `sw.js` e os ícones para essa pasta. Reverter: remover a pasta.

## Limites

- A folha precisa contrastar com a mesa; se as bordas não forem achadas, ajuste em Recortar.
- Páginas curvas (livro aberto) não são planificadas.
- O PDF é de imagem, sem reconhecimento de texto (OCR).
