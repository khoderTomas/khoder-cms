<?php
declare(strict_types=1);

namespace Cms\Inquiries;

use Cms\Http;
use Cms\Refused;
use Cms\RemoteError;
use Cms\SetupError;

/**
 * Odeslaný formulář: ověření, filtr spamu a uložení. Nejdřív se poptávka uloží, e-mail jde až po odpovědi z fronty.
 *
 * Kromě polí z cms.toml nese formulář page_path a page_title (stránka, ze které přišel), vyplneni (jak dlouho ho
 * člověk vyplňoval, v sekundách) a past pole_x, kterou člověk nevidí. Všechna doplňuje skript stránky a žádné není
 * povinné, bez JavaScriptu přijde poptávka taky.
 */
final class Form
{
    private const HOURLY = 5;                // uložených poptávek z jedné adresy, pokusy s překlepem se nepočítají
    private const FASTEST = 4;               // sekund, rychleji formulář vyplní jen robot
    private const REPEATED = 600;            // za jak dlouho je stejná poptávka nová
    private const FOREIGN_LINKS = 3;
    private const TRAP = 'pole_x';
    /** Azbuka, čínština, japonština a korejština. Weby jsou české a slovenské, v těchhle písmech chodí jen spam. */
    private const SCRIPTS = '~[\x{0400}-\x{04FF}\x{4E00}-\x{9FFF}\x{3040}-\x{30FF}\x{AC00}-\x{D7AF}]~u';
    private const DISPOSABLE = ['mailinator.com', 'guerrillamail.com', 'tempmail.com', '10minutemail.com', 'yopmail.com',
        'throwaway.email', 'getnada.com', 'temp-mail.org', 'trashmail.com', 'maildrop.cc', 'sharklasers.com', 'grr.la',
        'fakeinbox.com'];

    /** @var ?array<string, mixed> přijatá poptávka, null = žádná. Bez id = neuložila se, odešla jen e-mailem */
    public ?array $row = null;

    public function __construct(private readonly Site $site)
    {
    }

    /**
     * Přijme poptávku. Odmítnutí je Refused s důvodem, text k němu má stránka webu.
     *
     * @return string jak to dopadlo, do logu: saved, saved_past (past vyplnil prohlížeč), repeated (už ji máme), emailed
     *     (neuložila se, odešla e-mailem), honeypot (robot, neuložila se)
     */
    public function receive(): string
    {
        $source = (string) (parse_url($_SERVER['HTTP_ORIGIN'] ?? '', PHP_URL_HOST)
            ?: parse_url($_SERVER['HTTP_REFERER'] ?? '', PHP_URL_HOST));
        if (!$this->site->knows($source)) {
            throw new Refused('blocked_origin', ['note' => $source], 403);
        }
        $trapped = self::field(self::TRAP, 200) !== '';
        if ($trapped && !$this->human()) {
            return 'honeypot';
        }
        $time = (int) self::field('vyplneni', 20);
        if ($time > 0 && $time < self::FASTEST) {
            throw new Refused('too_fast', [], 400);
        }
        $row = $this->values() + ['suspicious' => (int) $trapped];
        $this->filter($row);
        try {
            return $this->save($row) ? ($trapped ? 'saved_past' : 'saved') : 'repeated';
        } catch (Refused $e) {
            throw $e;
        } catch (\Throwable $e) {
            // plný disk, práva, nastavení: poptávka se nesmí ztratit, pošle se rovnou
            error_log(Site::LOG . ' ' . Http::id() . ': poptávka se neuložila, posílá se e-mailem. ' . $e->getMessage());
            $this->direct($row);
            $this->row = $row;
            return 'emailed';
        }
    }

    /** Stránka, ze které formulář přišel, prázdná = neznámá nebo cizí. */
    public static function page(): string
    {
        $path = self::field('page_path', 200);
        return preg_match('~^/(?!/)[A-Za-z0-9/_.-]*$~D', $path) && !str_contains($path, '//') ? $path : '';
    }

