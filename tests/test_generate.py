import pathlib
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch
from types import SimpleNamespace
sys.path.insert(0,str(pathlib.Path(__file__).resolve().parents[1]))
from generate import validate,work

class TestPF1(unittest.TestCase):
    def test_validation(self):
        with tempfile.TemporaryDirectory() as d:
            p=pathlib.Path(d)/'s.pf1';p.write_text('PF1 15 2 112 113 2 114 100 111 50\n')
            self.assertEqual(validate(p,1,15),1)
            with self.assertRaises(ValueError):validate(p,2,15)
            p.write_text('PF1 15 2 112 112 1 114 100\n')
            with self.assertRaises(ValueError):validate(p)
    def test_worker_resume_and_failure(self):
        with tempfile.TemporaryDirectory() as d:
            d=pathlib.Path(d)
            a=SimpleNamespace(out=d,rapfi=d/'rapfi',config=None,seed=42,size=15,hash_mb=32,multipv=4,nodes=2000)
            def fake(cmd,**kwargs):
                file=pathlib.Path(cmd[cmd.index('--pf-output')+1]);size=int(cmd[cmd.index('--pf-positions')+1]);file.write_text('PF1 15 0 1 112 100\n'*size);return subprocess.CompletedProcess(cmd,0)
            with patch('generate.subprocess.run',side_effect=fake) as p:
                self.assertEqual(work(a,0,3),(3,False));self.assertEqual(work(a,0,3),(3,True));self.assertEqual(p.call_count,1)
            with patch('generate.subprocess.run',return_value=subprocess.CompletedProcess([],1)):
                with self.assertRaises(RuntimeError):work(a,1,3)
                self.assertFalse((d/'shard-000001.pf1').exists())
if __name__=='__main__':unittest.main()
