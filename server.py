"""广告组合 · 本机搜索词分析服务。运行 python -B server.py。"""
from pathlib import Path
import csv,io,sqlite3,sys,json,os,threading,time,uuid,secrets,tempfile,subprocess
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from datetime import date,datetime,timedelta
from urllib.parse import quote
from typing import Literal
import fastapi
from fastapi import FastAPI,HTTPException,Request
from fastapi.responses import FileResponse,JSONResponse,Response
from fastapi.middleware.gzip import GZipMiddleware
from pydantic import BaseModel,ConfigDict
import site_config
if __name__=='__main__':
    site_config.activate()
import catalog,engine,negatives,aba
from workbench_lan import LanGateway
from lan_code import LanCodeStore, normalize_code
from rule_auth import RuleAuth
from rule_desk import RuleDesk, install

ROOT=Path(__file__).resolve().parent
STATE=ROOT/'data'
STATE.mkdir(exist_ok=True)
DB=STATE/'reports.sqlite3'
PORT=site_config.PORT
lan=LanGateway(PORT)
DIRECTORY_TTL=300
POLICY='dialogue-codex-v10'
TOKEN=secrets.token_urlsafe(32)
app=FastAPI(docs_url=None,redoc_url=None,openapi_url=None)
app.add_middleware(GZipMiddleware,minimum_size=1800)

@app.exception_handler(fastapi.exceptions.RequestValidationError)
async def validation_failure(request:Request,exc):
    if request.url.path.startswith(('/api/personal/', '/api/rule-admin/')):
        return JSONResponse({'detail':'请求格式不正确，请检查输入内容。'},status_code=422)
    return await fastapi.exception_handlers.request_validation_exception_handler(request,exc)
pool=ThreadPoolExecutor(max_workers=4,thread_name_prefix='analysis')
lock=threading.RLock()
jobmap={}
guards={}
tickets={}
export_limit=threading.Semaphore(2)

def serial(x):
    return json.dumps(x,ensure_ascii=False,allow_nan=False,separators=(',',':'))
def stamp():
    return datetime.now().astimezone().isoformat(timespec='seconds')
def sql(query,*args):
    with closing(sqlite3.connect(DB,timeout=15)) as db, db:
        db.row_factory=sqlite3.Row
        return [dict(r) for r in db.execute(query,args)]
def initialize():
    sql('create table if not exists cache (name text primary key, updated real, stamp text, value text)')
    sql('create table if not exists reports (id text primary key, created real, scope text, summary text, payload text)')
    sql('create table if not exists events (id text primary key, report text, created text, kind text, term text, status text, message text)')
    sql("update events set status='unknown',message='服务中断，需核对领星回执。' where status='sending'")
initialize()
admin_auth=RuleAuth(STATE)
rule_desk=RuleDesk(STATE,engine)

def invalid(code,message):
    raise HTTPException(status_code=code,detail=message)
def check_window(start,end):
    try:
        a=date.fromisoformat(start);b=date.fromisoformat(end)
        if a>b or b>=date.today() or (b-a).days>89:raise ValueError
    except (TypeError,ValueError):
        invalid(422,'请选择截至昨天、跨度不超过 90 天的完整日期。')
    return f'{a} - {b}'
def _cache_write(statement,*args):
    try:
        sql(statement,*args)
    except sqlite3.Error:
        # A successful live read does not depend on saving a directory snapshot.
        print('目录缓存写入失败，继续使用本次实时结果。',flush=True)


def get_cache(name,fetch,refresh=False):
    with lock:
        guard=guards.setdefault(name,threading.Lock())
    with guard:
        cached=None
        try:
            row=next(iter(sql('select * from cache where name=?',name)),None)
            if row:
                items=json.loads(row['value'])
                fields={'profile_id','portfolio_id','name','state'}
                if name.startswith('campaign/'):fields.update(('campaign_id','type'))
                if not isinstance(items,list) or any(not isinstance(x,dict) or not fields<=x.keys() for x in items):
                    raise ValueError()
                age=time.time()-row['updated']
                cached=dict(items=items,updated=row['stamp'],cached=True)
                if not refresh and 0<=age<DIRECTORY_TTL:return cached
        except (sqlite3.Error,ValueError,TypeError,KeyError):
            cached=None
        try:
            try:data=fetch()
            except RuntimeError:
                time.sleep(1)
                data=fetch()
            if not isinstance(data,list):raise ValueError()
            value=serial(data)
        except Exception as err:
            print('目录读取失败',type(err).__name__,flush=True)
            if cached is not None:return dict(cached,stale=True)
            invalid(502,'暂时无法从领星读取完整目录。请检查本机领星 MCP 连接和授权后重试。')
        now=stamp()
        _cache_write('insert or replace into cache values (?,?,?,?)',name,time.time(),now,value)
        return dict(items=data,updated=now,cached=False)


