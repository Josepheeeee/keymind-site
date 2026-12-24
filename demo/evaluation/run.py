"""在临时目录运行可信版本。失败时不覆盖已有报告。"""
import argparse
import hashlib
import json
from pathlib import Path
import subprocess
import sys
import tempfile

HERE=Path(__file__).resolve().parent
WORKER=HERE/'replay.py'

def digest(files):
    h=hashlib.sha256()
    for f in files:
        h.update(f.name.encode()+hashlib.sha256(f.read_bytes()).digest())
    return h.hexdigest()

def capture(root,ref):
    with tempfile.TemporaryDirectory() as tmp:
        if ref:
            def git(*cmd):
                return subprocess.check_output(['git','-C',root,*cmd])
            ref=git('rev-parse','--verify','--end-of-options',ref+'^{commit}').decode().strip()
            subprocess.run(['tar','-xf','-','-C',tmp],input=git('archive',ref,'demo','public/catalog.js'),check=True)
            root=Path(tmp)
        demo=root/'demo'
        catalogs=[demo/'catalog.js',root/'public/catalog.js']
        files=sorted(f for f in demo.iterdir() if f.suffix in ('.py','.js','.css','.html'))+catalogs[1:]
        source=digest(files)
        out=subprocess.check_output([sys.executable,'-B',WORKER,root],cwd=tmp,timeout=120)
        row=json.loads(out.splitlines()[-1])
        if digest(files)!=source:
            raise RuntimeError('回放期间源码变化')
        row.update(ref=ref or '工作区-'+source[:10],source=source,catalog=digest(catalogs),
                   suite=digest([WORKER]),mode='desktop-1440x900-offline-v1')
        return row

if __name__=='__main__':
    ap=argparse.ArgumentParser()
    ap.add_argument('--repo',type=Path,default=HERE.parents[1])
    ap.add_argument('--ref',action='append')
    ap.add_argument('--out',type=Path,required=True)
    args=ap.parse_args()
    rows=[]
    for ref in args.ref or [None]:
        print('回放',ref or '工作区',flush=True)
        rows.append(capture(args.repo.resolve(),ref))
    args.out.write_text(json.dumps(rows,ensure_ascii=False,indent=2)+'\n')
