"""Exercise the actual added C++ writer independently of Rapfi/weights."""
import shutil
import subprocess
import tempfile
import unittest
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from generate import validate_packed

class NativeWriter(unittest.TestCase):
    @unittest.skipUnless(shutil.which('g++'), 'standalone native test requires g++')
    def test_cpp_writer_and_tiers(self):
        # The header is distributed in the native patch, not as a duplicate source.
        patch = (ROOT/'patches/rapfi-gensfen.patch').read_text()
        header = patch.split('+++ b/Rapfi/command/pf_datagen.h\n', 1)[1]
        header = '\n'.join(line[1:] for line in header.splitlines() if line.startswith('+'))+'\n'
        with tempfile.TemporaryDirectory() as folder:
            d = Path(folder)
            (d/'pf_datagen.h').write_text(header)
            (d/'test.cpp').write_text(r'''
#include "pf_datagen.h"
#include <cassert>
#include <fstream>
int main() {
    assert(PFData::tier(79,128,4).nodes==128 && PFData::tier(79,128,4).pv==1);
    assert(PFData::tier(80,128,4).nodes==512 && PFData::tier(94,128,4).pv==2);
    assert(PFData::tier(95,128,4).nodes==2048 && PFData::tier(99,128,4).pv==4);
    PFData::Seen seen;
    auto key=PFData::mix(15)^PFData::stone(112,0)^PFData::stone(113,1);
    assert(seen.insert(key).second && !seen.insert(key).second);
    std::ofstream file("native.pfb",std::ios::binary);
    file.write("PFB1",4);
    PFData::AsyncWriter writer(file);
    PFData::Record row(15,2,2);
    row.u16(112);row.u16(113);row.pair(114,100);row.pair(111,-50);
    for(int i=0;i<20000;++i)row.write(writer);
    writer.finish();file.close();assert(file);
    std::ostream broken(nullptr);
    PFData::AsyncWriter bad(broken);
    row.write(bad);
    bool threw=false;
    try { bad.finish(); } catch (const std::runtime_error&) { threw=true; }
    assert(threw);
}''')
            exe = d/'test.exe'
            subprocess.run(['g++','-std=c++17','-pthread','-Wall','-Wextra','-Werror',
                            str(d/'test.cpp'),'-o',str(exe)],check=True,timeout=60)
            subprocess.run([str(exe)],cwd=d,check=True,timeout=30)
            self.assertEqual(validate_packed(d/'native.pfb',20000,15),20000)

if __name__ == '__main__':
    unittest.main()
