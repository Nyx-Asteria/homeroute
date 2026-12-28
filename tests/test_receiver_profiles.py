"""Profile selection tests independent of private firmware or Android SDK."""
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT/'tools'))
import native_patch


class ReceiverProfiles(unittest.TestCase):
    def test_unknown_and_cross_kind_refused(self):
        for name, profile in native_patch.PROFILES.items():
            for kind in ('core','utils'):
                digest = profile[kind]
                with patch.object(native_patch.hashlib,'sha256') as mock:
                    mock.return_value.hexdigest.return_value = digest
                    self.assertEqual(native_patch.profile_for_input(b'fixture',kind),name)
                    with self.assertRaises(ValueError):
                        native_patch.profile_for_input(b'fixture','utils' if kind=='core' else 'core')
        with self.assertRaises(ValueError):
            native_patch.profile_for_input(b'unknown','core')

    def test_mismatched_pair_refused(self):
        with tempfile.TemporaryDirectory() as directory:
            receiver=Path(directory)
            for name in native_patch.LIBRARIES.values():
                (receiver/name).write_bytes(b'fixture')
            with patch.object(native_patch,'profile_for_input',side_effect=list(native_patch.PROFILES)):
                with self.assertRaisesRegex(ValueError,'Mixed receiver profiles'):
                    native_patch.receiver_profile(receiver)

    def test_native_private_entry_points_match_build_profiles(self):
        compiler=shutil.which(os.environ.get('CC','cc'))
        if not compiler:
            self.skipTest('Host C compiler required')
        rows=[]
        for p in native_patch.PROFILES.values():
            derive,cleanup,idle=p['private_core']
            rows.append(f'assert(ehr_receiver_profile({p["screen_create"]}, {p["setup_symbol"]+1}, &p));'
                        f'assert(p.derive == {derive} && p.cleanup == {cleanup} && p.idle == {idle});')
            rows.append(f'assert(!ehr_receiver_profile({p["screen_create"]}, 0, &p));')
        source=('#include <assert.h>\n#include "receiver_profile.h"\n'
                'int main(void) { struct ehr_receiver_profile p;\n'+'\n'.join(rows)+
                '\nassert(!ehr_receiver_profile(0x14515, 0x10f59, &p)); return 0; }\n')
        with tempfile.TemporaryDirectory() as directory:
            path=Path(directory)
            (path/'test.c').write_text(source)
            subprocess.run([compiler,'-std=c99','-Wall','-Wextra','-Werror','-I',str(ROOT/'native'),
                            str(path/'test.c'),'-o',str(path/'test')],check=True)
            subprocess.run([str(path/'test')],check=True)


if __name__=='__main__': unittest.main()
