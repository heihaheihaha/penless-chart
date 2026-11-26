import io
import json
from pathlib import Path
import tempfile
import unittest
import numpy as np
from PIL import Image,ImageChops,ImageDraw
from app import paper_templates as t,paper_calibration as c
from app.paper_geometry import homography,apply,affine_fit,validate_corners
import test_font_render


def sample_template(root):
    im=Image.new('RGB',(700,940),'#555555');d=ImageDraw.Draw(im);d.rectangle((35,25,665,916),fill='white')
    stream=io.BytesIO();im.save(stream,format='PNG');scan=t.upload(root,stream.getvalue())
    p={'scan_id':scan['id'],'corners':[[35,25],[665,25],[665,916],[35,916]],'corners_confirmed':True,'body':{'x':25,'y':30,'width':160,'height':240,'first':40,'last':260,'lines':26},'fields':[]}
    return t.save(root,{'name':'Synthetic blank form','width_mm':210,'height_mm':297,'pages':{'first':p}})


class PaperGeometryTests(unittest.TestCase):
    def test_rotated_scan_coordinates(self):
        corners=[[100,40],[750,90],[700,1010],[50,960]]
        matrix=homography(corners,[[0,0],[210,0],[210,297],[0,297]])
        self.assertTrue(np.allclose(apply(matrix,corners),[[0,0],[210,0],[210,297],[0,297]]))
        with self.assertRaises(ValueError):validate_corners([[0,0],[700,0],[700,900],[0,900]],(701,901),True)

    def test_affine_recovery_and_rejection(self):
        targets=np.array([[x,y] for y in [12,148,285] for x in [12,105,198]])
        actual=np.array([[1.003,-.002,2],[.001,.998,-1.5],[0,0,1]])
        fitted,inverse,residual=affine_fit(targets,apply(actual,targets))
        self.assertTrue(np.allclose(fitted,actual));self.assertLess(residual.max(),1e-8)
        self.assertTrue(np.allclose(apply(fitted,apply(inverse,targets)),targets))
        bad=apply(actual,targets);bad[4]+=[3,0]
        with self.assertRaises(ValueError):affine_fit(targets,bad)
        with self.assertRaises(ValueError):affine_fit(targets,bad[:8])


class TemplateCalibrationTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup);self.root=Path(self.tmp.name);self.template=sample_template(self.root)

    def test_package_versions_and_validation(self):
        clone=t.import_package(self.root,t.export_package(self.root,self.template))
        self.assertNotEqual(clone['id'],self.template['id']);self.assertEqual(clone['pages']['first']['body'],self.template['pages']['first']['body'])
        updated=t.save(self.root,self.template)
        self.assertEqual({x['revision'] for x in t.list_templates(self.root) if x['id']==updated['id']},{1,2});self.assertEqual(updated['revision'],2);self.assertEqual(t.load(self.root,self.template)[0]['revision'],1)
        with self.assertRaises(ValueError):t.save(self.root,self.template)
        bad={**updated,'pages':{'first':{**updated['pages']['first'],'body':{'x':200,'y':0,'width':100,'height':200,'first':10,'last':100,'lines':10}}}}
        with self.assertRaises(ValueError):t.save(self.root,bad)

    def test_vector_package_preserved_until_page_geometry_changes(self):
        from reportlab.lib.units import mm
        from reportlab.pdfgen.canvas import Canvas

        stream = io.BytesIO()
        canvas = Canvas(stream, pagesize=(210 * mm, 297 * mm))
        canvas.line(50, 720, 80, 720)
        canvas.showPage()
        canvas.save()
        vector = stream.getvalue()
        template = t.save(self.root, self.template, vector_pages={'first': vector})
        imported = t.import_package(self.root, t.export_package(self.root, template))
        updated = t.save(self.root, {**imported, 'name': 'New label'})
        self.assertEqual((t.load(self.root, updated)[1] / 'first.pdf').read_bytes(), vector)
        resized = t.save(self.root, {**updated, 'width_mm': 211})
        self.assertFalse((t.load(self.root, resized)[1] / 'first.pdf').exists())

    def test_calibration_verification_is_independent_measurement(self):
        p=c.create(self.root,{'template':self.template,'printer':'Test','paper':'A4','tray':'one','feed':'top','mode':'text'})
        page=self.template['pages']['first'];scan=page['scan_id'];corners=page['corners']
        to_scan=homography([[0,0],[210,0],[210,297],[0,297]],corners)
        targets=np.array(p['targets']);observed=targets+[2,-1]
        payload={'id':p['id'],'revision':1,'scan_id':scan,'corners':corners,'corners_confirmed':True,'marks':apply(to_scan,observed).tolist(),'stage':'initial'}
        p=c.analyze(self.root,payload);self.assertEqual(p['status'],'pending_verification')
        self.assertAlmostEqual(p['compensation'][0][2],-2)
        payload.update(revision=p['revision'],stage='verify',marks=apply(to_scan,targets+[.7,0]).tolist())
        p=c.analyze(self.root,payload);self.assertEqual(p['status'],'verification_failed')
        payload.update(revision=p['revision'],marks=apply(to_scan,targets+[.1,-.1]).tolist())
        p=c.analyze(self.root,payload);self.assertEqual(p['status'],'verified')
        self.assertTrue(c.sheet(self.root,p['id'],'verify').startswith(b'%PDF'))
        with self.assertRaises(ValueError):c.compatible(p,self.template,'template')


