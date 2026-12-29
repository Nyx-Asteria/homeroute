"""Build the 1.0.6 ccNC variant using unchanged 1.0.5 native artifacts and the upstream 1.0.6 installer fix."""
import argparse
import configparser
import hashlib
import os
from pathlib import Path
import shutil
import subprocess
import sys
import zipfile

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT/'tools'))
from build import stage_package, stage_ccnc_variant, pinned_access_source
from build_widget import verify_widget

BASELINE_SHA = '9e45943f637f90ec9e5f8bd0779af4c4c83c2edc3c72e52a796049e1caa14f24'
UPSTREAM = 'e6e7829557a5a34b2c60c247b3683dba96557facdb16e9e98509e448931dbe01'
BASELINE_SOURCE = '295e18e489bf62e1653bacfda2810852096591cea526075b04c8e1e281da49f4'
INPUTS = ('core|ee821de523634a17725305b964b5b3f7|79b4e263193476da66ff3adfe4cbcf4b\n'
          'utils|1d5d95d4e71bc82974b16817ab5e8a39|b86d292c139af692f25fca44fefff442\n'
          'core-b|5551688da2107e817515f5ea97b3a6c6|9309fd8f65eef96763f97ab924bdeba6\n'
          'utils-b|776f054a1eed900853da0a7b383f21d0|17d683c26e60f38aa6621e3c43c453ed\n').encode()

def run(*args):
    subprocess.run([str(a) for a in args], cwd=ROOT, check=True)

def check_baseline(path):
    if hashlib.sha256(path.read_bytes()).hexdigest()!=BASELINE_SHA:
        raise ValueError('Official package SHA-256 changed')
    with zipfile.ZipFile(path) as base:
        if base.read('files/inputs') != INPUTS or hashlib.sha256(base.read('bin/patch')).hexdigest() != '4bb532332b537e18884acdb8b503ba085b418a91cad24528902b7bc17a86f3f2':
            raise ValueError('Upstream receiver compatibility changed')
        for name in ('core','utils','core-b','utils-b'):
            if not base.read('files/'+name+'.delta').startswith(b'EHRD0001'):
                raise ValueError('Invalid native delta: '+name)
        if base.testzip() is not None:
            raise ValueError('Corrupt upstream package')

