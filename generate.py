"""Restartable multi-process PF1 generation. One Rapfi search thread per worker."""
import argparse
import concurrent.futures as cf
import hashlib
import json
import os
import re
import struct
from pathlib import Path
import subprocess
import time


def require(condition):
    if not condition:
        raise ValueError('invalid field')


def validate(path, expected=None, size_expected=None):
    count = 0
    with open(path, 'rt', encoding='ascii') as f:
        for count, line in enumerate(f, 1):
            t = line.split()
            try:
                require(t[0] == 'PF1')
                size, ply = map(int, t[1:3]); require(size in (15,19))
                require(size_expected is None or size == size_expected)
                require(0 <= ply < size*size)
                h = list(map(int, t[3:3+ply])); require(len(h) == ply)
                require(len(set(h)) == ply and all(0 <= m < size*size for m in h))
                n = int(t[3+ply]); require(n >= 1 and len(t) == 4+ply+2*n)
                moves = list(map(int,t[4+ply::2])); scores = list(map(int,t[5+ply::2]))
                require(len(set(moves)) == n and all(0 <= m < size*size and m not in h for m in moves))
                require(all(-32768 <= v <= 32767 and v != -30002 for v in scores))
            except (AssertionError, IndexError, ValueError) as e:
                raise ValueError(f'{path}:{count}: invalid PF1 row') from e
    if expected is not None and count != expected:
        raise ValueError(f'{path}: expected {expected}, got {count}')
    return count


PFB_MAGIC = b'PFB1'
PFB_HEADER = struct.Struct('<BHB')

def validate_packed(path, expected=None, size_expected=None):
    """Validate complete binary records; never publish a truncated shard."""
    count = 0
    with open(path, 'rb') as f:
        if f.read(4) != PFB_MAGIC:
            raise ValueError(f'{path}: invalid PFB1 header')
        while True:
            header = f.read(PFB_HEADER.size)
            if not header:
                break
            count += 1
            try:
                require(len(header) == PFB_HEADER.size)
                size, ply, n = PFB_HEADER.unpack(header)
                require(size in (15,19) and (size_expected is None or size == size_expected))
                require(0 <= ply < size*size and 1 <= n <= 16)
                data = f.read(2*ply+4*n)
                require(len(data) == 2*ply+4*n)
                history = struct.unpack_from(f'<{ply}H', data)
                occupied = set(history)
                require(len(occupied) == ply and all(m < size*size for m in history))
                pairs = tuple(struct.iter_unpack('<Hh', data[2*ply:]))
                moves = [m for m, _ in pairs]
                require(len(set(moves)) == n and all(m < size*size and m not in occupied for m in moves))
                require(all(v != -30002 for _, v in pairs))
            except (ValueError, struct.error) as e:
                raise ValueError(f'{path}: invalid PFB1 record {count}') from e
    if expected is not None and count != expected:
        raise ValueError(f'{path}: expected {expected}, got {count}')
    return count


def packed(a):
    return getattr(a, 'format', 'text') == 'packed'


def shard_path(a, index):
    return a.out / f"shard-{index:06}.{'pfb' if packed(a) else 'pf1'}"


def validate_shard_set(a, jobs):
    """Prevent unrelated shards from being silently consumed by the engine."""
    expected = {shard_path(a, index).name for index, _ in jobs}
    actual = {p.name for p in a.out.iterdir()
              if p.is_file() and p.suffix in ('.pf1', '.pfb')}
    extra = sorted(actual - expected)
    if extra:
        raise ValueError(f'unexpected training shards in {a.out}: '
                         f'{", ".join(extra[:5])}'
                         + (f' (+{len(extra)-5} more)' if len(extra)>5 else '')
                         + '; move them elsewhere or use a fresh --out')


def validate_output(a, path, count):
    return (validate_packed if packed(a) else validate)(path, count, a.size)


def read_progress(log):
    # Native periodic progress is cumulative per shard. The tail read is
    # bounded regardless of how many millions of rows have been generated.
    try:
        with open(log, 'rb') as f:
            f.seek(0, os.SEEK_END)
            f.seek(max(0, f.tell()-8192))
            matches = re.findall(rb'PF progress (\d+) policy (\d+) duplicate (\d+)', f.read())
        return int(matches[-1][0]) if matches else 0
    except OSError:
        return 0


def digest(path):
    h = hashlib.sha256()
    with open(path,'rb') as f:
        for b in iter(lambda:f.read(1<<20), b''): h.update(b)
    return h.hexdigest()


