#!/usr/bin/env python3
"""Minimal Threads keyword research collector; Python 3.10+, standard library only."""
import argparse
import datetime as dt
import json
import os
from pathlib import Path
import re
import secrets
import sqlite3
import sys
import urllib.error
import urllib.parse
import urllib.request

GRAPH_HOST = 'https://graph.threads.net'
API = GRAPH_HOST + '/v1.0'
AUTH = 'https://threads.net/oauth/authorize'
DEFAULT_REDIRECT = 'https://localhost:8765/callback'
FIELDS = 'id,username,text,timestamp,permalink,has_replies'
SCOPES = 'threads_basic,threads_keyword_search'
DEFAULT_TERMS = ['量化交易','台指期','程式交易','自動交易','Shioaji','回測','OOS','過度擬合','滑價','手續費','Paper Trading','Live Trading','Algo Trading','Systematic Trading','Quant Trading','AI Trading','LLM Trading']
SIGNALS = ['策略','交易','期貨','台指','量化','程式','自動','回測','oos','out-of-sample','overfit','擬合','滑價','手續費','成本','paper','live','algo','systematic','quant','shioaji','風控','下單','成交','斷線','llm','ai trading']
ADS = re.compile(r'加賴|加line|私訊領|免費群|保證獲利|穩賺|跟單|帶單|招生|報名課程|課程優惠|訂閱連結|discord.{0,10}付費', re.I)
KEYWORD_ALIASES = {
    'oos': ('oos', 'out-of-sample', 'out of sample'),
    'paper trading': ('paper trading', 'paper-trading', 'paper'),
    'live trading': ('live trading', 'live-trading'),
    'algo trading': ('algo trading', 'algorithmic trading'),
    'systematic trading': ('systematic trading',),
    'quant trading': ('quant trading', 'quantitative trading'),
    'ai trading': ('ai trading', 'ai-trading'),
    'llm trading': ('llm trading', 'llm-trading'),
    '過度擬合': ('過度擬合', 'overfitting', 'overfit'),
}
UTC = dt.timezone.utc


def request(path, params=None, token=None, method='GET', base=API):
    """Call a Threads endpoint without placing the bearer token in the URL."""
    url = base + path
    body = None
    if method == 'POST':
        body = urllib.parse.urlencode(params or {}).encode()
    elif params:
        url += '?' + urllib.parse.urlencode(params)
    headers = {'Accept':'application/json'}
    if token:
        headers['Authorization'] = 'Bearer ' + token
    req = urllib.request.Request(url, body, headers, method=method)
    try:
        with urllib.request.urlopen(req, timeout=30) as res:
            return json.load(res)
    except urllib.error.HTTPError as exc:
        raw = exc.read(2048).decode('utf-8', 'replace')
        if token:
            raw = raw.replace(token, '[REDACTED]')
        raise RuntimeError(f'Meta API HTTP {exc.code}: {raw}') from None


def secret_file(path):
    path.parent.mkdir(parents=True, exist_ok=True)
    if os.name != 'nt':
        os.chmod(path.parent, 0o700)
    return path


def save_token(path, data):
    secret_file(path)
    tmp = path.with_suffix('.tmp')
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, 'w') as f:
        json.dump(data, f)
    os.replace(tmp, path)


def read_token(path):
    if not path.exists():
        raise RuntimeError('尚未授權：先執行 auth，或設定 THREADS_ACCESS_TOKEN。')
    return json.loads(path.read_text())


def save_private_json(path, data):
    secret_file(path)
    tmp = path.with_suffix('.tmp')
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, 'w', encoding='utf-8') as f:
        json.dump(data, f)
    os.replace(tmp, path)


def read_private_json(path):
    if not path.exists():
        raise RuntimeError('找不到待處理的 OAuth 狀態，請先執行 auth。')
    return json.loads(path.read_text(encoding='utf-8'))


def pending_file(token_file):
    return token_file.with_name('oauth_pending.json')


