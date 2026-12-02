"""Prepare private native character buffers and call the player's morph ports.

Pointers are relocated only in the temporary process image. The returned model
keeps original file offsets, polygon streams, vertex indices and source identity.
This is an offline assembly operation, never a native resource import/writer.
"""
import math
from pathlib import Path
import struct
import subprocess
import tempfile

from . import native
from .character_assembly import node_records
from .formats import FormatError

RAM_BASE = 0x80000000
RAM_SIZE = 24 * 1024 * 1024
SMALL_TARGETS, SMALL_SOURCES = 0x804B0388, 0x804B03B0
BODY_TARGETS, BODY_SOURCES = 0x804B04C8, 0x804B06D0


def word(data, offset):
    if offset < 0 or offset + 4 > len(data):
        raise FormatError('Character pointer outside model payload')
    return struct.unpack_from('>I', data, offset)[0]


def put(data, offset, value):
    struct.pack_into('>I', data, offset, value)


def model_payload(data):
    from .model_export import bml, is_little_endian_nj, nj_to_gamecube
    chunks = [(m, p) for m, p in bml.iter_chunks(data) if m in (b'NJCM', b'GJCM')]
    if len(chunks) != 1 or chunks[0][0] != b'NJCM':
        raise FormatError('Expected one chunk-based NJCM character model')
    payload = chunks[0][1]
    if is_little_endian_nj(payload):
        payload = nj_to_gamecube(payload)
    if len(payload) > 1024 * 1024:
        raise FormatError('Character part exceeds the assembly budget')
    return bytes(payload)


def stream_layout(data, offset):
    """Morph traversal from 80187F8C/80188284, with bounds checked first."""
    result = []
    for _ in range(1000):
        kind = word(data, offset) & 255
        if kind == 255:
            return result
        if kind not in (0x29, 0x2C):
            raise FormatError('Unsupported vertex chunk in character morph')
        count = word(data, offset + 4) >> 16
        stride = 24 if kind == 0x29 else 28
        end = offset + 8 + count * stride
        if end > len(data):
            raise FormatError('Truncated character morph vertices')
        # Every position/normal is a finite native float; weight/index are packed.
        for vertex in range(offset + 8, end, stride):
            if not all(math.isfinite(v) for v in struct.unpack_from('>6f', data, vertex)):
                raise FormatError('Non-finite character morph vertex')
        result.append((kind, count))
        offset = end
    raise FormatError('Character morph chunk limit exceeded')


class ModelBuffer:
    def __init__(self, data):
        self.original = model_payload(data)
        self.nodes = node_records(self.original)
        self.pointers = {}
        self.layouts = []
        for node in self.nodes:
            at = node['offset']
            # Traversal has already checked the child/sibling node pointers.
            for field in (4, 0x2C, 0x30):
                self.pointers[at + field] = word(self.original, at + field)
            if not all(math.isfinite(v) for v in struct.unpack_from('>3f', self.original, at + 8)):
                raise FormatError('Non-finite character node position')
            if not all(math.isfinite(v) for v in struct.unpack_from('>3f', self.original, at + 0x20)):
                raise FormatError('Non-finite character node scale')
            model = node['model_offset']
            layout = None
            if model:
                if model + 0x18 > len(self.original):
                    raise FormatError('Character model header outside payload')
                for field in (0, 4):
                    pointer = word(self.original, model + field)
                    if pointer and pointer >= len(self.original):
                        raise FormatError('Character model stream outside payload')
                    self.pointers[model + field] = pointer
                if not all(math.isfinite(v) for v in struct.unpack_from('>4f',self.original,model+8)):
                    raise FormatError('Non-finite character model bounds')
                vertex = word(self.original, model)
                if vertex:
                    layout = stream_layout(self.original, vertex)
            self.layouts.append(layout)

    def relocated(self, address):
        out = bytearray(self.original)
        for field, pointer in self.pointers.items():
            if pointer:
                put(out, field, address + pointer)
        return out

    def restore(self, data, address):
        out = bytearray(data)
        if len(out) != len(self.original):
            raise FormatError('Character helper changed model allocation size')
        for field, pointer in self.pointers.items():
            if word(out, field) != (address + pointer if pointer else 0):
                raise FormatError('Character helper changed a topology pointer')
            put(out, field, pointer)
        return bytes(out)


def native_records(memory, address, model, base):
    """800A026C: {node,flags} records used by the native deformation loops."""
    for index, node in enumerate(model.nodes):
        at = node['offset']
        flags = (~node['flags']) & 7
        pointer = node['model_offset']
        if pointer:
            flags |= 8
            if word(model.original, pointer):
                flags |= 16
            if word(model.original, pointer + 4):
                flags |= 32
        if word(model.original, at + 0x2C):
            flags |= 64
        if word(model.original, at + 0x30):
            flags |= 128
        struct.pack_into('>2I', memory, address - RAM_BASE + index * 8, base + at, flags)


# PAL control plane, already proved against native weight traces for every regional stock appearance. Values are
# binary32, including the seam aliases. Shared by the deformation job and the recipe job (character_catalog.py).
SECTOR_TRIPLES = [(1, 3, 0), (0, 4, 3), (3, 5, 4), (1, 3, 2), (2, 6, 3), (3, 5, 6), (2, 6, 7), (8, 7, 2)]
SECTOR_POINTS = [(0, 0), (1/3, 0), (2/3, 0), (1/3, .5), (0, 1), (1/3, 1), (2/3, 1), (1, 1), (1, 0)]


