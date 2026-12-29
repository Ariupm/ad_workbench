"""Transport for the configured Lingxing MCP endpoint. No credentials bundled."""
import time
import json,os,tomllib,urllib.request as http
from pathlib import Path
def rpc(method,params):
    c=tomllib.loads((Path(os.environ.get('CODEX_HOME') or Path.home()/'.codex')/'config.toml').read_text('utf8'))['mcp_servers']['lingxing-mcp']
    if c['url'].split('/')[2]!='openmcp.lingxing.com' or not c['url'].startswith('https://'): raise ValueError('MCP URL')
    headers={k:os.environ[v] for k,v in c['env_http_headers'].items()}
    headers.update({'Content-Type':'application/json','Accept':'application/json, text/event-stream'})
    req=http.Request(c['url'],json.dumps(dict(jsonrpc='2.0',id=1,method=method,params=params)).encode(),headers)
    with http.build_opener(NoRedirect()).open(req,timeout=60) as r:
        s=r.read().decode()
    return json.loads(next((l[5:] for l in s.splitlines() if l.startswith('data:')),s))['result']

def call(name,**kw):
    s=rpc('tools/call',dict(name=name,arguments=kw))['content'][0]['text']
    if not s.startswith('{'): raise ValueError('MCP 请求失败')
    d=json.loads(s)['data']
    return d

class NoRedirect(http.HTTPRedirectHandler):
    def redirect_request(self,*args):
        return None

checked=set()
def read(tool,**kw):
    if tool not in checked:
        call('search',toolId=tool)
        checked.add(tool)
    for attempt in range(3):
        try:
            obj=call('action',toolId=tool,params=kw)
            if str(obj['code'])!='1': raise ValueError('领星接口异常 '+tool)
            return obj['data']
        except (OSError,ValueError,KeyError):
            if attempt==2:
                raise
            time.sleep(5*(attempt+1))
