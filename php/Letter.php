<?php
declare(strict_types=1);

namespace Cms;

/** E-mail složený z odstavců, tabulky a odkazů. Textová i HTML podoba vzniká z týchž dat, nemůžou se rozejít. */
final class Letter
{
    private string $text = '';
    private string $html = '';
    /** @var list<array{0: string, 1: string}> */
    private array $files = [];

    public function __construct(public readonly string $subject)
    {
    }

    public function p(string $text): self
    {
        $this->text .= $text . "\n\n";
        $this->html .= '<p style="margin:0 0 16px">' . nl2br(self::esc($text), false) . "</p>\n";
        return $this;
    }

    public function h(string $text): self
    {
        $this->text .= mb_strtoupper($text) . "\n";
        $this->html .= '<p style="margin:28px 0 8px;font-weight:bold">' . self::esc($text) . "</p>\n";
        return $this;
    }

    /**
     * @param list<array{0: string, 1: string}> $rows
     * @param bool $sum poslední řádek je součet
     */
    public function rows(array $rows, bool $sum = false): self
    {
        $this->html .= '<table role="presentation" cellpadding="0" cellspacing="0" style="width:100%;margin:0 0 16px;border-collapse:collapse">';
        foreach ($rows as $i => [$k, $v]) {
            $last = $sum && $i === count($rows) - 1;
            $style = 'padding:8px 0;border-top:1px solid #dddddd;vertical-align:top' . ($last ? ';font-weight:bold' : '');
            $this->text .= "$k: $v\n";
            $this->html .= "<tr><td style=\"$style;padding-right:16px\">" . self::esc($k) . "</td><td style=\"$style;text-align:right\">"
                . nl2br(self::esc($v), false) . '</td></tr>';
        }
        $this->text .= "\n";
        $this->html .= "</table>\n";
        return $this;
    }

    public function link(string $label, string $url): self
    {
        $this->text .= "$label: $url\n\n";
        $this->html .= '<p style="margin:0 0 16px"><a href="' . self::esc($url) . '" style="color:#111111;font-weight:bold">'
            . self::esc($label) . "</a></p>\n";
        return $this;
    }

    public function attach(string $name, string $text): self
    {
        $this->files[] = [$name, $text];
        return $this;
    }

    /**
     * Celá zpráva pro SMTP.
     *
     * @param string|list<string> $to
     */
    public function build(string $from, string $fromName, string|array $to, string $replyTo): string
    {
        $mixed = 'm' . bin2hex(random_bytes(12));
        $alt = 'a' . bin2hex(random_bytes(12));
        $html = "<!doctype html>\n<html lang=\"cs\"><head><meta charset=\"utf-8\"><title>" . self::esc($this->subject)
            . "</title></head>\n<body style=\"margin:0;padding:24px 16px;background:#ffffff;color:#111111;"
            . "font:16px/1.5 Arial,Helvetica,sans-serif\">\n<div style=\"max-width:560px;margin:0 auto\">\n"
            . $this->html . "</div>\n</body></html>\n";
        $out = [
            'Date: ' . date('r'),
            'From: ' . self::name($fromName) . " <$from>",
            'To: ' . implode(', ', array_map(static fn (string $a): string => "<$a>", (array) $to)),
            "Reply-To: <$replyTo>",
            'Subject: ' . self::word($this->subject),
            'Message-ID: <' . bin2hex(random_bytes(16)) . '@' . substr((string) strrchr($from, '@'), 1) . '>',
            'MIME-Version: 1.0',
            'Auto-Submitted: auto-generated',
            "Content-Type: multipart/mixed; boundary=\"$mixed\"",
            '',
            "--$mixed",
            "Content-Type: multipart/alternative; boundary=\"$alt\"",
            '',
            "--$alt",
            ...self::part('text/plain; charset=utf-8', $this->text),
            "--$alt",
            ...self::part('text/html; charset=utf-8', $html),
            "--$alt--",
        ];
        foreach ($this->files as [$name, $text]) {
            array_push($out, "--$mixed", ...self::part("text/plain; charset=utf-8; name=\"$name\"", "\u{feff}" . $text,
                "Content-Disposition: attachment; filename=\"$name\""));
        }
        $out[] = "--$mixed--";
        return implode("\r\n", $out);
    }

    /** @return list<string> */
    private static function part(string $type, string $body, string ...$headers): array
    {
        return ["Content-Type: $type", 'Content-Transfer-Encoding: base64', ...$headers, '',
            rtrim(chunk_split(base64_encode(str_replace("\n", "\r\n", str_replace("\r\n", "\n", $body))), 76, "\r\n"))];
    }

    private static function word(string $s): string
    {
        $s = preg_replace('~[\r\n]+~', ' ', $s);
        return preg_match('~^[\x20-\x7e]*$~', (string) $s) ? (string) $s
            : mb_encode_mimeheader((string) $s, 'UTF-8', 'B', "\r\n", 9);
    }

    private static function name(string $s): string
    {
        return preg_match('~^[A-Za-z0-9 ]+$~', $s) ? $s : self::word($s);
    }

    private static function esc(string $s): string
    {
        return htmlspecialchars($s, ENT_QUOTES | ENT_SUBSTITUTE, 'UTF-8');
    }

    /** Text stránky webu (obsah <main>) pro přílohu: nadpisy, odstavce, odrážky a adresy odkazů. */
    public static function plain(string $html): string
    {
        $doc = new \DOMDocument();
        @$doc->loadHTML('<?xml encoding="utf-8"?>' . $html, LIBXML_NONET | LIBXML_NOERROR);
        $main = $doc->getElementsByTagName('main')->item(0) ?? $doc->getElementsByTagName('body')->item(0);
        $out = $main === null ? '' : self::walk($main, '');
        $out = preg_replace(['~[ \t]+~', '~ *\n *~', '~\n{3,}~'], [' ', "\n", "\n\n"], $out);
        return trim((string) $out) . "\n";
    }

    private static function walk(\DOMNode $node, string $mark): string
    {
        $out = '';
        $n = 0;
        foreach ($node->childNodes as $c) {
            if ($c instanceof \DOMText) {
                $out .= preg_replace('~\s+~u', ' ', str_replace("\u{a0}", ' ', $c->data));
                continue;
            }
            if (!$c instanceof \DOMElement || in_array($c->tagName, ['script', 'style', 'template', 'svg'], true)
                || $c->hasAttribute('hidden')) {
                continue;
            }
            $inner = self::walk($c, $c->tagName === 'ol' ? '1' : ($c->tagName === 'ul' ? '-' : ''));
            $href = $c->getAttribute('href');
            $out .= match (true) {
                $c->tagName === 'br' => "\n",
                $c->tagName === 'li' => "\n" . ($mark === '1' ? ++$n . '. ' : '- ') . trim($inner),
                $c->tagName === 'a' && str_starts_with($href, 'http') && !str_contains($inner, $href) => "$inner ($href)",
                in_array($c->tagName, ['h1', 'h2', 'h3', 'p', 'div', 'section', 'ul', 'ol', 'table', 'tr', 'header', 'article',
                    'address', 'dl', 'dt', 'dd', 'blockquote'], true) => "\n\n" . trim($inner) . "\n\n",
                default => $inner,
            };
        }
        return $out;
    }
}
