# -*- coding: utf-8 -*-
"""Dočasná zkouška INSTALACE.md § 6 v čistém Debianu a Ubuntu (kontejner v CI, běží jako root): pustí příkazy z návodu
a přes PHP-FPM, Caddy a nginx z distribuce projede zkoušky prodeje. Před sloučením se maže."""
import os
import re
import shutil
import socket
import subprocess
import sys
import textwrap
import threading
import time
import unittest
from pathlib import Path

CMS = Path("/home/cms/web/cms")
sys.path[:0] = [str(Path(__file__).resolve().parent), str(Path(__file__).resolve().parents[1])]
os.environ["PYTHONDONTWRITEBYTECODE"] = "1"
import shop_world as SW  # noqa: E402

Base = SW.World                                  # suite() podstrčí zkouškám World odsud

WWW, CONF, VAR = Path("/var/www/mojedilna"), Path("/var/www/mojedilna.prodej.php"), Path("/var/lib/prodej")
GUIDE = (Path(__file__).resolve().parents[1] / "INSTALACE.md").read_text(encoding="utf-8")
FAILS = []


def sh(cmd, **kw):
    print("$", cmd.strip().replace("\n", "\n  "), flush=True)
    r = subprocess.run(["bash", "-euo", "pipefail", "-c", cmd], capture_output=True, text=True, **kw)
    out = (r.stdout + r.stderr).strip()
    print(textwrap.indent("\n".join(out.splitlines()[-12:]), "    "), flush=True)
    if r.returncode:
        raise SystemExit("příkaz skončil %d" % r.returncode)
    return r.stdout


def ok(what, cond, detail=""):
    print("%s %s %s" % ("OK   " if cond else "CHYBA", what, detail), flush=True)
    if not cond:
        FAILS.append(what)


def section(title):
    a = GUIDE.index("\n## " + title)
    return GUIDE[a:GUIDE.find("\n## ", a + 4)]


def blocks(text):
    return [(m.group(2), textwrap.dedent(m.group(3))) for m in re.finditer(r"^( *)```(\w*)\n(.*?)^\1```$", text, re.S | re.M)]


def guide(title, start):
    """Blok příkazů z oddílu, který začíná řádkem start."""
    found = [b for _, b in blocks(section(title)) if b.startswith(start)]
    assert len(found) == 1, (title, start, len(found))
    return found[0]


SYSTEMCTL = """#!/bin/bash
# v kontejneru není systemd: PHP-FPM a Caddy se pouští přímo
case "$1 $2" in
  "restart php"*) v=${2#php}; v=${v%-fpm}; pkill -x "php-fpm$v" || true; sleep 0.5; mkdir -p /run/php; "php-fpm$v" --daemonize;;
  *) echo "systemctl $*";;
esac
"""


