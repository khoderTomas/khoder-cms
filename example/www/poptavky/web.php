<?php
// Khoder CMS 0.7.0: nastavení webu pro poptávky. Píše ho build z cms.toml, ručně se neupravuje.
return [
    'root' => '..',
    'url' => 'https://www.example.com',
    'anchor' => 'poptavka',
    'subject' => 'kus',
    'noSubject' => 'Na míru',
    'keepMonths' => 12,
    'links' => [
        'pinterest.com',
        'pin.it',
        'instagram.com',
    ],
    'fields' => [
        [
            'key' => 'zajem',
            'label' => 'Zájem',
            'type' => 'choice',
            'required' => false,
            'max' => 100,
            'options' => [
                [
                    'kuchyn',
                    'Kuchyň',
                ],
                [
                    'skrin',
                    'Vestavěná skříň',
                ],
                [
                    'nabytek',
                    'Jiný nábytek na míru',
                ],
                [
                    'kus',
                    'Hotový kus',
                ],
            ],
        ],
        [
            'key' => 'kus',
            'label' => 'Kus',
            'type' => 'text',
            'required' => false,
            'max' => 200,
            'options' => [],
        ],
        [
            'key' => 'jmeno',
            'label' => 'Jméno',
            'type' => 'name',
            'required' => true,
            'max' => 100,
            'options' => [],
        ],
        [
            'key' => 'email',
            'label' => 'E-mail',
            'type' => 'email',
            'required' => true,
            'max' => 200,
            'options' => [],
        ],
        [
            'key' => 'telefon',
            'label' => 'Telefon',
            'type' => 'phone',
            'required' => false,
            'max' => 40,
            'options' => [],
        ],
        [
            'key' => 'zprava',
            'label' => 'Zpráva',
            'type' => 'message',
            'required' => false,
            'max' => 5000,
            'options' => [],
        ],
    ],
    'measurement' => 'mereni',
];
