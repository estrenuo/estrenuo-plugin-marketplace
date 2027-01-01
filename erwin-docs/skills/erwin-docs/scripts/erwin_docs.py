#!/usr/bin/env python3
"""Zoek en lees de erwin Data Modeler 12.5-bookshelf. Alleen standaardbibliotheek.
  erwin_docs.py zoek "<erwin-term>" ["<term 2>" ...] [-n 4]   beste pagina's per term, met volledige tekst
  erwin_docs.py lees "<paginatitel of URL>" [...]             deze pagina's, onverkort
  erwin_docs.py fouten "<regex>"                              opgeloste en bekende fouten, 12.5 t/m 15.0, volledig doorzocht
  erwin_docs.py pdf "<deel van gidsnaam>" "<regex>" [-n 12]   treffers met paginanummer in een PDF-gids (heeft pdftotext nodig)
  erwin_docs.py pdf                                           lijst van PDF-gidsen
Bestaat een pagina in twee gidsen met afwijkende tekst, dan staat de afwijkende tekst eronder."""
import argparse, bisect, hashlib, html, http.client, json, math, os, re, shutil, subprocess, sys, tempfile, threading, time, urllib.error, urllib.parse, urllib.request
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
sys.stdout.reconfigure(encoding='utf-8', errors='replace')
HOSTS = ['https://bookshelf.erwin.com', 'https://bookshelf.quest.com']
ROOT = '/bookshelf/public_html/12.5/'
CACHE = Path(os.environ.get('XDG_CACHE_HOME') or Path.home() / '.cache') / 'erwin-docs-12.5'
PAGE, TOTAL, DAYS = 6000, 27000, 90
STOP = set('a an and are as at by for from how in into is it of on or the to what when with erwin data modeler'.split())

LOCAL = threading.local()
def fetch(u):
    """GET met hergebruik van de verbinding per thread; achter een proxy of bij een hapering via urllib."""
    p = urllib.parse.urlsplit(u)
    if not urllib.request.getproxies().get('https'):
        try:
            c = getattr(LOCAL, 'c', None)
            if not c or c.host != p.netloc: c = LOCAL.c = http.client.HTTPSConnection(p.netloc, timeout=40)
            c.request('GET', p.path, headers={'User-Agent': 'Mozilla/5.0'}); r = c.getresponse(); b = r.read()
            if r.status == 200: return b
        except (http.client.HTTPException, OSError): pass
        LOCAL.c = None
    return urllib.request.urlopen(urllib.request.Request(u, headers={'User-Agent': 'Mozilla/5.0'}), timeout=40).read()
def get(path, version='12.5'):
    """Haal een pad onder 12.5 op, met schijfcache en de tweede mirror als terugval."""
    root = ROOT.replace('12.5', version); f = CACHE / (hashlib.sha1((path if version == '12.5' else version + path).encode()).hexdigest() + Path(path).suffix)
    if f.exists() and time.time() - f.stat().st_mtime < DAYS * 86400: return f.read_bytes()
    err = None
    for h in HOSTS:
        try:
            b = fetch(h + root + urllib.parse.quote(path, safe="/()%,'&+"))
            CACHE.mkdir(parents=True, exist_ok=True)
            fd, t = tempfile.mkstemp(dir=CACHE); os.write(fd, b); os.close(fd); os.replace(t, f)
            return b
        except (urllib.error.URLError, TimeoutError, OSError) as e: err = e
    raise RuntimeError(f'{path}: {err}')
def many(paths):
    with ThreadPoolExecutor(12) as x: return list(x.map(get, paths))
def url(p): return HOSTS[0] + ROOT + p.replace(' ', '%20')
def guide(p): return p.split('/')[-2]

