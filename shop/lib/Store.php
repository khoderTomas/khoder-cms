<?php
declare(strict_types=1);

namespace Cms\Shop;

use Cms\Database;

/**
 * Evidence objednávek v SQLite. Leží mimo složku webu i mimo git, jsou v ní osobní údaje.
 *
 * Názvy sloupců a stavů jsou ze schématu objednávky v Shoptet API (GET /api/orders/{code}, /api/shipments), dokument
 * v jeho tvaru z nich skládá Orders::document(). Částky jsou celé haléře, hmotnost gramy, rozměry milimetry a časy
 * unixové. Co Shoptet nemá (rezervace kusu, úlohy, odstoupení, znění podmínek), má vlastní tabulku.
 */
final class Store extends Database
{
    protected const WHAT = 'objednávek';
    protected const VERSION = 1;
    protected const SCHEMA = <<<'SQL'
        CREATE TABLE orders (
          id INTEGER PRIMARY KEY,
          code TEXT NOT NULL UNIQUE,
          guid TEXT NOT NULL UNIQUE,            -- v adrese stránky po platbě, osobní údaje za ní nejsou
          statusId INTEGER NOT NULL,            -- Orders::STATUSES
          paid INTEGER NOT NULL DEFAULT 0,      -- platba je oddělená od stavu
          creationTime INTEGER NOT NULL,
          changeTime INTEGER NOT NULL,
          paidTime INTEGER,
          email TEXT NOT NULL, phone TEXT NOT NULL,
          fullName TEXT NOT NULL, company TEXT, -- z fakturační adresy, kvůli hledání a seznamu
          billingAddress TEXT NOT NULL,         -- JSON
          deliveryAddress TEXT,                 -- JSON, NULL = stejná jako fakturační
          shippingDetails TEXT,                 -- JSON výdejního místa
          delivery TEXT NOT NULL,               -- personal, address, branch: kam zboží jde
          carrier TEXT,                         -- kód dopravce (shippingCompanyCode), NULL = bez dopravce
          vatPayer INTEGER NOT NULL,
          currencyCode TEXT NOT NULL,
          toPay INTEGER NOT NULL,
          billingMethodId INTEGER NOT NULL,     -- 1 dobírka, 2 převodem, 3 hotově, 4 kartou
          customerRemark TEXT, eshopRemark TEXT,
          terms TEXT NOT NULL,                  -- otisk znění podmínek, se kterým zákazník souhlasil
          problem TEXT                          -- co musí vyřešit člověk
        );
        CREATE INDEX orders_status ON orders (statusId, id);
        CREATE TABLE orderItems (               -- zboží, doprava i platba, stejně jako v Shoptetu
          id INTEGER PRIMARY KEY,
          orderId INTEGER NOT NULL REFERENCES orders (id) ON DELETE CASCADE,
          itemType TEXT NOT NULL,               -- product, shipping, billing
          code TEXT NOT NULL, name TEXT NOT NULL, remark TEXT,
          amount INTEGER NOT NULL DEFAULT 1,
          price INTEGER NOT NULL,               -- za jednotku, s DPH
          vatRate TEXT NOT NULL,
          weight INTEGER, width INTEGER, height INTEGER, depth INTEGER,
          url TEXT, image TEXT
        );
        CREATE INDEX orderItems_order ON orderItems (orderId, itemType);
        CREATE TABLE payments (                 -- platba u brány, objednávka má jednu
          id INTEGER PRIMARY KEY,
          orderId INTEGER NOT NULL UNIQUE REFERENCES orders (id) ON DELETE CASCADE,
          gateway TEXT NOT NULL, test INTEGER NOT NULL,
          status TEXT NOT NULL,                 -- NEW, PENDING, OK, FAILED
          price INTEGER NOT NULL,
          sessionId TEXT, url TEXT, until INTEGER NOT NULL,
          transactionId TEXT,                   -- platba v administraci brány
          checked INTEGER NOT NULL DEFAULT 0,   -- kdy jsme se naposledy ptali brány
          refunded INTEGER NOT NULL DEFAULT 0,
          creationTime INTEGER NOT NULL, changeTime INTEGER NOT NULL
        );
        CREATE INDEX payments_session ON payments (sessionId);
        CREATE INDEX payments_transaction ON payments (transactionId);
        CREATE TABLE shipments (                -- zásilka u dopravce; zrušená zůstává, platí poslední nezrušená
          id INTEGER PRIMARY KEY,
          guid TEXT NOT NULL UNIQUE,
          orderId INTEGER NOT NULL REFERENCES orders (id) ON DELETE CASCADE,
          status TEXT NOT NULL,                 -- requested, created, request_failed, canceled
          packetId TEXT, trackingNumber TEXT, trackingUrl TEXT,
          error TEXT,                           -- u requested: dopravce neodpověděl, není jisté, jestli vznikla
          creationTime INTEGER NOT NULL, changeTime INTEGER NOT NULL
        );
        CREATE INDEX shipments_order ON shipments (orderId, id);
        CREATE TABLE history (
          id INTEGER PRIMARY KEY,
          orderId INTEGER NOT NULL REFERENCES orders (id) ON DELETE CASCADE,
          creationTime INTEGER NOT NULL, text TEXT NOT NULL, userName TEXT
        );
        CREATE INDEX history_order ON history (orderId, id);
        CREATE TABLE claims (                   -- každý kus existuje jednou, drží ho nejvýš jedna objednávka
          code TEXT PRIMARY KEY,
          orderId INTEGER NOT NULL REFERENCES orders (id) ON DELETE CASCADE,
          until INTEGER                         -- NULL = prodáno
        );
        CREATE TABLE withdrawals (              -- odstoupení od smlouvy na webu (§ 1830a občanského zákoníku)
          id INTEGER PRIMARY KEY, creationTime INTEGER NOT NULL,
          fullName TEXT NOT NULL, contract TEXT NOT NULL, email TEXT NOT NULL,
          orderId INTEGER REFERENCES orders (id) ON DELETE SET NULL, closedTime INTEGER
        );
        CREATE TABLE jobs (                     -- e-maily a zásilky, které vznikly s událostí a dělají se po ní
          id INTEGER PRIMARY KEY,
          kind TEXT NOT NULL, orderId INTEGER NOT NULL DEFAULT 0, withdrawalId INTEGER NOT NULL DEFAULT 0,
          status TEXT NOT NULL DEFAULT 'waiting',   -- waiting, running, done, failed, resolved (zařídil to prodejce)
          attempts INTEGER NOT NULL DEFAULT 0, next INTEGER NOT NULL, error TEXT,
          UNIQUE (kind, orderId, withdrawalId)
        );
        CREATE INDEX jobs_status ON jobs (status, next);
        CREATE TABLE terms (hash TEXT PRIMARY KEY, creationTime INTEGER NOT NULL, text TEXT NOT NULL);
        CREATE TABLE notifications (            -- přijatá oznámení brány, opakované se přeskočí
          gateway TEXT NOT NULL, id TEXT NOT NULL, creationTime INTEGER NOT NULL, PRIMARY KEY (gateway, id)
        );
        CREATE TABLE attempts (client TEXT NOT NULL, kind TEXT NOT NULL, time INTEGER NOT NULL);
        CREATE INDEX attempts_client ON attempts (client, kind, time);
        CREATE TABLE counters (year TEXT PRIMARY KEY, last INTEGER NOT NULL);
        CREATE TABLE timers (what TEXT PRIMARY KEY, time INTEGER NOT NULL);
        SQL;
}
