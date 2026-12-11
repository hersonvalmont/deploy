#!/usr/bin/env python3
"""Roteia o Pushover de isis_delegacao_checkpoints por AC.enviar (antes: AC._post direto), preservando as garantias do módulo:
prioridade 2, retry 300, expire 1800, som, URL de ação, recibo próprio (check/cancel/Telegram de contingência do módulo), mesmo retorno (ok, receipt) e mesmos motivos de falha.
Para não duplicar a contingência, o recibo é retirado dos pendentes do AC (o módulo continua dono do acompanhamento e do fallback).
Uso: aplicar_checkpoints_ac.py ARQUIVO [--reverter]   (backup .bak-atencao-ckpt; aborta sem alterar se a âncora não ocorrer exatamente uma vez)"""
import shutil, sys
ANCORA = '''        r=AC._post("messages.json",{"token":AC.token(c,APP),"user":c["user_key"],"title":title[:250],"message":body[:1000],"priority":2,"retry":300,"expire":1800,"sound":c.get("som","persistent"),"url":URL,"url_title":"Atualizar ou confirmar disponibilidade"})
        return (True,r["receipt"]) if r.get("status")==1 and r.get("receipt") else (False,"pushover_recusou")'''
NOVO = '''        ok,info=AC.enviar(title[:250],body[:1000],"delegacao-checkpoint",url=URL,prioridade=2,url_titulo="Atualizar ou confirmar disponibilidade",retry=300,expire=1800,app=APP)   # ATENCAO-V1.3: via AC (classificação/observação/dedup)
        if ok and info:
            try:
                pend=AC._ler(AC.PEND,{});pend.pop(info,None);AC._gravar(AC.PEND,pend)       # o módulo é dono do recibo e do fallback: sem contingência duplicada do AC
            except Exception:pass
            return True,info
        return False,(info if isinstance(info,str) and info in ("incerto_nao_repetido","em_envio_concorrente") else "pushover_recusou")'''
def main():
    alvo = sys.argv[1]; bak = alvo + ".bak-atencao-ckpt"
    if "--reverter" in sys.argv: shutil.copy2(bak, alvo); print("revertido"); return 0
    s = open(alvo).read()
    if "ATENCAO-V1.3" in s: print("já aplicado"); return 0
    if s.count(ANCORA) != 1: print("ABORTADO: âncora não ocorre exatamente uma vez"); return 2
    shutil.copy2(alvo, bak); open(alvo, "w").write(s.replace(ANCORA, NOVO)); print("aplicado"); return 0
if __name__ == "__main__": sys.exit(main())