@unittest.skipUnless(test_font_render.AVAILABLE,'install .[font]')
class PaperRenderingTests(unittest.TestCase):
    setUp=test_font_render.FontRenderTests.setUp

    def test_vector_backdrop_survives_white_paper_calibration_only(self):
        from app import paper_render as render
        from pypdf import PdfReader
        from reportlab.pdfgen.canvas import Canvas

        root = Path(self.tmp.name) / 'project'
        template = sample_template(root)
        _, folder = t.load(root, template)
        points_per_mm = 72 / 25.4
        vector = Canvas(str(folder / 'first.pdf'),
                        pagesize=(210 * points_per_mm, 297 * points_per_mm))
        vector.line(50, 720, 80, 720)
        vector.showPage()
        vector.save()

        plan = render.layout(self.font, 'A x', template)
        matrix = [[1, .003, 2.5], [-.002, 1, -1.5], [0, 0, 1]]
        output = root / 'test-render'
        render.output(plan, folder, output, {'compensation': matrix, 'margin_mm': 12},
                      mode='template')
        combined = PdfReader(output / 'personal-font-template.pdf').pages[0]
        text_only = PdfReader(output / 'personal-font-text.pdf').pages[0]
        operations = combined.get_contents().operations
        self.assertIn(([80, 720], b'l'), operations)
        self.assertNotIn(([80, 720], b'l'), text_only.get_contents().operations)
        self.assertEqual(combined.images[0].image.mode, 'RGBA')
        self.assertEqual(text_only.images[0].image.mode, 'RGB')
        expected = (1, .002, -.003, 1, (2.5 + .003 * 297) * points_per_mm,
                    1.5 * points_per_mm)
        transforms = [values for values, operator in operations if operator == b'cm']
        self.assertEqual(sum(np.allclose(list(map(float, values)), expected)
                             for values in transforms), 2)

    def test_fixed_lines_continuation_fields_and_snapshot(self):
        from app import paper_render as r,font_projects as f
        root=Path(self.tmp.name)/'project';template=sample_template(root)
        template['pages']['first']['body'].update(first=40,last=50,lines=2)
        template['pages']['continuation']={**template['pages']['first'],'body':{**template['pages']['first']['body'],'first':60,'last':80,'lines':3}}
        template=t.save(root,template)
        plan=r.layout(self.font,'A\nx\nA\nx',template)
        self.assertEqual(len(plan['pages']),2)
        self.assertEqual([i['baseline'] for p in plan['pages'] for i in p['placements']],[40,50,60,70])
        f.attach(root,self.font.read_bytes());result=f.trial(root,{'text':'A\nx\nA','template':template,'mode':'text'})
        folder=root/'font-renders'/result['render_id'];snapshot=json.loads((folder/'snapshot.json').read_text())
        self.assertEqual(snapshot['template']['revision'],template['revision']);self.assertTrue((folder/'template/first.png').exists())
        from pypdf import PdfReader
        self.assertEqual(len(PdfReader(folder/'personal-font-text.pdf').pages),2)
        self.assertEqual(len(PdfReader(folder/'personal-font-template.pdf').pages),2)
        self.assertEqual(float(PdfReader(folder/'personal-font-text.pdf').pages[0].mediabox.width),float(PdfReader(folder/'personal-font-template.pdf').pages[0].mediabox.width))
        t.save(root,template);self.assertEqual(json.loads((folder/'snapshot.json').read_text()),snapshot)
        template['pages']['first']['fields']=[{'name':'name','x':30,'y':10,'width':3,'height':15,'baseline':20}]
        with self.assertRaises(ValueError):r.layout(self.font,'A',template,{'name':'AAAA'})
        with self.assertRaises(r.MissingCharacters):r.layout(self.font,'A',template,{'name':'1'})

    def test_manual_offset_changes_only_text_layer_and_snapshots_it(self):
        from app import font_projects as fonts
        from pypdf import PdfReader

        root = Path(self.tmp.name) / 'project'
        template = sample_template(root)
        _, template_dir = t.load(root, template)
        with Image.open(template_dir / 'first.png') as source:
            background = source.convert('RGB')
        ImageDraw.Draw(background).line((60, 90, 750, 90), fill='black', width=5)
        background.save(template_dir / 'first.png')
        fonts.attach(root, self.font.read_bytes())
        body = {'text': 'A x', 'template': template, 'mode': 'text'}

        default = fonts.trial(root, body)
        offset = {'x': 2.5, 'y': -1.5}
        adjusted = fonts.trial(root, {**body, 'offset_mm': offset})
        white_paper = fonts.trial(root, {**body, 'mode': 'template', 'offset_mm': offset})
        self.assertEqual(adjusted['offset_mm'], offset)
        self.assertTrue(adjusted['manual_alignment'])
        self.assertFalse(white_paper['manual_alignment'])

        default_dir, adjusted_dir, white_dir = [
            root / 'font-renders' / result['render_id']
            for result in (default, adjusted, white_paper)
        ]
        self.assertEqual((default_dir / 'layout.json').read_bytes(),
                         (adjusted_dir / 'layout.json').read_bytes())
        self.assertEqual(json.loads((adjusted_dir / 'snapshot.json').read_text())['offset_mm'], offset)
        self.assertEqual(json.loads((root / 'font-draft.json').read_text())['offset_mm'],
                         {'x': 0.0, 'y': 0.0})

        def first_image(folder, name):
            page = PdfReader(folder / f'personal-font-{name}.pdf').pages[0]
            return page.images[0].image.convert('RGB')

        def ink_bounds(image):
            difference = ImageChops.difference(image, Image.new('RGB', image.size, 'white'))
            return difference.convert('L').point(lambda value: 255 if value > 100 else 0).getbbox()

        original_text = first_image(default_dir, 'text')
        adjusted_text = first_image(adjusted_dir, 'text')
        before, after = (ink_bounds(image) for image in (original_text, adjusted_text))
        self.assertAlmostEqual((after[0] - before[0]) * 25.4 / 225, offset['x'], delta=0.2)
        self.assertAlmostEqual((after[1] - before[1]) * 25.4 / 225, offset['y'], delta=0.2)
        self.assertGreater(before[1], 250)  # The high background rule never appears in the text PDF.
        self.assertEqual(original_text.tobytes(), first_image(white_dir, 'text').tobytes())
        original_template = first_image(default_dir, 'template')
        for folder in (adjusted_dir, white_dir):
            self.assertEqual(original_template.tobytes(), first_image(folder, 'template').tobytes())

    def test_manual_alignment_rejects_invalid_values_and_clipping(self):
        from app import font_projects as fonts, paper_render as render

        root = Path(self.tmp.name) / 'project'
        template = sample_template(root)
        template['pages']['first']['body']['x'] = 2
        template = t.save(root, template)
        fonts.attach(root, self.font.read_bytes())
        body = {'text': 'A', 'template': template, 'mode': 'text'}
        for value in (float('nan'), float('inf'), 21, -21):
            with self.assertRaisesRegex(ValueError, '横向套印偏移'):
                fonts.draft_data({**body, 'offset_mm': {'x': value}})
        with self.assertRaisesRegex(ValueError, '纸张范围'):
            fonts.trial(root, {**body, 'offset_mm': {'x': -20}})

        template, folder = t.load(root, template)
        template['pages']['first']['body']['x'] = 25
        plan = render.layout(self.font, 'A', template)
        calibration = {'compensation': np.eye(3).tolist(), 'margin_mm': 12}
        with self.assertRaisesRegex(ValueError, '校准安全边距'):
            render.output(plan, folder, root / 'test-render', calibration,
                          mode='text', offset_mm={'x': -15})

class MarkDetectionTests(unittest.TestCase):
    def test_cross_centres_not_top_left_of_thick_stroke(self):
        from app.paper_geometry import paper_map
        with tempfile.TemporaryDirectory() as root:
            template=sample_template(root);p=c.create(root,{'template':template,'printer':'test','paper':'A4','tray':'one','feed':'top','mode':'text'})
            page=template['pages']['first'];im=Image.open(t.scan_path(root,page['scan_id'])).convert('RGB');d=ImageDraw.Draw(im)
            matrix=paper_map(page['corners'],210,297)
            for x,y in apply(np.linalg.inv(matrix),p['targets']):
                d.line((x-6,y,x+6,y),fill='black',width=1);d.line((x,y-6,x,y+6),fill='black',width=1)
            marks=c.propose_marks(im,page['corners'],p)
            self.assertTrue(all(m is not None for m in marks))
            self.assertLess(np.linalg.norm(apply(matrix,marks)-p['targets'],axis=1).max(),.4)