def build(args):
    check_baseline(args.baseline)
    work=ROOT/'.local/build'
    work.mkdir(parents=True,exist_ok=True)
    stage=work/'package'
    if stage.exists(): shutil.rmtree(stage)
    stage.mkdir()
    with zipfile.ZipFile(args.baseline) as base:
        preserved=[n for n in base.namelist() if 'Launcher_WP3' not in n and n not in ('NEMESIS.data','bin/patch','files/porter/delta/HKMC_DiPO.delta')]
        for n in base.namelist():
            if 'Launcher_WP3' not in n:
                out=stage/n; out.parent.mkdir(parents=True,exist_ok=True); out.write_bytes(base.read(n))
    # The only native-install behavior changed in 1.0.6 is the escaped-pipe mksh parser.
    patch = (ROOT/'package/bin/patch').read_bytes()
    if hashlib.sha256(patch).hexdigest() != 'de4984f6c696a183c21ac94afdd25cf73dc49ff7a0f8ba5994d5da11445601a8':
        raise ValueError('1.0.6 upstream installer script changed')
    (stage/'bin/patch').write_bytes(patch)
    shutil.copyfile(ROOT/'package/NEMESIS.data',stage/'NEMESIS.data')
    cert=verify_widget(args.widget,args.sdk)
    stage_ccnc_variant(stage,cert,args.version,args.widget)
    old_delta=work/'official-HKMC_DiPO.delta'
    dest=stage/'files/porter/delta/HKMC_DiPO.delta'
    shutil.copyfile(dest,old_delta)
    android=args.sdk/'platforms/android-30/android.jar'
    classes,dex,smali,porter=(work/n for n in ('classes','dex','smali','porter'))
    for folder in (classes,dex,smali,porter):
        if folder.exists(): shutil.rmtree(folder)
        folder.mkdir()
    pin_source=ROOT/'native/java/ev/homeroutes/CcncAccess.java'
    pinned=work/'CcncAccess.java'
    pinned.write_text(pinned_access_source(pin_source,cert),encoding='utf8')
    java=[pinned if p==pin_source else p for p in sorted((ROOT/'native/java').rglob('*.java'))]
    run('javac','--release','8','-cp',android,'-d',classes,*java)
    jar=work/'homeroutes.jar'
    run('jar','cf',jar,'-C',classes,'.')
    run('java','-cp',args.sdk/'build-tools/35.0.0/lib/d8.jar','com.android.tools.r8.D8','--release','--min-api','17','--lib',android,'--output',dex,jar)
    run('java','-jar',args.bak/'baksmali.jar','d','-a','17','-o',smali,dex/'classes.dex')
    deps=os.pathsep.join(str(p) for p in sorted((args.bak/'jars').glob('*.jar')))
    run('javac','--release','8','-cp',deps,'-d',porter,*sorted((args.nemesis/'NEMESIS Source/porter/src').rglob('*.java')),Path(__file__).with_name('ReleaseDelta.java'))
    run('java','-cp',str(porter)+os.pathsep+deps,'porter.ReleaseDelta',old_delta,stage/'files/porter/fp/HKMC_DiPO.zip',smali,dest)
    (stage/'files/HomeRoute-build-provenance.txt').write_text(f'HomeRoute 1.0.6 source: {UPSTREAM}\nOfficial 1.0.5 binary baseline: {BASELINE_SOURCE}\nPackage SHA-256: {BASELINE_SHA}\nNative receiver, codec, exact A/B deltas and DiPO fingerprints preserved byte-for-byte; upstream 1.0.6 mksh installer applied. Java classes and signed ccNC widget rebuilt.\n',encoding='utf8')
    out=ROOT/'dist';out.mkdir(exist_ok=True)
    package=out/f'homeroute-{args.version}.zip'
    run(sys.executable,args.nemesis/'NEMESIS Source/tools/make_nemesis_package.py',stage,'-o',package)
    with zipfile.ZipFile(args.baseline) as base, zipfile.ZipFile(package) as rebuilt:
        for n in preserved:
            if base.read(n)!=rebuilt.read(n): raise ValueError('Upstream member changed: '+n)
        assert rebuilt.read('bin/patch') == patch
        assert rebuilt.read('files/inputs') == INPUTS
        meta=configparser.ConfigParser(interpolation=None)
        meta.read_string(rebuilt.read('NEMESIS.data').decode())
        assert meta['nemesis']['package-version']==args.version
        assert meta['app.1']['package']=='dev.nyx.homeroute' and meta['app.1']['kind']=='apk'
        assert rebuilt.read(meta['app.1']['path'])==args.widget.read_bytes()
        assert 'ccnc.gen5w@>=2.1.2.1001' in meta['nemesis']['depends']
        assert [meta[f'patch.{i}']['target'] for i in (1,2,3)]==['/system/app/HKMC_DiPO.odex','/system/lib/libCarPlayCore.so','/system/lib/libCarPlayUtils.so']
        assert all('Launcher_WP3' not in n for n in rebuilt.namelist())
        assert rebuilt.testzip() is None
    usb=out/f'HomeRoute-{args.version}-USB.zip'
    with zipfile.ZipFile(usb,'w',zipfile.ZIP_DEFLATED) as z:
        z.writestr('NEMESIS.data',f'[nemesis]\nversion=1.0\ntype=install\npath=packages/{package.name}\n')
        z.write(package,f'packages/{package.name}')
    with zipfile.ZipFile(usb) as z:
        assert z.read(f'packages/{package.name}')==package.read_bytes()
        assert z.testzip() is None
    print('Verified official receiver bytes, embedded signed APK, and USB bundle:',usb)

if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    for n in ('baseline','sdk','bak','widget','nemesis'):
        p.add_argument('--'+n,type=lambda x:Path(x).resolve(),required=True)
    p.add_argument('--version',required=True)
    build(p.parse_args())
