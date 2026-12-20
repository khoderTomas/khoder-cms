# -*- coding: utf-8 -*-
"""Chyba požadavku: zpráva pro uživatele, strojový kód, HTTP status a podrobnosti.
Bez závislostí, ať ji může použít i hostitel editoru pro vlastní stránky."""


def for_admin(msg, tech):
    """Zpráva pro toho, kdo web upravuje, a na dalším řádku technická podrobnost pro správce webu."""
    return "%s\nPro správce webu: %s" % (msg, tech)


class Fail(Exception):
    def __init__(self, msg, code="error", status=400, details=None):
        super().__init__(msg)
        self.msg, self.code, self.status, self.details = msg, code, status, details or []