class DirectoryUnavailable(HTTPException):
    """Database availability failures only. Never substitute for rejected or inconsistent rows."""


import configparser,importlib
PG_FILE=STATE/'数据库连接.ini'
db_lock=threading.RLock()
pg_version=None

def pg_settings():
    if not PG_FILE.exists():return None
    try:
        cfg=configparser.ConfigParser(interpolation=None)
        cfg.read_string(PG_FILE.read_text('utf-8-sig'))
        opt=cfg['postgresql']
        pwd=opt.get('password','')
        if not pwd:return None
        params={k:opt[k] for k in ('host','port','dbname','user')}
        params['port']=int(params['port'])
        if not all(params.values()) or not 1<=params['port']<=65535:raise ValueError()
        mode=opt.get('sslmode','require').lower()
        if mode not in ('require','disable'):raise ValueError()
        return (params,pwd,mode=='disable')
    except Exception:invalid(503,'数据库连接.ini 的格式有误，请检查连接信息并以 UTF-8 保存。')

def backend(refresh=False):
    global pg_version
    with db_lock:
        cfg=pg_settings()
        if not cfg:
            if pg_version is not None:
                importlib.import_module('pg_catalogue').disconnect()
                pg_version=None
            return None
        params,pwd,plain=cfg
        try:
            version=PG_FILE.stat().st_mtime_ns
            pg=importlib.import_module('pg_catalogue')
            if version!=pg_version or not pg.status().get('connected') or (refresh and not pg.status().get('mapped')):
                pg_version=None
                status=pg.connect(pwd,allow_plain=plain,params=params)
                if not status.get('connected'):raise RuntimeError()
                pg_version=version
            if not pg.status().get('mapped'):
                invalid(503,'已连接 PostgreSQL，暂未识别出可用的广告表。请核对 data/pg_schema.json 和目录映射。')
            return pg
        except HTTPException:raise
        except PermissionError:
            invalid(503,'数据库访问受限，请检查本机读取权限。')
        except (RuntimeError,ImportError,OSError):
            raise DirectoryUnavailable(503,'PostgreSQL 连接暂不可用。') from None
        except Exception:
            invalid(503,'PostgreSQL 连接失败，请检查本机配置、账号权限、网络和 SSL 选项。未使用缓存代替。')

def live_list(fn):
    try:
        try:items=fn()
        except RuntimeError:
            # A long-idle read-only session may have been closed by RDS.
            pg=importlib.import_module('pg_catalogue')
            if pg.status().get('connected'):raise
            if backend(True) is None:raise
            items=fn()
        if not isinstance(items,list):raise ValueError()
        return dict(items=items,updated=stamp(),cached=False,source='PostgreSQL')
    except HTTPException:raise
    except RuntimeError:
        raise DirectoryUnavailable(502,'PostgreSQL 目录查询暂不可用。') from None
    except Exception:
        invalid(502,'PostgreSQL 广告目录读取失败。请核对只读权限、表结构和映射后刷新。')

def connection_info():
    """Probe the current session. No credentials or server identifiers go to the client."""
    try:
        pg=backend()
        if not pg:return dict(state='unconfigured',checked=stamp())
        try:info=pg.health_check()
        except RuntimeError:
            pg=backend(True)
            info=pg.health_check()
        if not info.get('read_only') or not info.get('connected'):
            return dict(state='offline',checked=stamp())
        return dict(state='online',read_only=True,encrypted=bool(info.get('encrypted')),checked=stamp())
    except Exception:
        return dict(state='offline',checked=stamp())

@app.get('/api/connection')
def connection():
    return connection_info()

def combine_directory(pg,port,period,response,supplement):
    """Database states take precedence. Only genuinely new SP IDs can be added by Lingxing."""
    partial=bool(supplement.get('stale'))
    fresh=[] if partial else supplement['items']
    members={i['campaign_id']:i for i in fresh if i['type']=='sp'}
    known={i['campaign_id'] for i in response['items']}
    missing=set(members)-known
    pending=set()
    if missing:
        try:pending=pg.unseen_sp(port['profile_id'],sorted(missing))
        except RuntimeError:partial=True
    merged=[dict(row,period=period,live=members.get(row['campaign_id']),state_source='PostgreSQL')
            for row in response['items']]
    for c in supplement['items']:
        if c['type']=='sp':
            if c['campaign_id'] not in pending:continue
            merged.append(dict(c,period=period,state_source='领星',pending_db=True))
        else:
            merged.append(dict(c,period=period,state_source='领星',source_stale=partial))
    response.update(items=merged,partial=partial,extra_time=supplement.get('updated'),
                    pending_count=len(pending))
    return response

