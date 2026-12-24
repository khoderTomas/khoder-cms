<?php
declare(strict_types=1);

namespace Cms\Inquiries;

use Cms\Queue;
use Cms\SetupError;

/** Upozornění na poptávky a úklid. */
final class Jobs extends Queue
{
    /** Kolik e-mailů nejvýš odejde za tolik sekund. Zbytek počká ve frontě, poptávky jsou uložené. */
    private const CAP = [3600 => 10, 86400 => 30];

    public function __construct(private readonly Site $site)
    {
        parent::__construct($site->store(), Site::LOG);
    }

    public static function add(Store $db, int $inquiry): void
    {
        $db->insert('jobs', ['kind' => 'notice', 'inquiryId' => $inquiry, 'next' => time()], 'OR IGNORE');
    }

    /** Udělá, co je na řadě, a uklidí. Volá se po každé odpovědi a z cronu. */
    public static function tick(Site $site): void
    {
        $jobs = new self($site);
        $jobs->run();
        $jobs->sweep();
    }

    /**
     * Je strop vyčerpaný?
     *
     * @param list<int> $times kdy odešly poslední e-maily
     */
    public static function full(array $times): bool
    {
        foreach (self::CAP as $seconds => $most) {
            if (count(array_filter($times, static fn (int $t): bool => $t > time() - $seconds)) >= $most) {
                return true;
            }
        }
        return false;
    }

    protected function open(): bool
    {
        return !self::full(array_column($this->db->all("SELECT time FROM attempts WHERE kind = 'mail'"), 'time'));
    }

    protected function work(array $job): void
    {
        $row = $this->db->one('SELECT * FROM inquiries WHERE id = ?', [$job['inquiryId']]);
        if ($row === null) {
            return;                                 // mezitím ji někdo smazal
        }
        $refused = Notice::send($this->site, $row);
        $this->db->insert('attempts', ['client' => '', 'kind' => 'mail', 'time' => time()]);
        if ($refused) {
            $this->site->store()->event($row['id'], 'Upozornění nedostali všichni příjemci. ' . implode(' ', $refused));
        }
    }

    /** Chybějící nastavení se samo nespraví, ať je v editoru vidět hned. */
    protected function hopeless(array $job, \Throwable $e): bool
    {
        return $e instanceof SetupError || parent::hopeless($job, $e);
    }

    protected function failed(array $job, \Throwable $e): void
    {
        $this->site->store()->event($job['inquiryId'], 'Upozornění se nepodařilo odeslat'
            . ($job['attempts'] === 6 ? ' ani na šestý pokus.' : '. ' . $e->getMessage()));
    }

    /**
     * Pošle upozornění znovu: první hned, ať editor ukáže, jak to dopadlo, další po odpovědi.
     *
     * @param list<int> $inquiries
     * @return ?string proč to nevyšlo
     */
    public function again(array $inquiries): ?string
    {
        $this->db->tx(function () use ($inquiries): void {
            foreach ($inquiries as $id) {
                $this->db->run("DELETE FROM jobs WHERE inquiryId = ? AND status <> 'running'", [$id]);
                self::add($this->site->store(), $id);
            }
        });
        $job = $this->db->one("SELECT * FROM jobs WHERE inquiryId = ? AND status = 'waiting'", [$inquiries[0]]);
        if ($job === null) {
            return null;                            // právě ho posílá souběžný požadavek
        }
        $this->attempt($job);
        return $this->db->value('SELECT error FROM jobs WHERE id = ?', [$job['id']]);
    }

    /** Smaže poptávky starší než keep_months, i s historií a e-maily, a staré otisky adres. */
    private function sweep(): void
    {
        if (!$this->db->due('sweep', 600)) {
            return;
        }
        $months = (int) $this->site->web['keepMonths'];
        $measured = new Measurement($this->site);
        if ($months > 0) {
            $this->db->run('DELETE FROM inquiries WHERE creationTime < ?', [self::monthsAgo($months)]);
            $measured->expired(self::monthsAgo($months));
        }
        $measured->tick();
        $this->db->run('DELETE FROM attempts WHERE time < ?', [time() - 86400]);
    }

    /** Začátek dnešního dne před tolika měsíci. 31. den, který tehdejší měsíc nemá, je jeho poslední den. */
    private static function monthsAgo(int $months): int
    {
        $first = new \DateTimeImmutable("first day of -$months months midnight");
        return $first->modify('+' . (min((int) date('j'), (int) $first->format('t')) - 1) . ' days')->getTimestamp();
    }
}
