"""DXF path of the bridge (no AutoCAD): bridge/dxf_sketch.py must build the same sketch graph as ACEXPORT.

Needs ezdxf (pip install ezdxf). The last part also runs the model when
  SKETCHCONCEPT_REPO=/path/to/SketchConcept  SKETCHCONCEPT_PYTHON=/path/to/python (with torch)
are set; without a checkpoint it uses --random-init.
"""
import json, math, os, subprocess, sys, tempfile
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(HERE, '..', 'bridge'))
try:
    import ezdxf
except ImportError:
    print('SKIP: pip install ezdxf'); sys.exit(0)
import minilisp as ml
import dxf_sketch

fails = 0


def check(name, ok, info=''):
    global fails
    print(('PASS ' if ok else 'FAIL ') + name + ('' if ok else '  ' + str(info)))
    fails += not ok


# One drawing, described once and built twice: as mocked AutoCAD objects for ACEXPORT, and as DXF.
SHAPES = [
    ('poly', [(0, 0), (0.6, 0), (0.6, 0.2), (0, 0.2)], [0, 1, 0, 1], True),    # slot (CCW bulges)
    ('poly', [(1, 0), (2, 0), (2, 0.5), (1, 0.5)], [0, 0, 0, 0], True),        # rectangle
    ('circle', (1.5, 0.25), 0.05),                                             # hole
    ('circle', (0.3, 0.1), 0.05),                                              # equal hole
    ('circle', (1.5, 0.25), 0.1),                                              # concentric with hole
    ('line', (3, 0), (4, 0)),                                                  # U: line - arc - line
    ('arc', (4, 0.5), 0.5, -90, 90),
    ('line', (4, 1), (3, 1)),
    ('line', (3, 0), (3, 1)),
    ('poly', [(0, 2), (1, 2), (1.5, 2.5)], [-1, 0, 0], False),                 # open, CW bulge
    ('line', (6, 6), (6, 6)),                                                  # zero length: dropped
    ('point', (5, 5)),
]


def lisp_entities():
    out = []
    for s in SHAPES:
        if s[0] == 'poly':
            out.append(ml.Poly(s[1], s[2], closed=s[3]))
        elif s[0] == 'circle':
            out.append(ml.Circle(s[1], s[2]))
        elif s[0] == 'line':
            out.append(ml.Line(s[1], s[2]))
        elif s[0] == 'arc':
            out.append(ml.Arc(s[1], s[2], math.radians(s[3]), math.radians(s[4])))
        else:
            out.append(ml.Point(s[1]))
    return out


def write_dxf(path):
    doc = ezdxf.new()
    msp = doc.modelspace()
    for s in SHAPES:
        if s[0] == 'poly':
            msp.add_lwpolyline([(x, y, 0, 0, b) for (x, y), b in zip(s[1], s[2])], format='xyseb', close=s[3])
        elif s[0] == 'circle':
            msp.add_circle(s[1], s[2])
        elif s[0] == 'line':
            msp.add_line(s[1], s[2])
        elif s[0] == 'arc':
            msp.add_arc(s[1], s[2], s[3], s[4])
        else:
            msp.add_point(s[1])
    msp.add_text('not geometry')       # ignored, like ACEXPORT's selection filter
    msp.add_ellipse((9, 9), (1, 0), 0.5)
    doc.saveas(path)


def close(a, b, eps=1e-6):
    return math.dist(a, b) < eps


def same_prim(p, q):
    if p['type'] != q['type']:
        return False
    a, b = p['g'], q['g']
    if p['type'] == 'Line' or p['type'] == 'Point':
        return all(close(x, y) for x, y in zip(a, b))
    if p['type'] == 'Circle':
        return close(a[0], b[0]) and abs(a[1] - b[1]) < 1e-6
    # Arc: centre, radius, the two ends in either order, arc midpoint
    ends = (close(a[2], b[2]) and close(a[3], b[3])) or (close(a[2], b[3]) and close(a[3], b[2]))
    return close(a[0], b[0]) and abs(a[1] - b[1]) < 1e-6 and ends and close(a[4], b[4])


tmp = tempfile.mkdtemp()

# ---- reference: ACEXPORT on the mocked AutoCAD
ml.load(os.path.join(HERE, '..', 'autodim.lsp'))
ml.VARS['DWGPREFIX'] = tmp + os.sep
ml.run('ACEXPORT', lisp_entities())
ref = json.load(open(os.path.join(tmp, 'test_sketch.json')))

# ---- DXF
dxf_in = os.path.join(tmp, 'drawing.dxf')
write_dxf(dxf_in)
got = dxf_sketch.read_dxf(dxf_in)