FALLBACK_SOURCE='领星 MCP（数据库未核实）'


def _labels(period,refresh):
    def fetch():
        return [p for p in catalog.portfolios(period) if p['name'].startswith(site_config.PREFIX)]
    return get_cache('port/'+period+'/'+site_config.PREFIX,fetch,refresh)


def _require_fresh(result):
    if result.get('cached') or result.get('stale'):
        invalid(503,'数据库目录不可用，未能通过领星重新核实目录。请检查连接和读取权限。')
    return result


def portfolios(period,refresh=False,enabled=False,*,verify=False):
    labels=_labels(period,refresh or verify)
    try:
        pg=backend(refresh)
        if pg:
            response=live_list(lambda:pg.portfolios(period,enabled=enabled,labels=labels['items']))
            response.update(source='PostgreSQL + 领星',labels_time=labels['updated'],stale=labels.get('stale',False))
        else:
            response=dict(labels,source='领星 MCP')
    except DirectoryUnavailable:
        if labels.get('cached') and not labels.get('stale'):labels=_labels(period,True)
        response=dict(_require_fresh(labels),source=FALLBACK_SOURCE,directory_fallback=True)
    if refresh and not labels.get('stale'):
        _cache_write('update cache set updated=0 where name like ?', 'campaign/'+period+'/%')
    if enabled:response['items']=[p for p in response['items'] if p['state']=='enabled']
    response.update(interval=DIRECTORY_TTL,db_time=max((p.get('db_time') or '' for p in response['items']),default=''))
    return response


def _select_port(result,profile,pid):
    if result.get('stale'):invalid(503,'组合目录已过期，暂时无法核实归属。请刷新后重试。')
    matches=[p for p in result['items'] if str(p['profile_id'])==profile and str(p['portfolio_id'])==pid
             and p['name'].startswith(site_config.PREFIX)]
    if len(matches)!=1:invalid(404,'未在当前账号的指定组合中找到该组合。请刷新后重试。')
    return dict(matches[0])


def find_port(profile,pid,period,verify=False):
    result=portfolios(period,verify=verify)
    port=_select_port(result,profile,pid)
    if result.get('directory_fallback'):port['directory_fallback']=True
    if verify or result.get('directory_fallback'):port['_verified_period']=period
    return port


def campaigns(port,period,refresh=False,enabled=False):
    # A successful SQL result, even an empty one, remains authoritative for SP.
    # Only a failed connection/query can switch to an independently verified live list.
    fallback=False
    try:
        pg=backend(refresh)
        if pg:response=live_list(lambda:pg.campaigns(port,period,enabled=enabled))
    except DirectoryUnavailable:
        pg=None
        fallback=True
        if port.get('_verified_period')!=period:
            port=_select_port(_require_fresh(_labels(period,True)),str(port['profile_id']),str(port['portfolio_id']))

    def fetch():
        data=catalog.campaigns(port,period)
        if any(str(c['profile_id'])!=str(port['profile_id']) or str(c['portfolio_id'])!=str(port['portfolio_id']) for c in data):
            raise ValueError()
        return [dict(c,portfolio_name=port['name'],period=period) for c in data]
    key='/'.join(map(str,['campaign',period,port['profile_id'],port['portfolio_id'],port['name']]))
    if pg:
        try:
            supplement=get_cache(key,fetch,refresh)
        except HTTPException:
            supplement=dict(items=[],stale=True)
        combine_directory(pg,port,period,response,supplement)
        response['db_time']=port.get('db_time')
    elif fallback or port.get('directory_fallback'):
        response=_require_fresh(get_cache(key,fetch,True))
        response.update(source=FALLBACK_SOURCE,directory_fallback=True,
                        items=[dict(c,directory_fallback=True,state_source=FALLBACK_SOURCE) for c in response['items']])
    else:
        response=get_cache(key,fetch,refresh)
        response['source']='领星 MCP'
    if enabled:response['items']=[c for c in response['items'] if c['state']=='enabled']
    response['pending_count']=sum(int(bool(c.get('pending_db'))) for c in response['items'])
    return response

