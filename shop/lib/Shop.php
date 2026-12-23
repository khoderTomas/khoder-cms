<?php
declare(strict_types=1);

namespace Cms\Shop;

/** Nastavení na serveru, data z nasazených stránek webu a to, co z nich plyne. */
final class Shop
{
    private ?Store $store = null;
    /** @var array<string, Gateway> */
    private array $gateways = [];

    /**
     * @param array<string, mixed> $config soubor <složka webu>.prodej.php, jen na serveru
     * @param array<string, string> $web web.php z buildu
     */
    public function __construct(
        public readonly array $config,
        public readonly array $web,
        public readonly string $root,
    ) {
        date_default_timezone_set((string) ($config['timezone'] ?? 'Europe/Prague'));
        Http::$caFile = $config['caFile'] ?? null;
    }

    /** Nastavení leží vedle složky webu, ne v ní: /var/www/web → /var/www/web.prodej.php. */
    public static function open(): self
    {
        $dir = dirname(__DIR__);
        $web = is_file("$dir/web.php") ? require "$dir/web.php" : null;
        if (!is_array($web)) {
            throw new SetupError('Chybí ' . basename($dir) . '/web.php, píše ho build webu.');
        }
        $root = str_replace("\\", "/", (string) realpath("$dir/{$web['root']}"));
        $file = (string) ($_SERVER['CMS_SHOP_CONFIG'] ?? '') ?: (string) getenv('CMS_SHOP_CONFIG') ?: "$root.prodej.php";
        $config = is_file($file) && is_readable($file) ? require $file : null;
        if (!is_array($config)) {
            throw new SetupError("Chybí nastavení prodeje $file, nebo ho uživatel PHP nepřečte.");
        }
        return new self($config, $web, $root);
    }

    public function store(): Store
    {
        $path = (string) ($this->config['database'] ?? '');
        if ($path === '' || str_starts_with($path, $this->root . '/')) {
            throw new SetupError('Nastavení database musí být cesta k souboru mimo složku webu.');
        }
        return $this->store ??= new Store($path);
    }

    /** Kód brány, přes kterou se platí nové objednávky. */
    public function gatewayCode(): string
    {
        return (string) ($this->config['gateway'] ?? 'stripe');
    }

    public function gateway(?string $code = null): Gateway
    {
        $code ??= $this->gatewayCode();
        return $this->gateways[$code] ??= match ($code) {
            'stripe' => new Stripe($this->need('stripe', 'secretKey'), (string) ($this->config['stripe']['webhookSecret'] ?? ''),
                (string) ($this->config['stripe']['api'] ?? 'https://api.stripe.com')),
            default => throw new SetupError("Neznámá platební brána $code."),
        };
    }

    public function carrier(string $code): Carrier
    {
        return match ($code) {
            'zasilkovna' => new Packeta($this->need('zasilkovna', 'apiKey'), $this->need('zasilkovna', 'apiPassword'),
                $this->config['zasilkovna']),
            default => throw new SetupError("Neznámý dopravce $code."),
        };
    }

    private function need(string $section, string $key): string
    {
        $v = $this->config[$section][$key] ?? '';
        return is_string($v) && $v !== '' ? $v : throw new SetupError("V nastavení prodeje chybí $section.$key.");
    }

    // ── stránky webu ──
    /** JSON blok data-prodej="…" ze stránky, null = stránka nebo blok není. */
    private function block(string $page, string $name): ?array
    {
        $html = $this->page($page);
        if ($html === null || !preg_match('~<script type="application/json" data-prodej="' . $name . '">(.*?)</script>~s',
            $html, $m)) {
            return null;
        }
        $data = json_decode($m[1], true);
        return is_array($data) ? $data : null;
    }

    public function page(string $rel): ?string
    {
        $path = $this->root . '/' . $rel;
        $html = is_file($path) ? file_get_contents($path) : false;
        return $html === false ? null : $html;
    }

    /**
     * Kus, který jde koupit, podle jeho stránky na webu: produkt v tvaru Shoptet API s jednou variantou. Null = není
     * na prodej.
     */
    public function product(string $code): ?array
    {
        if (!preg_match('~^[a-z0-9][a-z0-9-]{0,63}$~', $code)) {
            return null;
        }
        $p = $this->block(str_replace('{id}', $code, $this->web['product']), 'product');
        $v = $p['variants'][0] ?? null;
        return is_array($v) && ($v['code'] ?? null) === $code && Money::minor($v['price'] ?? null) > 0 ? $p : null;
    }

    /** Kontakty, fakturační údaje, měna, plátcovství a způsoby dopravy ze stránky objednávky (tvar GET /api/eshop). */
    public function eshop(): array
    {
        return $this->block($this->web['order'], 'eshop')
            ?? throw new SetupError('Stránka ' . $this->web['order'] . ' nemá blok s nastavením prodeje.');
    }

    /**
     * Způsoby dopravy, kterými jde kus poslat, s cenou price v haléřích a sazbou vatRate z prvního stupně ceníku, do
     * kterého se kus vejde. Balík pro dopravce potřebuje hmotnost. Totéž pravidlo má shop.py (fits).
     *
     * @param array<string, mixed> $product
     * @return array<string, array<string, mixed>>
     */
    public function shippingMethods(array $product): array
    {
        $grams = self::grams($product['variants'][0]['weight'] ?? null);
        $out = [];
        foreach ($this->eshop()['shippingMethods'] ?? [] as $m) {
            if ($m['shippingCompany'] !== null && $grams === null) {
                continue;
            }
            foreach ($m['priceList']['priceTiers'] as $tier) {
                $until = self::grams($tier['weightUntil'] ?? null);
                if ($until === null || $grams === null || $grams <= $until) {
                    $out[$m['guid']] = $m + ['price' => (int) Money::minor($tier['price']), 'vatRate' => $tier['vatRate']];
                    break;
                }
            }
        }
        return $out;
    }

    /** „3.200“ kg na gramy, prázdné = null. */
    public static function grams(?string $kg): ?int
    {
        return $kg === null || $kg === '' ? null : (int) round((float) $kg * 1000);
    }

    /** „62.0“ cm na milimetry, prázdné = null. */
    public static function millimetres(?string $cm): ?int
    {
        return $cm === null || $cm === '' ? null : (int) round((float) $cm * 10);
    }

    public function url(string $path): string
    {
        return $this->web['url'] . $path;
    }

    // ── časy ──
    /** Čas do dokumentu, ve tvaru Shoptet API: 2026-12-22T10:15:00+0100. */
    public static function time(?int $time): ?string
    {
        return $time === null ? null : date('Y-m-d\TH:i:sO', $time);
    }

    /** Čas pro lidi do e-mailu. */
    public static function date(int $time, bool $clock = true): string
    {
        return date($clock ? "j.\u{a0}n.\u{a0}Y H:i" : "j.\u{a0}n.\u{a0}Y", $time);
    }
}
