"""Execute ARM gates from the current install ZIP: python tests/test_gates.py (requires Unicorn)."""
import configparser
import os
from pathlib import Path
import struct
import sys
import unittest
import zipfile

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / '.local/testdeps'), str(ROOT / 'tools')]
try:
    from unicorn import Uc, UC_ARCH_ARM, UC_MODE_THUMB, UC_HOOK_CODE
    from unicorn.arm_const import (
        UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2, UC_ARM_REG_R3,
        UC_ARM_REG_R4, UC_ARM_REG_R5, UC_ARM_REG_R6, UC_ARM_REG_R7,
        UC_ARM_REG_R8, UC_ARM_REG_R9, UC_ARM_REG_R10, UC_ARM_REG_R11,
        UC_ARM_REG_R12, UC_ARM_REG_SP, UC_ARM_REG_LR, UC_ARM_REG_PC, UC_ARM_REG_CPSR,
    )
except ImportError as error:
    raise RuntimeError('Unicorn is required; use the test-only .local/testdeps environment') from error
from native_patch import Elf, gate_image, packaged_image, PROFILES, receiver_profile

REGS = [UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2, UC_ARM_REG_R3,
        UC_ARM_REG_R4, UC_ARM_REG_R5, UC_ARM_REG_R6, UC_ARM_REG_R7,
        UC_ARM_REG_R8, UC_ARM_REG_R9, UC_ARM_REG_R10, UC_ARM_REG_R11,
        UC_ARM_REG_R12, UC_ARM_REG_SP, UC_ARM_REG_LR]
STACK = 0x70008000
OBJECT = 0x71000100
RETURN = 0x72000000
HANDLER = RETURN + 0x100


class Machine:
    def __init__(self, image):
        self.uc = Uc(UC_ARCH_ARM, UC_MODE_THUMB)
        elf = Elf(image)
        pages = set()
        for p in elf.ph:
            if p[0] != 1:
                continue
            for page in range(p[2] & ~4095, (p[2] + p[5] + 4095) & ~4095, 4096):
                if page not in pages:
                    self.uc.mem_map(page, 4096)
                    pages.add(page)
            self.uc.mem_write(p[2], image[p[1]:p[1] + p[4]])
        self.uc.mem_map(STACK - 0x8000, 0x10000)
        self.uc.mem_map(OBJECT & ~4095, 8192)
        self.uc.mem_map(RETURN, 4096)
        self.uc.mem_write(STACK - 256, bytes(range(256)) * 3)
        self.uc.mem_write(OBJECT, bytes([0xa5]) * 256)
        for i in range(13):
            self.set(i, 0x11110000 + i * 0x101)
        self.set(13, STACK)
        self.set(14, RETURN | 1)
        self.calls = []

    def get(self, i):
        return self.uc.reg_read(REGS[i])

    def set(self, i, value):
        self.uc.reg_write(REGS[i], value)

    def words(self, address, count):
        return struct.unpack('<' + 'I' * count, self.uc.mem_read(address, count * 4))

    def put(self, address, *values):
        self.uc.mem_write(address, struct.pack('<' + 'I' * len(values), *values))

    def registers(self):
        return [self.get(i) for i in range(15)]

    def external_return(self, result):
        # AAPCS permits every external callee to destroy these scratch registers.
        for i in (1, 2, 3, 12):
            self.set(i, 0xcafe0000 + i)
        self.set(0, result)
        self.uc.reg_write(UC_ARM_REG_PC, self.get(14))

    def run(self, start, stops, externals=None):
        externals = externals or {}
        self.stopped = None

        def instruction(uc, address, size, _):
            if address in stops:
                self.stopped = address
                uc.emu_stop()
            elif address in externals:
                self.calls.append(address)
                externals[address](self)

        hook = self.uc.hook_add(UC_HOOK_CODE, instruction)
        try:
            self.uc.emu_start(start | 1, RETURN + 0x1000, count=1000)
        finally:
            self.uc.hook_del(hook)
        if self.stopped is None:
            raise AssertionError('Gate did not reach a stock continuation or return in 1000 instructions')
        return self.stopped


class GateTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.images = {}
        metadata = configparser.ConfigParser(interpolation=None)
        metadata.read(ROOT / 'package/NEMESIS.data', encoding='utf-8')
        identity = metadata['nemesis']
        package = ROOT / 'dist' / f'{identity["id"]}-{identity["package-version"]}.zip'
        receiver = Path(os.environ.get("EHR_RECEIVER_DIR", ROOT / ".local/car"))
        cls.profile = PROFILES[receiver_profile(receiver)]
        inputs = {kind: (receiver / f'libCarPlay{kind.title()}.so',
                         ROOT / '.local/build' / f'{kind}.elf') for kind in ('core', 'utils')}
        required = [package, *inputs['core'], *inputs['utils']]
        missing = [str(path) for path in required if not path.is_file()]
        if missing:
            raise RuntimeError('Build the install ZIP and gate ELFs and provide authorized local firmware first; missing: '
                               + ', '.join(missing))
        with zipfile.ZipFile(package) as archive:
            for kind, (library, gate_elf) in inputs.items():
                original = library.read_bytes()
                revised = packaged_image(archive, kind, original, gate_elf)
                _, symbols = gate_image(gate_elf)
                elf = Elf(revised)
                segment = [p for p in elf.ph if p[0] == 1][-1]
                code = segment[2] + elf.phnum * 32
                table_address = code + symbols['gate_table']
                offsets = struct.unpack_from('<11I' if kind == 'core' else '<7I',
                                             revised, elf.offset(table_address))
                table = [(table_address + offset) & 0xffffffff for offset in offsets]
                cls.images[kind] = original, revised, table

    def machine(self, kind, original=False):
        return Machine(self.images[kind][0 if original else 1])

    def test_primary_width_height_only_writes_normal_fields(self):
        m = self.machine('utils')
        m.set(0, OBJECT)
        m.set(1, 1920)
        m.set(2, 720)
        before = m.registers()
        expected = bytearray(m.uc.mem_read(OBJECT, 256))
        struct.pack_into('<II', expected, 0x1c, 1920, 720)
        m.run(self.profile["utils_sites"][0], {RETURN})
        self.assertEqual(m.registers(), before)
        self.assertEqual(m.uc.mem_read(OBJECT, 256), expected)
        self.assertEqual(m.calls, [])

    def test_primary_video_prologues_match_stock_exactly(self):
        _, process, start, stop = self.profile["utils_sites"]
        for site, resume in [(start, start+6), (stop, stop+4), (process, process+4)]:
            with self.subTest(site=hex(site)):
                machines = [self.machine('utils', original=value) for value in (True, False)]
                for m in machines:
                    m.set(0, OBJECT)
                    m.put(OBJECT + 8, 0x12345678)
                    args = m.registers()[:4]
                    def stock_start(cpu):
                        self.assertEqual(cpu.registers()[:4], args)
                        self.assertEqual(cpu.get(13), STACK - 8)
                        self.assertEqual(cpu.words(STACK - 8, 2), (args[3], RETURN | 1))
                        cpu.external_return(0x7351)
                    m.run(site, {resume}, {self.profile["stock_start"] & ~1: stock_start})
                stock, gated = machines
                # LR/r12 are call scratch; the original saved LR and complete stack must match.
                self.assertEqual(gated.registers()[:12], stock.registers()[:12])
                self.assertEqual(gated.get(13), stock.get(13))
                sp = stock.get(13)
                self.assertEqual(gated.uc.mem_read(sp, STACK + 256 - sp),
                                 stock.uc.mem_read(sp, STACK + 256 - sp))
                self.assertEqual(gated.uc.mem_read(OBJECT, 256), stock.uc.mem_read(OBJECT, 256))
                self.assertEqual(gated.calls, stock.calls)

    def test_secondary_dispatch_and_missing_symbols(self):
        bridge, process, start, stop = self.profile['utils_sites']
        lookup_plt = self.profile['dlsym_plt']
        for site, symbol in [(bridge, 'ehr_dispatch'), (start, 'ehr_screen_start'),
                             (stop, 'ehr_screen_stop'), (process, 'ehr_screen_process')]:
            for available in (True, False):
                with self.subTest(symbol=symbol, available=available):
                    m = self.machine('utils')
                    m.set(0, 1 if site == bridge else OBJECT)
                    m.put(OBJECT + 8, 1)
                    args = m.registers()
                    state = bytes(m.uc.mem_read(OBJECT, 256))
                    stack = bytes(m.uc.mem_read(STACK, 256))
                    def lookup(cpu):
                        self.assertEqual(cpu.get(0), 0xffffffff)
                        name = bytes(cpu.uc.mem_read(cpu.get(1), 64)).split(b'\0')[0]
                        self.assertEqual(name.decode('ascii'), symbol)
                        self.assertEqual(cpu.get(13) % 8, 0)
                        cpu.external_return(HANDLER | 1 if available else 0)
                    def handler(cpu):
                        self.assertEqual(cpu.registers()[:12], args[:12])
                        self.assertEqual(cpu.get(13), STACK)
                        self.assertEqual(cpu.get(14), RETURN | 1)
                        self.assertEqual(cpu.uc.mem_read(STACK, 256), stack)
                        cpu.external_return(0x7654)
                    m.run(site, {RETURN}, {lookup_plt: lookup, HANDLER: handler})
                    expected = 0x7654 if available else (0 if site == bridge else 0xffffe5d4)
                    self.assertEqual(m.get(0), expected)
                    self.assertEqual(m.registers()[4:12], args[4:12])
                    self.assertEqual(m.get(13), STACK)
                    self.assertEqual(m.uc.mem_read(STACK, 256), stack)
                    self.assertEqual(m.uc.mem_read(OBJECT, 256), state)
                    self.assertEqual(m.calls, [lookup_plt, HANDLER] if available else [lookup_plt])

    def test_core_info_original_result_and_arguments(self):
        original, revised, table = self.images['core']
        info_site = (table[1] & ~1) - 4
        for result in (0, OBJECT):
            with self.subTest(result=result):
                m = self.machine('core')
                args = m.registers()
                stack = bytes(m.uc.mem_read(STACK, 256))
                def info(cpu):
                    self.assertEqual(cpu.registers()[:4], args[:4])
                    cpu.external_return(result)
                def bridge(cpu):
                    self.assertEqual(cpu.registers()[:3], [1, 1, result])
                    self.assertEqual(cpu.get(13) % 8, 0)
                    cpu.external_return(0xdead)
                m.run(info_site, {table[1] & ~1}, {table[0] & ~1: info, table[2] & ~1: bridge})
                self.assertEqual(m.get(0), result)
                self.assertEqual(m.registers()[4:12], args[4:12])
                self.assertEqual(m.get(13), STACK)
                self.assertEqual(m.get(14), args[14])
                self.assertEqual(m.uc.mem_read(STACK, 256), stack)
                self.assertEqual(m.calls, [table[0] & ~1] + ([table[2] & ~1] if result else []))

    def test_core_setup_stack_arguments_and_untouched_registers(self):
        m = self.machine('core')
        table = self.images['core'][2]
        m.put(STACK + 0x70, 0x10203040)
        m.put(STACK + 0x58, 0x50607080)
        before = m.registers()
        stack = bytes(m.uc.mem_read(STACK, 256))
        def bridge(cpu):
            self.assertEqual(cpu.registers()[:2], [1, 2])
            self.assertEqual(cpu.words(cpu.get(2), 2), (0x10203040, 0x50607080))
            self.assertEqual(cpu.get(13) % 8, 0)
            cpu.external_return(0xdead)
        m.run(self.profile["core_sites"][0], {table[4] & ~1}, {table[2] & ~1: bridge})
        before[0] = table[3]
        self.assertEqual(m.registers(), before)
        self.assertEqual(m.uc.mem_read(STACK, 256), stack)
        self.assertEqual(m.calls, [table[2] & ~1])

    def test_core_stream_handled_and_unhandled_resume(self):
        table = self.images['core'][2]
        for handled in (0, 1, 0x7351):
            with self.subTest(handled=handled):
                m = self.machine('core')
                m.put(STACK + 0x58, 0x50607080)
                before = m.registers()
                stack = bytes(m.uc.mem_read(STACK, 256))
                def bridge(cpu):
                    self.assertEqual(cpu.registers()[:2], [1, 3])
                    self.assertEqual(cpu.words(cpu.get(2), 4),
                                     (before[11], before[7], 0x50607080, before[10]))
                    self.assertEqual(cpu.get(13) % 8, 0)
                    cpu.external_return(handled)
                destination = m.run(self.profile["core_sites"][1], {table[5] & ~1, table[6] & ~1},
                                    {table[2] & ~1: bridge})
                self.assertEqual(destination, table[6 if handled else 5] & ~1)
                before[0] = handled if handled else table[3]
                self.assertEqual(m.registers(), before)
                self.assertEqual(m.uc.mem_read(STACK, 256), stack)
                self.assertEqual(m.calls, [table[2] & ~1])

    def _idle_bridge(self, owner, response):
        def bridge(cpu):
            self.assertEqual(cpu.registers()[:2], [1, 4])
            self.assertEqual(cpu.words(cpu.get(2), 1), (owner,))
            self.assertEqual(cpu.get(13) % 8, 0)
            cpu.external_return(response)
        return bridge

    def test_core_idle_predicate_counts_alternate_only_without_audio_or_primary(self):
        bridge_address = self.images['core'][2][2] & ~1
        for main, alt, primary, registered in ((0, 0, 0, 0), (0, 0, 0, 1),
                                               (1, 0, 0, 0), (0, 1, 0, 0), (0, 0, 1, 0)):
            with self.subTest(main=main, alt=alt, primary=primary, registered=registered):
                stock, gated = self.machine('core', original=True), self.machine('core')
                for m in (stock, gated):
                    m.set(0, OBJECT)
                    m.put(OBJECT + 0x3ec, main)
                    m.put(OBJECT + 0xaa4, alt)
                    m.uc.mem_write(OBJECT + 0x16c4, bytes([primary]))
                entry = self.profile["private_core"][2] & ~1
                resume = entry + 0x30
                stock.run(entry, {resume})
                gated.run(entry, {resume}, {bridge_address: self._idle_bridge(OBJECT, registered)})
                stock_idle = not (main or alt or primary)
                self.assertEqual(stock.words(stock.get(13) + 0x1c, 1), (int(stock_idle),))
                self.assertEqual(gated.words(gated.get(13) + 0x1c, 1), (int(stock_idle and not registered),))
                self.assertEqual(gated.calls, [bridge_address] if stock_idle else [])

    def test_core_idle_screen_preserves_primary_flag_and_counts_owner(self):
        table = self.images['core'][2]
        site = self.profile["core_sites"][2]
        self.assertEqual(table[7], site+7)
        resume = table[7] & ~1
        bridge_address = table[2] & ~1
        flag = OBJECT + 0x16c4
        # Distinguish the original load base from the callback's r10 argument.
        owner = OBJECT + 0x100
        for raw_flag, response in ((0, 0), (0, 1), (0, 0x7351), (0xa5, 0)):
            with self.subTest(raw_flag=raw_flag, response=response):
                stock, gated = self.machine('core', original=True), self.machine('core')
                flag_word = 0x12345600 | raw_flag
                for m in (stock, gated):
                    m.set(0, OBJECT)
                    m.set(10, owner)
                    m.put(flag, flag_word)
                stack = bytes(gated.uc.mem_read(STACK, 256))

                stock.run(site, {resume})
                gated.run(site, {resume}, {bridge_address: self._idle_bridge(owner, response)})
                expected = stock.registers()
                if not raw_flag and response:
                    expected[6] = 1
                self.assertEqual(gated.registers(), expected)
                self.assertTrue(gated.uc.reg_read(UC_ARM_REG_CPSR) & 0x20)
                self.assertEqual(gated.uc.mem_read(STACK, 256), stack)
                self.assertEqual(gated.words(flag, 1), (flag_word,))
                self.assertEqual(gated.calls, [] if raw_flag else [bridge_address])

    def test_core_teardown_resumes_stock_unless_owner_handles_type_111(self):
        table = self.images['core'][2]
        site = self.profile["core_sites"][3]
        self.assertEqual(table[8:10], [self.profile["handled_teardown"], site+5])
        handled_resume, stock_resume = table[8] & ~1, table[9] & ~1
        bridge_address = table[2] & ~1
        for stream_type, response in ((111, 1), (111, 0), (110, 1), (112, 1)):
            with self.subTest(stream_type=stream_type, response=response):
                stock, gated = self.machine('core', original=True), self.machine('core')
                for m in (stock, gated):
                    m.set(5, OBJECT)
                    m.set(12, stream_type)
                before = gated.registers()
                stack = bytes(gated.uc.mem_read(STACK, 256))

                def bridge(cpu):
                    self.assertEqual(cpu.registers()[:2], [1, 5])
                    self.assertEqual(cpu.words(cpu.get(2), 1), (OBJECT,))
                    self.assertEqual(cpu.get(13) % 8, 0)
                    cpu.external_return(response)

                stock.run(site, {stock_resume})
                destination = gated.run(site, {handled_resume, stock_resume},
                                        {bridge_address: bridge})
                handled = stream_type == 111 and response == 1
                self.assertEqual(destination, handled_resume if handled else stock_resume)
                self.assertEqual(gated.registers(), before if handled else stock.registers())
                self.assertTrue(gated.uc.reg_read(UC_ARM_REG_CPSR) & 0x20)
                self.assertEqual(gated.uc.mem_read(STACK, 256), stack)
                self.assertEqual(gated.calls, [bridge_address] if stream_type == 111 else [])

    def test_core_full_teardown_always_replays_stock_arguments(self):
        table = self.images['core'][2]
        site = self.profile["core_sites"][4]
        self.assertEqual(table[10], site+5)
        resume = table[10] & ~1
        bridge_address = table[2] & ~1
        nzcvq = 0xf8000000
        flags = 0xa8000000
        stock = self.machine('core', original=True)
        stock.set(5, OBJECT)
        stock.run(site, {resume})
        expected = stock.registers()
        for response in (0, 1):
            with self.subTest(response=response):
                gated = self.machine('core')
                gated.set(5, OBJECT)
                stack = bytes(gated.uc.mem_read(STACK, 256))
                cpsr = gated.uc.reg_read(UC_ARM_REG_CPSR)
                gated.uc.reg_write(UC_ARM_REG_CPSR, (cpsr & ~nzcvq) | flags)

                def bridge(cpu):
                    self.assertEqual(cpu.registers()[:2], [1, 5])
                    self.assertEqual(cpu.words(cpu.get(2), 1), (OBJECT,))
                    self.assertEqual(cpu.get(13) % 8, 0)
                    cpsr = cpu.uc.reg_read(UC_ARM_REG_CPSR)
                    cpu.uc.reg_write(UC_ARM_REG_CPSR, (cpsr & ~nzcvq) | (nzcvq ^ flags))
                    cpu.external_return(response)

                gated.run(site, {resume}, {bridge_address: bridge})
                self.assertEqual(gated.registers(), expected)
                cpsr = gated.uc.reg_read(UC_ARM_REG_CPSR)
                self.assertTrue(cpsr & 0x20)
                self.assertEqual(cpsr & nzcvq, flags)
                self.assertEqual(gated.uc.mem_read(STACK, 256), stack)
                self.assertEqual(gated.calls, [bridge_address])


if __name__ == '__main__':
    unittest.main()
