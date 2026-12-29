import os, sys, subprocess, time, webbrowser, urllib.request, json
from pathlib import Path

ROOT = Path(__file__).resolve().parent
import site_config
site_config.activate()
PORT = site_config.PORT
BASE = f'http://127.0.0.1:{PORT}'

def running():
    try:
        with urllib.request.build_opener(urllib.request.ProxyHandler({})).open(BASE+'/health', timeout=1.5) as res:
            info=json.load(res)
            return info.get('app')=='ad-terms' and info.get('mode')==('production' if site_config.PRODUCTION else 'development')
    except Exception:
        return False

def main():
    if not running():
        (ROOT/'data').mkdir(exist_ok=True)
        with open(ROOT/'data'/'service.log', 'ab') as log:
            process=subprocess.Popen([sys.executable,'-X','utf8','-B',str(ROOT/'server.py')], cwd=ROOT,
                   stdin=subprocess.DEVNULL, stdout=log, stderr=log,
                   creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0)|getattr(subprocess,'CREATE_NEW_PROCESS_GROUP',0))
        for _ in range(60):
            time.sleep(.25)
            if running():break
            if process.poll() is not None:break
        if not running():
            print(f'无法启动服务，请检查 {PORT} 端口和 data/service.log。')
            return 1
    with urllib.request.build_opener(urllib.request.ProxyHandler({})).open(BASE+'/health',timeout=3) as response:
        lan=json.load(response).get('lan')
    if lan:print('局域网入口',lan,'访问码见本机网站的「局域网」按钮。')
    elif site_config.PRODUCTION and (ROOT/'data'/'lan.json').exists():print('未启用局域网入口，请检查网卡地址和 data/lan.json，确认已重启服务。')
    if '--serve-only' not in sys.argv:webbrowser.open(BASE+'/')
    print('搜索词分析站已启动',BASE)
    return 0

if __name__=='__main__':
    sys.exit(main())