@app.middleware('http')
async def protect(request:Request,call_next):
    response=await lan.route(request,call_next,ROOT,TOKEN,auth=admin_auth)
    response.headers['Cache-Control']='no-store'
    response.headers['X-Content-Type-Options']='nosniff'
    response.headers['X-Frame-Options']='DENY'
    response.headers['Referrer-Policy']='no-referrer'
    response.headers['Content-Security-Policy']="default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data:; frame-ancestors 'none'; object-src 'none'; base-uri 'none'; form-action 'self'"
    return response

@app.get('/health')
def health():
    return dict(app='ad-terms',lan=lan.url,mode='production' if site_config.PRODUCTION else 'development',revision=site_config.REVISION)
@app.get('/')
def home():
    return FileResponse(ROOT/'static'/'index.html')
@app.get('/static/{name}')
def asset(name:str):
    if name not in ('app.js','app.css','icon.svg','workbook.mjs','lan-login.js'):invalid(404,'找不到文件')
    return FileResponse(ROOT/'static'/name,media_type={'js':'text/javascript','mjs':'text/javascript','css':'text/css','svg':'image/svg+xml'}[name.split('.')[-1]])
@app.post('/api/personal/login')
def access_login(request:Request,body:dict):
    code=normalize_code(body.get('code'))
    if len(code)==12:
        ordinary=lan.code
        if not ordinary and not site_config.PRODUCTION and not request.state.remote:
            try:
                ordinary=LanCodeStore(STATE).load()
            except (OSError,ValueError):
                invalid(503,'暂时无法核对访问码。')
        if ordinary and secrets.compare_digest(code,normalize_code(ordinary)):
            return admin_auth.logout(request)
    return admin_auth.login(request,code)

@app.get('/api/settings')
def settings(request:Request):
    yesterday=date.today()-timedelta(days=1)
    remote=request.state.remote
    user=admin_auth.user(request)
    return dict(token=request.state.console_key,write=not remote and negatives.enabled(),policy=POLICY,
                production=site_config.PRODUCTION,portfolioPrefix=site_config.PREFIX,revision=site_config.REVISION,
                remote=remote,lanUrl=lan.url,canAnalyze=not remote or lan.allow_analysis or bool(user),
                canManageRules=bool(user),ruleAdmin=user['username'] if user else None,
                personalLogin=not remote or request.url.scheme=='https',**rule_desk.current(),
                combinationMode=getattr(engine,'COMBINATION_MODE',None),interval=DIRECTORY_TTL,start=str(yesterday-timedelta(days=29)),end=str(yesterday))
@app.get('/api/portfolios')
def directory(start:str,end:str,refresh:bool=False,enabled:bool=False):
    return portfolios(check_window(start,end),refresh,enabled)
@app.get('/api/campaigns/{profile}/{pid}')
def directory_detail(profile:str,pid:str,start:str,end:str,refresh:bool=False,enabled:bool=False):
    period=check_window(start,end)
    return campaigns(find_port(profile,pid,period),period,refresh,enabled)

class Input(BaseModel):
    model_config=ConfigDict(extra='forbid',str_max_length=200)
class Selection(Input):
    profile_id:str
    portfolio_id:str
    campaign_id:str
    start:str
    end:str

def update(jobid,step,description,**extra):
    with lock:jobmap[jobid].update(step=step,message=description,**extra)
def attach_listing(c,period):
    if c.get('type')!='sp' or c.get('pending_db') or c.get('directory_fallback'):return
    try:
        pg=backend()
        if not pg:return
        items=pg._read("""WITH prod AS (
 SELECT DISTINCT sid,asin,sku FROM public.lingxing_sp_advertised_product_daily
 WHERE profile_id=%s AND campaign_id=%s AND report_date BETWEEN %s::date AND %s::date AND rn=1
)
SELECT DISTINCT p.asin,l.item_name
FROM prod p LEFT JOIN LATERAL (
  SELECT item_name FROM raw_api.lingxing_amazon_listing
  WHERE sid=p.sid AND asin=p.asin AND seller_sku=p.sku
  ORDER BY response_time DESC NULLS LAST LIMIT 1
) l ON TRUE ORDER BY p.asin,l.item_name""",
          (int(c['profile_id']),int(c['campaign_id']),*period.split(' - ')))
        c['advertised_asins']=sorted(set(x[0] for x in items if x[0]))
        if items and all(x[1] for x in items):
            c['product_titles']=list(dict.fromkeys(x[1] for x in items))
    except Exception:
        # Listing coverage is optional. Never turn a missing title into a product fact.
        c['product_titles']=[]

