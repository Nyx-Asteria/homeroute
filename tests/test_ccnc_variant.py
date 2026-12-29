"""Source and host validation of the optional ccNC HomeRoute transport; no firmware needed."""
import configparser
from pathlib import Path
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

from tests.test_lifecycle import ROOT, jdk_tool
sys.path.insert(0, str(ROOT/'tools'))
from build import stage_package, stage_ccnc_variant, pinned_access_source

class CcncVariantTests(unittest.TestCase):
    def test_only_factory_launcher_patch_removed(self):
        with tempfile.TemporaryDirectory() as temp:
            destination=Path(temp)/'package'
            stage_package(ROOT/'package',destination,ROOT)
            stage_ccnc_variant(destination,'a'*64,'1.0.5.1001')
            meta=configparser.ConfigParser(interpolation=None)
            meta.read(destination/'NEMESIS.data')
            self.assertEqual(meta['nemesis']['id'],'homeroute')
            self.assertEqual(meta['nemesis']['package-version'],'1.0.5.1001')
            self.assertIn('!projection.carplay-ultra',meta['nemesis']['depends'])
            self.assertIn('projection.carplay-aa@>=1.0.27',meta['nemesis']['depends'])
            self.assertEqual([meta[f'patch.{i}']['target'] for i in (1,2,3)],
                             ['/system/app/HKMC_DiPO.odex','/system/lib/libCarPlayCore.so','/system/lib/libCarPlayUtils.so'])
            self.assertNotIn('patch.4',meta)
            with self.assertRaises(ValueError): stage_ccnc_variant(destination,'not-a-pin')
            with self.assertRaises(ValueError): stage_ccnc_variant(destination,'a'*64,'../../oops')
    def test_pinned_source_safely_generated(self):
        path=ROOT/'native/java/ev/homeroutes/CcncAccess.java'
        before=path.read_text()
        self.assertIn('SIGNER_SHA256 = "'+'a'*64+'"', pinned_access_source(path, 'a'*64))
        self.assertEqual(path.read_text(),before)
    def test_companion_compiles_against_api19_and_identity_geometry(self):
        home=os.environ.get('ANDROID_HOME') or os.environ.get('ANDROID_SDK_ROOT')
        if not home: self.skipTest('Android SDK not configured')
        jar=Path(home)/'platforms/android-19/android.jar'
        if not jar.exists(): self.skipTest('API 19 SDK not installed')
        with tempfile.TemporaryDirectory() as temp:
            subprocess.run([jdk_tool('javac'), '--release','8','-cp',str(jar),'-d',temp,
                            *map(str,sorted((ROOT/'ccnc-widget').rglob('*.java'))),
                            str(ROOT/'native/java/ev/homeroutes/CcncAccess.java'),
                            str(ROOT/'native/java/ev/homeroutes/Viewport.java'),
                            str(ROOT/'tests/CcncVariantTest.java')],check=True,timeout=45)
            subprocess.run([jdk_tool('java'),'-cp',temp+os.pathsep+str(jar),
                            'ev.homeroutes.CcncVariantTest'],check=True,timeout=10)


    def test_widget_transport_host_lifecycle(self):
        home=os.environ.get('ANDROID_HOME') or os.environ.get('ANDROID_SDK_ROOT')
        if not home: self.skipTest('Android SDK not configured')
        jar=Path(home)/'platforms/android-19/android.jar'
        if not jar.exists(): self.skipTest('API 19 SDK not installed')
        fixtures=[ROOT/'tests/host/android/os'/name for name in
                  ('Binder.java','Handler.java','HandlerThread.java','Looper.java','Parcel.java','RemoteException.java')]
        fixtures += [ROOT/'tests/startup/android/os/ServiceManager.java']
        fixtures += list((ROOT/'tests/widget').rglob('*.java'))
        with tempfile.TemporaryDirectory() as temp:
            subprocess.run([jdk_tool('javac'),'--release','8','-cp',str(jar),'-d',temp,
                            *map(str,fixtures), str(ROOT/'ccnc-widget/src/dev/nyx/homeroute/MapExtension.java'),
                            str(ROOT/'tests/WidgetTransportTest.java')],check=True,timeout=45)
            subprocess.run([jdk_tool('java'),'-cp',temp+os.pathsep+str(jar),
                            'dev.nyx.homeroute.WidgetTransportTest'],check=True,timeout=10)

if __name__=='__main__': unittest.main()
