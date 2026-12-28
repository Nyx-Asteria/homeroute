from io import BytesIO
import os
from pathlib import Path
import struct
import subprocess
import sys
import tempfile
import unittest
from zipfile import ZipFile

ROOT=Path(__file__).resolve().parents[1]
RECEIVER=Path(os.environ.get('EHR_RECEIVER_DIR', ROOT/'.local/car'))
sys.path.insert(0,str(ROOT/'tools'))
from native_patch import branch, delta, Elf, fingerprint, gate_image, packaged_image, patch, PROFILES, receiver_profile


class PatchTests(unittest.TestCase):
    def test_branch_direction_and_limits(self):
        self.assertEqual(branch(0x1000,0x1004),bytes.fromhex('00f000b8'))
        self.assertEqual(branch(0x1000,0x1000),bytes.fromhex('fff7febf'))
        for target in (0x1001,0x2001004,-0x1000000):
            with self.assertRaises(ValueError): branch(0x1000,target)

    def test_existing_receiver_patches_preserved(self):
        for kind,name in [('core','libCarPlayCore.so'),('utils','libCarPlayUtils.so')]:
            original=(RECEIVER/name).read_bytes()
            gate,symbols=gate_image(ROOT/'.local/build'/(kind+'.elf'))
            result=patch(original,kind,gate,symbols)
            # No existing allocated data or read-only configuration is changed.
            old=Elf(original); new=Elf(result)
            self.assertEqual(len([p for p in new.ph if p[0]==1]),3)
            for segment in old.ph:
                if segment[0]==1 and not segment[6]&1:
                    start,size=segment[1],segment[4]
                    self.assertEqual(result[start:start+size],original[start:start+size])
            with self.assertRaises(ValueError): patch(result,kind,gate,symbols)
            damaged=bytearray(original)
            profile=PROFILES[receiver_profile(RECEIVER)]
            damaged[old.offset(profile['core_sites'][1]+2 if kind=='core' else profile['utils_sites'][0])]^=1
            with self.assertRaises(ValueError): patch(bytes(damaged),kind,gate,symbols)
            self.assertEqual((RECEIVER/name).read_bytes(),original)

    def test_only_reviewed_hook_and_elf_header_bytes_change(self):
        profile = PROFILES[receiver_profile(RECEIVER)]
        for kind, name in [('core','libCarPlayCore.so'),('utils','libCarPlayUtils.so')]:
            source=(RECEIVER/name).read_bytes()
            gate,symbols=gate_image(ROOT/'.local/build'/(kind+'.elf'))
            image=patch(source,kind,gate,symbols)
            elf=Elf(source)
            expected=set(range(28,32)) | set(range(44,46))
            if kind=='core':
                setup, stream, idle, teardown, session=profile['core_sites']
                info=next(i for i in range(0,len(source)-16,2)
                          if source[i+4:i+16]==bytes.fromhex('079b0546002b45d1d9f80400'))
                sites=((info,4),(setup,6),(stream,4),(idle,6),(teardown,4),(session,4))
            else:
                bridge, process, start, stop=profile['utils_sites']
                sites=((bridge,4),(process,4),(start,6),(stop,4))
            for site,size in sites:
                off=elf.offset(site)
                expected.update(range(off,off+size))
            changed={i for i,(a,b) in enumerate(zip(source,image)) if a!=b}
            self.assertLessEqual(changed,expected)
            self.assertTrue(all(any(i in changed for i in range(elf.offset(site),elf.offset(site)+size))
                                for site,size in sites))
            self.assertEqual(len([p for p in Elf(image).ph if p[0]==1]),3)

    def test_packaged_multi_profile_selects_matching_identity(self):
        for kind,name in [('core','libCarPlayCore.so'),('utils','libCarPlayUtils.so')]:
            source=(RECEIVER/name).read_bytes()
            gate_elf=ROOT/'.local/build'/(kind+'.elf')
            image=patch(source,kind,*gate_image(gate_elf))
            before,after=fingerprint(source),fingerprint(image)
            other_before,other_after='1'*32,'2'*32
            for malformed in (False,True):
                buffer=BytesIO()
                with ZipFile(buffer,'w') as archive:
                    archive.writestr('files/inputs', f'{kind}|{before}|{after}\n'
                                     f'{kind}|{before if malformed else other_before}|{other_after}\n')
                    archive.writestr(f'files/{kind}.{before}.delta',delta(source,image))
                    archive.writestr(f'files/{kind}.{other_before}.delta',b'not selected')
                with ZipFile(buffer) as archive:
                    if malformed:
                        with self.assertRaises(ValueError):
                            packaged_image(archive,kind,source,gate_elf)
                    else:
                        self.assertEqual(packaged_image(archive,kind,source,gate_elf),image)

    def test_unreviewed_inputs_are_refused_before_gate_mutation(self):
        for kind, name in [('core', 'libCarPlayCore.so'), ('utils', 'libCarPlayUtils.so')]:
            original = (RECEIVER / name).read_bytes()
            elf = Elf(original)
            # Neither the ELF identification padding nor the private cleanup
            # dependency is covered by the old selected-hook byte checks.
            offsets = [15]
            if kind == 'core':
                offsets.append(elf.offset(PROFILES[receiver_profile(RECEIVER)]['private_core'][1] & ~1))
            for offset in offsets:
                with self.subTest(kind=kind, offset=offset):
                    damaged = bytearray(original)
                    damaged[offset] ^= 1
                    gate, symbols = gate_image(ROOT / '.local/build' / (kind + '.elf'))
                    before = bytes(gate)
                    with self.assertRaisesRegex(ValueError, 'exact reviewed library required'):
                        patch(bytes(damaged), kind, gate, symbols)
                    self.assertEqual(bytes(gate), before)

    def test_input_kind_cannot_relabel_a_reviewed_library(self):
        source = (RECEIVER / 'libCarPlayCore.so').read_bytes()
        with self.assertRaisesRegex(ValueError, 'exact reviewed library required'):
            patch(source, 'utils', bytearray(), {})
        with self.assertRaisesRegex(ValueError, 'Unknown patch kind'):
            patch(source, 'unknown', bytearray(), {})

    def test_packaged_core_requires_every_branch_and_a_complete_delta(self):
        source = (RECEIVER / 'libCarPlayCore.so').read_bytes()
        gate_elf = ROOT / '.local/build/core.elf'
        complete = patch(source, 'core', *gate_image(gate_elf))
        encoded = delta(source, complete)
        source_id = fingerprint(source)

        def package(image, payload):
            buffer = BytesIO()
            with ZipFile(buffer, 'w') as archive:
                archive.writestr('files/inputs', f'core|{source_id}|{fingerprint(image)}\n')
                archive.writestr('files/core.delta', payload)
            return ZipFile(buffer)

        with package(complete, encoded) as archive:
            self.assertEqual(packaged_image(archive, 'core', source, gate_elf), complete)

        # Keep the appended gates and matching fingerprints, but remove one call site.
        elf = Elf(source)
        _, _, idle, teardown, session = PROFILES[receiver_profile(RECEIVER)]['core_sites']
        for site, size in ((idle, 6), (teardown, 4), (session, 4)):
            with self.subTest(site=hex(site)):
                start = elf.offset(site)
                end = start + size
                missing = complete[:start] + source[start:end] + complete[end:]
                with package(missing, delta(source, missing)) as archive, self.assertRaises(ValueError):
                    packaged_image(archive, 'core', source, gate_elf)

        with package(complete, encoded[:-1]) as archive, self.assertRaises(ValueError):
            packaged_image(archive, 'core', source, gate_elf)

    def test_delta_round_trip(self):
        original=bytes(range(128)); revised=bytearray(original)
        revised[10:14]=b'edit'; revised.extend(b'new segment')
        encoded=delta(original,bytes(revised))
        before,after,count=struct.unpack_from('<III',encoded,8)
        self.assertEqual(before,len(original))
        result=bytearray(original)+bytearray(after-before); at=20
        for _ in range(count):
            offset,size=struct.unpack_from('<II',encoded,at); at+=8
            result[offset:offset+size]=encoded[at:at+size]; at+=size
        self.assertEqual(bytes(result),bytes(revised)); self.assertEqual(at,len(encoded))