def describe_exit(code):
    status = code & 0xffffffff
    if status == 0xc000001d or (os.name != 'nt' and code == -4):
        return (f'{code} (0x{status:08X}, illegal CPU instruction / SIGILL). '
                'Rebuild with prepare_rapfi.py --isa scalar, then use that new executable and a new --out directory.')
    if status == 0xc0000005:
        return f'{code} (0x{status:08X}, Windows access violation)'
    return str(code)


def run_teacher(a, index, count, tmp, log):
    tmp.unlink(missing_ok=True)
    seed = (a.seed + index * 0x9E3779B97F4A7C15) & ((1<<64)-1)
    cmd = [str(a.rapfi), 'selfplay', '--number', str(count), '--pf-positions', str(count),
           '--pf-output', str(tmp), '--thread','1','--hashsize',str(a.hash_mb),
           '--boardsize',str(a.size),'--rule','freestyle','--multipv',str(a.multipv),
           '--budget-unit','nodes','--budget-distribution','fixed','--budget-value',str(a.nodes),
           '--seed',str(seed),'--no-search-message','--report-interval','10000',
           '--min-move',str(a.opening_min),'--max-move',str(a.opening_max),
           '--balance1-node',str(a.opening_balance1),'--balance2-node',str(a.opening_balance2)]
    if getattr(a, 'mode', 'fixed') == 'mixed': cmd += ['--pf-mixed']
    if packed(a): cmd += ['--pf-binary']
    if getattr(a, 'dedup', False): cmd += ['--pf-dedup']
    if a.config: cmd += ['--config',str(a.config)]
    with open(log,'wb') as f:
        result = subprocess.run(cmd, cwd=a.rapfi.parent, stdout=f, stderr=subprocess.STDOUT)
    if result.returncode != 0:
        with open(log,'rb') as f:
            f.seek(0, os.SEEK_END); f.seek(max(0,f.tell()-4096))
            tail=f.read().decode('utf-8', errors='replace').strip()
        raise RuntimeError(f'worker {index} exited {describe_exit(result.returncode)}\nLog: {log}\n{tail}')
    try:
        validate_output(a, tmp, count)
    except (OSError, ValueError) as e:
        raise RuntimeError(f'invalid teacher output: {e}; see {log}') from e


def preflight(a):
    tmp = a.out/'preflight.partial'
    log = a.out/'preflight.log'
    print('Preflight: testing one actual Rapfi search stream before launching CPU workers...', flush=True)
    run_teacher(a, -1, 1, tmp, log)
    tmp.unlink(missing_ok=True)
    print('Preflight PASS', flush=True)