def index():
    f = CACHE / 'index.json'
    if f.exists() and time.time() - f.stat().st_mtime < DAYS * 86400: return json.loads(f.read_text())
    s = get('Data/Search.js').decode('utf-8-sig')
    nt, starts = len(re.search(r'\bt:\[([^\]]*)\]', s)[1].split(',')), [x[1:-1] for x in re.findall(r"'(?:[^'\\]|\\.)*'", re.search(r"\bs:\[(.*?)\],p:", s, re.S)[1])]
    top = {}
    for b in many([f'Data/SearchTopic_Chunk{i}.js' for i in range(nt)]):
        for i, body in re.findall(r'"(\d+)":\{(y:.*?")\}', b.decode('utf-8-sig'), re.S):
            g = lambda k: json.loads('"' + (re.search(r'\b%s:"((?:[^"\\]|\\.)*)"' % k, body) or [0, ''])[1] + '"', strict=False)
            top[i] = [g('u').replace('../', '', 1), html.unescape(g('t')), html.unescape(g('a'))]
    if len(top) < 1000: raise RuntimeError('de zoekindex van de bookshelf is van vorm veranderd')
    d = {'top': top, 'starts': starts}; f.write_text(json.dumps(d)); return d
def words(ix, qs):
    """Alleen de delen van de woordenlijst waar deze zoekwoorden in kunnen staan."""
    s = ix['starts']; need = set()
    for t in qs: need.update(range(max(0, bisect.bisect_right(s, t[:4]) - 1), bisect.bisect_right(s, t) + 1))
    out = {}
    for b in many([f'Data/SearchStem_Chunk{i}.js' for i in sorted(need) if i < len(s)]):
        for w, ids in re.findall(r'"((?:[^"\\]|\\.)*)":\[([\d,]*)\]', b.decode('utf-8-sig')):
            out.setdefault(w.lower(), set()).update(x for x in ids.split(',') if x)
    return out

def toks(s): return [t for t in re.findall(r'[a-z0-9]+', s.lower().replace('3-way', 'three way')) if t not in STOP]
def same(a, b):
    a, b = (x[:-1] if len(x) > 3 and x.endswith('s') else x for x in (a, b))
    return a == b or (min(len(a), len(b)) >= 5 and (a.startswith(b) or b.startswith(a)))
def rank(ix, q):
    top = ix['top']; qs = toks(q) or re.findall(r'\w+', q.lower()); sc = {}; wl = words(ix, qs)
    for t in qs:
        hit = set()
        for w, ids in wl.items():
            if same(t, w): hit.update(ids)
        hit |= {i for i, v in top.items() if any(same(t, x) for x in toks(v[1]))}
        idf = math.log(1 + len(top) / (1 + len(hit)))
        for i in hit:
            if i not in top: continue
            tt, ab = toks(top[i][1]), toks(top[i][2])
            sc[i] = sc.get(i, 0) + idf * (1 + 2 * any(same(t, x) for x in ab) + 5 * any(same(t, x) for x in tt))
    for i in sc:
        tt = toks(top[i][1]); extra = sum(not any(same(x, t) for t in qs) for x in tt)
        sc[i] *= 1 / (1 + .12 * extra)
        if ' '.join(qs) in ' '.join(tt): sc[i] *= 1.4
        if guide(top[i][0]) == 'erwin Help': sc[i] *= 1.1
    return sorted(sc, key=lambda i: -sc[i])

def text(b):
    t = b.decode('utf-8', 'replace'); m = re.search(r'You are here:', t); t = t[m.end():] if m else t
    t = re.split(r'Was this helpful\?', t)[0]
    t = re.sub(r'(?s)<!--.*?-->|<(script|style|head)\b.*?</\1>', '', t)
    t = re.sub(r'(?i)</t[dh]>\s*<t[dh][^>]*>', ' | ', t); t = re.sub(r'(?i)<li\b[^>]*>', '\n- ', t)
    t = re.sub(r'(?i)<(br|/?p|/?div|/?h\d|/?tr|/?table|/?ul|/?ol|/li)\b[^>]*>', '\n', re.sub(r'\s+', ' ', t))
    t = html.unescape(re.sub(r'<[^>]+>', '', t)); t = re.sub(r'[ \t\xa0]+', ' ', t)
    t = re.sub(r'-\s*\n\s*', '- ', t) if '\n- \n' in t else t
    return '\n'.join(l.strip() for l in t.split('\n') if l.strip(' -|>')).strip()
