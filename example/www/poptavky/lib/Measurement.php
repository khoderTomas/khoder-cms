<?php
declare(strict_types=1);

namespace Cms\Inquiries;

use Cms\Measured;
use Cms\Measurement\Conversions;

/**
 * Poptávky pro modul měření. Kdo ji poslal a odkud na web přišel, je znát jen z požadavku, kterým dorazila. Evidence
 * poptávek o měření nic neví: měření si u konverze pamatuje, ke které poptávce patří.
 */
final class Measurement extends Measured
{
    public function __construct(Site $site)
    {
        parent::__construct($site, Site::LOG);
    }

    /**
     * Přijatá poptávka. Stejná odeslaná dvakrát má jedno číslo, počítá se jednou. Předmět, který psal zákazník, má jen
     * poptávka uložená v evidenci: až odtamtud zmizí, zmizí i z měření. Od té, která odešla jen e-mailem, by tu zůstal.
     *
     * @param array<string, mixed> $row bez id = neuložila se, odešla jen e-mailem
     * @return ?string číslo, pod kterým ji hlásí prohlížeč, null = web nemá evidenci měření
     */
    public function received(array $row): ?string
    {
        $title = isset($row['id']) ? $row['subject'] : '';
        foreach (json_decode($row['fields'], true) as $f) {
            $title = $title ?: ($f['type'] === 'choice' ? $f['value'] : '');
        }
        return $this->ask(static fn (Conversions $c): string => $c->lead($title ?: 'Poptávka', record: self::record($row))['id']);
    }

    /** Odkud zákazník přišel, do e-mailu. Prázdné = nevíme. */
    public function source(array $row): string
    {
        return (string) $this->ask(static fn (Conversions $c): string => $c->source('lead', $c->code((string) self::record($row))));
    }

    /** @return list<array{0: string, 1: string, 2: ?string}> totéž do detailu v editoru: popisek, text a odkaz */
    public function visit(array $row): array
    {
        return $this->ask(static fn (Conversions $c): array => $c->visit('lead', $c->code((string) self::record($row)))) ?? [];
    }

    /** Majitel webu poptávku smazal: spam a zkoušky se počítat nemají. */
    public function deleted(array $row): void
    {
        $this->ask(static fn (Conversions $c) => $c->drop($c->code((string) self::record($row))));
    }

    /** Poptávky starší než keep_months se smazaly samy. Počítají se dál, jen bez předmětu, který psal zákazník. */
    public function expired(int $before): void
    {
        $this->ask(static fn (Conversions $c) => $c->untitle($before));
    }

    /** Číslo řádku samo nestačí, v nové evidenci se počítá znovu od jedničky. */
    private static function record(array $row): ?string
    {
        return isset($row['id']) ? "{$row['creationTime']}-{$row['id']}" : null;
    }
}