def control_words():
    """(address, u32) pairs the morph routines read."""
    words = [(0x803F49E0, 0x43300000), (0x803F49E4, 0x80000000)]   # the packed-weight routine's fctiwz double bias
    for i, triple in enumerate(SECTOR_TRIPLES):
        words += [(0x8045DADC + i * 12 + k * 4, v) for k, v in enumerate(triple)]
    for i, point in enumerate(SECTOR_POINTS):
        words += [(0x8045DB3C + i * 8 + k * 4, struct.unpack('>I', struct.pack('>f', v))[0]) for k, v in enumerate(point)]
    words += [(0x80581B90, 0), (0x80581B94, 0x3F800000), (0x80581BA8, 0), (0x80581BAC, 0x3F800000),
              (0x80581BB0, 0x3F2AAAAB), (0x80581BB4, 0x40400000), (0x80581BB8, 0x3EAAAAAB), (0x80581BBC, 0xBF2AAAAB)]
    return words


def sector_shapes(sector):
    """Native shape IDs of a sector's triple, in blend order (80188460 maps 7 -> 4 and 8 -> 0)."""
    return [4 if v == 7 else 0 if v == 8 else v for v in SECTOR_TRIPLES[sector]]


def prepare_job(parts, sources, proportions):
    """parts: body/head file bytes; sources: three {shape,head,body} file pairs.

    Shape IDs retain native identity; selecting by array/load priority would
    silently associate the wrong geometry with each barycentric weight.
    """
    if set(parts) != {'body', 'head'} or len(sources) != 3:
        raise FormatError('A character morph needs body/head and three source pairs')
    if len(proportions) != 2 or not all(math.isfinite(v) and abs(v)<=3.4028234663852886e38 for v in proportions):
        raise FormatError('Invalid character proportions')
    ids = [source['shape'] for source in sources]
    if len(set(ids)) != 3 or any(type(v) is not int or not 0 <= v < 7 for v in ids):
        raise FormatError('Invalid native character shape identities')
    targets = {role: ModelBuffer(data) for role, data in parts.items()}
    models = {source['shape']: {role: ModelBuffer(source[role]) for role in ('head', 'body')}
              for source in sources}
    for role in ('head', 'body'):
        target = targets[role]
        count = len(target.nodes)
        if (role == 'body' and count != 64) or (role == 'head' and not 1 <= count <= 5):
            raise FormatError('Character model hierarchy differs from native morph layout')
        for model in (pair[role] for pair in models.values()):
            if len(model.nodes) != count:
                raise FormatError('Base part and morph have different node counts')
            for i, node in enumerate(target.nodes):
                if node['model_offset'] and not model.nodes[i]['model_offset']:
                    raise FormatError('Morph lacks a required model node')
                if target.layouts[i] is not None and target.layouts[i] != model.layouts[i]:
                    raise FormatError('Base part and morph vertex layouts differ')
    memory = bytearray(RAM_SIZE)
    for address, bits in control_words():
        put(memory, address - RAM_BASE, bits)
    struct.pack_into('>2f', memory, 0x1700000, *proportions)
    allocation = 0x80800000
    output = []
    def place(model, table):
        nonlocal allocation
        address = allocation
        allocation += (len(model.original) + 31) & ~31
        if allocation >= 0x81600000:
            raise FormatError('Character assembly memory budget exceeded')
        memory[address - RAM_BASE:address - RAM_BASE + len(model.original)] = model.relocated(address)
        native_records(memory, table, model, address)
        return address
    for role in ('body', 'head'):
        model = targets[role]
        address = place(model, BODY_TARGETS if role == 'body' else SMALL_TARGETS)
        output.append((role, address, model))
    for shape, pair in models.items():
        place(pair['body'], BODY_SOURCES + shape * 0x208)
        place(pair['head'], SMALL_SOURCES + shape * 0x28)
    # Validate that the native-selected sector actually uses these three IDs.
    # The helper repeats this check before entering native pointer traversal.
    return memory, output


def job_bytes(memory, output):
    header = b'CMORPH01' + struct.pack('>I', len(output))
    header += b''.join(struct.pack('>2I', address, len(model.original)) for _, address, model in output)
    return header + memory


def result_parts(data, output):
    if data[:8] != b'CMRESULT' or word(data, 8) != len(output):
        raise FormatError('Invalid character helper result')
    at, result = 12, {}
    for role, address, model in output:
        got, size = word(data, at), word(data, at + 4)
        at += 8
        if got != address or size != len(model.original) or at + size > len(data):
            raise FormatError('Invalid character helper output allocation')
        result[role] = model.restore(data[at:at + size], address)
        at += size
    if at != len(data):
        raise FormatError('Trailing character helper result data')
    return result


def deform(parts, sources, proportions, bridge=None):
    bridge = Path(bridge) if bridge else native.bridge_path('character_bridge')
    if not bridge.is_file():
        raise FormatError(native.BUILD_HINT + ' to build the character deformation helper')
    memory, output = prepare_job(parts, sources, proportions)
    with tempfile.TemporaryDirectory(prefix='caelum_character_') as folder:
        folder = Path(folder)
        job, result = folder / 'input.bin', folder / 'output.bin'
        job.write_bytes(job_bytes(memory, output))
        run = subprocess.run([str(bridge.resolve()), str(job), str(result)], capture_output=True, timeout=20,
                             creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
        if run.returncode or run.stderr:
            raise FormatError(run.stderr.decode('utf-8', 'replace')[-1500:] or 'Character deformation failed')
        return result_parts(result.read_bytes(), output)
