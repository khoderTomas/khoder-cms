<?php
declare(strict_types=1);

namespace Cms\Inquiries;

use Cms\Letter;
use Cms\SetupError;
use Cms\Smtp;

/** E-mail o nové poptávce pro majitele webu. Zákazníkovi web nic neposílá: přes formulář by šlo psát cizím lidem. */
final class Notice
{
    /**
     * @param array<string, mixed> $row poptávka z evidence, bez id = do evidence se ji nepodařilo zapsat
     * @return list<string> proč ji některý z příjemců nedostane
     */
    public static function send(Site $site, array $row): array
    {
        $to = array_values(array_filter((array) ($site->config['to'] ?? [])));
        if (!$to) {
            throw new SetupError('V nastavení poptávek chybí příjemce (to).');
        }
        $mail = (array) ($site->config['mail'] ?? []);
        $smtp = new Smtp($mail, 'poptávek');
        $name = (string) ($mail['fromName'] ?? '') ?: (string) parse_url($site->web['url'], PHP_URL_HOST);
        return $smtp->send($to, self::letter($site, $row)->build($mail['from'], $name, $to, $row['email'] ?: $mail['from']));
    }

    /** @param array<string, mixed> $row */
    private static function letter(Site $site, array $row): Letter
    {
        $columns = ['name' => $row['fullName'], 'email' => $row['email'], 'phone' => $row['phone']];
        $values = array_column(json_decode($row['fields'], true), 'value', 'key');
        $rows = $texts = [];
        $kind = '';
        foreach ($site->fields() as $f) {
            $v = $columns[$f['type']] ?? $values[$f['key']] ?? '';
            if ($f['type'] === 'message') {
                $texts[] = [$f['label'], $row['message'] ?: '(bez textu)'];
            } elseif ($v !== '' && $f['type'] === 'textarea') {
                $texts[] = [$f['label'], $v];
            } elseif ($v !== '') {
                $rows[] = [$f['label'], $v];
                $kind = $kind ?: ($f['type'] === 'choice' ? $v : '');
            }
        }
        // do předmětu jen začátek dlouhého odkazu, celý je v těle
        $about = mb_strimwidth($row['subject'] ?: $kind, 0, 60, '…');
        $m = new Letter(($row['suspicious'] ? '[zachyceno filtrem] ' : '') . 'Poptávka z webu: '
            . implode(', ', array_filter([$about, $row['fullName'] ?: $row['email']])));
        $m->p('Z webu přišla nová poptávka.')->rows($rows);
        foreach ($texts as [$label, $text]) {
            $m->h($label)->p($text);
        }
        $source = (new Measurement($site))->source($row);
        if ($source !== '') {
            $m->h('Odkud zákazník přišel')->p($source);
        }
        if ($row['suspicious']) {
            $m->p('Bylo vyplněné i skryté pole, do kterého píšou roboti. Nejspíš ho doplnil prohlížeč, ale může jít o spam.');
        }
        $editor = (string) ($site->config['overviewUrl'] ?? '');
        if (!isset($row['id'])) {
            $m->p('Poptávku se nepodařilo uložit do editoru, máte ji jen v tomhle e-mailu. Dejte prosím vědět správci webu.');
        } elseif ($editor !== '') {
            $m->link('Otevřít poptávku v editoru', $editor . (str_contains($editor, '?') ? '&' : '?') . 'id=' . $row['id']);
        }
        if ($row['pagePath'] !== '') {
            $m->link('Stránka, ze které přišla', $site->url($row['pagePath']));
        }
        return $row['email'] === '' ? $m : $m->p('Když na tenhle e-mail odpovíte, odpověď půjde rovnou zákazníkovi.');
    }
}
