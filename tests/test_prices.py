"""The makers' price pages: read now and then, never by these tests, and never believed blindly."""
import json
import os
import unittest
from unittest import mock

from util import START, Case, until
import test_panel
from forgeband import base, panel, spent
from forgeband.adapters import _prices

# as the real ones were on 2026-12-28, shorter
CLAUDE = """---
title: Pricing
---
| Model | Input |
| Claude Opus 5.6 | $99 / MTok |

## Model pricing

The following table shows pricing for all Claude models:

| Model | Base input tokens | 5m cache writes | 1h cache writes | Cache hits and refreshes | Output tokens |
| :---- | :---- | :---- | :---- | :---- | :---- |
| Claude Opus 5.6 | $4 / MTok | $5 / MTok | $8 / MTok | $0.20 / MTok<sup>2</sup> | $20 / MTok |
| Claude Opus 5 | $5 / MTok | $6.25 / MTok | $10 / MTok | $0.50 / MTok | $25 / MTok |
| Claude Haiku 5.5 (for prompts up to 100,000 tokens) | $0.10 / MTok | $0.125 / MTok | $0.20 / MTok | $0.01 / MTok | $0.50 / MTok |
| Claude Haiku 5.5 (for prompts over 100,000 tokens) | $0.50 / MTok | $0.625 / MTok | $1 / MTok | $0.05 / MTok | $2.50 / MTok |
| Claude Old 1 ([retired, except](https://x.test/a)) | $5 / MTok | $6.25 / MTok | $10 / MTok | $0.50 / MTok | $25 / MTok |
| Claude Free 1 | Not available | $1 | $1 | $1 | $1 |

### Fast mode

| Model | Base input tokens | 5m cache writes | 1h cache writes | Cache hits and refreshes | Output tokens |
| Claude Opus 5.6 | $8 / MTok | $10 / MTok | $16 / MTok | $0.40 / MTok | $40 / MTok |
"""
COLUMNS = ('| Model | Short context input | Short context output | Short context cached input |'
           ' Short context 30m write | Short context 12h write | Long context input |'
           ' Long context output | Long context cached input | Long context 30m write |'
           ' Long context 12h write |\n' + '| --- ' * 11 + '|\n')
CHATGPT = ('# Pricing\n\nPrices per 1M tokens.\n\nFast\n\n### Fast pricing data\n\n' + COLUMNS +
           '| gpt-6.3-astra | $16.00 | $80.00 | $0.80 | $20.00 | $40.00 | $32.00 | $120.00 | $1.60 | $40.00 | $80.00 |\n\n'
           '    Prices per 1M tokens.\n\n  \n\nStandard\n\n      \n### Standard pricing data\n\n' + COLUMNS +
           '| gpt-6.3-astra | $8.00 | $40.00 | $0.40 | $10.00 | $20.00 | $16.00 | $60.00 | $0.80 | $20.00 | $40.00 |\n'
           '| gpt-5.5 (<272K context length) | $5.00 | $30.00 | $0.50 ' + '| - ' * 7 + '|\n')


def section(title, name, *prices):
    return '\n## %s {#%s}\n\nWords.\n\nStandard\n\n<table>\n<thead>\n<tr>\n<th>\n\nFeature\n\n</th>\n<th>\n\nFree Tier\n\n</th>\n<th>\n\nPaid Tier, per 1M tokens in USD\n\n</th>\n</tr>\n</thead>\n<tbody>\n' % (
        title, name) + ''.join('<tr>\n<td>\n\n%s\n\n</td>\n<td>\n\nNot available\n\n</td>\n<td>\n\n'
                               '%s\n\n</td>\n</tr>\n' % x for x in zip((
                                   'Input price', 'Output price (including thinking tokens)',
                                   'Context caching price'), prices)) + (
        '</table>\n\nBatch\n\n<table>\n<tr>\n<td>Input price</td><td>$0.01</td>\n</tr>\n</table>\n')


GEMINI = '# Pricing\n' + section('Gemini Neon', 'gemini-4-neon', '$3.00', '$15.00', '$0.15   \nImplicit caching only (explicit caching is not supported).') + (
    section('Lyria', 'lyria-4', 'Free', '$1', '$1'))
ALL = {'claude': CLAUDE, 'chatgpt': CHATGPT, 'gemini': GEMINI}


