<?php
declare(strict_types=1);

namespace Cms;

/** Volání ven (cURL) a odpovědi dovnitř. */
final class Http
{
    /** Chyby, při kterých požadavek ze serveru vůbec neodešel (jméno, spojení, TLS). */
    private const NOT_SENT = [CURLE_COULDNT_RESOLVE_PROXY, CURLE_COULDNT_RESOLVE_HOST, CURLE_COULDNT_CONNECT,
        CURLE_SSL_CONNECT_ERROR, CURLE_SSL_CACERT, CURLE_SSL_CERTPROBLEM];

    public static ?string $caFile = null;

    /**
     * @param list<string> $headers
     * @return array{0: int, 1: string} stav a tělo odpovědi
     */
    public static function send(string $method, string $url, array $headers = [], ?string $body = null, int $timeout = 25): array
    {
        $c = curl_init($url);
        curl_setopt_array($c, [
            CURLOPT_CUSTOMREQUEST => $method,
            CURLOPT_HTTPHEADER => $headers,
            CURLOPT_RETURNTRANSFER => true,
            CURLOPT_FOLLOWLOCATION => false,
            CURLOPT_CONNECTTIMEOUT => 8,
            CURLOPT_TIMEOUT => $timeout,
        ]);
        if ($body !== null) {
            curl_setopt($c, CURLOPT_POSTFIELDS, $body);
        }
        if (self::$caFile !== null) {
            curl_setopt($c, CURLOPT_CAINFO, self::$caFile);
        }
        $out = curl_exec($c);
        if (!is_string($out)) {
            $host = (string) parse_url($url, PHP_URL_HOST);
            throw new RemoteError("$host neodpovídá: " . curl_error($c), !in_array(curl_errno($c), self::NOT_SENT, true));
        }
        return [(int) curl_getinfo($c, CURLINFO_RESPONSE_CODE), $out];
    }

    /** Číslo požadavku do odpovědi i do logu, ať k chybě jde najít její řádek. */
    public static function id(): string
    {
        static $id = null;
        return $id ??= bin2hex(random_bytes(8));
    }

    /** Otisk adresy návštěvníka na počítání pokusů, adresa sama se neukládá. IPv6 po /64, tolik má jedna přípojka. */
    public static function client(string $key): string
    {
        $ip = (string) inet_pton((string) ($_SERVER['REMOTE_ADDR'] ?? '0.0.0.0'));
        return substr(hash_hmac('sha256', strlen($ip) === 16 ? substr($ip, 0, 8) : $ip, $key), 0, 24);
    }

    /**
     * Odpověď v obálce {data, errors, metadata}, jakou má Shoptet API.
     *
     * @param ?array<string, mixed> $data
     * @param ?list<array{errorCode: string, message: string, instance: string}> $errors
     */
    public static function json(?array $data, int $status = 200, ?array $errors = null): void
    {
        self::reply(json_encode(['data' => $data, 'errors' => $errors, 'metadata' => ['requestId' => self::id()]],
            JSON_UNESCAPED_UNICODE | JSON_UNESCAPED_SLASHES | JSON_THROW_ON_ERROR), 'application/json; charset=utf-8', $status);
    }

    /** Odmítnutý požadavek: chyba za každé pole, které nesedí, jinak jedna s důvodem. $message = null: kód stačí. */
    public static function refuse(Refused $e, ?string $message): void
    {
        $errors = [];
        foreach ($e->fields as $path => $what) {
            $errors[] = ['errorCode' => $e->reason, 'message' => $message ?? $what, 'instance' => "data.$path"];
        }
        self::json($e->data ?: null, $e->status, $errors ?: [['errorCode' => $e->reason, 'message' => $message ?? $e->reason, 'instance' => '']]);
    }

    /**
     * Pošle odpověď a pod PHP-FPM uvolní spojení: e-mail nebo zásilka se dodělá potom, zákazník ani brána
     * na ně nečekají.
     */
    public static function reply(string $body, string $type, int $status = 200): void
    {
        http_response_code($status);
        header('Content-Type: ' . $type);
        header('Cache-Control: no-store');
        header('X-Content-Type-Options: nosniff');
        header('X-Robots-Tag: noindex');
        header('Content-Length: ' . strlen($body));
        echo $body;
        self::finish();
    }

    /** Zpět na stránku webu po formuláři bez JavaScriptu. */
    public static function redirect(string $location): void
    {
        header('Cache-Control: no-store');
        header('Location: ' . $location, true, 303);
        self::finish();
    }

    private static function finish(): void
    {
        if (function_exists('fastcgi_finish_request')) {
            fastcgi_finish_request();
        }
    }
}
