"""Patch only application-identity attributes in Android binary XML."""
import struct

ANDROID = 'http://schemas.android.com/apk/res/android'
NONE = 0xffffffff


def u16(data, offset):
    return struct.unpack_from('<H', data, offset)[0]


def u32(data, offset):
    return struct.unpack_from('<I', data, offset)[0]


def chunks(data):
    if u16(data, 0) != 3 or u16(data, 2) != 8 or u32(data, 4) != len(data):
        raise ValueError('Not a complete binary XML document')
    offset = 8
    while offset < len(data):
        kind, header, size = struct.unpack_from('<HHI', data, offset)
        if header < 8 or size < header or offset + size > len(data):
            raise ValueError('Invalid binary XML chunk')
        yield kind, offset, header, size
        offset += size
    if offset != len(data):
        raise ValueError('Trailing binary XML data')


def read_length(data, offset, utf8):
    if utf8:
        n = data[offset]
        return (((n & 127) << 8) | data[offset + 1], offset + 2) if n & 128 else (n, offset + 1)
    n = u16(data, offset)
    return (((n & 32767) << 16) | u16(data, offset + 2), offset + 4) if n & 32768 else (n, offset + 2)


def encode_length(n, utf8):
    if utf8:
        if n > 32767:
            raise ValueError('UTF8 string too long')
        return bytes([(n >> 8) | 128, n & 255]) if n > 127 else bytes([n])
    return struct.pack('<HH', (n >> 16) | 32768, n & 65535) if n > 32767 else struct.pack('<H', n)


def pool_info(data):
    found = [(off, h, size) for kind, off, h, size in chunks(data) if kind == 1]
    if len(found) != 1:
        raise ValueError('Expected one string pool')
    off, header, size = found[0]
    if header != 28:
        raise ValueError('Unsupported string pool header')
    count, styles, flags, start, style_start = struct.unpack_from('<IIIII', data, off + 8)
    utf8 = bool(flags & 256)
    strings = []
    for index in range(count):
        pos = off + start + u32(data, off + header + index * 4)
        length, pos = read_length(data, pos, utf8)
        if utf8:
            byte_length, pos = read_length(data, pos, True)
            value = data[pos:pos + byte_length].decode('utf-8')
            if data[pos + byte_length] != 0:
                raise ValueError('Invalid UTF8 terminator')
        else:
            value = data[pos:pos + length * 2].decode('utf-16-le')
            if u16(data, pos + length * 2) != 0:
                raise ValueError('Invalid UTF16 terminator')
        strings.append(value)
    return off, header, size, count, styles, flags, start, style_start, strings


def attributes(data):
    strings = pool_info(data)[-1]
    for kind, off, header, size in chunks(data):
        if kind != 0x102:
            continue
        if header != 16:
            raise ValueError('Unsupported XML node header')
        ns, tag, start, attr_size, count = struct.unpack_from('<IIHHH', data, off + 16)
        if attr_size != 20 or off + 16 + start + count * attr_size > off + size:
            raise ValueError('Unsupported XML attribute layout')
        for i in range(count):
            pos = off + 16 + start + i * attr_size
            attr_ns, name, raw = struct.unpack_from('<III', data, pos)
            value_size, zero, value_type, value = struct.unpack_from('<HBBI', data, pos + 12)
            if value_size != 8 or zero:
                raise ValueError('Unsupported typed attribute')
            text = strings[value] if value_type == 3 else (strings[raw] if raw != NONE else value)
            yield {'tag': strings[tag], 'namespace': None if attr_ns == NONE else strings[attr_ns],
                   'name': strings[name], 'value': text, 'type': value_type, 'offset': pos, 'raw': raw}


def parse_manifest(data):
    return [{k: v for k, v in attr.items() if k not in ('offset', 'raw')} for attr in attributes(data)]