    /** Hodnota pole, nejvýš o znak delší než $max, ať jde poznat, že je moc dlouhá. */
    private static function field(string $key, int $max): string
    {
        $v = $_POST[$key] ?? '';
        if (!is_string($v)) {
            return '';
        }
        // prohlížeč posílá konec řádku jako CRLF, maxlength ho počítá za jeden znak
        $v = str_replace("\r\n", "\n", mb_scrub($v, 'UTF-8'));
        return mb_substr(trim((string) preg_replace('~[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]~', '', $v)), 0, $max + 1);
    }

    /** Vyplnil past prohlížeč člověku? Pozná se podle skriptu stránky, který měří dobu vyplnění, a jména z písmen. */
    private function human(): bool
    {
        foreach ($this->site->fields() as $f) {
            if ($f['type'] === 'name' && !preg_match("~^\\p{L}+(?:[ .'-]+\\p{L}+)*\\.?$~Du", self::field($f['key'], $f['max']))) {
                return false;
            }
        }
        return str_contains((string) ($_SERVER['HTTP_X_REQUESTED_WITH'] ?? ''), 'fetch') && self::page() !== ''
            && (int) self::field('vyplneni', 20) > 0;
    }

    /**
     * Ověřené hodnoty: sloupce poptávky a ostatní pole v JSON.
     *
     * @return array<string, mixed>
     */
    private function values(): array
    {
        $title = self::field('page_title', 200);
        $row = ['fullName' => '', 'email' => '', 'phone' => '', 'message' => '', 'subject' => '', 'pagePath' => self::page(),
            'pageTitle' => mb_substr($title, 0, 200)];
        $fields = [];
        $lines = [$title, self::field('page_path', 200)];
        foreach ($this->site->fields() as $f) {
            $v = self::field($f['key'], $f['max']);
            $long = mb_strlen($v) > $f['max'];
            if (!in_array($f['type'], ['message', 'textarea'], true)) {
                $lines[] = $v;
            }
            if ($f['type'] === 'choice') {
                $v = array_column($f['options'], 1, 0)[$v] ?? '';
            }
            $reason = match ($f['type']) {
                'name' => $long || mb_strlen($v) < 2 ? 'invalid_name' : null,
                'email' => $long || !filter_var($v, FILTER_VALIDATE_EMAIL) ? 'invalid_email' : null,
                'phone' => $long || !preg_match('~^\+?(?:[ ()/.-]*\d){6,15}$~D', $v) ? 'invalid_phone' : null,
                default => $v === '' ? 'missing_field' : null,
            };
            if ($v === '' && !$f['required']) {
                continue;
            }
            if ($reason !== null && !preg_match('~[\r\n]~', $v)) {
                throw new Refused($reason, [], 400);
            }
            if ($f['type'] === 'message' || $f['type'] === 'textarea') {
                if ($long) {
                    throw new Refused('message_too_long', [], 400);
                }
                $v = str_replace("\r", "\n", $v);
            } else {
                // název ze skrytého pole návštěvník nezkrátí, delší se usekne
                $v = mb_substr($v, 0, $f['max']);
            }
            $column = ['name' => 'fullName', 'email' => 'email', 'phone' => 'phone', 'message' => 'message'][$f['type']] ?? null;
            if ($column !== null) {
                $row[$column] = $v;
                continue;
            }
            $fields[] = ['key' => $f['key'], 'type' => $f['type'], 'label' => $f['label'], 'value' => $v];
            if ($f['key'] === $this->site->web['subject']) {
                $row['subject'] = $v;
            }
        }
        if (preg_grep('~[\r\n]~', $lines)) {
            throw new Refused('header_injection', [], 400);
        }
        return $row + ['fields' => json_encode($fields, JSON_UNESCAPED_UNICODE | JSON_UNESCAPED_SLASHES | JSON_THROW_ON_ERROR)];
    }

