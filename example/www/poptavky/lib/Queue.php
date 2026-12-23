<?php
declare(strict_types=1);

namespace Cms;

/**
 * Práce, která následuje po události: e-maily a u prodeje zásilky. Úloha vzniká ve stejné transakci jako událost a dělá
 * se až po odpovědi, takže výpadek pošty nikoho nezastaví a nic se neudělá dvakrát. Tabulka jobs má sloupce id, kind,
 * status (waiting, running, done, failed), attempts, next a error, k čemu úloha patří, přidá modul.
 */
abstract class Queue
{
    /** Za jak dlouho znovu po 1., 2., … neúspěchu (sekundy). Potom úloha skončí jako failed a čeká na člověka. */
    private const RETRY = [60, 300, 1800, 7200, 43200];
    private const STUCK = 600;

    /** @param string $name jméno modulu v logu */
    public function __construct(protected readonly Database $db, private readonly string $name)
    {
    }

    /**
     * Udělá jednu úlohu. Výjimka = nepovedlo se.
     *
     * @param array<string, mixed> $job
     */
    abstract protected function work(array $job): void;

    /**
     * Úloha, uprostřed které skončil proces: pustí se znovu.
     *
     * @param array<string, mixed> $job
     */
    protected function interrupted(array $job): void
    {
        $this->db->update('jobs', $job['id'], ['status' => 'waiting']);
    }

    /**
     * Nemá cenu úlohu opakovat? Platí pro adresu příjemce, kterou poštovní server trvale odmítl.
     *
     * @param array<string, mixed> $job
     */
    protected function hopeless(array $job, \Throwable $e): bool
    {
        return $e instanceof RemoteError && $e->status >= 500;
    }

    /**
     * Úloha skončila jako failed, sama už se nezopakuje.
     *
     * @param array<string, mixed> $job
     */
    protected function failed(array $job, \Throwable $e): void
    {
    }

    /** Smí se teď pustit další úloha? Co se nepustí, čeká na příště. */
    protected function open(): bool
    {
        return true;
    }

    /** @param string $kind jen úlohy tohoto druhu */
    public function run(string $kind = ''): void
    {
        foreach ($this->db->all("SELECT * FROM jobs WHERE status = 'running' AND next < ?", [time()]) as $job) {
            $this->interrupted($job);
        }
        $end = time() + 90;
        while (time() < $end && $this->open()) {
            $job = $this->db->one("SELECT * FROM jobs WHERE status = 'waiting' AND next <= ? AND ? IN ('', kind) ORDER BY id LIMIT 1",
                [time(), $kind]);
            if ($job === null) {
                return;
            }
            $this->attempt($job);
        }
    }

    /**
     * Jeden pokus o čekající úlohu. Když si ji mezitím vzal souběžný požadavek, neudělá nic.
     *
     * @param array<string, mixed> $job
     */
    protected function attempt(array $job): void
    {
        $mine = $this->db->run("UPDATE jobs SET status = 'running', attempts = attempts + 1, next = ?
            WHERE id = ? AND status = 'waiting'", [time() + self::STUCK, $job['id']])->rowCount() === 1;
        if (!$mine) {
            return;
        }
        $job['attempts']++;
        try {
            $this->work($job);
            $this->db->update('jobs', $job['id'], ['status' => 'done', 'error' => null]);
        } catch (\Throwable $e) {
            if (!$e instanceof RemoteError && !$e instanceof SetupError && !$e instanceof Refused) {
                error_log("$this->name " . Http::id() . ': ' . $e);
            }
            $wait = self::RETRY[$job['attempts'] - 1] ?? null;
            $final = $wait === null || $this->hopeless($job, $e);
            $this->db->update('jobs', $job['id'], ['error' => $e->getMessage()]
                + ($final ? ['status' => 'failed'] : ['status' => 'waiting', 'next' => time() + $wait]));
            if ($final) {
                $this->failed($job, $e);
            }
        }
    }
}
