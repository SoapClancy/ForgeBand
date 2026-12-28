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
# Where the usual prices begin, and the columns for: read, written, read anew, read again. What a
# chat reads anew it nearly always keeps for its next step, and keeping it has a price of its own.
TABLES = {'claude': ('\n## Model pricing\n', 'Base input', 'Output', '1h cache', 'Cache hits'),
          'chatgpt': ('\n### Standard pricing data\n', 'Short context input',
                      'Short context output', 'Short context 30m', 'Short context cached')}
KINDS = ('read', 'written', 'new', 'again')


def norm(name):
    return re.sub('[ .]+', '-', name.strip().lower())


def dollars(cell):
    found = re.search(r'\$(\d+(?:\.\d+)?)', cell)
    return float(found[1]) if found else None


def table(text, start, *heads):
    """{model: prices}. A second line for the same model is what it costs in a long chat."""
    out, columns = {}, None
    for line in text.partition(start)[2].split('\n'):
        cells = [c.strip() for c in line.strip().strip('|').split('|')]
        if not line.startswith('|'):
            if columns:
                break
        elif columns is None:
            columns = [next((i for i, c in enumerate(cells) if c.startswith(h)), None)
                       for h in heads]
            if None in columns:
                return {}
        elif len(cells) > max(columns):
            prices = [dollars(cells[i]) for i in columns]
            name = norm(cells[0].split('(')[0])
            if all(prices) and name in out:
                out[name]['long'] = prices[1]
            elif all(prices):
                out[name] = dict(zip(KINDS, prices))
    return out


def sections(text):
    """The same from a page that has a part of its own for each model, with a table in HTML."""
    out = {}
    for part in text.split('\n## ')[1:]:
        name = re.search(r'\{#([\w.-]+)\}', part.split('\n')[0])
        rows = part.partition('\nStandard\n')[2].partition('</table>')[0].split('</tr>')
        prices = [next((dollars(r) for r in rows if head in r), None)
                  for head in ('Input price', 'Output price', 'Context caching price')]
        if name and all(prices):
            out[norm(name[1])] = dict(zip(KINDS, (*prices[:2], prices[0], prices[2])))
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