def norm(t): return ' '.join(toks(t))
def page(ix, i, cap, qs=()):
    u, t, _ = ix['top'][i]
    try: body = text(get(u))
    except RuntimeError as e: return f'## {t}\nNIET OPGEHAALD: {e}\n'
    out = [f'## {t}\n[{guide(u)}] {url(u)}', short(body, cap, qs)]
    for j, v in ix['top'].items():
        if j == i or norm(v[1]) != norm(t) or guide(v[0]) == guide(u) or not v[0].startswith('Content/User Guides/') or not u.startswith('Content/User Guides/'): continue
        try: other = text(get(v[0]))
        except RuntimeError: continue
        a, b = (re.split(r'\n|(?<=[.;])\s+', x) for x in (body, other))
        k = lambda s: re.sub(r'\W+', '', s).lower()
        ka = {k(x) for x in a}; ob = [x for x in b if len(k(x)) > 12 and k(x) not in ka]
        if ob:
            out.append(f'!! WIJKT AF: dezelfde pagina in [{guide(v[0])}] {url(v[0])} zegt ook, of in plaats daarvan:\n' + short('\n'.join(ob), 2200))
    return '\n'.join(out) + '\n'
def short(t, cap, qs=()):
    if len(t) <= cap: return t
    ls = t.split('\n'); head = []; n = 0
    while ls and n < cap * (.35 if qs else 1): n += len(ls[0]) + 1; head.append(ls.pop(0))
    hit = []
    for l in ls:
        if qs and sum(any(same(q, w) for w in toks(l)) for q in qs) >= min(2, len(qs)) and n < cap: hit.append(l[:500]); n += len(hit[-1])
    return '\n'.join(head)[:cap] + ('\n[... alleen regels met de zoekterm ...]\n' + '\n'.join(hit) if hit else '') + '\n[INGEKORT: trek hier geen conclusie uit wat ontbreekt; "lees" geeft de hele pagina]'

def zoek(terms, n):
    ix = index(); seen = set(); pick = []; more = []
    for q in terms:
        k = 0
        for i in rank(ix, q)[:40]:
            key = norm(ix['top'][i][1])
            if key in seen: continue
            seen.add(key)
            if k < n: pick.append((q, i)); k += 1
            elif k < n + 6: more.append(i); k += 1
        if not k: print(f'GEEN TREFFER voor "{q}". Is dit de naam die erwin zelf gebruikt?')
    # korte pagina's staan hun ruimte af aan lange
    with ThreadPoolExecutor(8) as x:
        size = list(x.map(lambda p: len(page(ix, p[1], PAGE, toks(p[0]))), pick)); lo, hi = 1000, PAGE
        while hi - lo > 50:
            mid = (lo + hi) // 2
            if sum(min(s, mid) for s in size) <= TOTAL - 1500: lo = mid
            else: hi = mid
        res = list(x.map(lambda p: page(ix, p[1], lo, toks(p[0])), pick))
    left = TOTAL
    for (q, i), r in zip(pick, res):
        if len(r) > left: print(f'## {ix["top"][i][1]}\n{url(ix["top"][i][0])}\n(paste niet meer; gebruik "lees")\n'); continue
        left -= len(r); print(r)
    if more: print('Ook gevonden (op te vragen met "lees"): ' + '; '.join(f'{ix["top"][i][1]} [{guide(ix["top"][i][0])}]' for i in more))
def lees(names):
    ix = index()
    for a in names:
        p = urllib.parse.unquote(a.split('/12.5/', 1)[1].split('#')[0]) if '/12.5/' in a else None
        if a.startswith('http') and not p: print(f'GEEN 12.5-URL: {a}'); continue
        m = [i for i, v in ix['top'].items() if (urllib.parse.unquote(v[0]) == p if p else norm(v[1]) == norm(a))]
        m.sort(key=lambda i: guide(ix['top'][i][0]) != 'erwin Help')
        if m: print(page(ix, m[0], 16000))
        elif p:
            try:
                b = get(p); t = text(b)
                print(f'## {a}\n' + (short(t, 16000) if t else 'GEEN TEKST, wel deze frames of links: ' + ', '.join(re.findall(r'(?:src|href)="([^"]+)"', b.decode('utf-8', 'replace'))[:20])) + '\n')
            except RuntimeError as e: print('NIET OPGEHAALD:', e)
        else: print(f'GEEN PAGINA met titel "{a}". Dichtbij: ' + '; '.join(ix['top'][i][1] for i in rank(ix, a)[:5]))
