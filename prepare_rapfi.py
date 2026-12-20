"""Fetch, patch and build the pinned GPLv3 teacher locally (Windows/Linux)."""
import argparse
import pathlib
import shutil
import subprocess

HERE = pathlib.Path(__file__).resolve().parent
PIN = '1387d11312190ec66665d361ff07a7c70221b78a'
URL = 'https://github.com/dotb1ue/rapfi.git'

def run(*cmd, cwd=None):
    subprocess.run([str(x) for x in cmd], cwd=cwd, check=True)

def main():
    p = argparse.ArgumentParser()
    p.add_argument('--src', type=pathlib.Path, default=HERE/'vendor'/'rapfi')
    p.add_argument('--jobs', type=int, default=4)
    p.add_argument('--scalar', action='store_true', help='Disable optional x86 SIMD for older CPUs')
    p.add_argument('--generator', default=None)
    a = p.parse_args()
    src = a.src.resolve()
    if not (src/'.git').exists():
        src.parent.mkdir(parents=True, exist_ok=True)
        run('git', 'clone', '--no-checkout', URL, src)
        run('git', 'checkout', '--detach', PIN, cwd=src)
    head = subprocess.check_output(['git','rev-parse','HEAD'], cwd=src, text=True).strip()
    if head != PIN:
        raise SystemExit(f'Expected {PIN}, got {head}; refusing to overwrite local checkout')
    patch = HERE/'patches'/'rapfi-pf1.patch'
    if subprocess.run(['git','apply','--reverse','--check',str(patch)], cwd=src, capture_output=True).returncode != 0:
        run('git','apply','--check',patch,cwd=src)
        run('git','apply',patch,cwd=src)
    run('git','submodule','update','--init','--recursive',cwd=src)
    build = src/'build-pf1'
    cmd = ['cmake','-S',src/'Rapfi','-B',build,'-DCMAKE_BUILD_TYPE=Release','-DNO_COMMAND_MODULES=OFF']
    if a.generator: cmd += ['-G',a.generator]
    if a.scalar: cmd += ['-DUSE_'+x+'=OFF' for x in ('SSE','AVX2','AVX512','VNNI','BMI2')]
    run(*cmd)
    run('cmake','--build',build,'--config','Release','--parallel',max(1,a.jobs))
    candidates = [p for p in build.rglob('pbrain-rapfi*') if p.is_file() and p.name in ('pbrain-rapfi','pbrain-rapfi.exe')]
    if not candidates: raise SystemExit('Cannot locate pbrain-rapfi executable')
    exe = sorted(candidates)[0]
    print('Teacher executable:',exe)
    print('Copy the required config and evaluation weights from',src/'Networks','next to that executable, following upstream README. Then run generate.py.')

if __name__ == '__main__': main()
