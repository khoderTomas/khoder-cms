<?php
declare(strict_types=1);

namespace Cms;

/** Chybí nebo nesedí nastavení na serveru. Zákazník uvidí obecnou hlášku, správce tenhle text. */
final class SetupError extends \RuntimeException
{
    /** Text do logu serveru, smí v něm být cesta na disku. */
    public readonly string $log;

    public function __construct(string $message, ?string $log = null, ?\Throwable $previous = null)
    {
        parent::__construct($message, 0, $previous);
        $this->log = $log ?? $message;
    }
}

/**
 * Požadavek nejde splnit. Důvod je errorCode odpovědi, text k němu má stránka webu (data-prodej-error) nebo přehled.
 * Chyby v polích nese $fields: cesta v těle požadavku → missing, nebo invalid.
 */
final class Refused extends \RuntimeException
{
    /**
     * @param array<string, mixed> $data co k důvodu patří (nová cena, do kdy kus někdo drží)
     * @param array<string, string> $fields
     */
    public function __construct(
        public readonly string $reason,
        public readonly array $data = [],
        public readonly int $status = 409,
        public readonly array $fields = [],
    ) {
        parent::__construct($reason);
    }

    /** @param array<string, string> $fields */
    public static function fields(array $fields): self
    {
        return new self('invalid-request-data', [], 422, $fields);
    }
}

/** Brána nebo dopravce neodpověděli, nebo odmítli. */
class RemoteError extends \RuntimeException
{
    /**
     * @param bool $sent mohl druhý server požadavek dostat? Když ano a odpověď nepřišla, nejde ho slepě opakovat
     * @param int $status HTTP stav odpovědi, 0 = odpověď nepřišla
     */
    public function __construct(string $message, public readonly bool $sent = true, public readonly int $status = 0)
    {
        parent::__construct($message);
    }
}
