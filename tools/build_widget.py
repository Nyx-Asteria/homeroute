"""Build the standalone API-19 ccNC HomeRoute extension using a locally owned Android key."""
from __future__ import annotations
import argparse
import os
from pathlib import Path
import re
import shutil
import subprocess
import tempfile
import zipfile

ROOT = Path(__file__).resolve().parents[1]
SOURCE = ROOT / 'ccnc-widget'
PACKAGE = 'dev.nyx.homeroute'


def build_tools(sdk):
    tools = sorted((sdk / 'build-tools').iterdir(),
                   key=lambda x: tuple(map(int, re.findall(r'\d+', x.name))))
    if not tools:
        raise ValueError('Android SDK build-tools not installed')
    return tools[-1]


def exe(tools, name):
    return tools / (name + ('.exe' if os.name == 'nt' else ''))


def apksigner(tools, *args):
    return ['java', '-jar', str(tools / 'lib/apksigner.jar'), *map(str, args)]


def verify_widget(apk, sdk):
    """Verify the actual APK (including API-19 v1 signature) and return its one public certificate pin."""
    tools = build_tools(sdk)
    verified = subprocess.check_output(apksigner(tools, 'verify', '--min-sdk-version', '19',
                                                 '--print-certs', apk), text=True)
    pins = re.findall(r'^Signer #\d+ certificate SHA-256 digest: ([0-9a-fA-F]{64})\s*$', verified, re.M)
    if len(pins) != 1:
        raise ValueError('The HomeRoute companion must have exactly one valid signing certificate')
    info = subprocess.check_output([str(exe(tools, 'aapt')), 'dump', 'badging', str(apk)], text=True)
    if not re.search(r"^package: name='dev\.nyx\.homeroute' ", info, re.M):
        raise ValueError('Wrong companion APK package')
    if "sdkVersion:'19'" not in info or "targetSdkVersion:'19'" not in info:
        raise ValueError('The companion must be an Android API 19 car build')
    return pins[0].lower()


def run(*args):
    subprocess.run([str(a) for a in args], check=True, cwd=ROOT)


def build(sdk, key, alias, output):
    tools = build_tools(sdk)
    platforms = list((sdk / 'platforms').glob('android-*/android.jar'))
    android = max(platforms, key=lambda p: int(p.parent.name.split('-')[-1]))
    if key is not None:
        if not key.is_file() or not alias:
            raise ValueError('Supply a locally owned keystore and alias; no key is generated or uploaded')
        for value in ('HOMEROUTE_WIDGET_STORE_PASS', 'HOMEROUTE_WIDGET_KEY_PASS'):
            if value not in os.environ:
                raise ValueError(f'Set {value} locally')
    output.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix='homeroute-widget-') as directory:
        work = Path(directory)
        classes = work/'classes'; classes.mkdir()
        assets = work/'assets'; assets.mkdir()
        shutil.copyfile(SOURCE/'CCNC-SDK-LICENSE', assets/'CCNC-SDK-LICENSE.txt')
        for name in ('LICENSE', 'NOTICE'):
            shutil.copyfile(ROOT/name, assets/f'HomeRoute-{name}.txt')
        run(exe(tools, 'aapt2'), 'link', '-o', work/'unsigned.apk', '-I', android,
            '--manifest', SOURCE/'AndroidManifest.xml', '-A', assets,
            '--min-sdk-version', '19', '--target-sdk-version', '19')
        run('javac', '-source', '8', '-target', '8', '-encoding', 'UTF-8', '-bootclasspath', android,
            '-classpath', android, '-d', classes, *sorted(SOURCE.rglob('*.java')))
        run('jar', 'cf', work/'classes.jar', '-C', classes, '.')
        dex = work/'dex'; dex.mkdir()
        run('java', '-cp', tools/'lib/d8.jar', 'com.android.tools.r8.D8', '--release', '--min-api', '19',
            '--lib', android, '--output', dex, work/'classes.jar')
        with zipfile.ZipFile(work/'unsigned.apk', 'a', zipfile.ZIP_DEFLATED) as apk:
            apk.write(dex/'classes.dex', 'classes.dex')
        run(exe(tools, 'zipalign'), '-f', '4', work/'unsigned.apk', work/'aligned.apk')
        if key is None:
            shutil.copyfile(work/'aligned.apk', output)
            print('Built unsigned APK; sign before installation or building the matching patch:', output)
            return
        run(*apksigner(tools, 'sign', '--ks', key, '--ks-key-alias', alias,
                        '--ks-pass', 'env:HOMEROUTE_WIDGET_STORE_PASS',
                        '--key-pass', 'env:HOMEROUTE_WIDGET_KEY_PASS',
                        '--v1-signing-enabled', 'true', '--v2-signing-enabled', 'true',
                        '--out', output, work/'aligned.apk'))
    print('Built:', output, 'certificate SHA-256:', verify_widget(output, sdk))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--sdk', type=Path, default=os.getenv('ANDROID_HOME'))
    mode=parser.add_mutually_exclusive_group(required=True)
    mode.add_argument('--keystore', type=Path)
    mode.add_argument('--unsigned', action='store_true')
    parser.add_argument('--alias')
    parser.add_argument('--output', type=Path)
    args = parser.parse_args()
    if args.sdk is None:
        parser.error('Set ANDROID_HOME or --sdk')
    if args.keystore and not args.alias:
        parser.error('--alias is required with --keystore')
    output=args.output or ROOT/'dist'/('homeroute-ccnc-widget-unsigned.apk' if args.unsigned else 'homeroute-ccnc-widget.apk')
    build(args.sdk.resolve(), args.keystore.resolve() if args.keystore else None, args.alias, output.resolve())


if __name__ == '__main__':
    main()
