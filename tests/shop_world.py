# -*- coding: utf-8 -*-
"""Zkušební svět prodeje, poptávek a měření: kopie webu na php -S, falešný Stripe, Zásilkovna, GA4 a poštovní server.

Zkouší se skutečná PHP část (shop/, inquiries/, measurement/), jen protistrany jsou falešné. Falešný Stripe umí i stránku
platby, takže jde v prohlížeči projít nákup až po přehled objednávek v editoru a poptávka od formuláře po její vyřízení:

  python tests/shop_world.py [--port 8080]          ukázkový web s editorem, vypíše adresy, konec Ctrl+C
  python cms/tests/shop_world.py --root .           totéž nad webem v aktuální složce (jeho kopií)
"""
import argparse
import base64
import copy
import email
import email.policy
import hashlib
import hmac
import html
import json
import os
import re
import shutil
import socket
import socketserver
import sqlite3
import subprocess
import sys
import tempfile
import threading
import time
import tomllib
import urllib.error
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

CMS = Path(__file__).resolve().parents[1]
EXAMPLE = CMS / "example"
SECRET = "zkusebni-podpis"
KEY, LIVE = "klic_test_zkouska", "klic_ostry_zkouska"      # _test_ v klíči = zkušební režim
TOKEN = "zkusebni-token-prodeje-0123456789abcdef"
MODULES = {"shop": ("prodej", "Prodej"), "inquiries": ("poptavky", "Poptavky"),
           "measurement": ("mereni", "Mereni")}                # soubor nastavení a jméno v hlavičkách
TIMES = {"orders": "creationTime changeTime paidTime", "payments": "until checked creationTime changeTime",
         "shipments": "creationTime changeTime", "history": "creationTime", "claims": "until",
         "withdrawals": "creationTime closedTime", "jobs": "next", "notifications": "creationTime", "attempts": "time",
         "timers": "time", "terms": "creationTime",
         "inquiries": "creationTime changeTime closedTime"}     # časy v evidenci (shop/lib/Store.php, inquiries/lib/Store.php)
MTIMES = {"consents": "time saved", "texts": "time", "conversions": "time counted seen revoked", "jobs": "time next sent",
          "timers": "time"}                                     # časy v evidenci měření (measurement/lib/Store.php)
BRANCH_EXTERNAL = {"branchId": "B-1234", "name": "Balíkovna Praha 2", "place": "Balíkovna", "street": "Dlouhá 1", "city": "Praha",
                   "zipCode": "12000", "countryCode": "CZ", "carrierId": 106}     # místo cizího dopravce
PDF = (b"%PDF-1.4\n1 0 obj<</Type/Catalog/Pages 2 0 R>>endobj\n2 0 obj<</Type/Pages/Kids[3 0 R]/Count 1>>endobj\n"
       b"3 0 obj<</Type/Page/Parent 2 0 R/MediaBox[0 0 298 420]>>endobj\ntrailer<</Root 1 0 R>>\n%%EOF\n")


def editor_call(url, path, data=None):
    """Požadavek na server editoru jako z jeho stránky: (status, JSON, PDF jako bajty, jinak text)."""
    req = urllib.request.Request(url + path, headers={"X-KE": "1", "Origin": url}, data=None if data is None else json.dumps(data).encode("utf-8"))
    try:
        with urllib.request.urlopen(req, timeout=60) as r:
            raw, st, ct = r.read(), r.status, r.headers.get_content_type()
    except urllib.error.HTTPError as e:
        with e:
            raw, st, ct = e.read(), e.code, e.headers.get_content_type()
    return st, json.loads(raw) if ct == "application/json" else raw if ct == "application/pdf" else raw.decode("utf-8")


def php():
    """Cesta k PHP 8.3+ s pdo_sqlite a curl, nebo None."""
    exe = os.environ.get("CMS_TEST_PHP") or shutil.which("php")
    if not exe:
        return None
    r = subprocess.run([exe, "-r", "echo PHP_VERSION_ID, ' ', (int)(extension_loaded('pdo_sqlite') && extension_loaded('curl')"
                        " && extension_loaded('mbstring') && extension_loaded('dom') && extension_loaded('simplexml'));"],
                       capture_output=True, text=True)
    v = r.stdout.split()
    return exe if len(v) == 2 and int(v[0]) >= 80300 and v[1] == "1" else None


def free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


