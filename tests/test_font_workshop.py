import io
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from PIL import Image, ImageDraw, ImageFont
from pypdf import PdfReader

from app import font_projects, font_workshop
from app.font_render import inspect_font


class FontWorkshopTests(unittest.TestCase):
    def setUp(self):
        temporary = TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.font = font_projects.create_font(self.root, 'Worksheet Test')
        self.sheet = font_workshop.create_sheet(self.root, 'OigZ')
        self.scan = self.make_scan(self.sheet)

    def make_scan(self, sheet, page=1, rotate=True):
        px = 6
        image = Image.new('L', (210 * px, 297 * px), 255)
        draw = ImageDraw.Draw(image)
        for x, y in font_workshop.MARKS:
            draw.rectangle(((x - 2.5) * px, (y - 2.5) * px, (x + 2.5) * px, (y + 2.5) * px), fill=0)
        for i, bit in enumerate(font_workshop._tag(sheet, page)):
            if bit:
                x = font_workshop._tag_x(i)
                draw.rectangle(((x - .8) * px, 26 * px, (x + .8) * px, 28 * px), fill=0)
        characters = font_workshop._pages(sheet)[page - 1]
        for ch, (x0, y0, x1, y1), baseline in font_workshop._cells(characters):
            draw.rectangle((x0 * px, y0 * px, x1 * px, y1 * px), outline=211)
            draw.line((x0 * px, baseline * px, x1 * px, baseline * px), fill=193)
            if ch == 'O':
                draw.ellipse(((x0 + 9) * px, (baseline - 10) * px,
                              (x0 + 17) * px, baseline * px), outline=5, width=6)
            elif ch == 'i':
                draw.line(((x0 + 14) * px, (baseline - 6) * px,
                           (x0 + 14) * px, baseline * px), fill=10, width=6)
                draw.ellipse(((x0 + 13) * px, (baseline - 9) * px,
                              (x0 + 15) * px, (baseline - 8) * px), fill=10)
            elif ch == 'g':
                draw.line((x0 * px, (baseline - 2) * px,
                           (x0 + 8) * px, (baseline + 2) * px), fill=1, width=5)
        if rotate:
            image = image.rotate(2.2, expand=True, fillcolor=255, resample=Image.Resampling.BICUBIC)
        output = io.BytesIO()
        image.save(output, format='PNG')
        return output.getvalue()

    def test_from_empty_font_to_renderable_ttf(self):
        self.assertEqual(self.font['characters'], '')
        self.assertEqual(font_projects.check(self.root, 'Oig')['missing'], ['O', 'g', 'i'])
        batch = font_workshop.analyze(self.root, self.sheet['id'], self.scan)
        self.assertEqual([item['status'] for item in batch['glyphs']], ['ready', 'ready', 'edge', 'blank'])
        result = font_workshop.apply_batch(self.root, self.sheet['id'], batch['id'], [])
        self.assertEqual(result['imported'], 'Oi')
        self.assertEqual(result['font']['revision'], 1)
        self.assertEqual(result['font']['family'], 'Worksheet Test')
        self.assertEqual(font_projects.check(self.root, 'Oi')['missing'], [])
        current = font_projects.editor_for(self.root).current
        bounds = inspect_font(current)['bounds']['O']
        self.assertAlmostEqual(bounds[1], 0, delta=20)
        self.assertAlmostEqual(bounds[3], 625, delta=25)
        # The exported outline leaves the center of the handwritten O open.
        mask = ImageFont.truetype(current, 100).getmask('O')
        x0, y0, x1, y1 = mask.getbbox()
        self.assertEqual(mask[((y0 + y1) // 2) * mask.size[0] + (x0 + x1) // 2], 0)
        self.assertEqual(font_projects.editor_for(self.root).state['edits']['O']['source']['batch_id'], batch['id'])
        with self.assertRaisesRegex(ValueError, '版本'):
            font_workshop.apply_batch(self.root, self.sheet['id'], batch['id'], [])
        editor = font_projects.editor_for(self.root)
        editor.update({'action': 'scale', 'character': 'O', 'scale': 1, 'baseline': 20, 'revision': 1})
        shifted = inspect_font(editor.current)['bounds']['O']
        self.assertEqual(shifted[1] - bounds[1], 100)

    def test_wrong_sheet_rejected_and_second_page_detected(self):
        longer = font_workshop.create_sheet(self.root, font_workshop.BASIC)
        self.assertEqual(len(PdfReader(io.BytesIO(font_workshop.sheet_pdf(longer))).pages), 2)
        with self.assertRaisesRegex(ValueError, '编号'):
            font_workshop.analyze(self.root, longer['id'], self.scan)
        page_two = font_workshop.analyze(self.root, longer['id'], self.make_scan(longer, 2))
        self.assertEqual(page_two['page'], 2)
        self.assertEqual(page_two['glyphs'][0]['character'], longer['characters'][48])

    def test_skip_existing_and_excluded_characters(self):
        first = font_workshop.analyze(self.root, self.sheet['id'], self.scan)
        font_workshop.apply_batch(self.root, self.sheet['id'], first['id'], ['i'])
        second = font_workshop.analyze(self.root, self.sheet['id'], self.scan)
        self.assertTrue(second['glyphs'][0]['existing'])
        result = font_workshop.apply_batch(self.root, self.sheet['id'], second['id'], [])
        self.assertEqual(result['imported'], 'i')
        with self.assertRaisesRegex(ValueError, '确认'):
            font_projects.create_font(self.root, 'Second font')
        self.assertEqual(font_projects.info(self.root)['id'], self.font['id'])
