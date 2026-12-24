<?php
declare(strict_types=1);

namespace Cms\Inquiries;

use Cms\Refused;

/** Přehled poptávek pro editor webu. Volá ho jen server editoru s tokenem (sprava.php). Tvar odpovědí popisuje inquiries.py. */
final class Admin
{
    public const FRESH = 1;
    public const DONE = 2;
    /** První stav čeká na vyřízení, poslední je vyřízeno. */
    private const STATUSES = [
        ['id' => self::FRESH, 'name' => 'Nová', 'plural' => 'Nové'],
        ['id' => self::DONE, 'name' => 'Vyřízená', 'plural' => 'Vyřízené'],
    ];
    private const PAGE = 30;
    private const TODO = 50;

    private readonly Store $db;

    /** @param string $user kdo v editoru pracuje, zapisuje se do historie poptávky */
    public function __construct(private readonly Site $site, private readonly string $user = '')
    {
        $this->db = $site->store();
    }

    // ── čtení ──
    /** Kolik poptávek čeká na vyřízení. */
    public function count(): int
    {
        return (int) $this->db->value('SELECT COUNT(*) FROM inquiries WHERE statusId = ?', [self::FRESH]);
    }

    /** @param string $list id stavu, jinak všechny */
    public function overview(string $list, string $q, int $page): array
    {
        [$where, $params] = ['1', []];
        if (in_array($list, array_map(strval(...), array_column(self::STATUSES, 'id')), true)) {
            [$where, $params] = ['statusId = ?', [(int) $list]];
        }
        if ($q !== '') {
            $like = static fn (string $s): string => '%' . strtr(mb_strtolower($s), ['%' => '\%', '_' => '\_', '\\' => '\\\\']) . '%';
            // telefon se hledá i bez mezer
            $where .= " AND (search LIKE ? ESCAPE '\\'" . (preg_match('~^[+\d ]+$~', $q) ? " OR search LIKE ? ESCAPE '\\')" : ')');
            array_push($params, $like($q), ...(preg_match('~^[+\d ]+$~', $q) ? [$like(str_replace(' ', '', $q))] : []));
        }
        $total = (int) $this->db->value("SELECT COUNT(*) FROM inquiries WHERE $where", $params);
        $pages = max(1, (int) ceil($total / self::PAGE));
        $page = min(max(1, $page), $pages);
        $counts = ['all' => (int) $this->db->value('SELECT COUNT(*) FROM inquiries')];
        foreach (self::STATUSES as $s) {
            $counts[$s['id']] = (int) $this->db->value('SELECT COUNT(*) FROM inquiries WHERE statusId = ?', [$s['id']]);
        }
        $lost = $this->db->one("SELECT COUNT(*) AS failed, MAX(id) AS last FROM jobs WHERE status = 'failed'");
        return [
            'options' => $this->options(),
            'counts' => $counts,
            'todo' => $this->rows('statusId = ?', [self::FRESH], self::TODO, 0),
            'inquiries' => $this->rows($where, $params, self::PAGE, ($page - 1) * self::PAGE),
            'paginator' => ['totalCount' => $total, 'page' => $page, 'pageCount' => $pages, 'itemsPerPage' => self::PAGE],
            'mail' => $lost['failed'] === 0 ? null : ['failed' => $lost['failed'],
                'error' => $this->db->value('SELECT error FROM jobs WHERE id = ?', [$lost['last']])],
        ];
    }

    /** Co stránka ukazuje a co na ní jde dělat. */
    private function options(): array
    {
        $months = (int) $this->site->web['keepMonths'];
        return [
            'statuses' => self::STATUSES,
            'actions' => ['status', 'notes', 'delete', 'email'],
            'subject' => $this->site->subjectLabel(),
            'none' => $this->site->web['noSubject'],
            'search' => 'Jméno, e-mail nebo slovo ze zprávy',
            'note' => $months === 0 ? null : 'Poptávky starší než ' . match (true) {
                $months === 1 => 'měsíc',
                $months < 5 => "$months\u{a0}měsíce",
                default => "$months\u{a0}měsíců",
            } . ' se mažou samy.',
            'empty' => 'Až někdo vyplní formulář na webu, přijde vám e-mail a poptávka se ukáže tady.',
        ];
    }

    /**
     * @param list<mixed> $params
     * @return list<array<string, mixed>>
     */
    private function rows(string $where, array $params, int $limit, int $from): array
    {
        return array_map($this->row(...),
            $this->db->all("SELECT * FROM inquiries WHERE $where ORDER BY id DESC LIMIT ? OFFSET ?", [...$params, $limit, $from]));
    }

