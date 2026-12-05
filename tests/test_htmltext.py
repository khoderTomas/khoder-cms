# -*- coding: utf-8 -*-
"""Rekonstrukce bloku z prohlížeče: pevný prvek (číslo z dat, ikona, obrázek) jde smazat i zdvojit,
editor úpravu neodmítne. Odmítne jen nebezpečný odkaz a vložený komentář (značky slotů buildu)."""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import adapter as AD    # noqa: E402
import blocks as B      # noqa: E402
import htmltext as H    # noqa: E402


class _Rules(AD.Rules):
    atom_attrs = frozenset({"data-cs"})


SRC = '<html><body><main><h1>Až o <span data-cs="trzby">44 %</span> vyšší tržby díky nové šabloně.</h1></main></body></html>'


class AtomTest(unittest.TestCase):
    def setUp(self):
        prev = AD.RULES
        AD.install(_Rules())
        self.addCleanup(AD.install, prev)
        self.block = next(b for b in B.blocks(SRC) if b.node.tag == "h1")
        ann = B.annotate(SRC)
        self.inner = next(b for b in B.blocks(ann) if b.n == self.block.n).inner(ann)

    def atom(self):
        a = self.inner.index("<span")
        return self.inner[a:self.inner.index("</span>") + len("</span>")]

    def test_deleted_atom_disappears_from_source(self):
        after = self.inner.replace(self.atom() + " ", "").replace("Až o", "Vyšší tržby", 1).replace(" vyšší tržby", "", 1)
        new = H.reconstruct(SRC, self.block, after)
        self.assertNotIn("data-cs", new)
        self.assertNotIn("44", new)
        self.assertTrue(H.norm(new).startswith("Vyšší tržby díky nové šabloně."), new)

    def test_duplicated_atom_is_written_twice(self):
        after = self.inner.replace("šabloně.", "šabloně, " + self.atom() + ".")
        new = H.reconstruct(SRC, self.block, after)
        self.assertEqual(new.count('<span data-cs="trzby">44 %</span>'), 2, new)

    def test_unsafe_link_is_still_refused(self):
        after = self.inner.replace("šabloně", '<a href="javascript:alert(1)">šabloně</a>')
        with self.assertRaises(H.EditError) as cm:
            H.reconstruct(SRC, self.block, after)
        self.assertEqual(cm.exception.code, "link")


if __name__ == "__main__":
    unittest.main()
