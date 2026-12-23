<?php
declare(strict_types=1);

namespace Cms;

/**
 * Evidence modulu v SQLite. Leží mimo složku webu i mimo git, jsou v ní osobní údaje. Schéma a jeho verzi dodá modul,
 * časy jsou unixové.
 */
abstract class Database
{
    /** Evidence čeho, do hlášky pro správce. */
    protected const WHAT = '';
    protected const VERSION = 1;
    protected const SCHEMA = '';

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
            if ($version < static::VERSION) {
                $this->tx(function (): void {
                    if ((int) $this->db->query('PRAGMA user_version')->fetchColumn() === 0) {
                        $this->db->exec(static::SCHEMA);
                        $this->db->exec('PRAGMA user_version = ' . static::VERSION);
                    }
                });
            }
        } catch (\PDOException $e) {
            throw new SetupError('Evidence ' . static::WHAT . ' nejde otevřít (' . $path . '): ' . $e->getMessage()
                . ' Složka musí patřit uživateli, pod kterým běží PHP.', previous: $e);
        }
    }

    /** Transakce, která si hned vezme zápis: dva souběžné požadavky se tak seřadí za sebe. */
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
