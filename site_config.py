"""Choose a local instance at process startup. Imported test modules stay offline."""
import json
from pathlib import Path

BASE = Path(__file__).resolve().parent
PRODUCTION = False
PORT = 8880
PREFIX = '示例'
REVISION = ''
PG_DRIVER = ''


def read_instance(root):
    path = root / 'data' / 'instance.json'
    cfg = json.loads(path.read_text('utf-8-sig')) if path.exists() else {}
    mode = cfg.get('mode', 'development')
    if mode not in ('development', 'production'):
        raise ValueError('实例类型必须为 development 或 production。')
    if mode == 'production' and (root / '.git').exists():
        raise ValueError('Git 开发目录不能启动线上模式，请用独立的发布目录。')
    prefix = cfg.get('portfolio_prefix', '示例')
    if not isinstance(prefix, str) or not prefix.strip() or len(prefix) > 100:
        raise ValueError('请配置有效的广告组合名称前缀。')
    online = mode == 'production'
    version = root / 'RELEASE'
    port = 8879 if online else cfg.get('development_port', 8880)
    if not online and (type(port) is not int or not 8880 <= port <= 8899):
        raise ValueError('开发端口须在 8880 到 8899 之间。')
    return (online, port, prefix.strip(),
            version.read_text('utf8').strip() if version.is_file() else '',
            cfg.get('pg_driver_dir', ''))


def activate():
    global PRODUCTION, PORT, PREFIX, REVISION, PG_DRIVER
    PRODUCTION, PORT, PREFIX, REVISION, PG_DRIVER = read_instance(BASE)