def run(jobid,selected,period):
    try:
        update(jobid,1,'核实广告组合和活动归属')
        port=find_port(selected.profile_id,selected.portfolio_id,period,True)
        candidates=campaigns(port,period,refresh=True)
        if candidates.get('stale'):invalid(503,'活动目录已过期，请刷新目录后重试。')
        matches=[c for c in candidates['items'] if str(c['campaign_id'])==selected.campaign_id]
        if len(matches)!=1:invalid(404,'活动不属于所选组合，请刷新目录后重试。')
        c=matches[0]
        if c.get('source_stale'):invalid(503,'领星活动信息已过期，请刷新后重试。')
        if port.get('directory_fallback') or candidates.get('directory_fallback'):
            c['directory_fallback']=True
        c['directory_source']='PostgreSQL' if 'db_time' in c else candidates.get('source','领星 MCP')
        ref=c.pop('live',None)
        if ref and ref['name']!=c['name']:
            c['db_name']=c['name']
            c['name']=ref['name']
        if ref:
            fields=['spend','sales','clicks','orders','impressions']
            c['sql_total']={k:c.get(k) for k in fields}
            c.update({k:ref[k] for k in fields})
            c['activity_source']='领星'
        else:c['activity_source']=c['directory_source']
        if str(c['type']).lower() not in ('sp','sb','sbv'):
            invalid(422,'领星暂不提供此广告类型的买家搜索词报告。')
        update(jobid,2,'按活动 ID 读取全部广告组和搜索词')
        try:
            try:rows=catalog.terms(c,period)
            except RuntimeError:
                time.sleep(1)
                rows=catalog.terms(c,period)
        except catalog.NegativeEvidenceError as error:
            rows=getattr(error,'rows',None)
            if not rows:invalid(422,str(error))
            c['negative_details_missing']=True
        if not rows:invalid(422,'该活动在所选周期没有可分析的买家搜索词。可切换日期后重试。')
        update(jobid,3,'核对已否定行，合并单复数和尺寸写法')
        if c['currency']!='USD':
            try:
                import fx
                c['usd_to_local']=fx.rate_for_month(c['currency'],selected.end[:7])
            except Exception:
                c['usd_to_local']=None
        attach_listing(c,period)
        analyze_and_save(jobid,c,rows,period)
    except Exception as e:
        with lock:step=jobmap[jobid]['step']
        print('分析未完成',jobid,step,type(e).__name__,flush=True)
        msg=e.detail if isinstance(e,HTTPException) else ('领星没有返回完整且可核对的搜索词数据。请稍后重试。' if step<=2 else '本期报表字段或汇总校验失败，未生成不完整结果。')
        if isinstance(e,engine.ReviewError):msg=str(e)
        update(jobid,step,msg,status='failed')

def analyze_and_save(jobid,c,rows,period,*,snapshot=None):
    """Live fetches and offline verification use identical statistics and decision code."""
    frozen=jobmap[jobid].get('ruleSnapshot') or rule_desk.current()
    try:
        analysis=engine.analyze(c,rows,period,progress=lambda message:update(jobid,4,message),
                                best_effort=True,statistics_only=bool(c.get('negative_details_missing')),rules=frozen['rules'])
    except engine.ReviewError:
        # Rebuild from the source rows. Never publish a half-reviewed recommendation.
        update(jobid,4,'正在汇总搜索词明细和词根数据')
        analysis=engine.analyze(c,rows,period,statistics_only=True,rules=frozen['rules'])
    analysis['plan'].update(frozen)
    return _save_analysis(jobid,c,rows,period,analysis,snapshot=snapshot)

