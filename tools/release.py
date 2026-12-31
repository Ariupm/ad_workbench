"""Build and check the fetched main commit. Never publish working-tree changes."""
import argparse
import io
import json
from pathlib import Path, PurePosixPath
import shutil
import socket
import subprocess
import sys
import tempfile
import time
import zipfile

REPO = Path(__file__).resolve().parents[1]


def git(*args):
    return subprocess.check_output(['git', *args], cwd=REPO)


def build(folder, rev):
    data = git('archive', '--format=zip', rev)
    with zipfile.ZipFile(io.BytesIO(data)) as archive:
        for item in archive.infolist():
            if item.is_dir():
                continue
            rel = PurePosixPath(item.filename)
            if rel.is_absolute() or '..' in rel.parts or ':' in item.filename or '\\' in item.filename:
                raise ValueError('Invalid archive path')
            if (len(rel.parts) > 1 and rel.parts[0] not in ('static','tests','analysis')
                    and rel.as_posix() != 'tools/rule_admin.py'):
                continue
            if rel.suffix not in ('.py','.js','.css','.html','.svg','.mjs','.cmd','.md','.txt'):
                continue
            file = folder / rel
            file.parent.mkdir(parents=True,exist_ok=True)
            file.write_bytes(archive.read(item))
    (folder/'RELEASE').write_text(rev+'\n',encoding='ascii')
    for js in ('app.js','lan-login.js','workbook.mjs','desk.mjs'):
        subprocess.run(['node','--check','static/'+js],cwd=folder,check=True)
    subprocess.run([sys.executable,'-B','-X','utf8','-m','unittest','discover','-s','tests'],
                   cwd=folder,check=True)


def apply(folder, target):
    target=target.resolve(strict=True)
    if target==REPO or target.is_relative_to(REPO) or (target/'.git').exists():
        raise ValueError('The release directory must be separate from the checkout.')
    cfg=json.loads((target/'data'/'instance.json').read_text('utf-8-sig'))
    if cfg.get('mode')!='production' or not cfg.get('portfolio_prefix','').strip():
        raise ValueError('Expected a configured production instance.')
    with socket.socket() as sock:
        if sock.connect_ex(('127.0.0.1',8879))==0:
            raise RuntimeError('Stop the live workbench before publishing.')
    backup=target.parent/(target.name+'-backups')/time.strftime('%Y%m%d-%H%M%S')
    backup.mkdir(parents=True,exist_ok=False)
    paths=[p.relative_to(folder) for p in sorted(folder.rglob('*')) if p.is_file() and p.name!='RELEASE']
    paths.append(Path('RELEASE'))
    for rel in paths:
        dest=target/rel
        if not dest.resolve().is_relative_to(target) or dest.is_symlink() or dest.resolve()!=dest:
            raise ValueError(f'Unexpected deployment link: {rel}')
        if dest.exists():
            (backup/rel).parent.mkdir(parents=True,exist_ok=True)
            shutil.copy2(dest,backup/rel)
    print('Source backup:',backup,flush=True)
    written=[]
    try:
        for rel in paths:
            dest=target/rel
            dest.parent.mkdir(parents=True,exist_ok=True)
            written.append(rel)
            shutil.copyfile(folder/rel,dest)
            if dest.read_bytes()!=(folder/rel).read_bytes():
                raise OSError('Verification failed: '+str(rel))
    except Exception:
        for rel in reversed(written):
            if (backup/rel).is_file():
                shutil.copy2(backup/rel,target/rel)
            else:
                (target/rel).unlink(missing_ok=True)
        raise


if __name__=='__main__':
    parser=argparse.ArgumentParser()
    parser.add_argument('--apply',type=Path,metavar='STOPPED_PRODUCTION_DIR')
    args=parser.parse_args()
    rev=git('rev-parse','--verify','refs/remotes/origin/main^{commit}').decode().strip()
    with tempfile.TemporaryDirectory() as stage:
        build(Path(stage),rev)
        if args.apply:
            apply(Path(stage),args.apply)
        print('Published' if args.apply else 'Verified only',rev)