class Fake:
    """HTTP server v pozadí; handler dostane (metoda, cesta, dotaz, hlavičky, tělo) a vrátí (stav, typ, tělo, hlavičky)."""

    def __init__(self):
        me = self

        class H(BaseHTTPRequestHandler):
            def do(self):
                u = urllib.parse.urlsplit(self.path)
                body = self.rfile.read(int(self.headers.get("Content-Length") or 0))
                r = me.handle(self.command, u.path, dict(urllib.parse.parse_qsl(u.query)), self.headers, body)
                if r is None:                       # spojení spadne bez odpovědi
                    self.close_connection = True
                    self.connection.close()
                    return
                status, ct, out, extra = (r + ({},))[:4]
                self.send_response(status)
                self.send_header("Content-Type", ct)
                self.send_header("Content-Length", str(len(out)))
                for k, v in extra.items():
                    self.send_header(k, v)
                self.end_headers()
                self.wfile.write(out)
            do_GET = do_POST = do

            def log_message(self, *a):
                pass
        self.server = ThreadingHTTPServer(("127.0.0.1", 0), H)
        self.server.daemon_threads = True
        self.url = "http://127.0.0.1:%d" % self.server.server_address[1]
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def close(self):
        self.server.shutdown()
        self.server.server_close()


def js(status, data):
    return status, "application/json", json.dumps(data).encode("utf-8")


class FakeStripe(Fake):
    def __init__(self):
        self.key = KEY
        self.webhook = None                         # adresa oznameni.php
        self.reset()
        super().__init__()

    def reset(self):
        self.sessions, self.keys, self.requests, self.events, self.down = {}, {}, [], 0, False

    def handle(self, method, path, query, headers, body):
        if path.startswith("/pay/"):
            return self.page(method, path[5:])
        self.requests.append((method, path, body.decode("utf-8")))
        if self.down:
            return js(500, {"error": {"message": "výpadek"}})
        if headers.get("Authorization") != "Bearer " + self.key:
            return js(401, {"error": {"message": "Invalid API Key provided"}})
        if not (headers.get("Stripe-Version") or "").startswith("20"):
            return js(400, {"error": {"message": "chybí verze"}})
        parts = path.strip("/").split("/")
        if method == "POST" and parts == ["v1", "checkout", "sessions"]:
            return self.create(dict(urllib.parse.parse_qsl(body.decode("utf-8"))), headers.get("Idempotency-Key"))
        s = self.sessions.get(parts[3]) if len(parts) > 3 else None
        if s is None:
            return js(404, {"error": {"message": "No such checkout.session"}})
        if parts[4:] == ["expire"] and method == "POST":
            if s["status"] != "open":
                return js(400, {"error": {"message": "Only Checkout Sessions with a status in [\"open\"] can be expired."}})
            s["status"] = "expired"
        return js(200, s)

    def create(self, p, key):
        if key and key in self.keys:
            return js(200, self.sessions[self.keys[key]])
        total = 0
        i = 0
        while "line_items[%d][quantity]" % i in p:
            total += int(p["line_items[%d][price_data][unit_amount]" % i]) * int(p["line_items[%d][quantity]" % i])
            i += 1
        if "payment_method_types[0]" in p or not 1800 <= int(p["expires_at"]) - time.time() <= 86400:
            return js(400, {"error": {"message": "neplatný požadavek"}})
        sid = "cs_test_%d" % (len(self.sessions) + 1)
        self.sessions[sid] = {
            "id": sid, "object": "checkout.session", "url": "%s/pay/%s" % (self.url, sid), "status": "open",
            "payment_status": "unpaid", "payment_intent": None, "amount_total": total, "currency": p["line_items[0][price_data][currency]"],
            "client_reference_id": p["client_reference_id"], "expires_at": int(p["expires_at"]), "_params": p}
        if key:
            self.keys[key] = sid
        return js(200, self.sessions[sid])

    # ── co udělá zákazník a co po něm pošle Stripe ──
    def last(self):
        return self.sessions["cs_test_%d" % len(self.sessions)]

    def pay(self, s, notify=True):
        s.update(status="complete", payment_status="paid", payment_intent="pi_test_" + s["id"][8:])
        return self.event("checkout.session.completed", s) if notify else None

    def expire(self, s):
        s["status"] = "expired"
        return self.event("checkout.session.expired", s)

    def refund(self, s, amount):
        return self.event("charge.refunded", {"id": "ch_1", "object": "charge", "payment_intent": s["payment_intent"],
                                              "amount": s["amount_total"], "amount_refunded": amount})

    def event(self, kind, obj, eid=None, secret=SECRET, at=None):
        """Pošle podepsané oznámení jako Stripe, vrací HTTP stav."""
        self.events += 1
        body = json.dumps({"id": eid or "evt_%d" % self.events, "object": "event", "type": kind, "data": {"object": obj}})
        t = str(int(at if at is not None else time.time()))
        sig = hmac.new(secret.encode(), (t + "." + body).encode("utf-8"), hashlib.sha256).hexdigest()
        req = urllib.request.Request(self.webhook, data=body.encode("utf-8"), headers={
            "Content-Type": "application/json", "Stripe-Signature": "t=%s,v0=cizi,v1=%s,v1=%s" % (t, "0" * 64, sig)})
        try:
            with urllib.request.urlopen(req, timeout=60) as r:
                return r.status
        except urllib.error.HTTPError as e:
            with e:
                return e.code

    def page(self, method, sid):
        """Stránka platby pro průchod v prohlížeči."""
        s = self.sessions.get(sid)
        if s is None:
            return 404, "text/plain", b"?"
        p = s["_params"]
        if method == "POST":
            threading.Thread(target=self.pay, args=(s,), daemon=True).start()
            return 303, "text/plain", b"", {"Location": p["success_url"]}
        text = ('<!doctype html><html lang="cs"><meta charset="utf-8"><title>Falešný Stripe</title>'
                '<body style="font:16px system-ui;max-width:26em;margin:12vh auto"><h1>Falešný Stripe</h1><p>%s</p>'
                '<form method="post"><button id="zaplatit" style="font:inherit;padding:.8em 1.4em">Zaplatit %s</button></form>'
                '<p><a href="%s">Zpět do obchodu</a></p>' % (
                    html.escape(p["line_items[0][price_data][product_data][name]"]), s["amount_total"] / 100,
                    html.escape(p["cancel_url"])))
        return 200, "text/html; charset=utf-8", text.encode("utf-8")