class World(Base):
    """Svět, ve kterém PHP běží pod php-fpm jako uživatel prodej a web servíruje Caddy nebo nginx podle návodu."""
    kind = "caddy"
    wait = 0                                      # s poolem z balíčku si opcache změny nastavení všimne do 3 sekund

    db_path = property(lambda self: VAR / "objednavky.sqlite", lambda self, v: None)
    www = property(lambda self: WWW, lambda self, v: None)

    @property
    def config_path(self):
        return CONF

    def deploy(self):
        self.dir.chmod(0o755)
        sh("rm -rf /var/www/mojedilna/*")             # kusy, které přidal předchozí svět
        super().deploy()
        sh("chown -R web:web /var/www/mojedilna && chmod -R u=rwX,go=rX /var/www/mojedilna")
        if not (self.dir / "php.log").is_symlink():
            (self.dir / "php.log").symlink_to(VAR / "php.log")

    def write_config(self, **change):
        super().write_config(**change)
        shutil.chown(CONF, "root", "prodej")
        CONF.chmod(0o640)
        time.sleep(self.wait)

    def serve(self, port):
        shutil.chown(VAR / "php.log", "prodej", "prodej")
        user = "caddy" if self.kind == "caddy" else None
        if self.kind == "caddy":
            s = (CMS / "install/Caddyfile").read_text(encoding="utf-8")
            s = re.sub(r"^\t#(@|php_|error)", r"\t\1", s, flags=re.M)
            assert s.count("\n\t@prodej path") == 1 and "\n\tphp_fastcgi @prodej" in s and "\n\terror @prodej_ne 404" in s
            Path("/etc/caddy/Caddyfile").write_text(s, encoding="utf-8")
            a = s.index("www.mojedilna.cz {")
            s = s[a:s.index("\n}\n", a) + 3].replace("www.mojedilna.cz {", "http://127.0.0.1:%d {" % port, 1)
            Path("/etc/caddy/zkouska").write_text("{\n\tadmin off\n\tauto_https off\n}\n" + s, encoding="utf-8")
            cmd = ["caddy", "run", "--config", "/etc/caddy/zkouska", "--adapter", "caddyfile"]
        else:
            block = [b for lang, b in blocks(section("6. Prodej")) if lang == "nginx"]
            m = re.search(r"Web pak `(root [^`]*)`, `(try_files [^`]*)` a `(error_page [^`]*)`", GUIDE)
            assert len(block) == 1 and m, "nginx v návodu"
            Path("/etc/nginx/sites-enabled/default").unlink(missing_ok=True)
            Path("/etc/nginx/sites-enabled/mojedilna").write_text(
                "server {\n listen 127.0.0.1:%d;\n %s\n %s\n location / { %s }\n%s}\n" % (port, m[1], m[3], m[2], block[0]), encoding="utf-8")
            sh("nginx -t")
            cmd = ["nginx", "-g", "daemon off;"]
        out = open("/tmp/%s.log" % self.kind, "wb")
        proc = subprocess.Popen(cmd, stdout=out, stderr=out, user=user, env=dict(os.environ, HOME="/var/lib/caddy"))
        for _ in range(200):
            try:
                socket.create_connection(("127.0.0.1", port), 0.2).close()
                return proc
            except OSError:
                time.sleep(0.05)
        raise SystemExit(Path("/tmp/%s.log" % self.kind).read_text(encoding="utf-8", errors="replace")[-3000:])

    def twin(self):
        import copy
        w, port = copy.copy(self), SW.free_port()
        # pod stejným uživatelem jako PHP-FPM: rootovi by evidence na chvíli patřila a FPM by do ní nezapsal
        cmd = ["php", "-d", "opcache.revalidate_freq=0", "-S", "127.0.0.1:%d" % port, "-t", str(self.www), "/tmp/router.php"]
        shutil.copyfile(CMS / "tests/shop_router.php", "/tmp/router.php")
        os.chmod("/tmp/router.php", 0o644)
        w.url, w.proc = "http://127.0.0.1:%d" % port, subprocess.Popen(cmd, stdout=self.log, stderr=self.log, user="prodej", group="prodej")
        time.sleep(0.5)
        return w

    def reset(self):
        self.tick()
        for f in VAR.glob("objednavky.sqlite*"):
            f.unlink(missing_ok=True)              # -wal a -shm maže PHP samo, když evidenci zavírá
        self.stripe.reset()
        self.packeta.reset()
        self.smtp.reset()
        self.write_config()
        self.seen = (VAR / "php.log").stat().st_size

    def close(self):
        super().close()
        subprocess.run(["pkill", "-x", self.kind])
        for f in VAR.glob("objednavky.sqlite*"):
            f.unlink(missing_ok=True)


def pool(owner, children):
    """prodej.conf z balíčku, pro nginx s úpravou z návodu. Jeden proces, když zkoušky čekají na konec práce po odpovědi."""
    v = sh("php -r 'echo PHP_MAJOR_VERSION, \".\", PHP_MINOR_VERSION;'").strip()
    s = (CMS / "install/php-prodej.conf").read_text(encoding="utf-8")
    s = re.sub(r"^listen\.(owner|group) = caddy$", r"listen.\1 = " + owner, s, flags=re.M)
    if children:
        s, n = re.subn(r"^pm\.max_children = \d+$", "pm.max_children = %d" % children, s, flags=re.M)
        assert n == 1
        s += "php_admin_value[opcache.revalidate_freq] = 0\n"
    World.wait = 0 if children else 3.2
    Path("/etc/php/%s/fpm/pool.d/prodej.conf" % v).write_text(s, encoding="utf-8")
    sh("sudo systemctl restart php%s-fpm" % v)


def first_run():
    """Kroky 1, 3 a 7 návodu tak, jak stojí, s nastavením z balíčku."""
    sh("printf 'APT::Get::Assume-Yes \"true\";\\n' > /etc/apt/apt.conf.d/90ano")
    Path("/usr/local/bin/systemctl").write_text(SYSTEMCTL)
    Path("/usr/local/bin/systemctl").chmod(0o755)
    sh(guide("1. Uživatelé a složka webu", "sudo useradd"))
    CMS.parent.mkdir(parents=True)
    shutil.copytree(Path(__file__).resolve().parents[1], CMS, ignore=shutil.ignore_patterns(".git", "__pycache__"))
    sh("chown -R cms:cms /home/cms/web && chmod 700 /home/cms")
    sh(guide("6. Prodej", "sudo apt install"))
    sh("php -v; php -m | grep -E 'pdo_sqlite|curl|mbstring|dom|SimpleXML|openssl'; ls -l /run/php /etc/php/*/fpm/pool.d")
    sh("cp -r /home/cms/web/cms/example/www/. /var/www/mojedilna/ && chown -R web:web /var/www/mojedilna")
    sh(guide("6. Prodej", "sudo install -o root").replace("sudo nano", "sudo cat"))
    r = sh("sudo -u prodej php /var/www/mojedilna/prodej/uklid.php")
    ok("úklid s nastavením z balíčku", '"errors":null' in r, r.strip())
    sh("ls -la /var/lib/prodej; stat -c '%U %a %n' /var/www/mojedilna.prodej.php")
    sh("chmod 600 /var/www/mojedilna.prodej.php")
    r = sh("sudo -u prodej php /var/www/mojedilna/prodej/uklid.php 2>&1")
    ok("nečitelné nastavení řekne proč", "Chybí nastavení prodeje /var/www/mojedilna.prodej.php" in r, r.strip()[-200:])
    sh("rm -f /var/lib/prodej/objednavky.sqlite*")


