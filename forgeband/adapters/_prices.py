"""What each maker asks for its models, read from its own public price page now and then.

Only for a rough idea of what a task took: the user pays a subscription, not these prices. The
dashboard asks for the three pages and sends nothing about anybody. What it read last stays.
"""
import functools
import http.client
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
# Where the usual prices begin, what must be said before them, what one looks like, and the columns
# for: read, written, read anew, read again. What a chat reads anew it nearly always keeps for its
# next step, and keeping it has a price of its own.
ONE = r'\$(\d{1,3}(?:\.\d{1,4})?)'
TABLES = {'claude': ('\n## Model pricing\n', '', ONE + r' / MTok(?:<sup>\d</sup>)?',
                     'Base input tokens', 'Output tokens', '1h cache writes',
                     'Cache hits and refreshes'),
          'chatgpt': ('\n### Standard pricing data\n', 'Prices per 1M tokens.', ONE,
                      'Short context input', 'Short context output', 'Short context 30m write',
                      'Short context cached input')}
KINDS = ('read', 'written', 'new', 'again')
ROWS = ('Input price', 'Output price (including thinking tokens)', 'Context caching price')


def norm(name):
    return re.sub('[ .]+', '-', name.strip().lower())


def sane(cells, one):
    """The page may be cut off, or say something else tomorrow. Only what looks exactly as expected
    is a price: a wrong one would take the place of the right one from before."""
    found = [re.fullmatch(one, c) for c in cells]
    if not all(found):
        return None
    read, written, new, again = prices = [float(m[1]) for m in found]
    return dict(zip(KINDS, prices)) if 0 < again <= read <= min(new, written) else None


def table(text, start, unit, one, *heads):
    """{model: prices}. A second line for the same model is what it costs in a long chat."""
    out, columns = {}, None
    before, _, rest = text.partition(start)
    for line in rest.split('\n') if unit in before else ():
        cells = [c.strip() for c in line[1:-1].split('|')]
        if not line.startswith('|'):
            if columns:
                break
        elif columns is None:
            if not set(heads) <= set(cells):
                break
            columns, width = [cells.index(h) for h in heads], len(cells)
        elif line.endswith('|') and len(cells) == width:
            name, prices = norm(cells[0].split('(')[0]), sane([cells[i] for i in columns], one)
            if prices and name in out:
                out[name]['long'] = prices['written']
            elif prices:
                out[name] = prices
    return out


def sections(text):
    """The same from a page that has a part of its own for each model, with a table in HTML."""
    out = {}
    for part in text.split('\n## ')[1:]:
        name = re.search(r'\{#([\w.-]+)\}', part.split('\n')[0])
        usual, end, _ = part.partition('\nStandard\n')[2].partition('</table>')
        if name and end and 'Paid Tier, per 1M tokens in USD\n' in usual:
            rows = [re.findall(r'<t[dh]>\s*(.*?)\s*</t[dh]>', row, re.S)
                    for row in usual.split('</tr>')]
            last = {r[0]: r[-1] for r in rows if r}
            read, written, again = (last.get(k, '') for k in ROWS)
            prices = sane((read, written, read, again), '(?s)' + ONE + r'(?:[\s,].*)?')
            if prices:
                out[norm(name[1])] = prices
    return out


def parse(maker, text):
    text = text.replace('\r\n', '\n')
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
