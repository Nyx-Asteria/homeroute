"""Build exact-input LivePatch deltas; no OEM library is included in the package."""
from __future__ import annotations
import hashlib
import struct
from pathlib import Path
import zipfile


LIBRARIES = {'core': 'libCarPlayCore.so', 'utils': 'libCarPlayUtils.so'}

# Exact, paired post-CarPlay/AA 1.0.27 input identities. Firmware/model labels
# are informational only. Never add a hash without inspecting its private ABI.
PROFILES = {
    'ev6-may-2026': {
        'core': '1132fd7348ffe3d32352b1f4f91e3e80ebe3c9773efb7f4e77d2ca03ae030755',
        'utils': '6a033458fbba03471a32d3e55800f9da2cbf198cbfd42bb6af17cb0add8f13a5',
        'setup_symbol': 0x10ed0, 'screen_create': 0x14515,
        'core_sites': (0x12430, 0x11718, 0xd8fa, 0xf6be, 0xf75a),
        'teardown_call': '28464946fdf7e7fb',
        'handled_teardown': 0xf6df, 'bridge_plt': 0x67e0,
        'private_core': (0xf015, 0x14481, 0xd8e1),
        'utils_sites': (0x3708, 0x3c54, 0x41dc, 0x42a0),
        'stock_start': 0x4145, 'dlsym_plt': 0x33fc,
    },
    'k5-september-2026': {
        'core': 'cf830c64e41af69430873a9f981782da55c8e65e40e7045b7af6ce77da5bbcc3',
        'utils': 'a06339351dcd9362d04e90ac1ec249bb57e907e410704dc97d7e4e83a1f5baa8',
        'setup_symbol': 0x10f58, 'screen_create': 0x1459d,
        'core_sites': (0x124b8, 0x117a0, 0xd97a, 0xf766, 0xf802),
        'teardown_call': '28464946fdf7d3fb',
        'handled_teardown': 0xf787, 'bridge_plt': 0x67e0,
        'private_core': (0xf095, 0x14509, 0xd961),
        'utils_sites': (0x13e30, 0x1437c, 0x14904, 0x149c8),
        'stock_start': 0x1486d, 'dlsym_plt': 0x139c4,
    },
}


def profile_for_input(source: bytes, kind: str) -> str:
    if kind not in LIBRARIES:
        raise ValueError('Unknown patch kind')
    digest = hashlib.sha256(source).hexdigest()
    for name, profile in PROFILES.items():
        if digest == profile[kind]:
            return name
    raise ValueError(f'Unsupported {kind} input: exact reviewed library required (SHA-256 {digest})')


def receiver_profile(receiver: Path) -> str:
    names = {profile_for_input((receiver / filename).read_bytes(), kind)
             for kind, filename in LIBRARIES.items()}
    if len(names) != 1:
        raise ValueError('Mixed receiver profiles: Core and Utils must be a reviewed pair')
    return names.pop()


