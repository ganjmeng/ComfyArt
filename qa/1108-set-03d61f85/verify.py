"""Verify both sets with the shared cold-export oracle. Keep both ballots."""
import json
import sys
from pathlib import Path
from fixture.check import verify

case = Path(__file__).resolve().parent
assets, run = map(Path, sys.argv[1:])
panel = json.loads((case/'votes.json').read_text())
specs = json.loads((case/'sources.json').read_text())
a,b = panel['reviews']
assert a['order'] == b['order'][::-1] and set(a['order']) == set(panel['sources'])
assert set(specs) == {f'{name}{i}' for name in panel['sources'] for i in range(1,4)} | {"redo1","redo2","redo3"}
votes = {}
for w in ('320','1000'):
    assert len(a[w]) == len(b[w]) == len(panel['columns'])
    votes[w] = {role: [panel['sources'][r['order'][('A','B').index(r[w][i])]]
                       if r[w][i] != 'tie' else 'tie' for r in (a,b)]
                for i,role in enumerate(panel['columns'])}
results = {name: verify(spec, assets, run/name) for name,spec in specs.items()}
print(json.dumps(dict(votes=votes,downloads=results),indent=2))
