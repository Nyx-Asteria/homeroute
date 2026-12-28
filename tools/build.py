"""Build HomeRoute for the reviewed receiver inputs. Does not install anything."""
from __future__ import annotations
import argparse
import configparser
import os
from pathlib import Path
import shutil
import subprocess
import sys
import zipfile
import native_patch
from build_widget import verify_widget

ROOT = Path(__file__).resolve().parents[1]
BUILD = ROOT / '.local/build'
PACKAGE = BUILD / 'package'
PACKAGE_TEXT = ('NEMESIS.data', 'bin/patch', 'bin/status.sh', 'scripts/pre.sh',
                'scripts/preun.sh', 'scripts/postun.sh', 'svc/fw.sh')


def run(*args):
    subprocess.run([str(a) for a in args], check=True, cwd=ROOT)


def inject(text, signature, anchor, addition):
    start = text.index('.method ' + signature)
    end = text.index('.end method', start)
    body = text[start:end]
    if body.count(anchor) != 1:
        raise ValueError('Hook anchor must be unique: ' + signature)
    return text[:start] + body.replace(anchor, anchor + '\n\n    ' + addition) + text[end:]


def stage_package(source, destination, legal_dir):
    if destination.exists():
        shutil.rmtree(destination)
    for name in PACKAGE_TEXT:
        data = (source/name).read_bytes()
        if b'\r' in data:
            raise ValueError(f'Package requires LF line endings: {name}')
        out = destination/name
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_bytes(data)
    shutil.copyfile(source/'icon.png', destination/'icon.png')
    files = destination/'files'
    (files/'porter').mkdir(parents=True)
    for name in ('LICENSE', 'NOTICE'):
        shutil.copyfile(legal_dir/name, files/f'HomeRoute-{name}.txt')



def stage_ccnc_variant(destination, certificate, version="1.0.2-ccnc.1"):
    """Preserve the stock package and gates; omit only the factory Home patch."""
    import re
    if not re.fullmatch(r'[0-9a-f]{64}', certificate):
        raise ValueError('A verified widget certificate is required')
    if not re.fullmatch(r'[0-9]+(?:\.[0-9]+){2,3}(?:-[a-z0-9]+(?:[.-][a-z0-9]+)*)?', version):
        raise ValueError('Invalid ccNC test package version')
    metadata = destination/'NEMESIS.data'
    text = metadata.read_text(encoding='utf8')
    text = re.sub(r'(?ms)^\[patch\.1\]\n.*?(?=^\[patch\.2\])', '', text)
    if 'Launcher_WP3' in text:
        raise ValueError('Factory Home patch was not removed')
    for index in (2, 3, 4):
        text = text.replace(f'[patch.{index}]', f'[patch.{index-1}]')
    text = text.replace('name=HomeRoute\n', 'name=HomeRoute (ccNC)\n')
    text = text.replace('package-version=1.0.1', f'package-version={version}')
    text = re.sub(r'(?m)^short-desc=.*$', 'short-desc="CarPlay navigation as a ccNC Home widget."', text)
    text = re.sub(r'(?m)^detailed-desc=.*$', 'detailed-desc="Requires the matching signed HomeRoute widget APK and ccNC live-widget test build. Uses the existing CarPlay map receiver; no stock Launcher patch. By distantsoil; ccNC bridge by Nyx-Asteria."', text)
    text = re.sub(r'(?m)^changelog=.*$', 'changelog="Experimental ccNC surface transport."', text)
    metadata.write_text(text, encoding='utf8', newline='\n')


