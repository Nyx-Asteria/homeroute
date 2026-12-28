"""Stage only authorized inputs required by the ccNC variant; refuse unreviewed receiver hashes."""
from pathlib import Path, PurePosixPath
import argparse, hashlib, re, shutil, stat, zipfile

EXPECTED={'libCarPlayCore.so':'1132fd7348ffe3d32352b1f4f91e3e80ebe3c9773efb7f4e77d2ca03ae030755',
          'libCarPlayUtils.so':'6a033458fbba03471a32d3e55800f9da2cbf198cbfd42bb6af17cb0add8f13a5'}
REQUIRED=('stock/app/HKMC_DiPO.odex','stock/app/HKMC_DiPO.apk','receiver/HKMC_DiPO.odex',
          *('receiver/'+name for name in EXPECTED))

def sha(path):
    with path.open('rb') as f: return hashlib.file_digest(f,'sha256').hexdigest()

def prepare(archive, destination, checksum):
    if not re.fullmatch(r'[0-9a-fA-F]{64}',checksum) or sha(archive)!=checksum.lower():
        raise ValueError('Input archive does not match HOMEROUTE_INPUTS_SHA256')
    destination.mkdir(parents=True,exist_ok=True)
    with zipfile.ZipFile(archive) as z:
        selected={}
        for info in z.infolist():
            if info.is_dir(): continue
            name=info.filename;p=PurePosixPath(name)
            if p.is_absolute() or '..' in p.parts or '\\' in name or ':' in name or stat.S_ISLNK(info.external_attr >> 16):
                raise ValueError('Unsafe input archive entry')
            if name in REQUIRED or name.startswith('stock/framework/'):
                if name in selected: raise ValueError('Duplicate input entry')
                selected[name]=info
        if any(r not in selected for r in REQUIRED) or not any(n.startswith('stock/framework/') for n in selected):
            raise ValueError('Missing stock DiPO APK/odex/framework or loaded DiPO/receiver libraries')
        for n,info in selected.items():
            path=destination.joinpath(*PurePosixPath(n).parts);path.parent.mkdir(parents=True,exist_ok=True)
            with z.open(info) as src, path.open('wb') as dst: shutil.copyfileobj(src,dst)
    for name,expected in EXPECTED.items():
        if sha(destination/'receiver'/name)!=expected:
            raise ValueError(f'{name} is not a reviewed CarPlay/AA 1.0.27 input; do not override the guard')
    print('Exact receiver inputs verified; DiPO Porter checks will run during the normal build.')

if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('archive',type=Path);p.add_argument('destination',type=Path);p.add_argument('checksum')
    a=p.parse_args();prepare(a.archive,a.destination,a.checksum)