def suite(kind):
    World.kind = kind
    SW.World = World
    pool("caddy" if kind == "caddy" else "www-data", 1)
    sys.modules.pop("test_shop", None)
    import test_shop
    names = ("PurchaseTest", "ShipmentTest", "MailTest", "WithdrawalTest", "AdminTest", "VatPayerTest", "EditorTest")
    s = unittest.TestSuite(unittest.defaultTestLoader.loadTestsFromTestCase(getattr(test_shop, n)) for n in names)
    r = unittest.TextTestRunner(verbosity=1, stream=sys.stdout).run(s)
    ok("zkoušky prodeje přes " + kind, r.wasSuccessful(), "%d zkoušek" % r.testsRun)


def shipped(kind):
    """S poolem tak, jak je v balíčku: stránky, souběh, práce po odpovědi, log chyb, cron a záloha."""
    pool("caddy" if kind == "caddy" else "www-data", None)
    if kind == "caddy":
        World.kind = kind
    w = World()
    try:
        for path, want in (("/", 200), ("/kusy/orechova-policka", 200), ("/objednavka", 200), ("/neni", 404), ("/prodej/prodej.js", 200),
                           ("/prodej/web.php", 404), ("/prodej/lib/Shop.php", 404), ("/prodej/api.php?a=product&code=orechova-policka", 200)):
            st, ct, body = w.http("GET", path)
            ok("%s %s" % (kind, path), st == want and b"<?php" not in body, "%s %s" % (st, ct))
        cmd = re.search(r"`(curl -s -o /dev/null [^`]*)`", section("6. Prodej"))[1].replace("https://www.mojedilna.cz", w.url)
        ok(kind + " curl z návodu", sh(cmd).strip() == "404")
        out, start = [], threading.Barrier(6)

        def buy(i):
            start.wait()
            out.append(w.order(email="z%d@example.com" % i).status)
        ts = [threading.Thread(target=buy, args=(i,)) for i in range(6)]
        [t.start() for t in ts]
        [t.join() for t in ts]
        ok(kind + " šest zákazníků najednou, koupí jeden", sorted(out) == [201] + [409] * 5, out)
        slow = socket.create_server(("127.0.0.1", 0))          # pošta, která přijme spojení a mlčí
        w.write_config(mail=dict(w.config["mail"], port=slow.getsockname()[1]))
        t = time.time()
        st = w.stripe.pay(w.stripe.last())
        t = time.time() - t
        ok(kind + " oznámení brány nečeká na poštu", st == 200 and t < 1.5, "%s za %.2f s" % (st, t))
        time.sleep(0.5)
        jobs = {j["kind"]: j["status"] for j in w.db("SELECT * FROM jobs")}
        ok(kind + " e-maily se posílají po odpovědi", "running" in jobs.values(), jobs)
        slow.close()
        w.write_config(database="")
        w.http("GET", "/prodej/uklid.php")
        time.sleep(1)
        log = (VAR / "php.log").read_text(encoding="utf-8", errors="replace")
        ok(kind + " chyba po odpovědi je v logu z poolu", "Nastavení database musí být" in log, log[-300:])
        w.write_config()
        if kind == "caddy":
            rest(w)
    finally:
        w.close()


def rest(w):
    sh("cd /tmp && XDG_DATA_HOME=/tmp/c caddy validate --config /etc/caddy/Caddyfile --adapter caddyfile 2>&1 | tail -3")
    line = re.search(r"echo '(\*/5[^']*)' \| (sudo tee \S+)", guide("6. Prodej", "sudo -u prodej php"))
    sh("echo '%s' | %s" % (line[1].replace("*/5", "*", 1), line[2]))
    sh("sed -i 's/^session.*pam_loginuid.so/#&/' /etc/pam.d/cron; pkill -x cron || true; cron")
    w.db("UPDATE timers SET time = 0")
    seen = 0
    for _ in range(80):
        time.sleep(1)
        seen = max([r["time"] for r in w.db("SELECT time FROM timers")] or [0])
        if seen:
            break
    ok("cron z návodu pustil úklid", seen > 0, seen)
    cmd = re.search(r"`(sudo -u prodej sqlite3 [^`]*)`", GUIDE)[1]
    sh(cmd)
    sh(cmd)
    r = sh("sqlite3 /var/lib/prodej/zaloha.sqlite 'SELECT count(*) FROM orders'; rm /var/lib/prodej/zaloha.sqlite")
    ok("záloha evidence", int(r) > 0, r.strip())


if __name__ == "__main__":
    first_run()
    for kind in ("caddy", "nginx"):
        suite(kind)
        shipped(kind)
    print("\nCHYBY: %s" % FAILS if FAILS else "\nNÁVOD V POŘÁDKU")
    sys.exit(bool(FAILS))
