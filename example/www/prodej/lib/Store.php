<?php
declare(strict_types=1);

namespace Cms\Shop;

/**
 * Evidence objednávek v SQLite. Leží mimo složku webu i mimo git, jsou v ní osobní údaje.
 *
 * Názvy sloupců a stavů jsou ze schématu objednávky v Shoptet API (GET /api/orders/{code}, /api/shipments), dokument
 * v jeho tvaru z nich skládá Orders::document(). Částky jsou celé haléře, hmotnost gramy, rozměry milimetry a časy
 * unixové. Co Shoptet nemá (rezervace kusu, úlohy, odstoupení, znění podmínek), má vlastní tabulku.
 */
final class Store
{
    private const VERSION = 1;
    private const SCHEMA = <<<'SQL'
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

    private \PDO $db;

    public function __construct(string $path)
    {
        try {
            $this->db = new \PDO('sqlite:' . $path, null, null, [
                \PDO::ATTR_ERRMODE => \PDO::ERRMODE_EXCEPTION,
                \PDO::ATTR_DEFAULT_FETCH_MODE => \PDO::FETCH_ASSOC,
                \PDO::ATTR_TIMEOUT => 10,
            ]);
            $this->db->exec('PRAGMA journal_mode = WAL');
            $this->db->exec('PRAGMA foreign_keys = ON');
            $version = (int) $this->db->query('PRAGMA user_version')->fetchColumn();
            if ($version < self::VERSION) {
                $this->tx(function (): void {
                    if ((int) $this->db->query('PRAGMA user_version')->fetchColumn() === 0) {
                        $this->db->exec(self::SCHEMA);
                        $this->db->exec('PRAGMA user_version = ' . self::VERSION);
                    }
                });
            }
        } catch (\PDOException $e) {
            throw new SetupError('Evidence objednávek nejde otevřít (' . $path . '): ' . $e->getMessage()
                . ' Složka musí patřit uživateli, pod kterým běží PHP.', 0, $e);
        }
    }

    /** Transakce, která si hned vezme zápis: dvě objednávky téhož kusu se tak seřadí za sebe. */
    public function tx(callable $work): mixed
    {
        $this->db->exec('BEGIN IMMEDIATE');
        try {
            $out = $work();
            $this->db->exec('COMMIT');
            return $out;
        } catch (\Throwable $e) {
            try {
                $this->db->exec('ROLLBACK');
            } catch (\PDOException) {
                // při plném disku zruší transakci SQLite sám, důležitá je původní chyba
            }
            throw $e;
        }
    }

    /** @param list<mixed> $params */
    public function run(string $sql, array $params = []): \PDOStatement
    {
        $q = $this->db->prepare($sql);
        foreach ($params as $i => $v) {
            // číslo jako číslo: vázaný text by se s výpočtem nad sloupcem neporovnal
            $q->bindValue($i + 1, is_bool($v) ? (int) $v : $v,
                is_int($v) || is_bool($v) ? \PDO::PARAM_INT : ($v === null ? \PDO::PARAM_NULL : \PDO::PARAM_STR));
        }
        $q->execute();
        return $q;
    }

    /**
     * @param list<mixed> $params
     * @return ?array<string, mixed>
     */
    public function one(string $sql, array $params = []): ?array
    {
        return $this->run($sql, $params)->fetch() ?: null;
    }

    /**
     * @param list<mixed> $params
     * @return list<array<string, mixed>>
     */
    public function all(string $sql, array $params = []): array
    {
        return $this->run($sql, $params)->fetchAll();
    }

    /** @param list<mixed> $params */
    public function value(string $sql, array $params = []): mixed
    {
        $v = $this->run($sql, $params)->fetchColumn();
        return $v === false ? null : $v;
    }

    /** Pustí každých $every sekund nejvýš jednoho: vrátí true tomu, kdo má práci $what udělat teď. */
    public function due(string $what, int $every): bool
    {
        $this->run('INSERT OR IGNORE INTO timers (what, time) VALUES (?, 0)', [$what]);
        return $this->run('UPDATE timers SET time = ? WHERE what = ? AND time <= ?', [time(), $what, time() - $every])
            ->rowCount() === 1;
    }

    /** @param array<string, mixed> $row */
    public function insert(string $table, array $row, string $or = ''): int
    {
        $this->run("INSERT $or INTO $table (" . implode(', ', array_keys($row)) . ') VALUES ('
            . implode(', ', array_fill(0, count($row), '?')) . ')', array_values($row));
        return (int) $this->db->lastInsertId();
    }

    /** @param array<string, mixed> $row */
    public function update(string $table, int $id, array $row): void
    {
        $this->run("UPDATE $table SET " . implode(', ', array_map(static fn (string $k): string => "$k = ?",
            array_keys($row))) . ' WHERE id = ?', [...array_values($row), $id]);
    }
}