class FakePacketa(Fake):
    """api/rest v XML a ověření výdejního místa. mode: None, "fault" (odmítne), "drop" (spadne spojení)."""

    def __init__(self):
        self.reset()
        super().__init__()

    def reset(self):
        self.packets, self.cancelled, self.mode, self.valid, self.checked = {}, [], None, True, []

    def handle(self, method, path, query, headers, body):
        if path == "/validate":
            self.checked.append(json.loads(body))
            return js(200, {"isValid": self.valid})
        x = ET.fromstring(body)
        if x.findtext("apiPassword") != "heslo-zasilkovny":
            return self.xml("<status>fault</status><fault>IncorrectApiPasswordFault</fault><string>Incorrect API password.</string>")
        if x.tag == "createPacket":
            a = {e.tag: {y.tag: y.text for y in e} if len(e) else e.text for e in x.find("packetAttributes")}
            if self.mode == "drop":
                self.packets[str(1000000000 + len(self.packets) + 1)] = a
                return None
            if self.mode == "fault":
                return self.xml("<status>fault</status><fault>PacketAttributesFault</fault><string>Packet attributes are not valid.</string>"
                                "<detail><attributes><fault><name>phone</name><fault>Telefon není platný.</fault></fault></attributes></detail>")
            pid = str(1000000000 + len(self.packets) + 1)
            self.packets[pid] = a
            return self.xml("<status>ok</status><result><id>%s</id><barcode>Z%s</barcode><barcodeText>Z %s %s %s</barcodeText></result>"
                            % (pid, pid, pid[:3], pid[3:7], pid[7:]))
        if x.tag == "packetLabelPdf":
            return self.xml("<status>ok</status><result>%s</result>" % base64.b64encode(PDF).decode())
        if x.tag == "cancelPacket":
            self.cancelled.append(x.findtext("packetId"))
            return self.xml("<status>ok</status>")
        return self.xml("<status>fault</status><fault>x</fault><string>neznámá metoda</string>")

    def xml(self, inner):
        return 200, "text/xml", ('<?xml version="1.0" encoding="utf-8"?><response>%s</response>' % inner).encode("utf-8")


class FakeGa4(Fake):
    """Measurement Protocol: jako Google odpoví 204 na všechno, co přijme. down = výpadek, "hang" = spojení spadne."""

    def __init__(self):
        self.reset()
        super().__init__()

    def reset(self):
        self.hits, self.down = [], False

    def handle(self, method, path, query, headers, body):
        if self.down == "hang":
            return None
        if self.down:
            return 503, "text/plain", b""
        self.hits.append(dict(json.loads(body), _query=query))
        return 204, "text/plain", b""

    def events(self, name=None):
        return [e for h in self.hits for e in h["events"] if name in (None, e["name"])]


