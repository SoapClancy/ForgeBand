"""What each maker asks for its models, read from its own public price page now and then.

Only for a rough idea of what a task took: the user pays a subscription, not these prices. The
dashboard asks for the three pages and sends nothing about anybody. What it read last stays.
"""
import functools
import http.client
import itertools
import json
import os
import re
import urllib.request

from .. import base
from ..base import now

OLD = 6 * 3600
PAGES = {'claude': 'https://platform.claude.com/docs/en/about-claude/pricing.md',
         'chatgpt': 'https://developers.openai.com/api/docs/pricing.md',
         'gemini': 'https://aistudio.google.com/docs/pricing.md'}
# A price is taken only where the page still looks as it did when this was written: the words before
# the table, every column, and each line from end to end. Anything new there may stand for another
# unit, another tier or another date, and no look at a single cell can tell. Then the price from
# before stays. What a chat reads anew it nearly always keeps for its next step: a price of its own.
KINDS = ('read', 'written', 'new', 'again')
ONE = r'\$(\d{1,3}(?:\.\d{1,4})?)'
LONG = r'(?: \(for prompts (up to|over) 100,000 tokens\))?'
TABLES = {      # what comes before the lines, what a price looks like, and where the KINDS are
    'claude': ('\n## Model pricing\nThe following table shows pricing for all Claude models:\n'
               '| Model | Base input tokens | 5m cache writes | 1h cache writes |'
               ' Cache hits and refreshes | Output tokens |\n',
               ONE + r' / MTok(?:<sup>[123]</sup>)?', (0, 4, 2, 3)),
    'chatgpt': ('\nPrices per 1M tokens.\nStandard\n### Standard pricing data\n| Model |'
                ' Short context input | Short context output | Short context cached input |'
                ' Short context 30m write | Short context 12h write | Long context input |'
                ' Long context output | Long context cached input | Long context 30m write |'
                ' Long context 12h write |\n', ONE, (0, 1, 3, 2))}
SECTION = r'\n'.join((
    '', 'Standard', '<table>', 'Feature', 'Free Tier', 'Paid Tier, per 1M tokens in USD',
    'Input price', r'[^$\n]*', ONE, r'Output price \(including thinking tokens\)', r'[^$\n]*', ONE,
    'Context caching price', r'[^$\n]*', ONE,
    r'Implicit caching only \(explicit caching is not supported\)\.',
    '(?:Grounding with |</table>)'))


def norm(name):
    return re.sub('[ .]+', '-', name.strip().lower())


def sane(*prices):
    read, written, new, again = prices = [float(p) for p in prices]
    return 0 < again <= read <= min(new, written) and dict(zip(KINDS, prices))


def table(text, start, one, where):
    """{model: prices}. Two lines for the same model are a short chat and a long one."""
    lines, out = {}, {}
    whole = r'\| (\w[\w. -]*)' + LONG + (r' \| ' + one) * start.count(' | ') + r' \|'
    for line in itertools.takewhile(lambda s: s[:1] == '|', text.partition(start)[2].split('\n')):
        m = re.fullmatch(whole, line)
        lines.setdefault(norm(re.split('[|(]', line[1:])[0]), []).append(
            (m[2], sane(*(m[i + 3] for i in where))) if m else (None, None))
    for name, found in lines.items():
        lengths, prices = zip(*found)
        if all(prices) and lengths in ((None,), ('up to', 'over')):
            out[name] = dict(prices[0], **{'long': p['written'] for p in prices[1:]})
    return out


def sections(text):
    """The same from a page that has a part of its own for each model, with a table in HTML."""
    out = {}
    for part in text.split('\n## ')[1:]:
        name, m = re.search(r'\{#([\w.-]+)\}$', part.split('\n')[0]), re.search(SECTION, part)
        prices = name and m and sane(m[1], m[2], m[1], m[3])
        if prices:
            out[norm(name[1])] = prices
    return out


def parse(maker, text):
    lines = (' '.join(line.split()) for line in text.split('\n'))
    text = '\n'.join(s for s in lines if s and not re.fullmatch('</?(thead|tbody|tr|th|td)>', s))
    return table(text, *TABLES[maker]) if maker in TABLES else sections(text)


def fetch(maker):
    """BAND_PRICES is a folder with such pages, for the tests: they never ask the makers."""
    if 'BAND_PRICES' in os.environ:
        return base.read(os.path.join(os.environ['BAND_PRICES'], maker + '.md'))
    ask = urllib.request.Request(PAGES[maker], headers={'User-Agent': 'price-check'})
    with urllib.request.urlopen(ask, timeout=20) as r:
        return r.read(2 ** 22).decode('utf-8', 'replace')


def path():
    return os.path.join(base.local(), 'prices.json')


def keep():
    """Look again at what is old. If a page cannot be read, or looks different now, what it said
    last stays, with the time of then."""
    for maker in PAGES:
        known = load()
        old = known.get(maker, {'at': 0, 'models': {}})
        if abs(now() - old['at']) < OLD:      # `abs`: the clock may have been put back
            continue
        try:
            found = parse(maker, fetch(maker))
        except (OSError, ValueError, http.client.HTTPException):
            continue
        if found:
            new = dict(known, **{maker: {'at': now(), 'models': dict(old['models'], **found)}})
            with open('%s.%d' % (path(), os.getpid()), 'w', encoding='utf-8') as f:
                json.dump(new, f)
            os.replace(f.name, path())


def load():
    try:
        there = os.stat(path())
    except OSError:
        return {}
    return _load(path(), there.st_ino, there.st_mtime_ns)


@functools.lru_cache(4)
def _load(name, *version):
    try:
        return json.loads(base.read(name))
    except ValueError:
        return {}


def stamp():
    return max((known['at'] for known in load().values()), default=0)


def listed(maker, name, *known):
    """[read, written, written in a long chat], as the page says, or what was `known` before."""
    models, end = load().get(maker, {}).get('models', {}), '-' + norm(name)
    p = next((p for n, p in models.items() if ('-' + n).endswith(end)), None)
    return [p['read'], p['written'], p.get('long', p['written'])] if p else [
        float(x) for x in known]


def cost(r):
    """What one line of `spent` would have cost, in dollars. None: no price is known."""
    name = re.sub(r'-\d{8}$', '', norm(r['model'] or ''))
    for maker in load().values():
        if name in maker['models']:
            p = maker['models'][name]
            return sum(r[k] * p[k] for k in ('new', 'written', 'again')) / 1e6
    return None
