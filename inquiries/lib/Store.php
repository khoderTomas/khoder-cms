<?php
declare(strict_types=1);

namespace Cms\Inquiries;

use Cms\Database;

/** Evidence poptávek. */
final class Store extends Database
{
    protected const WHAT = 'poptávek';
    protected const VERSION = 1;
    protected const SCHEMA = <<<'SQL'
        CREATE TABLE inquiries (
          id INTEGER PRIMARY KEY AUTOINCREMENT,   -- číslo smazané poptávky se nevrací: odkaz ve starém e-mailu by otevřel cizí
          creationTime INTEGER NOT NULL,
          changeTime INTEGER NOT NULL,
          closedTime INTEGER,                     -- kdy byla vyřízená
          statusId INTEGER NOT NULL,              -- Admin::STATUSES
          fullName TEXT NOT NULL, email TEXT NOT NULL, phone TEXT NOT NULL, message TEXT NOT NULL,
          subject TEXT NOT NULL,                  -- o co jde, hodnota pole [inquiries] subject
          fields TEXT NOT NULL,                   -- JSON [{key, type, label, value}], popisky ze dne odeslání
          pagePath TEXT NOT NULL, pageTitle TEXT NOT NULL,
          suspicious INTEGER NOT NULL DEFAULT 0,  -- skryté pole bylo vyplněné, ale odeslal ji nejspíš člověk
          eshopRemark TEXT,
          search TEXT NOT NULL DEFAULT ''         -- všechno, v čem se hledá, malými písmeny
        );
        CREATE INDEX inquiries_status ON inquiries (statusId, id);
        CREATE INDEX inquiries_time ON inquiries (creationTime);
        CREATE TABLE history (
          id INTEGER PRIMARY KEY,
          inquiryId INTEGER NOT NULL REFERENCES inquiries (id) ON DELETE CASCADE,
          creationTime INTEGER NOT NULL, text TEXT NOT NULL, userName TEXT
        );
        CREATE INDEX history_inquiry ON history (inquiryId, id);
        CREATE TABLE jobs (                       -- e-maily, vznikají s poptávkou a posílají se po odpovědi
          id INTEGER PRIMARY KEY,
          kind TEXT NOT NULL,
          inquiryId INTEGER NOT NULL REFERENCES inquiries (id) ON DELETE CASCADE,
          status TEXT NOT NULL DEFAULT 'waiting', -- waiting, running, done, failed
          attempts INTEGER NOT NULL DEFAULT 0, next INTEGER NOT NULL, error TEXT,
          UNIQUE (kind, inquiryId)
        );
        CREATE INDEX jobs_status ON jobs (status, next);
        CREATE INDEX jobs_inquiry ON jobs (inquiryId);
        CREATE TABLE attempts (                   -- uložené poptávky podle otisku adresy a odeslané e-maily, kvůli limitům
          client TEXT NOT NULL, kind TEXT NOT NULL, time INTEGER NOT NULL
        );
        CREATE INDEX attempts_kind ON attempts (kind, client, time);
        CREATE TABLE timers (what TEXT PRIMARY KEY, time INTEGER NOT NULL);
        SQL;

    /** Zapíše do historie poptávky, co se stalo. $user = kdo v editoru, null = stalo se samo. */
    public function event(int $inquiry, string $text, ?string $user = null): void
    {
        if ($this->one('SELECT 1 FROM inquiries WHERE id = ?', [$inquiry]) !== null) {      // mezitím ji mohl někdo smazat
            $this->insert('history', ['inquiryId' => $inquiry, 'creationTime' => time(), 'text' => $text, 'userName' => $user]);
        }
    }

    /**
     * Text, ve kterém se hledá. SQLite nezná malá písmena mimo ASCII, proto je převádí PHP při zápisu.
     *
     * @param array<string, mixed> $row poptávka
     */
    public static function searchable(array $row): string
    {
        return mb_strtolower(implode("\n", [$row['fullName'], $row['email'], $row['phone'], str_replace(' ', '', $row['phone']),
            ...array_column(json_decode($row['fields'], true), 'value'), $row['message'], $row['eshopRemark'] ?? '']));
    }
}
