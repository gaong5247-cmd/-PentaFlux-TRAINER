import pathlib
import subprocess
import struct
import sys
import tempfile
import unittest
from unittest.mock import patch
from types import SimpleNamespace
sys.path.insert(0,str(pathlib.Path(__file__).resolve().parents[1]))
from generate import validate_shard_set,validate,validate_packed,work,preflight,describe_exit,read_progress
from prepare_rapfi import isa_flags

class TestPF1(unittest.TestCase):
    def test_validation(self):
        with tempfile.TemporaryDirectory() as d:
            p=pathlib.Path(d)/'s.pf1';p.write_text('PF1 15 2 112 113 2 114 100 111 50\n')
            self.assertEqual(validate(p,1,15),1)
            with self.assertRaises(ValueError):validate(p,2,15)
            p.write_text('PF1 15 2 112 112 1 114 100\n')
            with self.assertRaises(ValueError):validate(p)
    def test_unexpected_shards(self):
        with tempfile.TemporaryDirectory() as d:
            out=pathlib.Path(d)
            a=SimpleNamespace(out=out,format='packed')
            jobs=[(0,3),(1,1)]
            (out/'shard-000000.pfb').touch()
            (out/'shard-000001.partial').touch()
            validate_shard_set(a,jobs)
            for extra in ('shard-000002.pfb','shard-000000.pf1','unrelated.pf1'):
                p=out/extra; p.touch()
                with self.assertRaisesRegex(ValueError,'unexpected training shards'):
                    validate_shard_set(a,jobs)
                p.unlink()
    def test_worker_resume_and_failure(self):
        with tempfile.TemporaryDirectory() as d:
            d=pathlib.Path(d)
            a=SimpleNamespace(out=d,rapfi=d/'rapfi',config=None,seed=42,size=15,hash_mb=32,multipv=4,nodes=2000,opening_min=2,opening_max=10,opening_balance1=0,opening_balance2=0)
            def fake(cmd,**kwargs):
                self.assertEqual(cmd[cmd.index('--balance1-node')+1],'0')
                self.assertEqual(cmd[cmd.index('--balance2-node')+1],'0')
                file=pathlib.Path(cmd[cmd.index('--pf-output')+1]);size=int(cmd[cmd.index('--pf-positions')+1]);file.write_text('PF1 15 0 1 112 100\n'*size);return subprocess.CompletedProcess(cmd,0)
            with patch('generate.subprocess.run',side_effect=fake) as p:
                self.assertEqual(work(a,0,3),(3,False));self.assertEqual(work(a,0,3),(3,True));self.assertEqual(p.call_count,1)
            with patch('generate.subprocess.run',return_value=subprocess.CompletedProcess([],1)):
                with self.assertRaises(RuntimeError):work(a,1,3)
                self.assertFalse((d/'shard-000001.pf1').exists())
    def test_packed_validation_and_resume(self):
        record=struct.pack('<BHBHHHhHh',15,2,2,112,113,114,100,111,-50)
        with tempfile.TemporaryDirectory() as d:
            d=pathlib.Path(d);path=d/'test.pfb'
            path.write_bytes(b'PFB1'+record)
            self.assertEqual(validate_packed(path,1,15),1)
            for data in (b'BAD!', b'PFB1'+record[:-1],
                         b'PFB1'+struct.pack('<BHBHHHh',15,2,1,112,112,114,100),
                         b'PFB1'+struct.pack('<BHBHh',15,0,1,114,-30002)):
                path.write_bytes(data)
                with self.assertRaises(ValueError):validate_packed(path,1,15)
            a=SimpleNamespace(out=d,rapfi=d/'rapfi',config=None,seed=42,size=15,
                hash_mb=32,multipv=4,nodes=128,opening_min=2,opening_max=10,
                opening_balance1=0,opening_balance2=0,mode='mixed',format='packed',dedup=True)
            def fake(cmd,**kwargs):
                for flag in ('--pf-mixed','--pf-binary','--pf-dedup'):
                    self.assertIn(flag,cmd)
                file=pathlib.Path(cmd[cmd.index('--pf-output')+1])
                n=int(cmd[cmd.index('--pf-positions')+1])
                file.write_bytes(b'PFB1'+record*n)
                kwargs['stdout'].write(b'PF progress 2 policy 2 duplicate 0\n')
                return subprocess.CompletedProcess(cmd,0)
            with patch('generate.subprocess.run',side_effect=fake) as proc:
                self.assertEqual(work(a,0,3),(3,False))
                self.assertEqual(work(a,0,3),(3,True))
                self.assertEqual(proc.call_count,1)
            self.assertEqual(read_progress(d/'shard-000000.log'),2)
            path=d/'shard-000000.pfb'
            path.write_bytes(path.read_bytes()[:-1])
            with self.assertRaises(ValueError):work(a,0,3)
    def test_isa_flags(self):
        self.assertIn('-DUSE_AVX512=OFF',isa_flags('avx2'))
        self.assertIn('-DUSE_VNNI=OFF',isa_flags('avx2'))
        self.assertIn('-DUSE_AVX2=ON',isa_flags('avx2'))
        self.assertTrue(all(x.endswith('=OFF') for x in isa_flags('scalar')))
        self.assertEqual(isa_flags('native'),[])
    def test_preflight_illegal_instruction(self):
        self.assertIn('0xC000001D'.lower(),describe_exit(3221225501).lower())
        self.assertIn('--isa scalar',describe_exit(-1073741795))
        with tempfile.TemporaryDirectory() as d:
            d=pathlib.Path(d)
            a=SimpleNamespace(out=d,rapfi=d/'rapfi',config=None,seed=42,size=15,hash_mb=32,multipv=4,nodes=2000,opening_min=2,opening_max=10,opening_balance1=0,opening_balance2=0)
            with patch('generate.subprocess.run',return_value=subprocess.CompletedProcess([],3221225501)):
                with self.assertRaisesRegex(RuntimeError,'illegal CPU instruction'):preflight(a)
            self.assertTrue((d/'preflight.log').is_file())
            self.assertFalse(list(d.glob('shard-*.pf1')))
if __name__=='__main__':unittest.main()