def pinned_access_source(source, certificate):
    import re
    if not re.fullmatch(r'[0-9a-f]{64}', certificate):
        raise ValueError('A verified widget certificate is required')
    source = source.read_text(encoding='utf8')
    old = 'static final String SIGNER_SHA256 = "";'
    if source.count(old) != 1:
        raise ValueError('Missing or ambiguous signing pin placeholder')
    return source.replace(old, f'static final String SIGNER_SHA256 = "{certificate}";')


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--stock', type=Path, required=True, help='authorized decoded system directory')
    parser.add_argument('--receiver', type=Path, default=ROOT/'.local/car', help='actually loaded receiver libraries and Porter validation ODEX files')
    parser.add_argument('--additional-receiver', type=Path, action='append', default=[],
                        help='additional reviewed Core/Utils pair for the same package; repeat as needed')
    parser.add_argument('--ndk', type=Path, default=ROOT/'.local/toolchain/android-ndk-r21e/toolchains/llvm/prebuilt/windows-x86_64')
    parser.add_argument('--sdk', type=Path, default=os.environ.get('ANDROID_HOME'))
    parser.add_argument('--ffmpeg-archive', type=Path)
    parser.add_argument('--ccnc-apk', type=Path, help='verified, signed API 19 companion APK; skip stock launcher hooking')
    parser.add_argument('--ccnc-version', default='1.0.2-ccnc.1', help='version for the ccNC variant only')
    parser.add_argument('--bak', type=Path, default=Path(os.environ.get('TEMP', os.environ.get('TMPDIR', '/tmp')))/'bak')
    parser.add_argument('--nemesis', type=Path, default=ROOT.parent/'hmg_nemesis')
    args=parser.parse_args()
    receivers = [args.receiver, *args.additional_receiver]
    profiles = [native_patch.receiver_profile(directory) for directory in receivers]
    if len(set(profiles)) != len(profiles):
        raise ValueError('Duplicate receiver profile')
    print("Receiver profiles:", ", ".join(profiles), flush=True)
    BUILD.mkdir(parents=True,exist_ok=True)
    stage_package(ROOT/'package', PACKAGE, ROOT)
    certificate = verify_widget(args.ccnc_apk, args.sdk) if args.ccnc_apk else None
    if certificate:
        stage_ccnc_variant(PACKAGE, certificate, args.ccnc_version)
    clang=args.ndk/'bin/clang.exe'
    lld=args.ndk/'bin/ld.lld.exe'
    arm=['--target=armv7a-linux-androideabi19','-mthumb','-Os','-Wall','-Wextra','-Werror','-fno-stack-protector']
    link=['-Wl,--hash-style=sysv','-Wl,-z,max-page-size=4096','-Wl,--no-undefined']
    run(clang,*arm,'-shared','-fPIC','-fvisibility=hidden',*link,
        ROOT/'native/receiver.c','-o',PACKAGE/'files/libhomeroutes.so','-llog','-ldl')
    run(clang,*arm,'-fPIE','-pie',*link,ROOT/'native/apply.c','-o',PACKAGE/'bin/apply')
    run(sys.executable,ROOT/'tools/build_codec.py','--ndk',args.ndk,'--output',PACKAGE/'files/libhomeroutes_codec.so',
        *(['--ffmpeg-archive', args.ffmpeg_archive] if args.ffmpeg_archive else []))
    run(sys.executable,ROOT.parent/'projection.carplay-aa/native/livepatch/strip_gnu_dynamic.py',
        PACKAGE/'files/libhomeroutes.so',PACKAGE/'bin/apply')
    linker=BUILD/'gates.ld'
    linker.write_text('SECTIONS { . = 0x30000; .gates : { *(.text.entry) *(.text*) *(.rodata*) } /DISCARD/ : { *(.ARM.exidx*) *(.ARM.attributes) *(.comment) *(.note*) } }\n')
    inputs=[]
    for kind,library in native_patch.LIBRARIES.items():
        obj=BUILD/(kind+'.o'); elf=BUILD/(kind+'.elf')
        run(clang,*arm,*(['-DCORE'] if kind=='core' else []),'-c',ROOT/'native/gates.S','-o',obj)
        run(lld,'-static','--no-dynamic-linker','-e','info_gate' if kind=='core' else 'bridge_gate','-T',linker,'-o',elf,obj)
        for directory, profile in zip(receivers, profiles):
            gate,symbols=native_patch.gate_image(elf)
            source=(directory/library).read_bytes()
            patched=native_patch.patch(source,kind,gate,symbols)
            before=native_patch.fingerprint(source)
            after=native_patch.fingerprint(patched)
            if len(receivers) == 1:
                (BUILD/library).write_bytes(patched)
                dest=PACKAGE/'files'/f'{kind}.delta'
            else:
                (BUILD/f'{profile}-{library}').write_bytes(patched)
                dest=PACKAGE/'files'/f'{kind}.{before}.delta'
            dest.write_bytes(native_patch.delta(source,patched))
            inputs.append(f'{kind}|{before}|{after}')
    (PACKAGE/'files/inputs').write_text('\n'.join(inputs)+'\n',encoding='ascii',newline='\n')
    android=args.sdk/'platforms/android-30/android.jar'
    classes=BUILD/'classes'; dex=BUILD/'dex'; smali=BUILD/'smali'
    for directory in (classes,dex,smali):
        if directory.exists(): shutil.rmtree(directory)
        directory.mkdir()
    sources=sorted((ROOT/'native/java').rglob('*.java'))
    if certificate:
        source=ROOT/'native/java/ev/homeroutes/CcncAccess.java'
        pinned=BUILD/'CcncAccess.java'
        pinned.write_text(pinned_access_source(source, certificate), encoding='utf8')
        sources=[pinned if path==source else path for path in sources]
    run('javac','--release','8','-cp',android,'-d',classes,*sources)
    jar=BUILD/'homeroutes.jar'
    run('jar','cf',jar,'-C',classes,'.')
    r8=Path(os.environ['TEMP'])/'jdkdl/r8.jar'
    run('java','-cp',r8,'com.android.tools.r8.D8','--release','--min-api','17','--lib',android,'--output',dex,jar)
    run('java','-jar',args.bak/'baksmali.jar','d','-a','17','-o',smali,dex/'classes.dex')
    # Assemble these classes into a standalone lab harness jar too, without installing it.
    with zipfile.ZipFile(BUILD/'homeroutes-dex.jar','w',zipfile.ZIP_DEFLATED) as archive:
        archive.write(dex/'classes.dex','classes.dex')
    porter=BUILD/'porter'; porter.mkdir(exist_ok=True)
    dependencies=['dexlib2-2.5.2.jar','smali-2.5.2.jar','baksmali-2.5.2.jar',
                  'util-2.5.2.jar','antlr-runtime-3.5.2.jar','asm-9.1.jar','stringtemplate-3.2.1.jar']
    deps=os.pathsep.join(str(args.bak/'jars'/name) for name in dependencies)
    deps+=os.pathsep+os.pathsep.join(str(ROOT/'.local/toolchain/porter'/name) for name in
        ('guava-27.1-android.jar','failureaccess-1.0.1.jar'))
    run('javac','--release','8','-cp',deps,'-d',porter,
        *sorted((args.nemesis/'NEMESIS Source/porter/src').rglob('*.java')),ROOT/'tools/Pack.java')
    cp=str(porter)+os.pathsep+deps
    for app in (('HKMC_DiPO',) if certificate else ('Launcher_WP3','HKMC_DiPO')):
        stock=BUILD/(app+'-stock'); edited=BUILD/(app+'-patched')
        if stock.exists(): shutil.rmtree(stock)
        run('java','-jar',args.bak/'baksmali.jar','x','-a','17','-d',args.stock/'framework',
            '-o',stock,args.stock/('app/'+app+'.odex'))
        if edited.exists(): shutil.rmtree(edited)
        shutil.copytree(stock,edited)
        if app=='Launcher_WP3':
            file=edited/'com/android/launcher3/view/customviews/MapTextureView.smali'
            text=file.read_text()
            for signature,arguments in [('public constructor <init>(Landroid/content/Context;Landroid/util/AttributeSet;)V','p0, p1, p2'),
                                        ('public constructor <init>(Landroid/content/Context;Landroid/util/AttributeSet;I)V','p0, p1, p2, p3')]:
                method=signature.split(' <init>')[1]
                anchor='invoke-direct {'+arguments+'}, Landroid/view/TextureView;-><init>'+method
                text=inject(text,signature,anchor,'invoke-static {p0}, Lev/homeroutes/HomeSurface;->install(Landroid/view/TextureView;)V')
            file.write_text(text,encoding='utf8',newline='\n')
            file=edited/'com/android/launcher3/view/T.smali'
            text=inject(file.read_text(),'public onClick(Landroid/view/View;)V','.prologue',
                'invoke-static {}, Lcom/android/launcher3/utils/n;->dk()Z\n'
                '    move-result v0\n'
                '    if-eqz v0, :homeroute_stock_click\n'
                '    invoke-static {p1}, Lev/homeroutes/HomeSurface;->openMaps(Landroid/view/View;)Z\n'
                '    move-result v0\n'
                '    if-eqz v0, :homeroute_stock_click\n'
                '    return-void\n'
                '    :homeroute_stock_click')
            file.write_text(text,encoding='utf8',newline='\n')
            selected=list((smali/'ev/homeroutes').glob('HomeSurface*.smali'))
        else:
            file=edited/'com/daudio/app/dipo/telechips/CarPlayService.smali'
            text=file.read_text()
            text=inject(text,'public onCreate()V','invoke-super {p0}, Landroid/app/Service;->onCreate()V',
                'invoke-static {p0}, Lev/homeroutes/Bridge;->boot(Landroid/content/Context;)V')
            text=inject(text,'public onDestroy()V','const-string v1, "onDestroy()"',
                'invoke-static {}, Lev/homeroutes/Bridge;->ended()V')
            # Close every valid session before listener checks or asynchronous dispatch.
            text=inject(text,'public onSessionFinalized(I)V','\n    :cond_29',
                'invoke-static {}, Lev/homeroutes/Bridge;->ended()V')
            file.write_text(text,encoding='utf8',newline='\n')
            selected=[p for p in (smali/'ev/homeroutes').glob('*.smali') if not p.name.startswith('HomeSurface')]
        destination=edited/'ev/homeroutes'; destination.mkdir(parents=True,exist_ok=True)
        for path in selected: shutil.copy2(path,destination/path.name)
        run('java','-cp',cp,'porter.Pack',stock,edited,PACKAGE/'files/porter',app,args.stock/('app/'+app+'.apk'))
        installed=BUILD/(app+'-installed')
        if installed.exists(): shutil.rmtree(installed)
        run('java','-jar',args.bak/'baksmali.jar','x','-a','17','-d',args.stock/'framework',
            '-o',installed,args.receiver/(app+'.odex'))
        run('java','-cp',cp,'porter.Pack',stock,edited,PACKAGE/'files/porter',app,
            args.stock/('app/'+app+'.apk'),installed)
    metadata=configparser.ConfigParser(interpolation=None)
    metadata.read(PACKAGE/'NEMESIS.data',encoding='utf-8')
    identity=metadata['nemesis']
    output=ROOT/'dist'/f'{identity["id"]}-{identity["package-version"]}.zip'
    output.parent.mkdir(exist_ok=True)
    candidate = BUILD/output.name
    run(sys.executable,args.nemesis/'NEMESIS Source/tools/make_nemesis_package.py',PACKAGE,'-o',candidate)
    # A long-lived build host can have an obsolete native_patch in sys.modules.
    for directory in receivers:
        run(sys.executable,ROOT/'tools/native_patch.py',candidate,directory.resolve(),BUILD)
    candidate.replace(output)
    companion = output.with_name(output.stem + '-ffmpeg-source-and-relink.zip')
    shutil.copyfile(BUILD/'codec/ffmpeg-source-and-relink.zip', companion)
    if certificate:
        widget=output.with_name(output.stem+'-widget.apk')
        if args.ccnc_apk.resolve() != widget.resolve():
            shutil.copyfile(args.ccnc_apk, widget)
        print('Matching signed widget:',widget)
    print('Built locally; NOT INSTALLED:',output)
    print('FFmpeg source and relink materials:',companion)


if __name__=='__main__': main()
