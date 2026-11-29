"""Read-only decoding of Olympus / OM 'OE' update containers and olycompress spans.

Adapted (decode paths only) from xulfr/caduceus-om5 tools/oly_container.py and tools/oly_compress.py
(Apache-2.0), which in turn follow the format as cakelesscoder/caduceus-ep7 and androidfanman/caduceus-om3
state it (Apache-2.0):

  component = 32-byte header | scrambled payload | 32-byte trailer
  header:  'OE', 2 model bytes, ..., u32 address at +8, u32 payload length at +12, u16 kind at +20
  payload: in each 16-byte group, decoded[i] = stored[PERM[i]] ^ 0xff
  trailer: header bytes 0..27 again, then a u32 that makes the sum of all LE u32 words zero

Nothing here writes firmware or knows whether a payload is safe to run.
"""
import hashlib
import struct

PERM = (1, 3, 0, 2, 6, 4, 7, 5, 11, 10, 9, 8, 13, 14, 12, 15)
_FLIP = bytes(b ^ 0xFF for b in range(256))
OLYCOMPRESS = b'olycompress' + b' ' * 5


def decode(data):
    if len(data) % 16:
        raise ValueError('payload length must be a multiple of 16')
    view = memoryview(bytes(data))
    out = bytearray(len(data))
    for i, src in enumerate(PERM):
        out[i::16] = view[src::16]
    return bytes(out.translate(_FLIP))


def _sum32(data):
    return sum(v[0] for v in struct.iter_unpack('<I', data)) & 0xFFFFFFFF


def parse(data):
    """(components, error). Components decoded before an unparseable region are still returned, with the
    error describing where parsing stopped, so partial support is explicit rather than silent."""
    components, offset = [], 0
    while offset < len(data):
        header = data[offset:offset + 32]
        if len(header) < 32 or header[:2] != b'OE':
            return components, 'no OE component at %#x' % offset
        size = struct.unpack_from('<I', header, 12)[0]
        end = offset + 64 + size
        if not size or size % 16 or end > len(data):
            return components, 'bad component length at %#x' % offset
        trailer = data[end - 32:end]
        if trailer[:28] != header[:28]:
            return components, 'header and trailer disagree at %#x' % offset
        payload = decode(data[offset + 32:end - 32])
        if (_sum32(header) + _sum32(payload) + _sum32(trailer)) & 0xFFFFFFFF:
            return components, 'checksum wrong at %#x' % offset
        components.append({
            'index': len(components), 'offset': offset,
            'model': header[2:4].hex(), 'address': struct.unpack_from('<I', header, 8)[0],
            'kind': struct.unpack_from('<H', header, 20)[0], 'bytes': size,
            'sha256': hashlib.sha256(payload).hexdigest(), 'payload': payload})
        offset = end
    return components, None


def _lz4(data, raw_size):
    pos, out = 0, bytearray()

    def length(value):
        nonlocal pos
        if value != 15:
            return value
        while True:
            n = data[pos]
            pos += 1
            value += n
            if n != 255:
                return value

    while pos < len(data):
        token = data[pos]
        pos += 1
        literals = length(token >> 4)
        out += data[pos:pos + literals]
        pos += literals
        if pos >= len(data) or len(out) >= raw_size:
            break
        offset = data[pos] | data[pos + 1] << 8
        pos += 2
        if not offset or offset > len(out):
            raise ValueError('invalid LZ4 match offset')
        match = length(token & 15) + 4
        start = len(out) - offset
        for i in range(match):  # overlapping copies are legal in LZ4
            out.append(out[start + i])
    return bytes(out[:raw_size])


def spans(stored):
    position, result = 0, []
    while (position := stored.find(OLYCOMPRESS, position)) >= 0:
        packed, raw = struct.unpack_from('<II', stored, position + 16)
        if stored[position + 24:position + 32] != bytes(8) or position + 32 + packed > len(stored) \
                or position + raw > len(stored):
            raise ValueError('invalid olycompress span at %#x' % position)
        result.append((position, packed, raw))
        position += raw
    return result


def expand(stored):
    """The component with every olycompress span expanded in place (same length), and the span list."""
    result, found = bytearray(stored), spans(stored)
    for position, packed, raw in found:
        result[position:position + raw] = _lz4(stored[position + 32:position + 32 + packed], raw)
    return bytes(result), [{'offset': p, 'packed': k, 'raw': r} for p, k, r in found]


def string_pointer_score(image, base, sample=400000):
    """Fraction of aligned LE32 words that land in the image and point exactly at the start of a printable
    string, for a candidate load BASE. The right base scores far higher than a wrong one; this is evidence for
    the base, not proof."""
    import re
    starts = {m.start() for m in re.finditer(rb'(?<![\x20-\x7e])[\x20-\x7e]{6,}\x00', image)}
    hits = total = 0
    end = base + len(image)
    limit = min(len(image) - 4, sample * 4)
    for (word,) in struct.iter_unpack('<I', image[:limit - limit % 4]):
        if base <= word < end:
            total += 1
            if word - base in starts:
                hits += 1
    return {'base': '0x%08x' % base, 'pointers': total, 'string_hits': hits,
            'score': round(hits / total, 4) if total else 0.0}


def infer_base(image, strings=3000, words=20000):
    """Most frequent (absolute pointer - string offset) difference: the load base that makes the most
    pointers land on string starts. Returns (base, votes, runner_up_votes). Inference, so callers record
    it as such and check it with string_pointer_score."""
    import re
    starts = [m.start() for m in re.finditer(rb'(?<![\x20-\x7e])[\x20-\x7e]{8,}\x00', image)][:strings]
    values = sorted({w for (w,) in struct.iter_unpack('<I', image[:len(image) // 4 * 4])
                     if 0x40000000 <= w < 0x90000000})
    values = values[::max(1, len(values) // words)]
    try:
        import numpy as np
        diffs = (np.array(values, dtype=np.int64)[:, None] - np.array(starts, dtype=np.int64)[None, :]).ravel()
        diffs = diffs[(diffs >= 0x40000000) & (diffs < 0x90000000)]
        found, counts = np.unique(diffs, return_counts=True)
        order = np.argsort(counts)[::-1]
        ranked = [(int(found[i]), int(counts[i])) for i in order[:2]]
    except ImportError:
        import collections
        counter = collections.Counter(v - s for v in values[::4] for s in starts[:750]
                                      if 0x40000000 <= v - s < 0x90000000)
        ranked = counter.most_common(2)
    if not ranked:
        return None, 0, 0
    return ranked[0][0], ranked[0][1], ranked[1][1] if len(ranked) > 1 else 0
