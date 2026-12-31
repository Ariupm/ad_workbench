"""Interactive enrollment for the local workbench owner's Windows account."""
import argparse
from pathlib import Path
import sqlite3
import sys

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from rule_auth import RuleAuth
from lan_code import LanCodeStore, new_code
import site_config


def main(argv=None):
    parser = argparse.ArgumentParser(description='在部署电脑上管理规则助手专属码。')
    parser.add_argument('action', choices=['show', 'rotate', 'revoke', 'logout-all'])
    parser.add_argument('label', nargs='?', help='专属码备注，登录时不需要填写')
    args = parser.parse_args(argv)
    try:
        production = site_config.read_instance(ROOT)[0]
        auth = RuleAuth(ROOT / 'data', production=production)
        print('当前实例为' + ('线上版' if production else '开发版') + '。')
        label = args.label or '管理员'
        if args.action in ('show', 'rotate'):
            if not sys.stdout.isatty() or sys.stdout is not sys.__stdout__:
                raise ValueError('请在本机终端查看访问码，禁止重定向输出。')
            if not production and args.action == 'show':
                store = LanCodeStore(ROOT / 'data')
                ordinary = store.load()
                if ordinary is None:
                    ordinary = new_code()
                    store.save(ordinary)
                print(f'普通访问码      {ordinary}')
            code = auth.issue(label, rotate=args.action == 'rotate')
            print(f'管理员专属码    {code}')
            print('请保管好专属码。持码者可以查看该码的对话并修改规则。')
            print('在工作台右上角点击「访问码登录」，输入其中一个码即可。')
        elif args.action == 'revoke':
            if not auth.revoke(label):
                raise ValueError('没有找到指定专属码。')
            print('已撤销该专属码及全部关联会话。')
        else:
            count = auth.logout_all(args.label)
            if args.label and not count:
                raise ValueError('没有找到指定专属码。')
            print(f'已注销 {count} 个专属码的全部会话。')
    except (KeyboardInterrupt, EOFError):
        print('已取消。', file=sys.stderr)
        return 1
    except ValueError as exc:
        print(str(exc), file=sys.stderr)
        return 1
    except (OSError, sqlite3.Error):
        print('无法访问管理员存储。请核对当前实例、运行账户和本机权限。', file=sys.stderr)
        return 1
    return 0


if __name__ == '__main__':
    sys.exit(main())