def patch_manifest(data, old, new):
    info = pool_info(data)
    off, header, size, count, style_count, flags, start, style_start, strings = info
    patched = bytearray(data)
    additions = []
    audit = []
    for attr in attributes(data):
        value = attr['value']
        if not isinstance(value, str):
            continue
        replacement = None
        if attr['tag'] == 'manifest' and attr['namespace'] is None and attr['name'] == 'package':
            if value != old:
                raise ValueError('Unexpected original package')
            replacement = new
        elif attr['namespace'] == ANDROID:
            if attr['name'] == 'authorities':
                parts = value.split(';')
                replacement = ';'.join(new + s[len(old):] if s == old or s.startswith(old + '.') else s for s in parts)
            elif attr['name'] in ('name', 'permission', 'readPermission', 'writePermission') and (
                    attr['tag'] in ('permission', 'permission-tree', 'permission-group', 'uses-permission', 'uses-permission-sdk-23')
                    or attr['name'] != 'name') and (value == old or value.startswith(old + '.')):
                replacement = new + value[len(old):]
            elif attr['name'] == 'host' and value == 'cct.' + old:
                replacement = 'cct.' + new
            elif attr['name'] == 'name' and attr['tag'] in ('application', 'activity', 'activity-alias', 'service', 'receiver', 'provider'):
                if value.startswith('.'):
                    replacement = old + value
                elif '.' not in value:
                    replacement = old + '.' + value
            elif attr['name'] == 'targetActivity':
                if value.startswith('.'):
                    replacement = old + value
                elif '.' not in value:
                    replacement = old + '.' + value
            elif attr['name'] == 'taskAffinity' and (value == old or value.startswith(old + '.')):
                replacement = new + value[len(old):]
        if replacement is None or replacement == value:
            continue
        if attr['type'] != 3:
            raise ValueError('Identity attribute is not a string')
        if replacement in strings:
            index = strings.index(replacement)
        elif replacement in additions:
            index = count + additions.index(replacement)
        else:
            index = count + len(additions)
            additions.append(replacement)
        pos = attr['offset']
        if attr['raw'] != NONE:
            struct.pack_into('<I', patched, pos + 8, index)
        struct.pack_into('<I', patched, pos + 16, index)
        audit.append({'tag': attr['tag'], 'name': attr['name'], 'before': value, 'after': replacement})
    if not any(a['tag'] == 'manifest' and a['name'] == 'package' for a in audit):
        raise ValueError('Package attribute not patched')
    # Append strings, retaining all original indices and style contents.
    utf8 = bool(flags & 256)
    original_end = style_start if style_start else size
    string_data = bytearray(data[off + start:off + original_end])
    offsets = [u32(data, off + header + i * 4) for i in range(count)]
    for value in additions:
        offsets.append(len(string_data))
        utf16_length = len(value.encode('utf-16-le')) // 2
        if utf8:
            encoded = value.encode('utf-8')
            string_data += encode_length(utf16_length, True) + encode_length(len(encoded), True) + encoded + b'\0'
        else:
            string_data += encode_length(utf16_length, False) + value.encode('utf-16-le') + b'\0\0'
    while len(string_data) % 4:
        string_data.append(0)
    style_offsets = data[off + header + count * 4:off + header + (count + style_count) * 4]
    style_data = data[off + style_start:off + size] if style_start else b''
    new_start = header + (len(offsets) + style_count) * 4
    new_style_start = new_start + len(string_data) if style_start else 0
    new_size = new_start + len(string_data) + len(style_data)
    new_pool = struct.pack('<HHIIIIII', 1, header, new_size, len(offsets), style_count,
                           flags & ~1, new_start, new_style_start)
    new_pool += struct.pack('<' + 'I' * len(offsets), *offsets) + style_offsets + string_data + style_data
    result = bytearray(patched[:off] + new_pool + patched[off + size:])
    struct.pack_into('<I', result, 4, len(result))
    before, after = parse_manifest(data), parse_manifest(result)
    if len(before) != len(after) or sum(a != b for a, b in zip(before, after)) != len(audit):
        raise ValueError('Unexpected semantic difference')
    return bytes(result), audit
