"""Install the bundled A4 form as an editable project template."""
import json
from pathlib import Path

from . import paper_calibration, paper_templates


TEMPLATE_ID = '076f980ad6bf45d3a467251222b0579f'
SCAN3_ID = 'bb7b897431d54b7a98db0cd5fa300016'
ASSETS = Path(__file__).with_name('assets')


def create(root):
    template = json.loads((ASSETS / 'case-form.json').read_text(encoding='utf-8'))
    template['id'] = TEMPLATE_ID
    scan = paper_templates.upload(root, (ASSETS / 'case-form.png').read_bytes())
    template['pages']['first']['scan_id'] = scan['id']
    return paper_templates.save(
        root, template, vector_pages={'first': (ASSETS / 'case-form.pdf').read_bytes()},
    )


def install_scan3(root, templates):
    """Register the previous four-point measurement against the matching form."""
    path = Path(root) / 'paper-calibrations' / SCAN3_ID / 'profile.json'
    if path.exists():
        return
    reference = json.loads((ASSETS / 'case-form.json').read_text(encoding='utf-8'))
    for template in templates:
        if (template['id'] != TEMPLATE_ID
                or len(template['pages']) != 1
                or any(template[key] != reference[key] for key in ('width_mm', 'height_mm'))
                or template['pages']['first']['body'] != reference['pages']['first']['body']):
            continue
        _, folder = paper_templates.load(root, template)
        vector = folder / 'first.pdf'
        if not vector.is_file() or vector.read_bytes() != (ASSETS / 'case-form.pdf').read_bytes():
            continue
        measured = json.loads((ASSETS / 'case-form-scan3.json').read_text(encoding='utf-8'))
        profile = {
            **measured, 'id': SCAN3_ID, 'revision': 1, 'source': 'scan3',
            'label': 'Scan 3 四点定位', 'template': {key: template[key] for key in ('id', 'revision')},
            'width_mm': template['width_mm'], 'height_mm': template['height_mm'],
            'printer': paper_calibration.DEFAULT_PRINTER, 'paper': 'A4', 'tray': '原纸盒',
            'feed': '原进纸方向', 'mode': 'text', 'margin_mm': 0,
            'status': 'pending_verification',
        }
        paper_templates.write_json(path, profile)
        return
