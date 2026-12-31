import json, requests, yfinance as yf
S = requests.Session(); S.headers.update({'User-Agent': 'Mozilla/5.0', 'Referer': 'https://m.stock.naver.com/'})
for u in ('https://api.stock.naver.com/news/worldStock/MRNA.O?pageSize=3&page=1', 'https://api.stock.naver.com/news/stock/MRNA.O?pageSize=3&page=1', 'https://m.stock.naver.com/api/news/worldStock/MRNA.O?pageSize=3&page=1',
          'https://api.stock.naver.com/stock/MRNA.O/news?pageSize=3&page=1', 'https://m.stock.naver.com/front-api/worldstock/news?reutersCode=MRNA.O&pageSize=3&page=1', 'https://api.stock.naver.com/news/worldNews/MRNA.O?pageSize=3&page=1',
          'https://m.stock.naver.com/front-api/news/worldstock?reutersCode=MRNA.O&pageSize=3&page=1', 'https://m.stock.naver.com/front-api/news/list/worldStock?itemCode=MRNA.O&pageSize=3&page=1'):
    try:
        r = S.get(u, timeout=15); print(r.status_code, u, r.text[:700].replace('\n', ' '))
    except Exception as e: print('ERR', u, e)
for c in ('MRNA', 'PANW', 'AMD', 'CRWD', 'BE', 'DELL'):
    t = yf.Ticker(c)
    try: print(c, 'calendar', {k: str(v) for k, v in (t.calendar or {}).items()})
    except Exception as e: print(c, 'calendar ERR', e)
    try:
        n = t.news or []; print(c, 'news', len(n), json.dumps([{k: (x.get('content') or x).get(k) for k in ('title', 'pubDate', 'contentType')} | {'url': ((x.get('content') or {}).get('canonicalUrl') or {}).get('url'), 'by': ((x.get('content') or {}).get('provider') or {}).get('displayName')} for x in n[:4]], ensure_ascii=False))
    except Exception as e: print(c, 'news ERR', e)
    try: i = t.info; print(c, 'info', {k: i.get(k) for k in ('targetMeanPrice', 'targetMedianPrice', 'numberOfAnalystOpinions', 'recommendationKey', 'shortPercentOfFloat', 'beta', 'regularMarketPrice', 'postMarketPrice', 'preMarketPrice', 'marketState', 'earningsTimestampStart', 'revenueGrowth', 'fullTimeEmployees')})
    except Exception as e: print(c, 'info ERR', e)
j = S.get('https://api.stock.naver.com/stock/MRNA.O/basic', timeout=15).json(); print(json.dumps(j, ensure_ascii=False)[:2500])
j = S.get('https://api.stock.naver.com/stock/MRNA.O/integration', timeout=15).json(); print(json.dumps({k: j[k] for k in j if k not in ('corporateOverview',)}, ensure_ascii=False)[:3500])
