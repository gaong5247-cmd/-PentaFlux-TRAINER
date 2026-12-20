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

def isa_flags(profile):
    """Do not let CMake detection enable a higher ISA in a portable build."""
    if profile == 'native':
        return []
    enabled = {'scalar': set(), 'sse41': {'SSE'}, 'avx2': {'SSE', 'AVX2'}}[profile]
    return ['-DUSE_'+x+'='+('ON' if x in enabled else 'OFF')
            for x in ('SSE','AVX2','AVX512','VNNI','BMI2','NEON','NEON_DOTPROD','WASM_SIMD','WASM_SIMD_RELAXED')]


def main():
    p = argparse.ArgumentParser()
    p.add_argument('--src', type=pathlib.Path, default=HERE/'vendor'/'rapfi')
    p.add_argument('--jobs', type=int, default=4)
    p.add_argument('--isa', choices=('scalar','sse41','avx2','native'), default=None,
                   help='CPU profile; default sse41, scalar is portable fallback; avx2 requires AVX2+FMA')
    p.add_argument('--scalar', action='store_true', help='Alias for --isa scalar')
    p.add_argument('--generator', default=None)
    a = p.parse_args()
    if a.scalar and a.isa not in (None, 'scalar'):
        p.error('--scalar conflicts with --isa')
    profile = 'scalar' if a.scalar else (a.isa or 'sse41')
    src = a.src.resolve()
    if not (src/'.git').exists():
        src.parent.mkdir(parents=True, exist_ok=True)
        run('git', 'clone', '--no-checkout', URL, src)
        run('git', 'checkout', '--detach', PIN, cwd=src)
    head = subprocess.check_output(['git','rev-parse','HEAD'], cwd=src, text=True).strip()
    if head != PIN:
        raise SystemExit(f'Expected {PIN}, got {head}; refusing to overwrite local checkout')
    def applied(name):
        patch = HERE/'patches'/name
        return subprocess.run(['git','apply','--reverse','--check',str(patch)],
                              cwd=src, capture_output=True).returncode == 0

    def apply(name):
        patch = HERE/'patches'/name
        if not applied(name):
            run('git','apply','--check',patch,cwd=src)
            run('git','apply',patch,cwd=src)

    # The extension touches lines introduced by the first patch. Check it
    # first so previously upgraded checkouts do not reapply the old patch.
    if not applied('rapfi-gensfen.patch'):
        apply('rapfi-pf1.patch')
        apply('rapfi-gensfen.patch')
    apply('rapfi-scalar-mix10.patch')
    run('git','submodule','update','--init','--recursive','Networks',cwd=src)
    build = src/('build-pf1-'+profile)
    print('CPU profile:', profile, '| build directory:', build, flush=True)
    cmd = ['cmake','-S',src/'Rapfi','-B',build,'-DCMAKE_BUILD_TYPE=Release','-DNO_COMMAND_MODULES=OFF']
    if a.generator: cmd += ['-G',a.generator]
    cmd += isa_flags(profile)
    run(*cmd)
    run('cmake','--build',build,'--config','Release','--parallel',max(1,a.jobs))
    candidates = [p for p in build.rglob('pbrain-rapfi*') if p.is_file() and p.name in ('pbrain-rapfi','pbrain-rapfi.exe')]
    if not candidates: raise SystemExit('Cannot locate pbrain-rapfi executable')
    exe = sorted(candidates)[0]
    networks = src/'Networks'
    assets = [networks/'config-example'/'config.toml', *sorted((networks/'classical').glob('*.bin')), *sorted((networks/'mix9svq').glob('*.bin.lz4'))]
    if len(assets) != 8 or not all(x.is_file() for x in assets):
        raise SystemExit('Pinned network assets are missing; check Networks submodule')
    for asset in assets:
        target = exe.parent/asset.name
        if not target.exists(): shutil.copy2(asset,target)
        elif target.read_bytes() != asset.read_bytes():
            raise SystemExit(f'Existing runtime asset differs: {target}. Move it aside before retrying or use it with an explicit config.')
    print('Teacher executable:',exe)
    print('Pinned teacher configuration and weights are ready next to the executable.')

if __name__ == '__main__': main()