def authenticate(args):
    """Create a PKCE-free authorization-code URL; code exchange stays local."""
    client = os.getenv('THREADS_APP_ID')
    redirect = os.getenv('THREADS_REDIRECT_URI', DEFAULT_REDIRECT)
    if not client:
        raise RuntimeError('請在自己的環境設定 THREADS_APP_ID；不要傳到聊天。')
    state = secrets.token_urlsafe(32)
    url = AUTH + '?' + urllib.parse.urlencode({'client_id':client,'redirect_uri':redirect,'scope':SCOPES,'response_type':'code','state':state})
    save_private_json(pending_file(args.token_file), {'state':state, 'redirect_uri':redirect, 'created_at':dt.datetime.now(UTC).isoformat()})
    print('請在瀏覽器開啟以下授權網址，由你本人登入並同意權限：')
    print(url)
    print('\n授權後若 localhost 頁面無法載入，請複製瀏覽器網址列的完整 callback URL，於本機執行：')
    print('python collector.py exchange-code --callback-url "<貼上 callback URL>"')


def exchange_callback(callback_url, code, state, token_file):
    pending = read_private_json(pending_file(token_file))
    redirect = pending['redirect_uri']
    if callback_url:
        parsed = urllib.parse.urlparse(callback_url)
        values = urllib.parse.parse_qs(parsed.query)
        if values.get('error') or values.get('error_message'):
            raise RuntimeError(values.get('error_message', values.get('error'))[0])
        code = values.get('code', [None])[0]
        state = values.get('state', [None])[0]
    if not code:
        raise RuntimeError('缺少 OAuth authorization code。')
    if state != pending['state']:
        raise RuntimeError('OAuth state 不一致，拒絕交換 code。')
    exchange_code(code, redirect, token_file)
    try:
        pending_file(token_file).unlink()
    except FileNotFoundError:
        pass


def exchange_code(code, redirect, token_file):
    if not os.getenv('THREADS_APP_SECRET'):
        raise RuntimeError('請在自己的環境設定 THREADS_APP_SECRET；不要傳到聊天。')
    short = request('/oauth/access_token', {'client_id':os.environ['THREADS_APP_ID'], 'client_secret':os.environ['THREADS_APP_SECRET'], 'code':code, 'grant_type':'authorization_code', 'redirect_uri':redirect}, method='POST', base=GRAPH_HOST)
    long = request('/access_token', {'grant_type':'th_exchange_token','client_secret':os.environ['THREADS_APP_SECRET']}, short['access_token'], base=GRAPH_HOST)
    save_token(token_file, {'access_token':long['access_token'], 'expires_at':(dt.datetime.now(UTC) + dt.timedelta(seconds=long.get('expires_in', 0))).isoformat(), 'scope':SCOPES})
    print('已儲存長期 token 至私有檔案；未顯示 token。')


def get_token(path):
    if os.getenv('THREADS_ACCESS_TOKEN'):
        return os.environ['THREADS_ACCESS_TOKEN']
    data = read_token(path)
    expiry = dt.datetime.fromisoformat(data['expires_at'])
    if expiry < dt.datetime.now(UTC):
        raise RuntimeError('Token 已到期，需重新 OAuth 授權。')
    if expiry < dt.datetime.now(UTC) + dt.timedelta(days=10):
        new = request('/refresh_access_token', {'grant_type':'th_refresh_token'}, data['access_token'], base=GRAPH_HOST)
        if not new.get('access_token') or not new.get('expires_in'):
            raise RuntimeError('Token 更新回應缺少必要欄位，原 token 未覆寫。')
        data.update(access_token=new['access_token'], expires_at=(dt.datetime.now(UTC)+dt.timedelta(seconds=new['expires_in'])).isoformat())
        save_token(path, data)
    return data['access_token']


def parse_date(s):
    value = dt.datetime.fromisoformat(s.replace('Z', '+00:00'))
    if value.tzinfo is None: value = value.replace(tzinfo=UTC)
    return value.astimezone(UTC)


def keyword_match(text, keyword):
    haystack = text.casefold()
    needle = keyword.strip().casefold()
    candidates = KEYWORD_ALIASES.get(needle, (needle,))
    return any(candidate.casefold() in haystack for candidate in candidates if candidate)


