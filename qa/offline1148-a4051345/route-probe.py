"""Replay published planner text and a real logo brief through the local catalog."""
import json
from pathlib import Path
import socket
import subprocess
import sys

sys.path.insert(0, str(Path.cwd() / 'tests'))
import conftest  # installs the local ComfyUI stubs
from ComfyArt.api import auto_models
from ComfyArt.api.mcp_tools import canvas


def no_connection(*_args, **_kwargs):
    raise AssertionError('This probe must not connect to any network')


socket.socket.connect = socket.socket.connect_ex = no_connection
root = Path.cwd()
payload = json.loads(Path(__file__).with_name('planner-prompt.json').read_text())
prompt = payload['prompt']
catalog = json.loads((root / 'tests/fixtures/wavespeed_catalog_subset.json').read_text())
logo = 'Design a standalone wordmark "KuroBrew" in small clean sans-serif letters on a plain white background.'
other_host = 'The wordmark "Northlight" is embossed in widely spaced serif characters on the ceramic lamp base.'
mark = 'A wordmark "KuroBrew" is engraved in small clean sans-serif letters'



def run(text, locked):
    args = {'prompt': text, 'count': 1}
    if locked:
        args.update(size_lock=True, width=2048, height=1366, ratio='3:2')
    picked = canvas.select_model('generate_image', args, catalog=catalog, user_text='')
    model, quote = canvas.quote_route('generate_image', args, catalog=catalog, user_text='')
    assert picked['model'] == model == quote['_model_choice']['model']
    return {'locked': locked, 'candidate': picked, 'quote': quote['_model_choice'],
            'photo_signal': auto_models._is_photorealistic_product_photo(auto_models._norm(text))}


result = {'revision': subprocess.check_output(['git', 'rev-parse', 'HEAD'], text=True).strip(),
          'actual_fixture_revision': payload['revision'],
          'driver': 'Shared select_model and quote_route, frozen catalog, sockets blocked',
          'selected_catalog_entries': len(catalog),
          'product_prompt': prompt, 'standalone_logo_prompt': logo,
          'cases': {'product_unlocked': run(prompt, False), 'product_3_2': run(prompt, True),
                    'standalone_logo': run(logo, False), 'standalone_logo_3_2': run(logo, True),
                    'ceramic_host': run(other_host, False),
                    'blank_ground': run(mark + ' on a white background.', False),
                    'later_sentence': run(mark + '. On the kettle body is a dial.', False),
                    'later_clause': run(mark + '; on the kettle body is a dial.', False),
                    'separate_instruction': run(mark + ' and show a dial on the kettle body.', False),
                    'later_line': run(mark + '\nOn the kettle body is a dial.', False),
                    'wrapped_logo_request': run('Design a\nwordmark on a kettle body.', False),
                    'wrapped_noun': run('An embossed wordmark\non the ceramic lamp base.', False),
                    'wrapped_application': run('The wordmark "N" is engraved\non the kettle body.', False),
                    'background_with_shadows': run(mark + ' on a white background with soft shadows.', False),
                    'paper_bag_with_shadows': run(mark + ' on a paper bag with soft shadows.', False),
                    'modified_background': run('A wordmark "N" is engraved in small clean sans-serif letters '
                                               'on a plain white background with soft shadows.', False),
                    'modified_backdrop': run('A wordmark "N" is engraved in small clean sans-serif letters '
                                             'on a matte black backdrop with soft shadows.', False),
                    'background_tile': run('A wordmark "N" is engraved in small clean sans-serif letters '
                                           'on a black background tile with soft shadows.', False)}}
print(json.dumps(result, ensure_ascii=False, indent=2))