def fouten(rx):
    d = 'Content/Release Notes/Data Modeler Release Notes/'
    src = [('12.5', d + f'{k} Issues{s}.html', l) for s, l in (('', '12.5'), ('-12.5SP1', '12.5.1'), ('-12.5.2', '12.5.2')) for k in ('Fixed', 'Known')]
    src += [(v, d + f'{k} Issues.html', v) for v in ('14.0', '15.0') for k in ('Fixed', 'Known')]
    def one(s):
        try: return text(get(s[1], s[0]))
        except RuntimeError as e: return e
    with ThreadPoolExecutor(6) as x: res = list(x.map(one, src))
    for (v, p, l), t in zip(src, res):
        k = 'opgelost in' if 'Fixed' in p else 'bekend in'; u = HOSTS[0] + ROOT.replace('12.5', v) + p.replace(' ', '%20')
        if isinstance(t, Exception): print(f'## {k} {l}: NIET OPGEHAALD, dus niet doorzocht ({u})'); continue
        ls = t.split('\n'); hit = [c for c, x in enumerate(ls) if re.search(rx, x, re.I)]
        print(f'## {k} {l}: {len(hit)} treffers in {len(ls)} regels, hele pagina doorzocht\n{u}')
        for c in hit[:25]: print('- ' + ' / '.join(ls[max(0, c - 1):c + 1])[:400])
# bestaan wel, maar staan niet op de PDF-indexpagina
EXTRA = ['Template Language and Macro Reference.pdf', 'Implementation Guide.pdf', 'Metamodel Overview.pdf', 'Editing Forward Engineering Templates.pdf', 'Navigator Edition User Guide.pdf', 'Data Modeling Overview.pdf', 'Create Custom Mart Reports.pdf']
def pdf(name, rx, n):
    names = sorted({urllib.parse.unquote(x) for x in re.findall(r'href="(?:\.\./)*(?:Content/)?PDFs/([^"]+\.pdf)"', get('Content/PDF.htm').decode('utf-8', 'replace'), re.I)} | set(EXTRA))
    m = [x for x in names if name and name.lower() in x.lower()]
    if not m or not rx: print('PDF-gidsen:\n' + '\n'.join(names)); return
    if not shutil.which('pdftotext'): sys.exit('pdftotext ontbreekt; haal de PDF op met web_fetch: ' + url('Content/PDFs/' + m[0]))
    for x in m[:3]:
        try: b = get('Content/PDFs/' + x)
        except RuntimeError as e: print('NIET OPGEHAALD:', e); continue
        pages = subprocess.run(['pdftotext', '-layout', '-', '-'], input=b, capture_output=True).stdout.decode('utf-8', 'replace').split('\f')
        print(f'## {x}\n{url("Content/PDFs/" + x)}'); k = tot = 0
        for no, pg in enumerate(pages, 1):
            ls = [l.strip() for l in pg.split('\n') if l.strip()]; last = -1
            for c, l in enumerate(ls):
                if not re.search(rx, l, re.I) or re.search(r'\.{5,}|(\. ){5,}', l): continue
                tot += 1
                if c <= last or k >= n: continue
                last = c + 4; k += 1; print(f'PDF-p.{no}: ' + ' / '.join(ls[max(0, c - 1):c + 5])[:700])
        print(f'({tot} regels geraakt, {k} fragmenten getoond, {len(pages)} pagina\'s)\n')
if __name__ == '__main__':
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('cmd', choices=['zoek', 'lees', 'fouten', 'pdf']); ap.add_argument('args', nargs='*'); ap.add_argument('-n', type=int); a = ap.parse_args()
    if a.cmd != 'pdf' and not a.args: ap.error('geef een zoekterm of titel')
    try:
        if a.cmd == 'zoek': zoek(a.args, a.n or (4 if len(a.args) == 1 else 3 if len(a.args) == 2 else 2))
        elif a.cmd == 'lees': lees(a.args)
        elif a.cmd == 'fouten': fouten('|'.join(a.args))
        else: pdf(*(a.args + ['', ''])[:2], a.n or 12)
    except RuntimeError as e: sys.exit(f'FOUT: {e}\nGebruik de webroute: web_search op bookshelf erwin 12.5 "<term>".')
