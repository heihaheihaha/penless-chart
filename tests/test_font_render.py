"""Optional Penpad contract checks with a synthetic, redistributable font."""
import importlib.util
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

AVAILABLE = all(importlib.util.find_spec(n) for n in ('penpad', 'fontTools'))

@unittest.skipUnless(AVAILABLE, 'install .[font] to test font rendering')
class FontRenderTests(unittest.TestCase):
    def setUp(self):
        from fontTools.fontBuilder import FontBuilder
        from fontTools.pens.ttGlyphPen import TTGlyphPen
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.font = Path(self.tmp.name) / 'fixture.ttf'
        builder = FontBuilder(1000, isTTF=True)
        order = ['.notdef', 'space', 'A', 'x', 'empty']
        builder.setupGlyphOrder(order)
        builder.setupCharacterMap({32:'space', 65:'A', 120:'x', 66:'empty'})
        glyphs = {}
        for name in order:
            pen = TTGlyphPen(None)
            if name in ('A', 'x'):
                pen.moveTo((50, 100)); pen.lineTo((250, 500)); pen.lineTo((450, 100)); pen.closePath()
            glyphs[name] = pen.glyph()
        builder.setupGlyf(glyphs)
        builder.setupHorizontalMetrics({n:(500, 50) for n in order})
        builder.setupHorizontalHeader(ascent=800, descent=-200)
        builder.setupNameTable({'familyName':'Fixture', 'styleName':'Regular'})
        builder.setupOS2(sTypoAscender=800, sTypoDescender=-200)
        builder.setupPost(); builder.setupMaxp(); builder.save(self.font)

    def test_empty_and_absent_glyphs_block_before_output(self):
        from app.font_render import inspect_font, render
        self.assertEqual(inspect_font(self.font, 'AB0')['missing'], ['0', 'B'])
        dest = Path(self.tmp.name) / 'output'
        with self.assertRaisesRegex(ValueError, '缺字'):
            render(self.font, 'AB0', dest)
        self.assertFalse(dest.exists())

    def test_personal_font_only_and_repeatable_layout(self):
        from app.font_render import make_notebook
        from penpad import fonts
        original = fonts.resolve
        calls = []
        def checked(*args, **kwargs):
            result = original(*args, **kwargs)
            calls.append(result)
            self.assertEqual(fonts.FALLBACKS, ())
            self.assertTrue(result.startswith('personal-'))
            return result
        before = fonts.FALLBACKS
        with patch.object(fonts, 'resolve', side_effect=checked):
            first, _ = make_notebook(self.font, 'Ax xA\nAx', 17)
            second, _ = make_notebook(self.font, 'Ax xA\nAx', 17)
        self.assertTrue(calls)
        self.assertEqual(first.pages, second.pages)
        self.assertEqual(fonts.FALLBACKS, before)

    def test_fallback_restored_after_layout_error(self):
        from app.font_render import make_notebook
        from penpad import fonts
        before = fonts.FALLBACKS
        with self.assertRaisesRegex(ValueError, '过宽'):
            make_notebook(self.font, 'A' * 200)
        self.assertEqual(fonts.FALLBACKS, before)

    def test_spacing_changes_positions_only(self):
        from app.font_render import _compact_word
        svg='<path d="M0 0 L10 20" transform="translate(0.00 0.00) rotate(0) scale(1 -1)"/><path d="M0 0 L10 20" transform="translate(500.00 0.00) rotate(0) scale(1 -1)"/>'
        audit={'bounds':{'A':[50,0,450,500]},'advances':{'A':500}}
        result,removed=_compact_word(svg,'AA',1,audit,.35)
        self.assertAlmostEqual(removed,130)
        self.assertIn('translate(-32.5000 0.00)',result)
        self.assertIn('translate(402.5000 0.00)',result)
        self.assertEqual(result.count('d="M0 0 L10 20"'),2)
        self.assertEqual(result.count('scale(1 -1)'),2)
        self.assertEqual(_compact_word(svg,'AA',1,audit,1)[1],0)

    def test_template_layout_keeps_character_additions_at_tightest_spacing(self):
        from app.font_editor import FontEditor
        from app.paper_render import layout

        editor = FontEditor(self.font, Path(self.tmp.name) / 'project')
        template = {
            'width_mm': 210, 'height_mm': 297,
            'pages': {'first': {
                'body': {'x': 25, 'y': 30, 'width': 160, 'height': 60, 'first': 40, 'last': 80, 'lines': 5},
                'fields': [],
            }},
        }
        before = layout(editor.current, 'xAx xx', template, factor=0)['pages'][0]['placements']
        editor.update({'revision': 0, 'action': 'scale', 'character': 'A', 'scale': 1,
                       'left_space': .25, 'right_space': .5})
        after = layout(editor.current, 'xAx xx', template, factor=0)['pages'][0]['placements']

        # Penpad applies a small pen-position jitter when the input font changes.
        self.assertAlmostEqual(after[0]['width'] - before[0]['width'], 2.25, delta=.08)
        self.assertAlmostEqual(after[1]['x'] - before[1]['x'], 2.25, delta=.08)
        self.assertAlmostEqual(after[1]['width'], before[1]['width'], delta=.08)
        self.assertEqual([item['baseline'] for item in after], [item['baseline'] for item in before])

if __name__ == '__main__':
    unittest.main()