class ApplyTests(unittest.TestCase):
    def setUp(self):
        self.binary=os.environ.get('EHR_APPLY_HOST')
        if not self.binary: self.skipTest('Native applier tests run on the Mac with EHR_APPLY_HOST')
        self.temp=tempfile.TemporaryDirectory(); self.addCleanup(self.temp.cleanup)
        self.path=Path(self.temp.name); self.source=self.path/'input'; self.out=self.path/'output'; self.patch=self.path/'delta'
        self.original=bytes(range(128)); self.source.write_bytes(self.original)
        self.result=self.original[:20]+b'change'+self.original[26:]+b'extension'
        self.encoded=delta(self.original,self.result)

    def apply(self,encoded):
        self.patch.write_bytes(encoded)
        return subprocess.run([self.binary,str(self.patch),str(self.source),str(self.out)],capture_output=True,timeout=3)

    def test_output_and_original(self):
        result=self.apply(self.encoded)
        self.assertEqual(result.returncode,0,result.stderr)
        self.assertEqual(self.out.read_bytes(),self.result)
        self.assertEqual(self.source.read_bytes(),self.original)

    def test_bad_delta_never_publishes_output(self):
        variants=[self.encoded[:10],self.encoded[:-1],self.encoded+b'x']
        for offset,value in [(8,999),(12,9*1024*1024),(16,1025),(20,0xffffffff)]:
            damaged=bytearray(self.encoded); struct.pack_into('<I',damaged,offset,value); variants.append(bytes(damaged))
        for value in variants:
            with self.subTest(length=len(value)):
                self.assertNotEqual(self.apply(value).returncode,0)
                self.assertFalse(self.out.exists())
                self.assertEqual(self.source.read_bytes(),self.original)

    def test_existing_destination_not_overwritten(self):
        self.out.write_bytes(b'untouched')
        self.assertNotEqual(self.apply(self.encoded).returncode,0)
        self.assertEqual(self.out.read_bytes(),b'untouched')

    def test_same_input_output_refused(self):
        self.out=self.source
        self.assertNotEqual(self.apply(self.encoded).returncode,0)
        self.assertEqual(self.source.read_bytes(),self.original)

if __name__=='__main__': unittest.main()
