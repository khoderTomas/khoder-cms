<?php
declare(strict_types=1);

namespace Cms\Measurement;

use Cms\Database;

/**
 * Evidence měření v SQLite, mimo složku webu i mimo git. Od evidence objednávek je oddělená: má jiný účel, jinou dobu
 * uchování a web ji má i bez prodeje. Jméno, e-mail ani IP adresa v ní nejsou. Částky jsou celé haléře bez DPH, časy unixové.
 */
final class Store extends Database
{
    protected const WHAT = 'měření';
    protected const VERSION = 1;
    protected const SCHEMA = <<<'SQL'
        CREATE TABLE texts (                    -- celé znění lišty, na které se návštěvníci rozhodovali
          hash TEXT PRIMARY KEY, time INTEGER NOT NULL, text TEXT NOT NULL
        );
        CREATE TABLE consents (                 -- udělené a odvolané souhlasy. Odmítnutí se jen sčítá v days
          id INTEGER PRIMARY KEY,
          visitor TEXT NOT NULL,                -- náhodné číslo souhlasu, má ho i návštěvník v cookie
          time INTEGER NOT NULL,                -- kdy se rozhodl, podle prohlížeče
          how TEXT NOT NULL,                    -- all, selected, none, kept (rozhodnutí, které server nezastihl)
          purposes TEXT NOT NULL,               -- 'analytics marketing', prázdné = odvoláno
          revision INTEGER NOT NULL,            -- kolikáté znění to je
          text TEXT NOT NULL REFERENCES texts (hash),
          client TEXT,                          -- jen po odvolání: client_id, které má GA4 zapomenout
          saved INTEGER NOT NULL                -- kdy doklad zapsal server
        );
        CREATE INDEX consents_visitor ON consents (visitor, id);
        CREATE INDEX consents_saved ON consents (saved);
        CREATE TABLE days (day TEXT NOT NULL, what TEXT NOT NULL, count INTEGER NOT NULL, PRIMARY KEY (day, what));
        CREATE TABLE conversions (
          id INTEGER PRIMARY KEY,
          kind TEXT NOT NULL,                   -- order, lead
          code TEXT NOT NULL,                   -- číslo objednávky nebo poptávky
          record TEXT,                          -- poptávka v evidenci poptávek: <kdy přišla>-<číslo řádku>
          time INTEGER NOT NULL,                -- kdy ji zákazník odeslal
          counted INTEGER,                      -- kdy platí: poptávka hned, objednávka zaplacením
          title TEXT NOT NULL,
          value INTEGER, currency TEXT,
          ecommerce TEXT,                       -- JSON v názvech GA4, stejný dostane prohlížeč i GA4
          purposes TEXT,                        -- souhlas ve chvíli odeslání, NULL = žádný
          visitor TEXT, client TEXT, session TEXT,   -- číslo souhlasu, prohlížeče a relace, mažou se první
          revoked INTEGER,                      -- kdy zákazník souhlas s měřením odvolal
          first TEXT, last TEXT,                -- JSON: odkud přišel poprvé a naposledy
          internal INTEGER NOT NULL DEFAULT 0, test INTEGER NOT NULL DEFAULT 0,
          seen INTEGER,                         -- kdy ji ohlásil prohlížeč
          tags INTEGER NOT NULL DEFAULT 0,      -- načetl se v něm Google Tag Manager?
          UNIQUE (kind, code), UNIQUE (kind, record)
        );
        CREATE INDEX conversions_counted ON conversions (counted);
        CREATE TABLE jobs (                     -- co má dostat GA4 ze serveru
          id INTEGER PRIMARY KEY,
          kind TEXT NOT NULL,                   -- purchase, refund: jméno události
          conversion INTEGER NOT NULL REFERENCES conversions (id) ON DELETE CASCADE,
          eventId TEXT NOT NULL UNIQUE,         -- opakovaná úloha tutéž událost nezdvojí
          time INTEGER NOT NULL,                -- kdy se to stalo
          params TEXT NOT NULL,                 -- JSON
          status TEXT NOT NULL DEFAULT 'waiting',   -- waiting, running, done, failed
          attempts INTEGER NOT NULL DEFAULT 0, next INTEGER NOT NULL, error TEXT,
          sent INTEGER                          -- kdy ji Google přijal; done bez sent = zákazník souhlas odvolal, neodešla
        );
        CREATE INDEX jobs_status ON jobs (status, next);
        CREATE INDEX jobs_conversion ON jobs (conversion);
        CREATE TABLE settings (name TEXT PRIMARY KEY, value TEXT NOT NULL);
        CREATE TABLE timers (what TEXT PRIMARY KEY, time INTEGER NOT NULL);
        SQL;

    public static function pack(mixed $v): ?string
    {
        return $v === null ? null : json_encode($v, JSON_UNESCAPED_UNICODE | JSON_UNESCAPED_SLASHES | JSON_THROW_ON_ERROR);
    }

    public static function unpack(?string $v): ?array
    {
        $v = $v === null ? null : json_decode($v, true);
        return is_array($v) ? $v : null;
    }
}
