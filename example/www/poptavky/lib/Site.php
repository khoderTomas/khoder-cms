<?php
declare(strict_types=1);

namespace Cms\Inquiries;

use Cms\Http;
use Cms\Module;

/** Nastavení poptávek: pole formuláře z cms.toml (web.php) a to, co je jen na serveru. */
final class Site extends Module
{
    public const LOG = 'Poptavky';                   // jméno modulu v logu PHP

    protected const FILE = 'poptavky';
    protected const ENV = 'CMS_INQUIRIES_CONFIG';
    protected const OF = 'poptávek';

    private ?Store $store = null;

    public function store(): Store
    {
        return $this->store ??= new Store($this->database());
    }

    /** @return list<array{key: string, label: string, type: string, required: bool, max: int, options: list<array{0: string, 1: string}>}> */
    public function fields(): array
    {
        return $this->web['fields'];
    }

    /** Popisek pole, které říká, o co jde ([inquiries] subject), null = web takové pole nemá. */
    public function subjectLabel(): ?string
    {
        foreach ($this->fields() as $f) {
            if ($f['key'] === $this->web['subject']) {
                return $f['label'];
            }
        }
        return null;
    }

    /** Hosty, ze kterých smí formulář přijít: web sám s www i bez něj a hosts z nastavení. */
    public function knows(string $host): bool
    {
        $bare = static fn (string $h): string => (string) preg_replace('~^www\.~', '', strtolower($h));
        $own = [(string) parse_url($this->web['url'], PHP_URL_HOST), ...array_map(strval(...), (array) ($this->config['hosts'] ?? []))];
        return $host !== '' && in_array($bare($host), array_map($bare, $own), true);
    }

    /**
     * Jeden řádek JSON o každém odeslání formuláře do souboru log z nastavení. Odmítnuté poptávky se neukládají
     * a z logu webu poznat nejdou. Bez osobních údajů.
     */
    public function log(string $outcome, string $page, string $note): void
    {
        $file = (string) ($this->config['log'] ?? '');
        if ($file === '') {
            return;
        }
        $line = json_encode(['ts' => date('c'), 'outcome' => $outcome, 'page' => $page, 'note' => $note],
            JSON_UNESCAPED_UNICODE | JSON_UNESCAPED_SLASHES | JSON_INVALID_UTF8_SUBSTITUTE);
        if (@file_put_contents($file, $line . "\n", FILE_APPEND | LOCK_EX) === false) {
            error_log(self::LOG . ' ' . Http::id() . ": log $file nejde zapsat");
        }
    }
}