def _save_analysis(jobid,c,rows,period,analysis,*,snapshot=None):
    """Store a completed analysis, including comparisons based on frozen source data."""
    end=period.split(' - ')[-1]
    if analysis['plan']['policy']!=POLICY:
        raise RuntimeError('网站与技能的判断版本不一致。')
    if snapshot:
        analysis['plan']['notes'].insert(0,'同一活动历史搜索词明细复算，未重新拉取广告数据。')
        analysis['snapshot_of']=snapshot
    st,plan=analysis['stats'],analysis['plan']
    if st['counts']['raw']!=len(rows):raise ValueError('row mismatch')
    update(jobid,5,'核对月度 ABA 和输出清单')
    keys=set(st['terms'])|set(st['roots'])|set(plan['harvest'])
    for key,_ in plan['expand']: keys.add(key+' '+plan['core'])
    for attrs,batch,why,*chosen in plan['tests']:keys.add(' '.join(attrs+(chosen or [plan['core']])))
    aba_result=dict(note='小 T 月榜暂不可用，未纳入判断。',ranks={},month='',prior='')
    try:
        result=aba.lookup(keys,c['country'],end)
        if isinstance(result,dict):
            aba_result.update(result)
            aba_result['ranks']={k:v for k,v in (result.get('ranks') or {}).items() if isinstance(v,dict)}
    except Exception:
        aba_result.update(month='',ranks={})
    analysis['aba']=aba_result
    notes=plan.setdefault('notes',[])
    if c.get('usd_to_local'):
        notes.append(f"采用领星 {end[:7]} 月度企业汇率，按人民币同向汇率折算，1 USD 约合 {c['usd_to_local']:.6f} {c['currency']}。")
    if c.get('directory_fallback'):notes.append('活动目录来自领星，本次仅供分析。')
    if c.get('pending_db'):notes.append('该 SP 活动来自领星，生成报告时尚未同步至 PostgreSQL。')
    if c.get('db_name'):notes.append('活动已改名。按相同店铺、组合和活动 ID 核对领星的新名称。')

    if c.get('sql_total'):
        t=c['sql_total']
        notes.append('数据库日报汇总 '+str(t.get('clicks') if t.get('clicks') is not None else '暂无')+' 次点击，花费 '+str(t.get('spend') if t.get('spend') is not None else '暂无')+'。与领星可能因入库时间和统计口径不同存在差异，CPA 按有效搜索词计算。')
    notes.append('活动 ID '+str(c['campaign_id'])+'。按活动读取全部广告组的买家搜索词。')
    if aba_result['month']:
        notes.append('月度 ABA 搜索频率排名，'+aba_result['prior']+' 对比 '+aba_result['month']+'。数值越小，相对热度越高。')
        for q in dict.fromkeys(plan['harvest']+[a+' '+plan['core'] for a,b in plan['expand']]):
            r=aba_result['ranks'].get(q,{})
            notes.append(q+' 的 ABA 排名从 '+str(r['before'])+' 到 '+str(r['now'])+'。' if r.get('before') and r.get('now') else q+' 的可比 ABA 排名缺失。')
    else:notes.append(aba_result['note'])
    if not c.get('product_titles'):
        notes.append('本次未取得全部投放商品标题，组合属性须与实际商品核对。')
    for term in plan['harvest']:
        m=st['terms'][term]
        cv='—' if m.get('cvr') is None else format(m['cvr'],'.2%')
        ac='—' if m.get('acos') is None else format(m['acos'],'.2%')
        notes.append(f"{term} 已验证 {m['orders']} 单，转化率 {cv}，ACoS {ac}。精准优先，词组可扩展。ABA 仅作搜索热度参考。")
    counts={k:len(plan[k]) for k in ('phrase','exact','harvest','expand','tests')}
    report={'id':jobid,'policy':POLICY,'time':stamp(),'campaign':c,'total':st['total'],'counts':counts,
            'ruleRevision':plan.get('ruleRevision',1),
            'combinationMode':plan.get('review',{}).get('combinationMode')}
    if plan.get('review',{}).get('mode')=='statistics_only':
        report['statisticsOnly']=True
    payload={**analysis,**report}
    scope=str(c['profile_id'])+'/'+str(c['campaign_id'])
    sql('insert into reports values(?,?,?,?,?)',jobid,time.time(),scope,serial(report),serial(payload))
    update(jobid,5,'统计完成' if report.get('statisticsOnly') else '分析完成',status='done')

@app.post('/api/analyze')
def analyze(sel:Selection):
    period=check_window(sel.start,sel.end)
    if any(not i.isdigit() for i in [sel.profile_id,sel.portfolio_id,sel.campaign_id]):invalid(422,'标识不合法')
    with rule_desk.lock,lock:
        frozen=rule_desk.current()
        key=(sel.profile_id,sel.portfolio_id,sel.campaign_id,period,frozen['ruleRevision'])
        for jid in list(jobmap):
            job=jobmap[jid]
            if job['status']=='running' and job['key']==key:return {'id':jid}
            if job['status']!='running' and time.time()-job['at']>3600:del jobmap[jid]
        if sum(j['status']=='running' for j in jobmap.values())>=8:invalid(429,'分析任务较多，请稍后再试。')
        jid=uuid.uuid4().hex
        jobmap[jid]=dict(key=key,ruleSnapshot=frozen,status='running',step=0,at=time.time(),message='任务已接收，正在排队等待分析')
        pool.submit(run,jid,sel,period)
        return dict(id=jid)