def clean_post(raw, since, until, keyword):
    text = re.sub(r'\s+', ' ', str(raw.get('text') or '')).strip()
    if not text or len(text) < 18 or ADS.search(text): return None
    if not keyword_match(text, keyword): return None
    if not any(s in text.casefold() for s in SIGNALS): return None
    try: timestamp = parse_date(raw['timestamp'])
    except (KeyError, ValueError, TypeError): return None
    if not since <= timestamp <= until: return None
    if not all(raw.get(k) for k in ('id','username','permalink')): return None
    return {k: (text if k == 'text' else raw.get(k)) for k in ('id','username','text','timestamp','permalink','has_replies')}


def collect(args, fetch=request):
    token = get_token(args.token_file)
    since = parse_date(args.since) if args.since else dt.datetime.now(UTC)-dt.timedelta(days=args.days)
    until = parse_date(args.until) if args.until else dt.datetime.now(UTC)
    if since >= until: raise ValueError('since 必須早於 until')
    args.output.mkdir(parents=True, exist_ok=True)
    db = sqlite3.connect(args.output/'threads.sqlite3')
    db.execute('CREATE TABLE IF NOT EXISTS posts (id TEXT PRIMARY KEY, username TEXT, text TEXT, timestamp TEXT, permalink TEXT, has_replies INTEGER)')
    kept = {}
    for term in args.terms:
        cursor = None
        seen_cursors = set()
        for _ in range(args.max_pages):
            params = {'q':term,'search_type':'RECENT','search_mode':'KEYWORD','fields':FIELDS,'limit':args.page_size,'since':int(since.timestamp()),'until':int(until.timestamp())}
            if cursor: params['after'] = cursor
            payload = fetch('/keyword_search', params, token)
            rows = payload.get('data', [])
            if not isinstance(rows, list): raise RuntimeError('搜尋回應的 data 格式異常')
            for raw in rows:
                post = clean_post(raw, since, until, term)
                if post:
                    kept[post['id']] = post
                    db.execute('INSERT OR IGNORE INTO posts VALUES (?,?,?,?,?,?)', (post['id'],post['username'],post['text'],post['timestamp'],post['permalink'],int(bool(post['has_replies']))))
            db.commit()
            cursor = (payload.get('paging') or {}).get('cursors', {}).get('after')
            if not rows or not cursor or cursor in seen_cursors: break
            seen_cursors.add(cursor)
    # Only filtered, deduplicated, bounded records go to the model.
    selected = sorted(kept.values(), key=lambda p:p['timestamp'], reverse=True)[:args.candidate_limit]
    dest = args.output/'llm_candidates.jsonl'
    dest.write_text(''.join(json.dumps(p, ensure_ascii=False)+'\n' for p in selected), encoding='utf-8')
    db.close()
    print(f'篩選後本次 {len(kept)} 筆；交給模型上限 {len(selected)} 筆：{dest}')


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--token-file',type=Path,default=Path.home()/'.threads-research-collector'/'token.json')
    sub=p.add_subparsers(dest='command',required=True)
    sub.add_parser('auth')
    x=sub.add_parser('exchange-code')
    x.add_argument('--callback-url')
    x.add_argument('--code')
    x.add_argument('--state')
    c=sub.add_parser('collect')
    c.add_argument('--terms',nargs='+',default=DEFAULT_TERMS)
    c.add_argument('--days',type=int,default=14)
    c.add_argument('--since'); c.add_argument('--until')
    c.add_argument('--max-pages',type=int,default=2)
    c.add_argument('--page-size',type=int,default=25)
    c.add_argument('--candidate-limit',type=int,default=40)
    c.add_argument('--output',type=Path,default=Path('data'))
    args=p.parse_args()
    try:
        if args.command=='auth':
            authenticate(args)
        elif args.command=='exchange-code':
            if not args.callback_url and not args.code:
                raise ValueError('請提供 --callback-url 或 --code。')
            exchange_callback(args.callback_url, args.code, args.state, args.token_file)
        else:
            if not (1 <= args.max_pages <= 20 and 1 <= args.page_size <= 100 and 1 <= args.candidate_limit <= 500): raise ValueError('分頁與候選筆數超出安全範圍')
            collect(args)
    except (RuntimeError, ValueError, KeyError) as exc:
        print(f'錯誤：{exc}',file=sys.stderr); sys.exit(1)
if __name__=='__main__': main()