    /**
     * Co má poptávka stejné v seznamu i v detailu.
     *
     * @param array<string, mixed> $x
     */
    private function row(array $x): array
    {
        $kind = null;
        foreach (json_decode($x['fields'], true) as $f) {
            $kind ??= $f['type'] === 'choice' ? $f['value'] : null;
        }
        return ['id' => $x['id'], 'creationTime' => Site::time($x['creationTime']), 'changeTime' => Site::time($x['changeTime']),
            'closedTime' => Site::time($x['closedTime']), 'fullName' => $x['fullName'], 'email' => $x['email'], 'phone' => $x['phone'],
            'message' => $x['message'], 'kind' => $kind,
            // fotku a adresu doplní editor z kolekce
            'subject' => $x['subject'] === '' ? null : ['name' => $x['subject'], 'image' => null, 'url' => null],
            'page' => ['title' => $x['pageTitle'], 'path' => $x['pagePath'], 'url' => $x['pagePath'] === '' ? null : $this->site->url($x['pagePath'])],
            'status' => ['id' => $x['statusId'], 'name' => array_column(self::STATUSES, 'name', 'id')[$x['statusId']]],
            'suspicious' => (bool) $x['suspicious'], 'link' => null,
            // upozornění, které zatím neodešlo (waiting), nebo už se samo nepošle (failed)
            'mail' => $this->db->value("SELECT IIF(status = 'failed', status, 'waiting') FROM jobs
                WHERE inquiryId = ? AND error IS NOT NULL", [$x['id']])];
    }

    public function detail(int $id): array
    {
        $x = $this->inquiry($id);
        $fields = array_filter(json_decode($x['fields'], true), fn (array $f): bool => $f['key'] !== $this->site->web['subject']);
        return $this->row($x) + [
            'fields' => array_map(static fn (array $f): array => ['key' => $f['key'], 'label' => $f['label'], 'value' => $f['value']],
                array_values($fields)),
            'notes' => ['eshopRemark' => $x['eshopRemark']],
            'now' => null, 'extra' => [], 'visit' => (new Measurement($this->site))->visit($x),
            'emails' => array_map(static fn (array $j): array => ['kind' => $j['kind'], 'name' => 'Upozornění na poptávku',
                'status' => $j['status'], 'error' => $j['error']],
                $this->db->all('SELECT * FROM jobs WHERE inquiryId = ? ORDER BY id', [$id])),
            'history' => array_map(static fn (array $h): array => ['creationTime' => Site::time($h['creationTime']),
                'text' => $h['text'], 'author' => $h['userName']],
                $this->db->all('SELECT * FROM history WHERE inquiryId = ? ORDER BY id DESC', [$id])),
        ];
    }

    // ── zápis ──
    public function status(int $id, int $status): void
    {
        $this->db->tx(function () use ($id, $status): void {
            $x = $this->inquiry($id);
            if (!in_array($status, array_column(self::STATUSES, 'id'), true)) {
                throw new Refused('invalid-request-data', [], 422);
            }
            if ($status === $x['statusId']) {
                return;                             // druhé klepnutí, nebo to mezitím udělal někdo jiný
            }
            $this->db->update('inquiries', $id, ['statusId' => $status, 'changeTime' => time(),
                'closedTime' => $status === self::DONE ? time() : null]);
            $this->event($id, $status === self::DONE ? 'Označeno jako vyřízené.' : 'Vráceno k vyřízení.');
        });
    }

    /** Poznámka majitele webu, zákazník ji nevidí. */
    public function notes(int $id, string $remark): void
    {
        $x = $this->inquiry($id);
        $remark = mb_substr(trim((string) preg_replace('~[^\P{C}\n]~u', '', str_replace("\r\n", "\n", $remark))), 0, 2000);
        $x['eshopRemark'] = $remark === '' ? null : $remark;
        $this->db->update('inquiries', $id, ['eshopRemark' => $x['eshopRemark'], 'changeTime' => time(),
            'search' => Store::searchable($x)]);
    }

    /** Smaže poptávku i s historií a s e-mailem, který ještě neodešel. */
    public function delete(int $id): void
    {
        $x = $this->inquiry($id);
        $this->db->run('DELETE FROM inquiries WHERE id = ?', [$id]);
        (new Measurement($this->site))->deleted($x);
    }

    /**
     * Pošle upozornění znovu, bez $id všechna, která nedošla.
     *
     * @return ?string proč to nevyšlo
     */
    public function email(int $id): ?string
    {
        $ids = $id > 0 ? [$this->inquiry($id)['id']]
            : array_column($this->db->all("SELECT inquiryId FROM jobs WHERE status = 'failed' ORDER BY inquiryId"), 'inquiryId');
        if (!$ids) {
            return null;
        }
        $error = (new Jobs($this->site))->again($ids);
        if ($error === null) {
            foreach ($ids as $i => $x) {
                $this->event($x, $i === 0 ? 'Upozornění odesláno znovu.' : 'Upozornění se posílá znovu.');
            }
        }
        return $error;
    }

    /** @return array<string, mixed> */
    private function inquiry(int $id): array
    {
        return $this->db->one('SELECT * FROM inquiries WHERE id = ?', [$id]) ?? throw new Refused('inquiry-not-found', [], 404);
    }

    private function event(int $id, string $text): void
    {
        $this->db->event($id, $text, $this->user !== '' ? $this->user : null);
    }
}