@app.get('/api/jobs/{jid}')
def poll(jid:str):
    with lock:
        if jid not in jobmap:invalid(404,'任务不存在或已结束，请查看分析记录。')
        return {k:jobmap[jid][k] for k in ('status','step','message')}
@app.get('/api/history')
def history():
    items=[json.loads(r['summary']) for r in sql('select summary from reports order by created desc limit 300')]
    with lock:
        running=[dict(id=k,campaign_id=v['key'][2],period=v['key'][3],message=v['message']) for k,v in jobmap.items() if v['status']=='running']
    return dict(items=items,running=running)
def get_report(rid):
    rows=sql('select payload from reports where id=?',rid)
    if not rows:invalid(404,'未找到报告，请重新分析。')
    return json.loads(rows[0]['payload'])
@app.get('/api/reports/{rid}')
def show_report(rid:str):
    return get_report(rid)

install(app,rule_desk,admin_auth,ROOT/'static',get_report)

def raw_csv(report):
    buf=io.StringIO(newline='')
    out=csv.writer(buf)
    extra=report.get("policy")=="dialogue-codex-v10"
    out.writerow(['买家搜索词','合并后搜索词','曝光','点击','花费','销售额','广告订单','直接订单','间接订单','否定标记','广告组','投放对象','匹配方式','活动名称','报告周期','币种']
                 + (['全部否定关系'] if extra else []))
    def clean(v):
        if isinstance(v,str) and v.lstrip().startswith(('=','+','-','@')):return "'"+v
        return v
    for r in report['rows']:
        cols=[r.get(k) for k in ['term','normalized','impressions','clicks','spend','sales','orders','direct_orders','indirect_orders','negative','group_name','keyword','match_type']]
        cols.extend(report['campaign'][k] for k in ['name','period','currency'])
        if extra:
            entries=r.get("negative_entries") or []
            cols.append(serial(entries) if entries else "")
        out.writerow([clean(v) for v in cols])
    return buf.getvalue().encode('utf-8-sig')

