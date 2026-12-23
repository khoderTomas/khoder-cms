<?php
declare(strict_types=1);

namespace Cms\Shop;

use Cms\Module;
use Cms\SetupError;

/** Nastavení na serveru, data z nasazených stránek webu a to, co z nich plyne. */
final class Shop extends Module
{
    protected const FILE = 'prodej';
    protected const ENV = 'CMS_SHOP_CONFIG';
    protected const OF = 'prodeje';

    private ?Store $store = null;
    /** @var array<string, Gateway> */
    private array $gateways = [];

    public function store(): Store
    {
        return $this->store ??= new Store($this->database());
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
}