class FakeSmtp:
    """Poštovní server: zprávy sbírá v messages, příkazy v lines. refuse = {adresa: odpověď na RCPT, prázdná =
    zavěsí}, auth = nabízené přihlášení. S context (ssl.SSLContext) šifruje: od začátku (first), nebo po STARTTLS."""

    def __init__(self, host="127.0.0.1", port=0, context=None, first=False, auth="PLAIN LOGIN"):
        self.reset()
        me = self

        class H(socketserver.StreamRequestHandler):
            def secure(self):
                self.connection = context.wrap_socket(self.connection, server_side=True)
                self.rfile, self.wfile = self.connection.makefile("rb"), self.connection.makefile("wb", 0)

            def handle(self):
                try:
                    self.talk()
                except OSError:                     # klient certifikát odmítl nebo zavěsil
                    pass

            def talk(self):
                def say(t):
                    self.wfile.write((t + "\r\n").encode())

                def hear():
                    me.lines.append(self.rfile.readline().decode("utf-8", "replace").strip())
                    return me.lines[-1]
                safe = context is None
                if first:
                    self.secure()
                    safe = True
                say("220 zkouska ESMTP")
                rcpt = []
                while True:
                    line = hear()
                    up = line.upper()
                    if up.startswith("EHLO"):
                        say("250-zkouska")
                        say("250 AUTH " + auth if safe else "250 STARTTLS")
                    elif up == "STARTTLS":
                        say("220 ted")
                        self.secure()
                        safe = True
                    elif up.startswith("AUTH PLAIN"):
                        ok = base64.b64decode(line[11:]) == b"\0posta\0heslo-posty"
                        say("235 ok" if ok else "535 spatne heslo")
                    elif up == "AUTH LOGIN":
                        got = []
                        for ask in ("Username:", "Password:"):
                            say("334 " + base64.b64encode(ask.encode()).decode())
                            got.append(base64.b64decode(hear()))
                        say("235 ok" if got == [b"posta", b"heslo-posty"] else "535 spatne heslo")
                    elif up.startswith("RCPT TO:"):
                        addr = line[line.index("<") + 1:line.index(">")]
                        if me.refuse.get(addr) == "":
                            return
                        say(me.refuse.get(addr, "250 ok"))
                        if addr not in me.refuse:
                            rcpt.append(addr)
                    elif up == "DATA":
                        say("354 piste")
                        data = b""
                        while not data.endswith(b"\r\n.\r\n"):
                            data += self.rfile.readline()
                        raw = data[:-5].replace(b"\r\n..", b"\r\n.")
                        me.messages += [(a, email.message_from_bytes(raw, policy=email.policy.default)) for a in rcpt]
                        rcpt = []
                        say("250 prijato")
                    elif up == "QUIT" or not line:
                        return
                    else:
                        say("250 ok")

        class S(socketserver.ThreadingTCPServer):
            daemon_threads = True
            allow_reuse_address = True
        self.server = S((host, port), H)
        self.port = self.server.server_address[1]
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def reset(self):
        self.messages, self.lines, self.refuse = [], [], {}

    def to(self, addr):
        return [m for a, m in self.messages if a == addr]

    def close(self):
        self.server.shutdown()
        self.server.server_close()


class Answer:
    """Odpověď PHP části: status, data, error (první errorCode, nebo None), fields {cesta pole: co je s ním} a message."""

    def __init__(self, status, raw):
        body = json.loads(raw)
        errors = body["errors"] or []
        assert set(body) == {"data", "errors", "metadata"} and body["metadata"]["requestId"], body
        self.status, self.data = status, body["data"]
        self.error = errors[0]["errorCode"] if errors else None
        self.message = errors[0]["message"] if errors else None
        self.fields = {e["instance"][len("data."):]: e["message"] for e in errors if e["instance"]}

    def __repr__(self):
        return "%s %s %s %s" % (self.status, self.error, self.fields or self.message or "", json.dumps(self.data, ensure_ascii=False))