def work(a, index, count):
    final = shard_path(a, index)
    if final.exists():
        validate_output(a, final, count)
        return count, True
    tmp = final.with_suffix('.partial')
    run_teacher(a, index, count, tmp, final.with_suffix('.log'))
    os.replace(tmp, final)
    return count, False


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--rapfi',required=True,type=Path)
    p.add_argument('--config',type=Path)
    p.add_argument('--out',required=True,type=Path)
    p.add_argument('--positions',type=int,default=100000)
    p.add_argument('--workers',type=int,default=max(1,os.cpu_count() or 1))
    p.add_argument('--mode', choices=('fixed','mixed'), default='fixed')
    p.add_argument('--format', choices=('text','packed'), default=None)
    p.add_argument('--dedup', action=argparse.BooleanOptionalAction, default=None)
    p.add_argument('--nodes',type=int,default=None,help='Fixed budget, or base budget for mixed x1/x4/x16 tiers')
    p.add_argument('--multipv',type=int,default=4)
    p.add_argument('--hash-mb',type=int,default=32)
    p.add_argument('--chunk',type=int,default=None)
    p.add_argument('--size',type=int,choices=(15,19),default=15)
    p.add_argument('--seed',type=int,default=42)
    p.add_argument('--opening-min',type=int,default=2)
    p.add_argument('--opening-max',type=int,default=10)
    p.add_argument('--opening-balance1',type=int,default=0,help='Opening balancing node budget; upstream default is 1,000,000')
    p.add_argument('--opening-balance2',type=int,default=0,help='Second opening balancing budget; upstream default is 2,500,000')
    p.add_argument('--progress-interval',type=float,default=5.0)
    p.add_argument('--no-preflight',action='store_true',help='Skip the single-worker compatibility probe')
    a=p.parse_args()
    mixed = a.mode == 'mixed'
    if a.nodes is None: a.nodes = 128 if mixed else 2000
    if a.chunk is None: a.chunk = 32768 if mixed else 2048
    if a.format is None: a.format = 'packed' if mixed else 'text'
    if a.dedup is None: a.dedup = mixed
    if mixed and a.nodes > ((1<<53)-1)//16: p.error('mixed node budget too large')
    if mixed:
        print(f'Mixed tiers: 80% {a.nodes} nodes/PV1, 15% {4*a.nodes} nodes/PV{min(2,a.multipv)}, 5% {16*a.nodes} nodes/PV{a.multipv}', flush=True)
    for k in ('positions','workers','nodes','multipv','hash_mb','chunk'):
        if getattr(a,k)<1: p.error(k+' must be positive')
    if a.multipv>16: p.error('multipv must be at most 16')
    if not 1<=a.opening_min<=a.opening_max<=20: p.error('invalid opening ply range')
    if min(a.opening_balance1,a.opening_balance2)<0: p.error('opening balancing budgets must be nonnegative')
    if not 0<a.progress_interval<=300: p.error('invalid progress interval')
    a.rapfi=a.rapfi.resolve(); a.out=a.out.resolve()
    if not a.rapfi.is_file(): p.error('Rapfi binary not found')
    if a.config:
        a.config=a.config.resolve()
        if not a.config.is_file(): p.error('config not found')
    a.out.mkdir(parents=True,exist_ok=True)
    cfg={k:getattr(a,k) for k in ('positions','nodes','multipv','hash_mb','chunk','size','seed','opening_min','opening_max','opening_balance1','opening_balance2')}
    # Do not change legacy manifests when using legacy options.
    if mixed or packed(a) or a.dedup:
        cfg.update(mode=a.mode, format=a.format, dedup=a.dedup, datagen_version=1)
    cfg['teacher_sha256']=digest(a.rapfi)
    cfg['config_sha256']=digest(a.config) if a.config else None
    cfg['runtime_assets']={x.name:digest(x) for x in sorted(a.rapfi.parent.iterdir()) if x.is_file() and (x.suffix in ('.toml','.bin','.lz4'))}
    manifest=a.out/'manifest.json'
    if manifest.exists():
        if json.loads(manifest.read_text())!=cfg: p.error('run parameters differ from manifest; use a new --out')
    else:
        if list(a.out.glob('shard-*.pf1')) or list(a.out.glob('shard-*.pfb')): p.error('existing shards without manifest')
        manifest.write_text(json.dumps(cfg,indent=2)+'\n')
    jobs=[(i,min(a.chunk,a.positions-start)) for i,start in enumerate(range(0,a.positions,a.chunk))]
    try:
        validate_shard_set(a, jobs)
    except ValueError as e:
        p.error(str(e))
    if not a.no_preflight and not all(shard_path(a,i).exists() for i,_ in jobs):
        try:
            preflight(a)
        except RuntimeError as e:
            p.exit(1, f'Preflight FAILED: {e}\n')
    tag='PFB1' if packed(a) else 'PF1'
    done=0; new=0; started=time.monotonic(); pending=iter(jobs)
    with cf.ThreadPoolExecutor(max_workers=a.workers) as pool:
        active={}
        def next_job():
            job=next(pending,None)
            if job: active[pool.submit(work,a,*job)]=job
        for _ in range(min(a.workers,len(jobs))): next_job()
        while active:
            finished,_=cf.wait(active,timeout=a.progress_interval,return_when=cf.FIRST_COMPLETED)
            if not finished:
                provisional=0
                for i,n in active.values():
                    partial=shard_path(a,i).with_suffix('.partial')
                    if packed(a):
                        provisional += min(n, read_progress(shard_path(a,i).with_suffix('.log')))
                        continue
                    try:
                        with open(partial,'rb') as f:
                            provisional+=min(n,sum(block.count(b'\n') for block in iter(lambda:f.read(1<<20),b'')))
                    except OSError:
                        pass  # Worker startup, shard rename, or transient Windows file lock.
                elapsed=max(time.monotonic()-started,0.001)
                print(f'{tag} {done:,}/{a.positions:,} validated | ~{provisional:,} in flight | {(new+provisional)/elapsed:,.1f} provisional pos/s | {len(active)} active',flush=True)
                continue
            for f in finished:
                active.pop(f); n,resumed=f.result(); done+=n
                if not resumed: new+=n
                elapsed=max(time.monotonic()-started,0.001)
                print(f'{tag} {done:,}/{a.positions:,} positions | {new/elapsed:,.1f} new pos/s | active {len(active)}',flush=True)
                next_job()
    validate_shard_set(a, jobs)
    print(f'Completed {done:,} validated positions in {a.out}')

if __name__=='__main__':
    try:
        main()
    except RuntimeError as e:
        raise SystemExit(str(e)) from None