class Elf:
    def __init__(self, data: bytes):
        self.data = data
        if len(data) < 52 or data[:7] != b'\x7fELF\x01\x01\x01' or struct.unpack_from('<HH', data, 16) != (3, 40):
            raise ValueError('Expected ARM32 little-endian shared library')
        self.phoff = struct.unpack_from('<I', data, 28)[0]
        self.phsize, self.phnum, self.shsize, self.shnum, self.shstr = struct.unpack_from('<HHHHH', data, 42)
        self.shoff = struct.unpack_from('<I', data, 32)[0]
        if self.phsize != 32 or not 1 <= self.phnum <= 16 or self.phoff + self.phnum * 32 > len(data):
            raise ValueError('Invalid program headers')
        self.ph = [struct.unpack_from('<8I', data, self.phoff + 32*i) for i in range(self.phnum)]
        self.symbols = {}
        self.sections = []
        if self.shsize != 40 or self.shoff + self.shnum*40 > len(data):
            raise ValueError('Invalid section headers')
        self.sections = [struct.unpack_from('<10I', data, self.shoff+40*i) for i in range(self.shnum)]
        for section in self.sections:
            if section[1] != 11:
                continue
            strings = self.sections[section[6]]
            table = data[strings[4]:strings[4]+strings[5]]
            for offset in range(section[4], section[4]+section[5], 16):
                name, value, size, info, other, index = struct.unpack_from('<IIIBBH', data, offset)
                text = table[name:table.index(b'\0', name)].decode('ascii')
                if index and text:
                    self.symbols[text] = value

    def offset(self, address: int) -> int:
        for p in self.ph:
            if p[0] == 1 and p[2] <= address < p[2]+p[4]:
                return p[1]+address-p[2]
        raise ValueError(f'Unmapped address {address:#x}')

    def symbol(self, name: str) -> int:
        return self.symbols[name]

    def expect(self, address: int, expected: bytes):
        at = self.offset(address)
        if self.data[at:at+len(expected)] != expected:
            raise ValueError(f'Unexpected instructions at {address:#x}')

    def plt_entry(self, name: str) -> int:
        # Android's ARM gold PLT has a 20-byte resolver followed by 12-byte
        # entries in .rel.plt order. Validate the layout before using it.
        strings = self.sections[self.shstr]
        table = self.data[strings[4]:strings[4]+strings[5]]
        named = {table[x[0]:table.index(b'\0', x[0])].decode('ascii'): x
                 for x in self.sections}
        plt, rel = named['.plt'], named['.rel.plt']
        if rel[1] != 9 or rel[9] != 8 or plt[5] != 20 + (rel[5]//8)*12:
            raise ValueError('Unsupported ARM PLT layout')
        dynsym = self.sections[rel[6]]
        dynstr = self.sections[dynsym[6]]
        names = self.data[dynstr[4]:dynstr[4]+dynstr[5]]
        matches = []
        for i in range(rel[5]//8):
            _, info = struct.unpack_from('<II', self.data, rel[4]+i*8)
            at = struct.unpack_from('<I', self.data, dynsym[4]+(info>>8)*16)[0]
            if info & 255 == 22 and names[at:names.index(b'\0',at)].decode('ascii') == name:
                matches.append(plt[3]+20+i*12)
        if len(matches) != 1:
            raise ValueError(f'Missing or ambiguous PLT entry: {name}')
        return matches[0]


def thumb_bl_destination(data: bytes, offset: int, address: int) -> int:
    h1,h2 = struct.unpack_from('<HH', data, offset)
    if h1 & 0xf800 != 0xf000 or h2 & 0xd000 != 0xd000:
        raise ValueError('Expected Thumb BL')
    sign=(h1>>10)&1
    displacement=(sign<<24)|((1^((h2>>13)&1)^sign)<<23)|((1^((h2>>11)&1)^sign)<<22)|((h1&0x3ff)<<12)|((h2&0x7ff)<<1)
    if sign: displacement-=1<<25
    return address+4+displacement


def branch(source: int, destination: int) -> bytes:
    displacement = destination-source-4
    if displacement & 1 or not -(1 << 24) <= displacement < (1 << 24):
        raise ValueError('Thumb branch outside range')
    bits = displacement & 0x1ffffff
    sign, i1, i2 = (bits >> 24) & 1, (bits >> 23) & 1, (bits >> 22) & 1
    j1, j2 = 1 ^ i1 ^ sign, 1 ^ i2 ^ sign
    return struct.pack('<HH', 0xf000 | sign << 10 | (bits >> 12) & 0x3ff,
                       0x9000 | j1 << 13 | j2 << 11 | (bits >> 1) & 0x7ff)


def gate_image(path: Path):
    data = path.read_bytes()
    # Linked freestanding ELF is ET_EXEC, not a shared library.
    normalized = bytearray(data); struct.pack_into('<H', normalized, 16, 3)
    elf = Elf(bytes(normalized))
    symbols = {}
    for section in elf.sections:
        if section[1] != 2:
            continue
        strings = elf.sections[section[6]]
        table = data[strings[4]:strings[4]+strings[5]]
        for offset in range(section[4], section[4]+section[5], 16):
            name, value, size, info, other, index = struct.unpack_from('<IIIBBH', data, offset)
            if name and index:
                text = table[name:table.index(b'\0', name)].decode('ascii')
                symbols[text] = value & ~1
    base = 0x30000
    allocated = [s for s in elf.sections if s[2] & 2 and s[5]]
    if len(allocated) != 1 or allocated[0][3] != base:
        raise ValueError('Unexpected gate section layout')
    s = allocated[0]
    if any(s[1] in (4, 9) and s[5] for s in elf.sections):
        raise ValueError('Gate still contains relocations')
    return bytearray(data[s[4]:s[4]+s[5]]), {k:v-base for k,v in symbols.items()}


def patch(source: bytes, kind: str, gate: bytearray, symbols: dict[str,int]) -> bytes:
    profile = PROFILES[profile_for_input(source, kind)]
    elf = Elf(source)
    loads = [p for p in elf.ph if p[0] == 1]
    if len(loads) != 2 or loads[0][1:3] != (0, 0):
        raise ValueError('Unsupported or already-extended library')
    # These private ABIs are specific to the exact reviewed input.
    if kind == 'core':
        if (elf.symbol('AirPlayReceiverSessionSetup') & ~1 != profile['setup_symbol']
                or elf.symbol('AirPlayReceiverSessionScreen_Create') != profile['screen_create']):
            raise ValueError('Unsupported receiver ABI')
        candidates = [i for i in range(0, loads[0][4]-16, 2)
                      if source[i+4:i+16] == bytes.fromhex('079b0546002b45d1d9f80400')]
        if len(candidates) != 1:
            raise ValueError('Info call is not unique')
        info = candidates[0]
        # Check the branch against its original target by decoding Thumb BL.
        if thumb_bl_destination(source, info, info) != elf.symbol('AirPlayCopyServerInfo') & ~1:
            raise ValueError('Info call already intercepted')
        if elf.plt_entry('ScreenStreamSetWidthHeight') != profile['bridge_plt']:
            raise ValueError('Unexpected receiver bridge PLT')
        setup, stream, idle, teardown, teardown_session = profile['core_sites']
        elf.expect(setup, bytes.fromhex('dff8f0077844'))
        elf.expect(stream+2, bytes.fromhex('78440668322e'))
        elf.expect(idle, bytes.fromhex('00f5b6500679'))
        elf.expect(teardown, bytes.fromhex('acf1640e'))
        elf.expect(teardown_session, bytes.fromhex(profile['teardown_call']))
        derive, cleanup, idle_update = profile['private_core']
        elf.expect(derive & ~1, bytes.fromhex('f0b5d0f8e41387b0'))
        elf.expect(cleanup & ~1, bytes.fromhex('10b50446d0f8f002'))
        elf.expect(idle_update & ~1, bytes.fromhex('2de9f04fd0f8ec33'))
        # Literal references are resolved from the input, never from another module's ASLR address.
        literal = ((stream+4)&~3) + (struct.unpack_from('<H', source, stream)[0]&255)*4
        category = (struct.unpack_from('<i', source, literal)[0]+stream+6)&0xffffffff
        # Both logging paths must load the same category; the gate replays it.
        setup_literal = ((setup+4)&~3) + (struct.unpack_from('<H', source, setup+2)[0]&0xfff)
        setup_category = (struct.unpack_from('<i', source, setup_literal)[0]+setup+8)&0xffffffff
        if setup_category != category:
            raise ValueError('Setup and stream log categories differ')
        table = [elf.symbol('AirPlayCopyServerInfo'),info+5,profile['bridge_plt'],category,
                 setup+7,stream+5,stream+13,idle+7,profile['handled_teardown'],teardown+5,teardown_session+5]
        sites = [(info,'info_gate',4),(setup,'setup_gate',6),(stream,'stream_gate',4),
                 (idle,'idle_gate',6),(teardown,'teardown_gate',4),
                 (teardown_session,'teardown_session_gate',4)]
    elif kind == 'utils':
        bridge, process, start, stop = profile['utils_sites']
        if (elf.symbol('ScreenStreamProcessData') & ~1 != process
                or elf.symbol('ScreenStreamSetWidthHeight') & ~1 != bridge
                or elf.symbol('ScreenStreamStart') & ~1 != start
                or elf.symbol('ScreenStreamStop') & ~1 != stop
                or elf.symbol('TccCarPlayScreenInternal_StartScreenStream') != profile['stock_start']):
            raise ValueError('Unsupported screen ABI')
        elf.expect(bridge, bytes.fromhex('c1610262'))
        elf.expect(process, bytes.fromhex('2de9f04f'))
        elf.expect(stop, bytes.fromhex('10b50446'))
        elf.expect(start, bytes.fromhex('08b5'))
        if thumb_bl_destination(source, elf.offset(start+2), start+2) != profile['stock_start'] & ~1:
            raise ValueError('Unexpected screen start call')
        if elf.plt_entry('dlsym') != profile['dlsym_plt']:
            raise ValueError('Unexpected screen resolver PLT')
        table = [profile['dlsym_plt'],profile['stock_start'],start+7,stop+5,process+5,0,0]
        sites = [(bridge,'bridge_gate',4),(process,'process_gate',4),(start,'start_gate',6),(stop,'stop_gate',4)]
    # In particular, a valid ELF mapping isn't enough: every overwritten byte
    # must belong to an executable section, not dynstr/relocations/data.
    for site, _, size in sites:
        if not any(s[2] & 4 and s[3] <= site and site+size <= s[3]+s[5]
                   for s in elf.sections):
            raise ValueError(f'Hook outside executable section: {site:#x}')
    base = (max(len(source),max(p[2]+p[5] for p in loads))+4095)&~4095
    count=elf.phnum+1; code=base+count*32
    table_address=code+symbols['gate_table']
    for i,value in enumerate(table):
        struct.pack_into('<I',gate,symbols['gate_table']+i*4,(value-table_address)&0xffffffff)
    headers=[]
    for p in elf.ph:
        if p[0] == 6:
            p=(6,base,base,base,count*32,count*32,p[6],p[7])
        headers.append(p)
    length=count*32+len(gate)
    headers.append((1,base,base,base,length,length,5,4096))
    result=bytearray(source); result.extend(bytes(base-len(result)))
    result.extend(b''.join(struct.pack('<8I',*p) for p in headers)); result.extend(gate)
    struct.pack_into('<I',result,28,base); struct.pack_into('<H',result,44,count)
    for site,name,size in sites:
        offset=elf.offset(site)
        result[offset:offset+size]=branch(site,code+symbols[name])+bytes.fromhex('00bf')*((size-4)//2)
    return bytes(result)


def delta(source: bytes, result: bytes) -> bytes:
    changes=[]; i=0
    while i<len(source):
        if source[i] == result[i]: i+=1; continue
        start=i
        while i<len(source) and source[i] != result[i]: i+=1
        changes.append((start,result[start:i]))
    if len(result)>len(source): changes.append((len(source),result[len(source):]))
    return b'EHRD0001'+struct.pack('<III',len(source),len(result),len(changes))+b''.join(
        struct.pack('<II',at,len(data))+data for at,data in changes)


def fingerprint(data: bytes) -> str:
    return hashlib.md5(data,usedforsecurity=False).hexdigest()


def _member(archive: zipfile.ZipFile, name: str, limit: int) -> bytes:
    entries = [entry for entry in archive.infolist() if entry.filename == name]
    if len(entries) != 1 or entries[0].file_size > limit:
        raise ValueError(f'Missing, duplicate or oversized {name}')
    try:
        return archive.read(entries[0])
    except zipfile.BadZipFile as exc:
        raise ValueError(f'Corrupt {name}') from exc


def _apply_delta(data: memoryview, source: bytes, expected_size: int) -> bytes:
    # Mirror native/apply.c, but require the entire appended segment in the delta.
    if len(data) < 20:
        raise ValueError('Truncated delta header')
    magic, before, after, count = struct.unpack_from('<8sIII', data)
    if (magic != b'EHRD0001' or before != len(source) or after != expected_size
            or not 52 <= before <= after <= 8*1024*1024 or count > 1024):
        raise ValueError('Invalid delta header')
    image = bytearray(source)
    pos, end = 20, 0
    for _ in range(count):
        if pos + 8 > len(data):
            raise ValueError('Truncated delta record')
        offset, size = struct.unpack_from('<II', data, pos)
        pos += 8
        if (not size or not end <= offset <= len(image) or offset + size > after
                or pos + size > len(data)):
            raise ValueError('Invalid delta record')
        end = offset + size
        image[offset:end] = data[pos:pos+size]
        pos += size
    if pos != len(data) or len(image) != after:
        raise ValueError('Trailing data or incomplete delta')
    return bytes(image)


def packaged_image(archive: zipfile.ZipFile, kind: str, source: bytes, gate_elf: Path) -> bytes:
    """Reconstruct the installed library from the ZIP, not the staged build output."""
    try:
        gate, symbols = gate_image(gate_elf)
        expected = patch(source, kind, gate, symbols)
    except (FileNotFoundError, KeyError, IndexError, struct.error) as exc:
        raise ValueError(f'Missing or invalid {kind} gate: {exc}') from exc

    rows = _member(archive, 'files/inputs', 4096).splitlines()
    records = {}
    outputs = set()
    for row in rows:
        parts = row.split(b'|')
        if (len(parts) != 3 or parts[0] not in (b'core', b'utils')
                or any(len(h) != 32 or any(c not in b'0123456789abcdef' for c in h)
                       for h in parts[1:])):
            raise ValueError('Invalid files/inputs identity')
        name, before, after = parts
        key, output = (name, before), (name, after)
        if key in records or output in outputs or before == after:
            raise ValueError('Ambiguous files/inputs identity')
        records[key] = after
        outputs.add(output)
    if set(records) & outputs:
        raise ValueError('Overlapping input and output identities')
    identity = fingerprint(source)
    key = kind.encode(), identity.encode()
    if records.get(key) != fingerprint(expected).encode():
        raise ValueError(f'Invalid files/inputs identity for {kind}')
    count = sum(name == kind.encode() for name, _ in records)
    filename = f'files/{kind}.delta' if count == 1 else f'files/{kind}.{identity}.delta'
    data = _member(archive, filename, 20 + 1024*8 + len(expected))
    image = _apply_delta(memoryview(data), source, len(expected))
    if kind == 'core':
        # These inputs map code at its file offset. Check independently of patch()'s site list.
        code = len(image) - len(gate)
        _, _, idle, teardown, session = PROFILES[profile_for_input(source, kind)]['core_sites']
        for site, name in ((idle, 'idle_gate'), (teardown, 'teardown_gate'),
                           (session, 'teardown_session_gate')):
            target = symbols.get(name, -1)
            if not 0 <= target < len(gate) or image[site:site+4] != branch(site, code + target):
                raise ValueError(f'Expected branch at {site:#x} to {name}')
    if image != expected:
        raise ValueError(f'Packaged {kind} differs from the current patch')
    return image


if __name__ == '__main__':
    import sys

    package, receiver, build = map(Path, sys.argv[1:])
    receiver_profile(receiver)
    with zipfile.ZipFile(package) as archive:
        for kind, library in LIBRARIES.items():
            packaged_image(archive, kind, (receiver/library).read_bytes(), build/f'{kind}.elf')
