"""Interactive enrollment for the local workbench owner's Windows account."""
import argparse
import base64
from getpass import getpass
from pathlib import Path
import secrets
import sqlite3
import sys

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from rule_auth import RuleAuth, _name
import site_config


def enroll(auth, username):
    name = _name(username)
    if not (sys.stdin.isatty() and sys.stderr.isatty()) or sys.stdin is not sys.__stdin__:
        raise ValueError('请直接在本机交互终端开户，禁止重定向密码和动态密钥。')
    password = getpass('个人密码（12 到 128 个字符）> ')
    if not 12 <= len(password) <= 128 or password.isspace():
        raise ValueError('密码长度不符合要求或全为空格。')
    if not secrets.compare_digest(password.encode(), getpass('再次输入密码 > ').encode()):
        raise ValueError('两次输入的密码不一致。')
    seed = secrets.token_bytes(20)
    print('请在个人身份验证器中手动添加账户，选择基于时间、SHA-1、6 位、30 秒。', file=sys.stderr)
    print('请勿截图或分享密钥。录入后按回车清除显示。', file=sys.stderr)
    try:
        sys.stderr.write('TOTP  ' + base64.b32encode(seed).decode('ascii'))
        sys.stderr.flush()
        # Read one key at a time without echo or a newline on Windows.
        import msvcrt
        while msvcrt.getwch() != '\r':
            pass
    finally:
        sys.stderr.write('\r' + ' ' * 38 + '\r')
        sys.stderr.flush()
    otp = getpass('输入身份验证器显示的六位动态码 > ')
    uid = auth.create(name, password, seed, otp)
    print(f'个人管理员已创建（ID {uid}）。请等动态码刷新后再登录。')


def main(argv=None):
    parser = argparse.ArgumentParser(description='管理当前实例的个人规则管理员。请使用运行工作台的 Windows 账户。')
    commands = parser.add_subparsers(dest='action', required=True)
    commands.add_parser('create', help='创建个人账号并绑定身份验证器').add_argument('username', nargs='?')
    commands.add_parser('revoke', help='撤销账号及全部会话，同名重建将生成新身份').add_argument('username')
    commands.add_parser('logout-all', help='注销指定账号或所有管理员会话').add_argument('username', nargs='?')
    args = parser.parse_args(argv)
    try:
        production = site_config.read_instance(ROOT)[0]
        auth = RuleAuth(ROOT / 'data', production=production)
        print('当前实例为' + ('线上版' if production else '开发版') + '。')
        if args.action == 'create':
            enroll(auth, args.username or input('个人账号 > '))
        elif args.action == 'revoke':
            if not auth.revoke(args.username):
                raise ValueError('没有找到指定账号。')
            print('已撤销该账号及全部会话。')
        else:
            count = auth.logout_all(args.username)
            if args.username and not count:
                raise ValueError('没有找到指定账号。')
            print(f'已注销 {count} 个账号的全部会话。')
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
