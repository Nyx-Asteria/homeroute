"""Create the executable CLI launcher jar expected by HomeRoute, without repackaging dependency classes."""
import argparse, shutil, zipfile
from pathlib import Path

def prepare(bak, source):
    jars=sorted((bak/'jars').glob('*.jar'))
    required=('baksmali-2.5.2.jar','smali-2.5.2.jar','dexlib2-2.5.2.jar','util-2.5.2.jar',
              'antlr-runtime-3.5.2.jar','asm-9.1.jar','stringtemplate-3.2.1.jar',
              'guava-27.1-android.jar','failureaccess-1.0.1.jar')
    if any(not (bak/'jars'/name).exists() for name in required):
        raise ValueError('Missing pinned Porter dependencies')
    classpath='Class-Path: '+' '.join('jars/'+p.name for p in jars)
    # JAR manifest continuation lines are introduced by one space and max 72 bytes.
    lines=['Manifest-Version: 1.0','Main-Class: org.jf.baksmali.Main',classpath[:70]]
    tail=classpath[70:]
    while tail:
        lines.append(' '+tail[:69]);tail=tail[69:]
    content='\r\n'.join(lines)+'\r\n\r\n'
    with zipfile.ZipFile(bak/'baksmali.jar','w') as out:
        out.writestr('META-INF/MANIFEST.MF',content)
    porter=source/'.local/toolchain/porter';porter.mkdir(parents=True,exist_ok=True)
    for name in ('guava-27.1-android.jar','failureaccess-1.0.1.jar'):
        shutil.copyfile(bak/'jars'/name,porter/name)

if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('bak',type=Path);p.add_argument('source',type=Path)
    a=p.parse_args();prepare(a.bak,a.source)
