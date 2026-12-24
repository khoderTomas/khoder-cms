<?php
declare(strict_types=1);

namespace Cms;

/** Odeslání jednoho e-mailu přes SMTP s přihlášením. Šifrované spojení je povinné, výjimka je jen vlastní počítač. */
final class Smtp
{
    /** @var resource */
    private $socket;
    private int $code = 0;

    /**
     * @param array<string, mixed> $config klíče host, port, user, password, from a nepovinný helo (jméno v EHLO,
     *     výchozí je jméno serveru)
     * @param string $module čí nastavení to je, do hlášky (2. pád)
     */
    public function __construct(private readonly array $config, string $module)
    {
        foreach (['host', 'from'] as $k) {
            if (empty($config[$k])) {
                throw new SetupError("V nastavení $module chybí mail.$k.");
            }
        }
    }

    /**
     * Pošle zprávu. Když server některého z více příjemců odmítne, ostatním odejde.
     *
     * @param string|list<string> $to
     * @return list<string> proč některý příjemce zprávu nedostane
     */
    public function send(string|array $to, string $message): array
    {
        $to = (array) $to;
        $host = (string) $this->config['host'];
        $port = (int) ($this->config['port'] ?? 587);
        $local = in_array($host, ['127.0.0.1', 'localhost'], true);
        // IPv4 napřímo: server bez záznamu PTR pro IPv6 by pošta po IPv6 odmítala. Certifikát se ověřuje na jméno
        $ip = $local ? '127.0.0.1' : gethostbyname($host);
        $tls = ['peer_name' => $host, 'SNI_enabled' => true]
            + (Http::$caFile === null ? [] : ['cafile' => Http::$caFile]);
        $s = @stream_socket_client(($port === 465 ? 'ssl' : 'tcp') . "://$ip:$port", $code, $error, 15, STREAM_CLIENT_CONNECT,
            stream_context_create(['ssl' => $tls]));
        if ($s === false) {
            throw new RemoteError("Poštovní server $host neodpovídá: $error", false);
        }
        $this->socket = $s;
        stream_set_timeout($s, 20);
        try {
            $this->expect(220);
            $features = $this->hello();
            if ($port !== 465 && !$local) {
                $this->command('STARTTLS', 220);
                if (stream_socket_enable_crypto($s, true, STREAM_CRYPTO_METHOD_TLS_CLIENT) !== true) {
                    throw new RemoteError("Poštovní server $host nemá platné šifrované spojení.", false);
                }
                $features = $this->hello();
            }
            if (!empty($this->config['user'])) {
                $this->login($features);
            }
            $this->command('MAIL FROM:<' . $this->config['from'] . '>', 250, 'odesílatele ' . $this->config['from']);
            $refused = $codes = [];
            foreach ($to as $address) {
                try {
                    $this->command("RCPT TO:<$address>", 250, "adresu $address");
                } catch (RemoteError $e) {
                    $refused[] = $e->getMessage();
                    $codes[] = $this->code;
                }
            }
            if (count($refused) === count($to)) {
                // jen tady jde o adresu příjemce: když server trvale (5xx) odmítl všechny, nemá cenu zprávu opakovat
                throw new RemoteError(implode(' ', $refused), true, min($codes));
            }
            $this->command('DATA', 354);
            // řádek, který začíná tečkou, by zprávu ukončil
            fwrite($s, preg_replace('~^\.~m', '..', $message) . "\r\n.\r\n");
            $this->expect(250);
            fwrite($s, "QUIT\r\n");
            return $refused;
        } finally {
            fclose($s);
        }
    }

    private function hello(): string
    {
        return $this->command('EHLO ' . (($this->config['helo'] ?? '') ?: gethostname() ?: 'localhost'), 250);
    }

    private function login(string $features): void
    {
        $user = (string) $this->config['user'];
        $password = (string) ($this->config['password'] ?? '');
        if (preg_match('~AUTH[ =][^\n]*\bPLAIN\b~i', $features)) {
            $this->command('AUTH PLAIN ' . base64_encode("\0$user\0$password"), 235, 'AUTH PLAIN');
            return;
        }
        $this->command('AUTH LOGIN', 334);
        $this->command(base64_encode($user), 334, 'AUTH LOGIN');
        $this->command(base64_encode($password), 235, 'AUTH LOGIN');
    }

    private function command(string $line, int $code, ?string $name = null): string
    {
        fwrite($this->socket, "$line\r\n");
        return $this->expect($code, $name ?? $line);
    }

    /** $name = co se do chyby smí napsat (přihlašovací údaje ne). */
    private function expect(int $code, string $name = 'spojení'): string
    {
        $out = '';
        $this->code = 0;                            // bez odpovědi nesmí zůstat kód té minulé
        do {
            $line = fgets($this->socket, 2048);
            if ($line === false) {
                throw new RemoteError("Poštovní server přerušil spojení ($name).");
            }
            $out .= $line;
        } while (isset($line[3]) && $line[3] === '-');
        $this->code = (int) substr($line, 0, 3);
        if ($this->code !== $code) {
            throw new RemoteError("Poštovní server odmítl $name: " . trim($line));
        }
        return $out;
    }
}
