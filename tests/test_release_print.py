import io
import json
from pathlib import Path
import tempfile
import unittest

import numpy as np
from PIL import Image
from pypdf import PdfReader

from test_font_render import AVAILABLE


@unittest.skipUnless(AVAILABLE, 'install .[font]')
class ReleasePrintTests(unittest.TestCase):
    def test_scan3_preset_applies_for_matching_preprint_trial(self):
        from app import font_projects, paper_api

        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            catalog, _ = paper_api.get(root, {})
            profile, = catalog['calibrations']
            self.assertEqual(profile['source'], 'scan3')
            self.assertEqual(profile['mode'], 'text')
            self.assertEqual(profile['template'], catalog['default_template'])
            self.assertEqual(profile['status'], 'pending_verification')
            self.assertAlmostEqual(profile['compensation'][1][1], 1.1022796600975768)
            page, mime = paper_api.get(root, {'action':['sheet'], 'id':[profile['id']]})
            self.assertEqual(mime, 'application/pdf')
            self.assertEqual(len(PdfReader(io.BytesIO(page)).pages), 1)
            new_calibration = paper_api.post(root, {
                'action':'cal-create', 'template':catalog['default_template'],
                'mode':'text', 'paper':'A4', 'tray':'默认纸盒', 'feed':'顶边先入，正面打印',
            })
            self.assertEqual(new_calibration['printer'], '默认打印机')

            draft = {'text':'Test line.', 'font':'caveat', 'mode':'text', 'template':profile['template'],
                     'calibration':{'id':profile['id'], 'revision':profile['revision']}}
            with self.assertRaisesRegex(ValueError, '尚未通过复打'):
                font_projects.trial(root, draft)
            result = font_projects.trial(root, {**draft, 'allow_unverified': True})
            self.assertEqual(result['calibration_status'], 'pending_verification')
            self.assertTrue(json.loads((root / 'font-draft.json').read_text(encoding='utf-8'))['allow_unverified'])
            with self.assertRaisesRegex(ValueError, '校准安全边距'):
                font_projects.trial(root, {**draft, 'text':'\n'.join(['Test line.'] * 23), 'allow_unverified': True})

    def test_all_presets_fit_default_form_and_reserve_missing_slots(self):
        from app import font_presets, font_projects, paper_api, paper_render

        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            catalog,_ = paper_api.get(root, {})
            self.assertEqual(paper_api.get(root, {})[0], catalog)
            template, = catalog['templates']
            self.assertEqual(catalog['default_template'], {key: template[key] for key in ('id', 'revision')})
            self.assertEqual(template['name'], '原病案单 · A4 重绘版')
            page = template['pages']['first']
            self.assertEqual((page['body']['first'], page['body']['last'], page['body']['lines']), (77, 275.2, 23))
            self.assertEqual([field['name'] for field in page['fields']],
                             ['姓名', '病室', '床位', '门诊号次', '住院号次'])
            self.assertEqual(len(font_presets.listing()), 7)
            self.assertFalse(font_projects.info(root)['attached'])
            for preset in font_presets.listing():
                with self.subTest(preset=preset['key']):
                    key = preset['key']
                    text = 'Sample entry. BP 120/80 mmHg. Temperature 36.5 °C.\nA字B'
                    values = {'姓名':'A Li','病室':'02','床位':'15'}
                    self.assertEqual(font_projects.check(root,text,key)['missing'],['字'])
                    plan = paper_render.layout(font_presets.path(key),text,template,values,
                                               x_height_mm=preset['x_height_mm'],allow_missing=True)
                    mixed = next(p for p in plan['pages'][0]['placements'] if p['text']=='A字B')
                    self.assertEqual(mixed['svg'].count('<path '),2)
                    self.assertEqual(mixed['blanks'][0][0],'字')
                    self.assertAlmostEqual(mixed['blanks'][0][2],preset['x_height_mm'])

    def test_long_form_offsets_and_preview_blanks_stay_out_of_pdfs(self):
        from app import font_projects, paper_api, paper_templates

        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            template, = paper_api.get(root,{})[0]['templates']
            ref = {key:template[key] for key in ('id','revision')}
            _, folder = paper_templates.load(root, ref)
            vector = PdfReader(folder / 'first.pdf')
            self.assertFalse(vector.pages[0].images)
            text = 'A字B\n' + '\n'.join(['Sample BP 120/80.']*23)
            body = {'text':text,'template':ref,'font':'caveat','fields':{'姓名':'字'}}
            white = font_projects.trial(root,{**body,'mode':'template'})
            preprinted = font_projects.trial(root,{**body,'mode':'text','offset_mm':{'x':1.5,'y':-.5}})
            self.assertEqual(font_projects.trial(root,{**body,'mode':'text','offset_mm':{'x':1.5,'y':-.5},'reuse':True}),
                             preprinted)
            self.assertEqual(white['pages'],2)
            self.assertEqual(preprinted['missing'],['字'])
            self.assertTrue(preprinted['manual_alignment'])
            w,t = (root/'font-renders'/p['render_id'] for p in (white,preprinted))
            self.assertEqual((w/'layout.json').read_bytes(), (t/'layout.json').read_bytes())
            for path in (w/'personal-font-template.pdf',t/'personal-font-text.pdf'):
                pdf = PdfReader(path)
                self.assertEqual(len(pdf.pages),2)
                self.assertEqual(pdf.root_object['/ViewerPreferences']['/PrintScaling'],'/None')
                self.assertAlmostEqual(float(pdf.pages[0].mediabox.width)*25.4/72,210,places=4)
                image = np.asarray(pdf.pages[0].images[0].image)
                self.assertTrue(np.array_equal(image[:,:,0],image[:,:,1]))
            preview = np.asarray(Image.open(t/'personal-font-template-01.png'))
            self.assertTrue(np.any(preview[:,:,0] > preview[:,:,1]))
            alignment,mime = paper_api.get(root,{'action':['alignment'],'id':[ref['id']],
                                                 'revision':['1'],'x':['1.5'],'y':['-.5']})
            self.assertEqual(mime,'application/pdf')
            self.assertEqual(len(PdfReader(io.BytesIO(alignment)).pages),1)
            self.assertEqual(json.loads((root/'font-draft.json').read_text(encoding='utf-8'))['font'],'caveat')
            self.assertFalse((root/'font.json').exists())
