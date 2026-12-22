import sys,time,concurrent.futures as cf
sys.path.insert(0,".")
import bot
H="ocm police cmaa cnmc fmis.mef oda.cdc cafiu serc ccfdg.moc cib-cdc khmersme camstat.nis idpoor eac apsaraauthority napv pas mlmupc tourism mcfa moh moeys rac moj moi supremecourt eccc trc phnompenh".split()
U=[f"https://{h}.gov.kh/" for h in H]+["https://www.edc.com.kh/","https://www.ppap.com.kh/"]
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
