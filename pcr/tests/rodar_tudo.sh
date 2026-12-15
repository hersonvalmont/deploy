#!/usr/bin/env bash
# PCR-V1.0: reproduz todas as evidências do laboratório (sem rede, sem envio, só pastas temporárias). Rodar da raiz do repositório.
set -u
cd "$(dirname "$0")/../.."
E=pcr/evidencias; mkdir -p "$E"
st=0
node pcr/tests/referencia_baseline.mjs            > "$E/01_referencia_6_testes_baseline.txt" 2>&1 || st=1
node pcr/tests/referencia_baseline.mjs lab        > "$E/01b_referencia_6_testes_lab.txt" 2>&1 || st=1
node pcr/tests/indisponivel_teste_original.mjs    > "$E/02_regressao_indisponivel_teste_original_no_lab.txt" 2>&1 || st=1
node pcr/tests/test_pcr_v1.mjs                    > "$E/03_suite_pcr_js.txt" 2>&1 || st=1
python3 -I pcr/tests/test_pcr_fechamento.py       > "$E/04_suite_fechamento.txt" 2>&1 || st=1
python3 -I pcr/tests/test_aplicador.py            > "$E/05_suite_aplicador.txt" 2>&1 || st=1
for f in "$E"/0*.txt; do echo "== $f"; tail -n 2 "$f"; done
exit $st