class World:
    """module = shop nebo inquiries, čeho se týká evidence, nastavení a volání správy; na webu běží všechny, které má
    v cms.toml. live = ostrý režim (klíč bez _test_, zásilky se zakládají), pieces = další kusy na prodej do
    content/kusy.json, root = složka webu, measured = má web na serveru evidenci měření, config = přepsané klíče
    nastavení na serveru."""

    def __init__(self, port=None, live=False, pieces=(), root=EXAMPLE, module="shop", measured=True, **config):
        self.dir = Path(tempfile.mkdtemp(prefix="cms-prodej-"))
        self.web = self.dir / "web"                 # repo webu, pracuje v něm editor
        skip = {"__pycache__", ".cms", ".git", "node_modules"}
        shutil.copytree(root, self.web, ignore=lambda d, names: skip & set(names) | ({"cms"} if Path(d) == Path(root) else set()))
        toml = tomllib.loads((self.web / "cms.toml").read_text(encoding="utf-8"))
        self.pages, self.site = self.web / toml["deploy"]["source"], toml["deploy"]["site"].rstrip("/")
        self.paths = {m: "/" + toml[m].get("path", file) for m, (file, _) in MODULES.items() if m in toml}
        self.module, self.path = module, self.paths.get(module)
        self.www = self.dir / "server"              # nasazený web, z něj čte PHP
        self.stripe, self.packeta, self.smtp, self.ga4 = FakeStripe(), FakePacketa(), FakeSmtp(), FakeGa4()
        self.port = port or free_port()
        self.url = "http://127.0.0.1:%d" % self.port
        self.stripe.webhook = "%s%s/oznameni.php?gateway=stripe" % (self.url, self.paths.get("shop"))
        self.db_path = self.dir / "evidence" / (MODULES[module][0] + ".sqlite")
        self.mdb_path = self.db_path.parent / "mereni.sqlite"
        self.db_path.parent.mkdir(exist_ok=True)
        self.stripe.key = LIVE if live else KEY
        if pieces:
            self.add(pieces)
        self.deploy()
        self.measured = measured and "measurement" in self.paths
        for m in self.paths:
            if m != "measurement" or self.measured:
                self.write(self.settings_path(m), self.settings(m))
        self.config = dict(self.settings(module), **config)
        self.write_config()
        self.log, self.seen = open(self.dir / "php.log", "wb"), 0
        self.proc = self.serve(self.port)

    def settings(self, module):
        """Nastavení modulu na serveru."""
        mail = {"host": "127.0.0.1", "port": self.smtp.port, "user": "posta", "password": "heslo-posty", "from": "obchod@example.com"}
        common = {"database": (self.db_path.parent / (MODULES[module][0] + ".sqlite")).as_posix(), "token": TOKEN}
        if module == "inquiries":
            return dict(common, to=["dilna@example.com"], mail=dict(mail, fromName="Truhlářství Habr"),
                        overviewUrl="https://editor.example.com/_poptavky")
        if module == "measurement":
            return dict(common, endpoint=self.ga4.url)
        return dict(common, mail=dict(mail, to="dilna@example.com"), overviewUrl="https://editor.example.com/_objednavky", gateway="stripe",
                    stripe={"secretKey": self.stripe.key, "webhookSecret": SECRET, "api": self.stripe.url},
                    zasilkovna={"apiKey": "0123456789abcdef", "apiPassword": "heslo-zasilkovny", "eshop": "habr",
                                "api": self.packeta.url + "/api/rest", "validateApi": self.packeta.url + "/validate"})

    def serve(self, port):
        """Spustí PHP nad nasazeným webem. Opcache kontroluje soubory při každém požadavku, jinak by si změny
        nastavení všimla až za 3 sekundy."""
        proc = subprocess.Popen([php(), "-d", "opcache.revalidate_freq=0", "-d", "sys_temp_dir=%s" % self.dir, "-S", "127.0.0.1:%d" % port,
                                 "-t", str(self.www), str(CMS / "tests" / "shop_router.php")], stdout=self.log, stderr=self.log)
        for _ in range(100):
            try:
                socket.create_connection(("127.0.0.1", port), 0.2).close()
                break
            except OSError:
                time.sleep(0.05)
        return proc

    def twin(self):
        """Druhý proces PHP nad stejným webem a evidencí (souběh): svět s jinou adresou, .proc ukončí volající."""
        w, port = copy.copy(self), free_port()
        w.url, w.proc = "http://127.0.0.1:%d" % port, self.serve(port)
        return w

    # ── web ──
    def build(self):
        r = subprocess.run([sys.executable, "build/build.py"], cwd=self.web, capture_output=True, text=True, encoding="utf-8",
                           env=dict(os.environ, PYTHONPATH=str(CMS), PYTHONIOENCODING="utf-8", PYTHONDONTWRITEBYTECODE="1"))
        assert "BUILD OK" in r.stdout, r.stdout + r.stderr

    def deploy(self):
        """Nasadí web a nastaví mu zdejší adresu do e-mailů a návratu z platby, jinak je to [deploy] site."""
        shutil.copytree(self.pages, self.www, dirs_exist_ok=True)
        for m, path in self.paths.items():
            w = self.www / path[1:] / "web.php"
            w.write_text(w.read_text(encoding="utf-8").replace(self.site, self.url), encoding="utf-8", newline="")
        host = re.sub(r"^https?://(www\.)?", "", self.site)
        for f in self.www.rglob("*.html"):          # měření odesílá jen z adresy webu
            f.write_text(f.read_text(encoding="utf-8").replace('"host":"%s"' % host, '"host":"127.0.0.1"'), encoding="utf-8", newline="")

    def add(self, pieces):
        """Kusy na prodej navíc: {id, nazev, cena, hmotnost, foto (jméno z assets/img)}, stejné id kus přepíše."""
        data, manifest = self.web / "content" / "kusy.json", self.web / "content" / "pages.json"
        d, m = (json.loads(f.read_text(encoding="utf-8")) for f in (data, manifest))
        items = {x["id"]: x for x in d["polozky"]}
        for p in pieces:
            x = items.setdefault(p["id"], {"stav_od": "2026-12-10", "pridano": "2026-12-10", "material": "", "rozmer": "", "popis": "", "fotky": []})
            x.update({k: v for k, v in p.items() if k != "foto"}, stav="k-mani")
            if p.get("foto"):
                src = "foto/kusy/" + p["foto"]
                shutil.copy(self.web / "www" / "assets" / "img" / p["foto"], self.web / "www" / src)
                x["fotky"] = [{"src": src, "src_male": src, "w": 1200, "h": 900, "alt": p["nazev"]}]
            m["kusy/" + p["id"]] = {"kind": "generated", "output": "www/kusy/%s.html" % p["id"], "source": "build/kusy.py"}
        d["polozky"] = list(items.values())
        for f, v in ((data, d), (manifest, dict(sorted(m.items())))):
            f.write_text(json.dumps(v, ensure_ascii=False, indent=2) + "\n", encoding="utf-8", newline="")
        self.build()

    def editor(self, port=0, **kw):
        """Editor nad webem zkušebního světa, vrací jeho adresu. Web je pro něj git repo jako doopravdy."""
        sys.path.insert(0, str(CMS))
        import editor as E
        env = dict(os.environ, GIT_AUTHOR_NAME="t", GIT_AUTHOR_EMAIL="t@example.com", GIT_COMMITTER_NAME="t",
                   GIT_COMMITTER_EMAIL="t@example.com")
        if not (self.web / ".git").exists():
            for a in (["init", "-q", "-b", "main"], ["add", "-A"], ["commit", "-q", "-m", "ukázka"]):
                subprocess.run(["git", *a], cwd=self.web, env=env, check=True, capture_output=True)
        sources = {"%s_%s" % (m, k): v for m, path in self.paths.items() for k, v in (("token", TOKEN), ("url", self.url + path))}
        self.app = E.App(self.web, check_drift=False, **dict(sources, **kw))
        self.server = self.app.bind(port)
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        return "http://127.0.0.1:%d" % self.app.port

    def settings_path(self, module):
        return self.dir / ("server.%s.php" % MODULES[module][0])           # vedle složky webu, tam ho PHP hledá samo

    @property
    def config_path(self):
        return self.settings_path(self.module)

    def write_config(self, **change):
        """Zapíše nastavení na server, change = klíče jen pro tuhle zkoušku (None = klíč chybí)."""
        self.write(self.config_path, dict(self.config, **change))

    def write_measurement(self, **change):
        """Totéž pro měření, když svět zkouší prodej nebo poptávky."""
        self.write(self.settings_path("measurement"), dict(self.settings("measurement"), **change))

    def write(self, path, config):
        c = {k: v for k, v in config.items() if v is not None}
        path.write_text("<?php\nreturn json_decode(%s, true);\n" % php_str(json.dumps(c)), encoding="utf-8")

    server = None

    def close(self):
        if self.server:
            self.server.shutdown()
            self.server.server_close()
            self.app.close()
        self.proc.kill()
        self.proc.wait()
        self.log.close()
        for f in (self.stripe, self.packeta, self.smtp, self.ga4):
            f.close()
        shutil.rmtree(self.dir, ignore_errors=True)

    def errors(self):
        """Řádky logu PHP od posledního reset(), které stojí za pozornost: chyby modulů a varování PHP."""
        raw = (self.dir / "php.log").read_bytes()[self.seen:].decode("utf-8", "replace")
        return [x for x in raw.splitlines() if re.search("(Prodej|Poptavky|Mereni) [0-9a-f]{16}[:,] |PHP (?!.*Development Server)", x)]

    # ── čas a nový začátek ──
    def tick(self):
        """Počká, až PHP dodělá práci po odpovědi (e-maily, zásilky, úklid). php -S odbavuje po jednom, takže další
        požadavek začne, až předchozí opravdu skončí. Poslední evidenci neotvírá, soubory pak nikdo nedrží."""
        for path in (self.path + "/uklid.php", self.path + "/uklid.php", "/"):
            self.http("GET", path)

    def later(self, seconds):
        """Posune evidenci i platby u brány do minulosti, jako by mezitím uplynul čas."""
        self.tick()
        self.shift(self.db, TIMES, seconds)
        if self.mdb_path.is_file():
            self.shift(self.mdb, MTIMES, seconds)
            self.mdb("UPDATE conversions SET record = (CAST(record AS INTEGER) - ?) || substr(record, instr(record, '-'))"
                     " WHERE record IS NOT NULL", seconds)         # poptávka je v něm pod časem, kdy přišla
        for s in self.stripe.sessions.values():
            s["expires_at"] -= seconds
            if s["status"] == "open" and s["expires_at"] < time.time():
                s["status"] = "expired"             # bez oznámení, to si zkouška pošle sama
        self.tick()

    @staticmethod
    def shift(db, times, seconds):
        """Posune časy v evidenci. Tabulky druhých modulů v ní nejsou."""
        have = {r["name"] for r in db("SELECT name FROM sqlite_master WHERE type = 'table'")}
        for table in have & set(times):
            db("UPDATE %s SET %s" % (table, ", ".join("%s = %s - %d" % (c, c, seconds) for c in times[table].split())))

    def reset(self):
        """Prázdná evidence, protistrany a nastavení jako na začátku (rychlejší než nový svět)."""
        self.tick()
        for f in (*self.db_path.parent.iterdir(), *self.dir.glob("cms-*.json")):
            f.unlink()
        for f in (self.stripe, self.packeta, self.smtp, self.ga4):
            f.reset()
        self.write_config()
        if self.measured:
            self.write_measurement()
        self.seen = (self.dir / "php.log").stat().st_size

    # ── volání ──
    def http(self, method, path, body=None, headers=None):
        """(stav, typ, tělo); přesměrování se nenásleduje, vrátí se v těle jako adresa."""
        req = urllib.request.Request(self.url + path, data=body, method=method, headers=headers or {})

        class No(urllib.request.HTTPRedirectHandler):
            def redirect_request(self, *a):
                return None
        try:
            with urllib.request.build_opener(No).open(req, timeout=60) as r:
                return r.status, r.headers.get_content_type(), r.read()
        except urllib.error.HTTPError as e:
            with e:
                return e.code, e.headers.get_content_type(), e.headers.get("Location", "").encode() or e.read()

    def api(self, action, data=None, headers=None, **params):
        """api.php jako prodej.js: bez data čtení, s daty zápis."""
        q = urllib.parse.urlencode(dict(params, a=action))
        h = dict({"Content-Type": "application/json", "Sec-Fetch-Site": "same-origin"}, **(headers or {}))
        st, _, raw = self.http("GET" if data is None else "POST", self.path + "/api.php?" + q,
                               None if data is None else json.dumps({"data": data}).encode("utf-8"), h)
        return Answer(st, raw)

    def admin(self, action, data=None, token=TOKEN, who="Karel Habr", **params):
        """sprava.php jako server editoru. Štítek vrací jako PDF."""
        q = urllib.parse.urlencode(dict(params, a=action))
        name = MODULES[self.module][1]
        st, ct, raw = self.http("GET" if data is None else "POST", self.path + "/sprava.php?" + q,
                                None if data is None else json.dumps({"data": data}).encode("utf-8"),
                                {"X-%s-Token" % name: token, "X-%s-Kdo" % name: urllib.parse.quote(who)})
        return Answer(st, raw) if ct == "application/json" else raw

    def measure(self, action, data=None, cookies=None, headers=None):
        """api.php měření jako mereni.js. Vrací (odpověď, {cookie: hlavička Set-Cookie})."""
        h = {"Content-Type": "application/json", "Sec-Fetch-Site": "same-origin", "Cookie": cookies or "", **(headers or {})}
        req = urllib.request.Request("%s%s/api.php?a=%s" % (self.url, self.paths["measurement"], action), method="POST", headers=h,
                                     data=json.dumps({"data": data or {}}).encode("utf-8"))
        try:
            with urllib.request.urlopen(req, timeout=60) as r:
                raw, status, heads = r.read(), r.status, r.headers
        except urllib.error.HTTPError as e:
            with e:
                raw, status, heads = e.read(), e.code, e.headers
        return Answer(status, raw), heads.get_all("Set-Cookie") or []

    def measurement(self, action, data=None, token=TOKEN, who="Karel Habr", **params):
        """sprava.php měření jako server editoru."""
        q = urllib.parse.urlencode(dict(params, a=action))
        st, _, raw = self.http("GET" if data is None else "POST", "%s/sprava.php?%s" % (self.paths["measurement"], q),
                               None if data is None else json.dumps({"data": data}).encode("utf-8"),
                               {"X-Mereni-Token": token, "X-Mereni-Kdo": urllib.parse.quote(who), "Content-Type": "application/json"})
        return Answer(st, raw)

    def mdb(self, sql, *params):
        """Dotaz do evidence měření."""
        return self.db(sql, *params, path=self.mdb_path)

    def db(self, sql, *params, path=None):
        """Dotaz do evidence; zápis simuluje uplynutý čas."""
        c = sqlite3.connect(path or self.db_path, timeout=10)
        c.row_factory = sqlite3.Row
        c.execute("PRAGMA foreign_keys = ON")
        try:
            rows = [dict(r) for r in c.execute(sql, params)]
            c.commit()
            return rows
        finally:
            c.close()

    # ── nákup ──
    ADDRESS = {"fullName": "Jana Nováková", "streetWithNr": "Moravská 12", "city": "Praha", "zip": "120 00"}
    BRANCH = {"branchId": "95", "name": "Z-BOX Praha, Moravská 12", "place": "Z-BOX", "street": "Moravská 12", "city": "Praha",
              "zipCode": "12000", "countryCode": "CZ", "carrierId": None}
    ORDER = {"email": "jana@example.com", "phone": "601 234 567", "shippingGuid": "zasilkovna-vydejni-misto",
             "billingAddress": ADDRESS, "addressesEqual": True, "shippingDetails": BRANCH, "notes": {"customerRemark": ""},
             "price": {"toPay": "2479.00"}, "termsAgreed": True, "replaces": ""}

    def order(self, code="orechova-policka", to_pay=None, cookies=None, **change):
        """Objednávka z formuláře. to_pay = částka, kterou zákazník viděl („2479.00“)."""
        data = dict(self.ORDER, items=[{"itemType": "product", "code": code, "amount": "1.000"}], **change)
        if to_pay:
            data["price"] = {"toPay": to_pay}
        return self.api("orders", data, {"Cookie": cookies} if cookies else None)

    def paid_order(self, *args, **change):
        """Zaplacená objednávka, vrací její kód."""
        r = self.order(*args, **change)
        assert r.status == 201, r
        assert self.stripe.pay(self.stripe.last()) == 200
        return r.data["order"]["code"]

    # ── poptávka ──
    FORM = {"zajem": "nabytek", "kus": "", "jmeno": "Jana Nováková", "email": "jana@example.com", "telefon": "",
            "zprava": "Dobrý den, chtěla bych knihovnu do obýváku.", "pole_x": "", "page_path": "/kontakt",
            "page_title": "Kontakt a poptávka", "vyplneni": "42"}

    def inquiry(self, script=True, headers=None, cookies=None, **fields):
        """Odešle formulář: skriptem stránky vrací (stav, odpověď), bez něj (stav, kam prohlížeč pošle). None = pole chybí."""
        body = {k: v for k, v in dict(self.FORM, **fields).items() if v is not None}
        h = {"Content-Type": "application/x-www-form-urlencoded", "Origin": self.url}
        if script:
            h.update({"Accept": "application/json", "X-Requested-With": "fetch"})
        h.update(headers or {}, Cookie=cookies)
        st, ct, raw = self.http("POST", self.paths["inquiries"] + "/api.php", urllib.parse.urlencode(body).encode("ascii"),
                                {k: v for k, v in h.items() if v is not None})
        return st, json.loads(raw) if ct == "application/json" else raw.decode("utf-8")


def php_str(s):
    return "'%s'" % s.replace("\\", "\\\\").replace("'", "\\'")


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description="Web s prodejem, poptávkami a měřením, falešným Stripem, Zásilkovnou, GA4 a poštou."
                                             " Nic neodchází ven.")
    ap.add_argument("--root", type=Path, default=EXAMPLE, help="složka webu s [shop], [inquiries] nebo [measurement] v cms.toml, výchozí je ukázka")
    ap.add_argument("--port", type=int, help="port webu, výchozí je volný")
    args = ap.parse_args()
    if php() is None:
        sys.exit("Chybí PHP 8.3+ s pdo_sqlite, curl, mbstring, dom a simplexml.")
    w = World(port=args.port, root=args.root.resolve())
    editor = w.editor()
    print("web:       %s\neditor:    %s\nevidence:  %s\nlog PHP:   %s" % (w.url, editor, w.db_path.parent, w.dir / "php.log"), flush=True)
    try:
        while True:
            time.sleep(1)
    except KeyboardInterrupt:
        w.close()