class Pages(Case):
    def setUp(self):
        super().setUp()
        self.pages = self.folder('pages')
        for maker, text in ALL.items():
            self.page(maker, text)
        some = mock.patch.dict(os.environ, BAND_LOCAL=self.folder('own'), BAND_PRICES=self.pages,
                               BAND_CLOCK=self.clock)
        some.start()
        self.addCleanup(some.stop)

    def page(self, maker, text):
        with open(os.path.join(self.pages, maker + '.md'), 'w', encoding='utf-8') as f:
            f.write(text)

    def models(self, maker):
        return _prices.load()[maker]['models']

    def test_the_three_pages(self):
        """The usual prices, not those for more speed, and what a chat keeps costs its own price."""
        _prices.keep()
        kinds = ('read', 'written', 'new', 'again')
        self.assertEqual(self.models('claude'), {
            'claude-opus-5-6': dict(zip(kinds, (4, 20, 8, .2))),
            'claude-opus-5': dict(zip(kinds, (5, 25, 10, .5))),
            'claude-haiku-5-5': dict(zip(kinds, (.1, .5, .2, .01)), long=2.5)})
        self.assertEqual(self.models('chatgpt'),
                         {'gpt-6-3-astra': dict(zip(kinds, (8, 40, 10, .4)))})
        self.assertEqual(self.models('gemini'), {'gemini-4-neon': dict(zip(kinds, (3, 15, 3, .15)))})

    def test_what_cannot_be_read_stays_as_it_was(self):
        _prices.keep()
        was = _prices.load()
        for odd in ('', 'Not found', CLAUDE.replace('Output tokens', 'Out'), CLAUDE.replace('$', '€'),
                    CLAUDE.replace('## Model pricing', '## Prices'), '| ' * 9, '\0'):
            self.at(self.when() + 7 * 3600)
            for maker in ALL:
                self.page(maker, odd)
            _prices.keep()
            self.assertEqual(_prices.load(), was, odd[:30])
        with mock.patch.object(_prices, 'fetch', side_effect=OSError('no network')):
            _prices.keep()
        self.assertEqual(_prices.load(), was)

    def test_damaged_in_every_way_no_price_is_wrong(self):
        """Cut off anywhere, or a line gone, twice, or in the place of the next."""
        for maker, text in ALL.items():
            whole, rows = _prices.parse(maker, text), text.split('\n')
            odd = [text[:i] for i in range(len(text))]
            for i, row in enumerate(rows):
                odd += ['\n'.join(rows[:i] + instead) for instead in (
                    rows[i + 1:], [row] + rows[i:], rows[i + 1:i + 2] + [row] + rows[i + 2:])]
            for page in odd:
                for name, prices in _prices.parse(maker, page).items():
                    self.assertEqual(prices, whole[name], (maker, page[-300:]))

    def test_what_looks_different_is_not_guessed_at(self):
        for maker, was, now in (
                ('claude', '$20 / MTok', '$0.02 / KTok'), ('claude', '$20 / MTok', '$20'),
                ('claude', '$20 / MTok', '€20 / MTok'), ('claude', '$20 / MTok', '$20,5 / MTok'),
                ('claude', '$20 / MTok', '$20 / MTok (from $15 on)'), ('claude', '$20 / MTok', '$2000 / MTok'),
                ('claude', '$20 / MTok', '$2 / MTok'), ('claude', '$0.20 / MTok', '$20 / MTok'),
                ('chatgpt', 'per 1M tokens', 'per 1K tokens'), ('chatgpt', '| $40.00 |', '| $40.00 | $1 |'),
                ('chatgpt', 'Short context output', 'Short context output, per 1K'),
                ('gemini', 'per 1M tokens', 'per 1K tokens'), ('gemini', '$15.00', '$15.00000'),
                ('gemini', 'Output price', 'Output price, new'),
                ('gemini', '$3.00', '$3.00 through December 31, 2026. $6.00 starting January 1, 2027.'),
                ('gemini', 'supported).', 'supported).\n$1.00 for each hour'),
                ('gemini', '\nStandard\n', '\nStandard, at night\n'),
                ('claude', 'for all Claude models', 'in a batch'),
                ('claude', 'Output tokens |', 'Output tokens | Batch |'),
                ('claude', '$20 / MTok', '$20 / MTok<sup>4</sup>'),
                ('chatgpt', '\nStandard\n', '\nBatch\n')):
            first = next(iter(_prices.parse(maker, ALL[maker])))
            self.assertIn(was, ALL[maker])
            self.assertNotIn(first, _prices.parse(maker, ALL[maker].replace(was, now)), (was, now))

    def when(self):
        return base.now()

    def test_every_six_hours_and_each_for_itself(self):
        asked, read = [], _prices.fetch

        def fetch(maker):
            asked.append(maker)
            if maker == 'chatgpt' and len(asked) < 4:
                raise OSError('timed out')
            return read(maker)
        with mock.patch.object(_prices, 'fetch', fetch):
            for hour, new in ((0, list(ALL)), (1, ['chatgpt']), (5, []), (6, ['claude', 'gemini']),
                              (7, ['chatgpt']), (-9, list(ALL))):      # the clock was put back
                del asked[:0 if hour else None]
                before = len(asked)
                self.at(START + hour * 3600)
                _prices.keep()
                self.assertEqual(asked[before:], new, hour)

    def test_a_new_price_counts_and_an_old_model_stays(self):
        _prices.keep()
        self.at(START + 7 * 3600)
        self.page('claude', CLAUDE.replace('| $20 / MTok |', '| $30 / MTok |').replace(
            'Claude Opus 5 |', 'Claude Next 6 |'))
        _prices.keep()
        self.assertEqual([self.models('claude')[n]['written'] for n in (
            'claude-opus-5-6', 'claude-opus-5', 'claude-next-6')], [30, 25, 25])

    def test_what_a_line_cost(self):
        row = dict(time=1, new=10 ** 6, written=10 ** 5, again=10 ** 7)
        self.assertIsNone(_prices.cost(dict(row, model='claude-opus-5-6')))      # nothing read yet
        _prices.keep()
        for model, cost in (('claude-opus-5-6', 12), ('claude-opus-5-20251001', 17.5),
                            ('gpt-6.3-astra', 18), ('gemini-4-neon', 6), ('codex-auto-review', None),
                            ('opus', None), (None, None)):
            got = _prices.cost(dict(row, model=model))
            self.assertEqual(got and round(got, 6), cost, model)
        self.assertEqual([(r['cost'], r['least']) for r in (
            spent.priced(dict(row, model='nobody-1')), spent.priced({'model': None}))],
            [(0, True), (0, False)])

    def test_the_table_of_models(self):
        """Before the pages were read it shows what models.md says; then what they say."""
        def of(name):
            return next(x for *_, cells in panel.models()['rows'] for c in cells for x in c
                        if x['name'] == name)
        self.assertEqual((of('Opus 5.6')['price'], panel.models()['at']), ([4, 20], {}))
        self.page('claude', CLAUDE.replace('| $20 / MTok |', '| $30 / MTok |'))
        _prices.keep()
        self.assertEqual((of('Opus 5.6')['price'], of('Opus 5.6')['times']), ([4, 30], [1, 1]))
        self.assertEqual((of('Haiku 5.5')['price'], of('Haiku 5.5')['times']),
                         ([.1, .5], [.5 / 30, 2.5 / 30]))
        self.assertEqual(of('Fable 5.2')['price'], [8, 40])      # not on that page
        self.assertEqual(panel.models()['at'], dict.fromkeys(ALL, START))

    def test_a_broken_file_is_no_reason_to_stop(self):
        with open(_prices.path(), 'w') as f:
            f.write('{"claude": ')
        self.assertEqual((_prices.load(), _prices.stamp()), ({}, 0))
        _prices.keep()
        self.assertEqual(set(_prices.load()), set(ALL))


class Served(test_panel.Panel):
    def test_the_dashboard_asks_by_itself(self):
        os.makedirs(self.env['BAND_PRICES'])
        for maker, text in ALL.items():
            with open(os.path.join(self.env['BAND_PRICES'], maker + '.md'), 'w') as f:
                f.write(text)
        self.open()
        until(lambda: json.loads(self.ask('/data')[2])['priced'] == START)
        self.assertEqual(json.loads(self.ask('/prompts')[2])['models']['at'],
                         dict.fromkeys(ALL, START))


for name in dir(test_panel.Panel):      # only once
    if name.startswith('test_'):
        setattr(Served, name, None)


if __name__ == '__main__':
    unittest.main()