def xlsx(report):
    node=Path.home()/'.cache/codex-runtimes/codex-primary-runtime/dependencies/node/bin/node.exe'
    with export_limit, tempfile.TemporaryDirectory(dir=STATE) as folder:
        path=Path(folder)
        for k in ('stats','plan'):(path/(k+'.json')).write_text(serial(report[k]),'utf8')
        try:
            subprocess.run([str(node) if node.exists() else 'node',str(ROOT/'report.mjs'),'stats.json','plan.json','report.xlsx'],
                cwd=folder,timeout=110,check=True,capture_output=True,creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
            return (path/'report.xlsx').read_bytes()
        except (OSError,subprocess.SubprocessError):
            invalid(500,'Excel 导出校验未通过。可先下载原始明细，请核对本机 Node 依赖。')
@app.get('/api/export/{rid}/{fmt}')
def export(rid:str,fmt:Literal['xlsx','csv']):
    report=get_report(rid)
    name=report['campaign']['name'][:55]+'_'+report['campaign']['period'].replace(' - ','_')+('_搜索词分析.xlsx' if fmt=='xlsx' else '_搜索词明细.csv')
    name=''.join('_' if ch in '<>:"/\\|?*' or ord(ch)<32 else ch for ch in name)
    data=xlsx(report) if fmt=='xlsx' else raw_csv(report)
    ct='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet' if fmt=='xlsx' else 'text/csv; charset=utf-8'
    return Response(data,media_type=ct,headers={'Content-Disposition':"attachment; filename*=UTF-8''"+quote(name,safe='')})
class Pick(Input):
    report:str
    kind:Literal['phrase','exact']
    term:str
class Approve(Input):
    token:str
    confirmed:Literal[True]

def match(q,kind,term):
    return q==term if kind=='exact' else ' '+term+' ' in ' '+q+' '
def preview(sel):
    r=get_report(sel.report)
    if r.get('statisticsOnly'):invalid(400,'本报告仅含统计数据，没有否定建议。')
    if not any(z[0]==sel.term for z in r['plan'][sel.kind]):invalid(400,'仅支持本次分析推荐的否定词。')
    c=r['campaign']
    keys=[(k,v) for k,v in r['stats']['terms'].items() if match(k,sel.kind,sel.term)]
    hits=[dict(term=k,orders=v['orders'],spend=v['spend']) for k,v in keys if v['orders']>0]
    hits.sort(key=lambda x:-x['orders'])
    meta=sql('select created,scope from reports where id=?',sel.report)[0]
    reason=''
    if c['type'].lower()!='sp':reason='仅支持 SP 活动级否定，该类型不执行写入。'
    elif not negatives.enabled():reason='领星只读模式，当前可预览和复制，不会提交。'
    elif r.get('snapshot_of'):reason='历史明细复算仅用于对照，请重新读取当前活动。'
    elif c.get('directory_fallback'):reason='活动目录来自领星，本次仅供分析。'
    elif c.get('pending_db'):reason='此 SP 活动尚未入库，待数据库同步后请重新分析。'
    elif c['state'].lower()!='enabled':reason='活动未启用，不能执行。'
    elif r.get('time') and r.get('policy')!=POLICY:reason='这是旧规则报告，请按当前规则重新分析。'
    elif r['plan'].get('ruleRevision',1)!=rule_desk.current()['ruleRevision']:reason='规则门槛已更新，请重新分析后再提交。'
    elif time.time()-meta['created']>3600 or sql('select id from reports where scope=? order by created desc limit 1',meta['scope'])[0]['id']!=sel.report:
        reason='请重新分析当前活动，并使用一小时内的最新报告。'
    elif c['period'].split(' - ')[-1]!=str(date.today()-timedelta(days=1)):
        reason='执行前请按截至昨天的最新周期重新分析。'
    elif not keys:reason='未找到对应原始数据，不能执行。'
    return dict(campaign=c,term=sel.term,kind=sel.kind,coverage=len(keys),
        clicks=sum(v['clicks'] for _,v in keys),spend=round(sum(v['spend'] for _,v in keys),2),
        orders=sum(v['orders'] for _,v in keys),conversions=hits,allowed=not reason,reason=reason)

@app.post('/api/negatives/preview')
def negative_preview(sel:Pick,request:Request):
    info=preview(sel)
    if request.state.remote:
        info.update(allowed=False,reason='局域网仅支持查看、预览和复制，不允许提交否定。')
    if info['allowed']:
        token=secrets.token_urlsafe(32)
        with lock:
            for t in list(tickets):
                if tickets[t][0]<time.time():del tickets[t]
            tickets[token]=(time.time()+180,sel)
        info['token']=token
    return info

@app.post('/api/negatives/confirm')
def negative_confirm(body:Approve):
    if not negatives.enabled():invalid(403,'领星只读模式，未提交。')
    with lock:ticket=tickets.pop(body.token,None)
    if not ticket or ticket[0]<time.time():invalid(409,'本次确认已用过或过期，请重新预览。')
    sel=ticket[1]
    with rule_desk.lock:
        info=preview(sel)
        if not info['allowed']:invalid(403,info['reason'])
        eid=uuid.uuid4().hex
        sql('insert into events values(?,?,?,?,?,?,?)',eid,sel.report,stamp(),sel.kind,sel.term,'sending','正在提交并核对领星回执')
    try:result=negatives.execute(info['campaign'],sel.term,sel.kind)
    except Exception:result=dict(status='unknown',message='提交结果不明，请核对领星记录，切勿重复操作。')
    sql('update events set status=?,message=? where id=?',result['status'],result['message'],eid)
    return dict(id=eid,status=result['status'],message=result['message'])
@app.get('/api/events')
def events():
    items=sql('select e.*,r.summary from events e join reports r on r.id=e.report order by e.created desc limit 300')
    for entry in items:entry['campaign']=json.loads(entry.pop('summary'))['campaign']
    return dict(items=items)
@app.post('/api/events/{eid}/refresh')
def refresh_event(eid:str):
    row=sql('select * from events where id=?',eid)
    if not row:invalid(404,'未找到记录。')
    event=row[0]
    if event['status'] not in ('pending','unknown'):invalid(409,'此记录无需核验。')
    c=get_report(event['report'])['campaign']
    try:result=negatives.refresh(c,event['term'],event['kind'])
    except Exception:invalid(502,'领星回读失败，原状态保留。')
    if result['status'] in ('success','pending','unknown'):
        sql("update events set status=?,message=? where id=? and status in ('pending','unknown')",result['status'],result['message'],eid)
    return dict(status=result['status'],message=result['message'])
if __name__=='__main__':
    lan.serve(app,STATE,allow_lan=site_config.PRODUCTION)
