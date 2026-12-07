# SPDX-License-Identifier: MIT
"""Conservative unencrypted ESP-IDF NVS v2 editor for disposable emulator flash.

Preserve page positions and unrelated bytes; no values in errors or diagnostics.
"""
import struct
import zlib

PAGE = 4096
ENTRY = 32


def crc(data):
    return struct.pack('<I', zlib.crc32(data, 0xffffffff) & 0xffffffff)


def entry(namespace, kind, key, payload, span=1, chunk=255):
    out = bytearray(b'\xff' * ENTRY)
    out[:4] = bytes((namespace, kind, span, chunk))
    out[8:24] = key.encode('ascii').ljust(16, b'\0')
    out[24:32] = payload.ljust(8, b'\xff')
    out[4:8] = crc(out[:4] + out[8:])
    return bytes(out)


class NVS:
    def __init__(self, data):
        self.data = bytearray(data)
        if not data or len(data) % PAGE:
            raise ValueError('unsupported NVS partition')
        self.records = []
        self.namespaces = {}
        pages = []
        for page in range(0, len(data), PAGE):
            header = data[page:page+32]
            if header == b'\xff' * 32:
                if data[page:page+PAGE] != b'\xff' * PAGE:
                    raise ValueError('invalid empty NVS page')
                continue
            state, seq = struct.unpack_from('<II', header)
            if state not in (0xfffffffe, 0xfffffffc) or header[8] != 0xfe or header[28:32] != crc(header[4:28]):
                raise ValueError('unsupported NVS page')
            pages.append((seq, page))
        for _, page in sorted(pages):
            slot = 0
            while slot < 126:
                pos = page + 64 + slot * ENTRY
                state = self.state(page, slot)
                e = data[pos:pos+ENTRY]
                if state != 2:
                    slot += 1
                    continue
                ns, kind, span, chunk = e[:4]
                if not span or slot + span > 126 or e[4:8] != crc(e[:4]+e[8:]):
                    raise ValueError('invalid NVS entry')
                if any(self.state(page, slot+i) != 2 for i in range(span)):
                    raise ValueError('incomplete NVS entry')
                try:
                    key = e[8:24].split(b'\0', 1)[0].decode('ascii')
                except UnicodeError:
                    raise ValueError('invalid NVS entry') from None
                payload = e[24:32]
                if kind in (0x21, 0x41, 0x42):
                    length = struct.unpack_from('<H', payload)[0]
                    value = data[pos+ENTRY:pos+ENTRY+length]
                    if length > (span-1)*ENTRY or payload[4:8] != crc(value):
                        raise ValueError('invalid NVS payload')
                else:
                    value = payload
                self.records.append((page, slot, span, ns, kind, key, chunk, bytes(value)))
                if ns == 0 and kind == 1:
                    self.namespaces[key] = value[0]
                slot += span

    def state(self, page, slot):
        return (self.data[page+32+slot//4] >> ((slot%4)*2)) & 3

    def values(self):
        names = {v: k for k, v in self.namespaces.items()}
        out = {}
        for _, _, _, ns, kind, key, chunk, value in self.records:
            if ns:
                out[(names.get(ns, ''), key, kind, chunk)] = value
        return out

    def blob(self, namespace, key):
        ns = self.namespaces.get(namespace)
        records = [r for r in self.records if r[3] == ns and r[5] == key and r[4] in (0x41, 0x48)]
        if not records:
            return None
        record = records[-1]
        if record[4] == 0x41:
            return record[7]
        length, count, start = struct.unpack_from('<IBB', record[7])
        values = self.values()
        chunks = [values.get((namespace, key, 0x42, start+i)) for i in range(count)]
        if not count or any(chunk is None for chunk in chunks):
            raise ValueError('incomplete NVS blob')
        value = b''.join(chunks)
        if len(value) != length:
            raise ValueError('invalid NVS blob size')
        return value

    def erase(self, namespace, key):
        ns = self.namespaces.get(namespace)
        for page, slot, span, n, _, k, _, _ in self.records:
            if n == ns and k == key:
                for i in range(slot, slot+span):
                    self.data[page+32+i//4] &= ~(3 << ((i%4)*2))
                # Erased entries are ignored by NVS; scrub their former payloads.
                pos = page+64+slot*ENTRY
                self.data[pos:pos+span*ENTRY] = b'\xff'*(span*ENTRY)

    def append(self, raw):
        span = len(raw)//ENTRY
        for page in range(0, len(self.data), PAGE):
            state = struct.unpack_from('<I', self.data, page)[0]
            if state == 0xffffffff:
                seq = max((struct.unpack_from('<I', self.data, p+4)[0]
                           for p in range(0, len(self.data), PAGE)
                           if self.data[p:p+32] != b'\xff'*32), default=-1)+1
                header = bytearray(b'\xff'*32)
                struct.pack_into('<II', header, 0, 0xfffffffe, seq)
                header[8] = 0xfe
                header[28:32] = crc(header[4:28])
                self.data[page:page+32] = header
            elif state != 0xfffffffe:
                continue
            for slot in range(127-span):
                if all(self.state(page, i) == 3 for i in range(slot, slot+span)):
                    pos = page+64+slot*ENTRY
                    self.data[pos:pos+len(raw)] = raw
                    for i in range(slot, slot+span):
                        self.data[page+32+i//4] &= ~(1 << ((i%4)*2))
                    return
        raise ValueError('NVS provisioning needs more free entries')

    def string(self, namespace, key, value):
        if namespace not in self.namespaces:
            ns = max(self.namespaces.values(), default=0)+1
            if ns >= 255:
                raise ValueError('NVS namespace limit')
            self.append(entry(0, 1, namespace, bytes((ns,))))
            self.namespaces[namespace] = ns
        self.erase(namespace, key)
        data = value.encode('ascii') + b'\0'
        span = 1+(len(data)+31)//32
        self.append(entry(self.namespaces[namespace], 0x21, key,
                          struct.pack('<HH', len(data), 0xffff)+crc(data), span)
                    + data.ljust((span-1)*ENTRY, b'\xff'))


def partition(flash):
    for pos in range(0x8000, 0x8c00, 32):
        e = flash[pos:pos+32]
        if e[:2] != b'\xaa\x50':
            break
        if e[2:4] == b'\x01\x02':
            offset, size = struct.unpack_from('<II', e, 4)
            if offset+size > len(flash):
                break
            return offset, size
    raise ValueError('NVS partition missing')


def provision(flash, auth, name, reader):
    offset, size = partition(flash)
    nvs = NVS(flash[offset:offset+size])
    for key in ('machine_pri', 'machine_pub', 'wg_private', 'wg_public'):
        nvs.erase('microlink', key)
    nvs.string('tailnet', 'auth_key', auth)
    nvs.string('tailnet', 'device_name', name)
    nvs.string('tailnet', 'reader_id', reader)
    out = bytearray(flash)
    out[offset:offset+size] = nvs.data
    return bytes(out)
