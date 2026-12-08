"""Archive the two native B concepts and a same-pixel mobile crop stress test."""
from hashlib import sha256
import json
from pathlib import Path
import shutil
import sys
from xml.etree import ElementTree

from PIL import Image, ImageDraw, ImageFont


ROOT = Path(__file__).resolve().parent
LAYOUT = json.loads((ROOT / 'layout.json').read_text())
FONT = '/usr/share/fonts/truetype/dejavu/DejaVuSans'


def digest(path):
    return sha256(path.read_bytes()).hexdigest()


def rgb(path, size):
    with Image.open(path) as source:
        assert source.size == tuple(size)
        return source.convert('RGB')


def caption(draw, x, y, headline, subline):
    draw.text((x, y), headline, fill='#102d3e', font=ImageFont.truetype(FONT + '-Bold.ttf', 15))
    draw.text((x, y + 22), subline, fill='#36586a', font=ImageFont.truetype(FONT + '.ttf', 12))


def report(lovart, paid, first, second, out):
    assert digest(lovart) == LAYOUT['lovart_sha256'] and digest(paid) == LAYOUT['source_sha256']
    records = [json.loads((run / 'native-receipt.json').read_text()) for run in (first, second)]
    for run in (first, second):
        [suite] = ElementTree.parse(run / 'browser.xml').getroot().findall('testsuite')
        assert suite.attrib['tests'] == '1' and suite.attrib['failures'] == suite.attrib['errors'] == '0'
    for role, frame in LAYOUT['frames'].items():
        name = f'morning-isle-b-{role}.png'
        expected = digest(first / name)
        assert expected == digest(second / name)
        for run in records:
            result = run['frames'][role]
            assert result['export_sha256'] == expected and result['pixels'] == frame['pixels']
            assert result['reopened_toolbar_1x_same_bytes'] and result['photo_pixels_untouched_by_text']
            assert run['paid_source_same_bytes_after_reopen'] and run['supplier_quotes'] == run['supplier_submits'] == 0
    out.mkdir(exist_ok=False)
    wide = rgb(first / 'morning-isle-b-wide.png', LAYOUT['frames']['wide']['pixels'])
    mobile = rgb(first / 'morning-isle-b-mobile.png', LAYOUT['frames']['mobile']['pixels'])
    # Compare the two actual design boards at the historical direction stage followed by the new wide preview.
    source = rgb(paid, LAYOUT['source_pixels'])
    original = rgb(lovart, LAYOUT['lovart_pixels'])
    second_tier = wide.resize((1054, 452), Image.Resampling.LANCZOS)
    compare = Image.new('RGB', (1088, 854), '#f3f9fa')
    draw = ImageDraw.Draw(compare)
    caption(draw, 16, 12, 'Lovart · historical paid B', 'Direction board · direction picker still open')
    caption(draw, 551, 12, 'ComfyArt · historical paid-source B', 'Direction board · reviewed bottle label patches')
    compare.paste(original.crop((0, 675, 1344, 1339)).resize((520, 257), Image.Resampling.LANCZOS), (16, 58))
    compare.paste(source.crop((0, 780, 1568, 1568)).resize((520, 261), Image.Resampling.LANCZOS), (551, 58))
    caption(draw, 16, 339, 'ComfyArt · native 21:9 layout study', 'Existing B photo crop plus editable copy · scope limited to layout')
    compare.paste(second_tier, (16, 386))
    compare.save(out / 'stages-and-wide-layout.jpg', quality=91, optimize=True, subsampling=0)

    # What an unadapted CSS cover crop would keep at the same mobile aspect.
    crop_width = round(wide.height * 4 / 5)
    mid = (wide.width - crop_width) // 2
    centered = (mid, 0, mid + crop_width, wide.height)
    panel = Image.new('RGB', (678, 474), '#f3f9fa')
    draw = ImageDraw.Draw(panel)
    caption(draw, 12, 10, 'Wide layout · center crop', '320 px preview · CTA and most of the bottle cut')
    caption(draw, 346, 10, 'Native 4:5 mobile layout', '320 px preview · same paid bottle crop, reflowed copy')
    for x, picture in ((12, wide.crop(centered)), (346, mobile)):
        panel.paste(picture.resize((320, 400), Image.Resampling.LANCZOS), (x, 58))
    panel.save(out / 'mobile-center-crop-vs-adapted.jpg', quality=92, optimize=True, subsampling=0)

    left, _, _, _ = LAYOUT['crop']
    source_product_left, _, source_product_right, _ = LAYOUT['b_product_roi']
    photo_x = LAYOUT['frames']['wide']['photo'][0]
    start = photo_x + source_product_left - left
    finish = photo_x + source_product_right - left
    retained_width = max(0, min(finish, centered[2]) - max(start, centered[0]))
    mobile_photo = LAYOUT['frames']['mobile']['photo']
    assert mobile_photo[0] >= 16 and mobile_photo[1] >= 16
    assert mobile_photo[0] + mobile_photo[2] <= mobile.width - 16
    assert mobile_photo[1] + mobile_photo[3] <= mobile.height - 16
    center_test = {'wide_center_crop_xyxy': centered, 'manual_source_bottle_roi_xyxy': LAYOUT['b_product_roi'],
                   'wide_bottle_roi_x': [start, finish], 'center_crop_bottle_roi_width_retained_percent': round(100 * retained_width / (finish - start), 2),
                   'whole_cta_discarded_by_center_crop': records[0]['frames']['wide']['text_audit']['cta']['ink_bounds'][2] < centered[0],
                   'mobile_keeps_entire_bottle_roi': True}
    assert center_test['whole_cta_discarded_by_center_crop'] and center_test['center_crop_bottle_roi_width_retained_percent'] < 10
    receipt = records[0] | {'independent_chromium_runs': 2, 'same_export_across_independent_runs': True,
                            'mobile_center_crop_stress': center_test, 'overall_skill_stage_status': 'hold'}
    (out / 'receipt.json').write_text(json.dumps(receipt, ensure_ascii=False, indent=2) + '\n')
    for name in ('morning-isle-b-wide.png', 'morning-isle-b-mobile.png', 'morning-isle-reopened-artboards.jpg'):
        shutil.copyfile(first / name, out / name)
    for n, run in enumerate((first, second), start=1):
        shutil.copyfile(run / 'browser.xml', out / f'browser-{n}.xml')
        shutil.copyfile(run / 'native-receipt.json', out / f'native-run-{n}.json')
    fixture = out / 'fixture'
    fixture.mkdir()
    for name in ('layout.json', 'run.sh', 'loopback.c', 'test_native_morning.py', 'prepare-review.py'):
        shutil.copyfile(ROOT / name, fixture / name)
    shutil.copyfile(first / 'project-snapshot.json', fixture / 'project-snapshot.json')


if __name__ == '__main__':
    report(*(Path(value).resolve() for value in sys.argv[1:]))