    /** @param array<string, mixed> $row */
    private function filter(array $row): void
    {
        $fields = json_decode($row['fields'], true);
        $free = implode("\n", [...array_column($fields, 'value'), $row['message']]);
        if (preg_match(self::SCRIPTS, $row['fullName'] . "\n" . $free)) {
            throw new Refused('spam_script', [], 400);
        }
        $short = implode("\n", array_column(array_filter($fields, static fn (array $f): bool => $f['type'] === 'text'), 'value'));
        if (preg_match('~https?://|www\.|<a\s~i', $row['fullName']) || preg_match('~<a\s~i', $short)) {
            throw new Refused('spam_name_url', [], 400);
        }
        // odkaz na vlastní web nebo na inspiraci ([inquiries] links) je běžná poptávka
        $own = (string) preg_replace('~^www\.~', '', (string) parse_url($this->site->web['url'], PHP_URL_HOST));
        $known = implode('|', array_map(static fn (string $h): string => preg_quote($h, '~'), [$own, ...$this->site->web['links']]));
        if (preg_match_all('~https?://~i', $free)
            - preg_match_all('~https?://(?:[a-z0-9-]+\.)*(?:' . $known . ')(?=[/?#:\s]|$)~i', $free) > self::FOREIGN_LINKS) {
            throw new Refused('spam_links', [], 400);
        }
        if (in_array(strtolower(substr((string) strrchr($row['email'], '@'), 1)), self::DISPOSABLE, true)) {
            throw new Refused('disposable_email', [], 400);
        }
    }

    /**
     * Uloží poptávku i s úlohou na e-mail, false = stejnou jsme před chvílí uložili.
     *
     * @param array<string, mixed> $row
     */
    private function save(array $row): bool
    {
        $db = $this->site->store();
        $client = Http::client((string) ($this->site->config['token'] ?? ''));
        return $db->tx(function () use ($db, $row, $client): bool {
            $now = time();
            $same = ['fullName', 'email', 'phone', 'message', 'fields'];
            $this->row = $db->one('SELECT * FROM inquiries WHERE creationTime > ? AND ' . implode(' AND ', array_map(
                static fn (string $c): string => "$c = ?", $same)), [$now - self::REPEATED, ...array_map(
                    static fn (string $c): string => $row[$c], $same)]);
            if ($this->row !== null) {
                return false;
            }
            if ($db->value("SELECT COUNT(*) FROM attempts WHERE kind = 'inquiry' AND client = ? AND time > ?",
                [$client, $now - 3600]) >= self::HOURLY) {
                throw new Refused('rate_limited', [], 429);
            }
            $id = $db->insert('inquiries', $row + ['creationTime' => $now, 'changeTime' => $now, 'statusId' => Admin::FRESH,
                'search' => Store::searchable($row)]);
            $db->insert('attempts', ['client' => $client, 'kind' => 'inquiry', 'time' => $now]);
            $db->event($id, 'Poptávka přišla z webu.');
            Jobs::add($db, $id);
            $this->row = $row + ['id' => $id, 'creationTime' => $now];
            return true;
        });
    }

    /**
     * Poptávka, kterou nejde uložit, jde majiteli e-mailem hned. Strop e-mailů drží soubor v dočasné složce.
     *
     * @param array<string, mixed> $row
     */
    private function direct(array $row): void
    {
        $file = sys_get_temp_dir() . '/cms-poptavky-' . md5($this->site->root) . '.json';
        $times = json_decode(is_file($file) ? (string) @file_get_contents($file) : '', true);
        $times = array_values(array_filter(is_array($times) ? $times : [], static fn (mixed $t): bool => is_int($t) && $t > time() - 86400));
        try {
            if (Jobs::full($times)) {
                throw new RemoteError('Strop e-mailů je vyčerpaný.', false);
            }
            Notice::send($this->site, $row);
        } catch (RemoteError | SetupError $e) {
            throw new Refused('save_failed', ['note' => $e->getMessage()], 500);
        }
        @file_put_contents($file, json_encode([...$times, time()]), LOCK_EX);
    }
}
