import sys,time,concurrent.futures as cf
sys.path.insert(0,".")
import bot
U=['https://pas.gov.kh/km/news-category/news-events', 'https://pas.gov.kh/km/news-category/announcement', 'https://napv.gov.kh/home/announcement.html?lang=kh', 'https://ccfdg.moc.gov.kh/news-events/', 'https://ccfdg.moc.gov.kh/feed/', 'https://www.trc.gov.kh/en/media/news-releases', 'https://cmaa.gov.kh/news', 'https://cmaa.gov.kh/', 'https://cnmc.gov.kh/feed/', 'https://cnmc.gov.kh/news/', 'https://cib-cdc.gov.kh/en/news']
def one(u):
    try:
        if not bot.robots_allows(u): return u,"ROBOTS",[]
        res=bot.resolve_source(u)
        its=bot.fetch_feed(res["url"]) if res["type"]=="rss" else bot.fetch_page(res["url"],"")
        return u,res["type"]+" "+res["url"],its
    except Exception as e: return u,"ERR "+type(e).__name__+" "+str(e)[:120],[]
for u,t,its in cf.ThreadPoolExecutor(8).map(one,U):
    print("R|",u,"|",t,"|",len(its))
    for i in its[:6]:
        ts=i.get("published_at")
        print("  T|",time.strftime("%Y-%m-%d",time.gmtime(ts)) if ts else i.get("published_raw"),"|",str(i.get("title"))[:90],"|",str(i.get("link"))[:90])