check('same number of primitives (%d)' % len(ref['prims']), len(got['prims']) == len(ref['prims']),
      (len(got['prims']), len(ref['prims'])))
check('same primitive types in order', [p['type'] for p in got['prims']] == [p['type'] for p in ref['prims']],
      [p['type'] for p in got['prims']])
bad = [i for i, (p, q) in enumerate(zip(got['prims'], ref['prims'])) if not same_prim(p, q)]
check('same geometry', not bad, [(got['prims'][i], ref['prims'][i]) for i in bad])
gc, rc = set(map(tuple, got['constraints'])), set(map(tuple, ref['constraints']))
check('same constraints (%d)' % len(rc), gc == rc, ('extra', sorted(gc - rc), 'missing', sorted(rc - gc)))
for t in ('Tangent', 'Concentric', 'Equal', 'Perpendicular', 'Coincident', 'Horizontal', 'Vertical', 'Parallel'):
    check('has %s' % t, any(c[0] == t for c in got['constraints']))

# ---- results back into a DXF
prims = got['prims']
arcs = [i for i, p in enumerate(prims) if p['type'] == 'Arc']
rows = [(0, 0, 17), (1, 0, 17), (2, 0, 17), (3, 0, 17), (4, 1, 3)] + [(i, 2, 5) for i in arcs]
dxf_out = os.path.join(tmp, 'drawing_concepts.dxf')
n = dxf_sketch.write_concepts_dxf(dxf_in, dxf_out, prims, rows)
doc = ezdxf.readfile(dxf_out)
check('one layer per concept instance', n == 3 and all(
    ('SC_CONCEPT_%d_%d' % (lib, inst)) in doc.layers for _, inst, lib in rows))
colors = sorted(doc.layers.get('SC_CONCEPT_%d_%d' % k).color for k in ((17, 0), (3, 1), (5, 2)))
check('instances in different colours', colors == [1, 2, 3], colors)
msp = doc.modelspace()
drawn = [e for e in msp if e.dxf.layer.startswith('SC_CONCEPT_')]
check('every assigned primitive drawn once', len(drawn) == len(rows), len(drawn))
check('original drawing kept', len([e for e in msp if e.dxf.layer == '0']) == len(list(ezdxf.readfile(dxf_in).modelspace())))
redrawn, _ = dxf_sketch.prims_from_entities([e for e in drawn if e.dxf.layer == 'SC_CONCEPT_5_2'])
check('arcs redrawn on the same side', len(redrawn) == len(arcs) and all(
    same_prim(p, prims[i]) for p, i in zip(redrawn, arcs)), redrawn)

# ---- whole bridge on a DXF, with the authors' network
repo = os.environ.get('SKETCHCONCEPT_REPO')
if not repo:
    print('SKIP model run: set SKETCHCONCEPT_REPO')
else:
    py = os.environ.get('SKETCHCONCEPT_PYTHON', sys.executable)
    bridge = os.path.join(HERE, '..', 'bridge', 'sketchconcept_bridge.py')
    ckpt = os.path.join(repo, 'experiment_directory', 'sample_pretrain_exp', 'result', 'network_param', 'model_180.pth')
    extra = [] if os.path.exists(ckpt) else ['--random-init']
    out_dxf = os.path.join(tmp, 'model_concepts.dxf')
    out_lsp = os.path.join(tmp, 'model_concepts.lsp')
    dump = os.path.join(tmp, 'model_sketch.json')
    for out in (out_dxf, out_lsp):
        r = subprocess.run([py, bridge, '--repo', repo] + extra + ['--dump-json', dump, dxf_in, out],
                           capture_output=True, text=True)
        check('bridge DXF -> %s exits 0' % os.path.basename(out), r.returncode == 0, r.stderr[-1500:])
        print('   ', r.stdout.strip().splitlines()[-1] if r.stdout.strip() else '')
    check('dumped sketch = read_dxf', json.load(open(dump)) == json.loads(json.dumps(got)))
    ids = [int(l.strip('()\n').split()[0]) for l in open(out_lsp) if l.startswith('(')]
    check('lsp ids are primitive indices', all(0 <= i < len(prims) for i in ids) and len(ids) == len(set(ids)), ids)
    layers = [e.dxf.layer for e in ezdxf.readfile(out_dxf).modelspace() if e.dxf.layer.startswith('SC_CONCEPT_')]
    check('DXF output has one entity per assigned primitive', len(layers) == len(ids), (len(layers), len(ids)))

print('\nFAILURES: %d' % fails)
sys.exit(1 if fails else 0)
