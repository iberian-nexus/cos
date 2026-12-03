#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""autorizar_cuenta.py — autoriza UNA cuenta de Gmail para el CoS. 25/09/2026.

Se ejecuta a mano, en la Terminal del Mac, NUNCA desde el pipeline:

    cd "$HOME/Library/CloudStorage/GoogleDrive-benjamin@iberian-nexus.com/Meine Ablage/AI-CoS/scripts"
    ~/.aicos/venv/bin/python autorizar_cuenta.py nex

Abre el navegador, eliges la cuenta, aceptas leer + redactar borradores
(nunca enviar: S1) y deja el token en ~/.aicos/tokens/<cuenta>.json.
Despues hace una lectura de prueba para confirmar que funciona.
"""
import sys
from config import load_config
import mail_digest

def main():
    if len(sys.argv) != 2:
        sys.exit("uso: autorizar_cuenta.py <cuenta>   (p.ej. nex)")
    key = sys.argv[1]
    cfg = load_config()
    acct = cfg["mail_accounts"].get(key)
    if not acct:
        sys.exit("la cuenta '%s' no esta en config.json -> mail_accounts" % key)
    print("Cuenta: %s (%s)" % (key, acct["email"]))
    print("Se abre el navegador. ELIGE %s, no otra." % acct["email"])
    svc = mail_digest.get_service(key, acct["email"], interactivo=True)
    perfil = svc.users().getProfile(userId="me").execute()
    real = perfil.get("emailAddress", "")
    if real.lower() != acct["email"].lower():
        import os
        os.rename(mail_digest.os.path.join(mail_digest.TOKENS_DIR, key + ".json"),
                  mail_digest.os.path.join(mail_digest.TOKENS_DIR, key + ".json.CUENTA_EQUIVOCADA"))
        sys.exit("OJO: has autorizado %s, no %s. Token apartado; repite eligiendo la buena." % (real, acct["email"]))
    print("OK: token guardado para %s. Mensajes en el buzon: %s" % (real, perfil.get("messagesTotal")))
    print("El pipeline la recoge en la siguiente pasada (maximo 30 min).")

if __name__ == "__main__":
    main()
