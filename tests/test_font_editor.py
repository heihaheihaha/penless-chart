import hashlib
from pathlib import Path
import test_font_render
AVAILABLE = test_font_render.AVAILABLE
import unittest

@unittest.skipUnless(AVAILABLE, 'install .[font] to test font editing')
class FontEditorTests(unittest.TestCase):
    setUp=test_font_render.FontRenderTests.setUp

    def editor(self):
        from app.font_editor import FontEditor
        return FontEditor(self.font,Path(self.tmp.name)/'project')

    def test_scale_is_absolute_and_original_is_preserved(self):
        from app.font_render import inspect_font
        e=self.editor();source=self.font.read_bytes()
        e.update({'action':'scale','character':'A','scale':2,'revision':0})
        box=inspect_font(e.current)['bounds']['A']
        self.assertAlmostEqual(box[2]-box[0],800)
        e.update({'action':'scale','character':'A','scale':1.5,'revision':1})
        box=inspect_font(e.current)['bounds']['A']
        self.assertAlmostEqual(box[2]-box[0],600)
        self.assertEqual(self.font.read_bytes(),source)
        self.assertEqual(e.original.read_bytes(),source)
        self.assertEqual(self.editor().info()['revision'],2)
        e.update({'action':'restore','character':'A','revision':2})
        self.assertEqual(inspect_font(e.current)['bounds']['A'],[50,100,450,500])

    def test_add_scale_render_and_restore(self):
        from app.font_render import inspect_font, make_notebook
        e=self.editor()
        e.update({'action':'draw','character':'1','width':8,'strokes':[[[180,120],[180,300]]],'revision':0})
        self.assertIn('1',e.info()['characters'])
        a=inspect_font(e.current)['bounds']['1']
        e.update({'action':'scale','character':'1','scale':1.5,'revision':1})
        b=inspect_font(e.current)['bounds']['1']
        self.assertAlmostEqual((b[3]-b[1])/(a[3]-a[1]),1.5,places=2)
        nb,_=make_notebook(e.current,'Ax1');self.assertTrue(nb.pages)
        e.update({'action':'restore','character':'1','revision':2})
        self.assertNotIn('1',e.info()['characters'])

    def test_invalid_edits_do_not_commit(self):
        e=self.editor()
        for data in [
            {'action':'scale','character':'A','scale':float('nan'),'revision':0},
            {'action':'draw','character':'1','width':8,'strokes':[],'revision':0},
            {'action':'draw','character':'A','width':8,'strokes':[[[0,0]]],'revision':0},
            {'action':'scale','character':'A','scale':1.5,'revision':99},
        ]:
            with self.assertRaises(ValueError):e.update(data)
            self.assertEqual(e.info()['revision'],0)
            self.assertFalse(e.manifest.exists())

    def test_supplementary_unicode_roundtrip(self):
        e=self.editor()
        e.update({'action':'draw','character':'😀','width':8,'strokes':[[[180,120],[180,300]]],'revision':0})
        self.assertIn('😀',self.editor().info()['characters'])

    def test_baseline_is_absolute_and_independent_of_scale(self):
        from app.font_render import inspect_font
        e=self.editor()
        e.update({'action':'scale','character':'A','scale':1.5,'baseline':25,'revision':0})
        box=inspect_font(e.current)['bounds']['A']
        # Synthetic font body is 400 units: 25% raises every point by 100.
        self.assertEqual(box,[50,200,650,800])
        e.update({'action':'scale','character':'A','scale':1,'baseline':-25,'revision':1})
        self.assertEqual(inspect_font(e.current)['bounds']['A'],[50,0,450,400])
        self.assertEqual(self.editor().info()['edits']['A']['baseline'],-25)
        e.update({'action':'restore','character':'A','revision':2})
        self.assertEqual(inspect_font(e.current)['bounds']['A'],[50,100,450,500])

    def test_batch_saves_multiple_glyphs_in_one_revision(self):
        from app.font_render import inspect_font

        e = self.editor()
        source = {'sheet_id': 'sheet', 'batch_id': 'scan'}
        e.add_outlines({'1': {
            'contours': [[[50, 100], [250, 500], [450, 100]]],
            'advance': 500,
            'source': source,
        }})
        previous = e.current
        previous_bytes = previous.read_bytes()
        result = e.update({
            'action': 'scale_batch',
            'revision': 1,
            'adjustments': [
                {'character': 'A', 'scale': 1.5, 'baseline': 25},
                {'character': '1', 'scale': 0.5, 'baseline': -12.5},
            ],
        })

        self.assertEqual(result['revision'], 2)
        self.assertEqual(self.editor().state['edits']['1']['source'], source)
        bounds = inspect_font(e.current)['bounds']
        self.assertEqual(bounds['A'], [50, 200, 650, 800])
        self.assertEqual(bounds['1'], [50, 50, 250, 250])
        self.assertEqual(bounds['x'], [50, 100, 450, 500])
        self.assertEqual(previous.read_bytes(), previous_bytes)

    def test_invalid_or_stale_batch_saves_nothing(self):
        e = self.editor()
        valid = {'character': 'A', 'scale': 1.5, 'baseline': 25}
        invalid_adjustments = [
            [],
            [valid, valid],
            [valid, {'character': 'B', 'scale': 1, 'baseline': 0}],
            [valid, {'character': 'x', 'scale': 1, 'baseline': 101}],
            [valid, {'character': 'x', 'scale': float('nan'), 'baseline': 0}],
        ]
        for adjustments in invalid_adjustments:
            with self.subTest(adjustments=adjustments):
                with self.assertRaises(ValueError):
                    e.update({'action': 'scale_batch', 'revision': 0, 'adjustments': adjustments})
                self.assertEqual(e.state, {'revision': 0, 'edits': {}})
                self.assertFalse(e.manifest.exists())
                self.assertFalse((e.root / 'revision-1.ttf').exists())

        e.update({'action': 'scale', 'character': 'x', 'scale': 1.25, 'revision': 0})
        manifest = e.manifest.read_bytes()
        with self.assertRaisesRegex(ValueError, '其他窗口'):
            e.update({'action': 'scale_batch', 'revision': 0, 'adjustments': [valid]})
        self.assertEqual(e.manifest.read_bytes(), manifest)
        self.assertFalse((e.root / 'revision-2.ttf').exists())

    def test_independent_spacing_survives_save_and_font_import(self):
        from app.font_editor import FontEditor
        from app.font_render import inspect_font

        editor = self.editor()
        editor.update({'action': 'scale_batch', 'revision': 0, 'adjustments': [
            {'character': 'A', 'scale': 1.5, 'baseline': 25, 'left_space': .125, 'right_space': .25},
        ]})
        previous = inspect_font(editor.current)
        self.assertEqual(previous['bounds']['A'], [100, 200, 700, 800])
        self.assertEqual(previous['advances']['A'], 875)
        self.assertEqual(previous['added_spacing'], {'A': [50, 100]})
        self.assertEqual(previous['bounds']['x'], [50, 100, 450, 500])
        self.assertEqual(previous['advances']['x'], 500)

        editor = self.editor()
        result = editor.update({'action': 'scale', 'character': 'A', 'revision': 1, 'right_space': .375})
        after = inspect_font(editor.current)
        self.assertEqual(result['edits']['A'], {
            'scale': 1.5, 'baseline': 25, 'left_space': .125, 'right_space': .375,
        })
        self.assertEqual(after['bounds']['A'], previous['bounds']['A'])
        self.assertEqual(after['advances']['A'], 925)
        self.assertEqual(after['added_spacing'], {'A': [50, 150]})

        imported = FontEditor(editor.current, Path(self.tmp.name) / 'reimport')
        self.assertEqual(imported.info()['added_spacing'], {'A': [50, 150]})
        imported.update({'action': 'scale', 'character': 'A', 'revision': 0, 'scale': .5})
        resized = inspect_font(imported.current)
        self.assertEqual(resized['added_spacing'], {'A': [50, 150]})
        self.assertEqual(resized['bounds']['A'][::2], [100, 400])
        self.assertEqual(resized['advances']['A'], 588)

        imported.add_outlines({'A': {'contours': [[[50, 100], [250, 500], [450, 100]]], 'advance': 500}})
        self.assertEqual(imported.info()['added_spacing'], {})
        imported.update({'action': 'restore', 'character': 'A', 'revision': 2})
        self.assertEqual(imported.info()['added_spacing'], {'A': [50, 150]})

    def test_invalid_spacing_does_not_save_batch(self):
        editor = self.editor()
        for invalid in ({'left_space': -0.1}, {'right_space': 1.1}, {'left_space': float('nan')}):
            with self.subTest(invalid=invalid), self.assertRaisesRegex(ValueError, '左、右留白'):
                editor.update({'action': 'scale_batch', 'revision': 0, 'adjustments': [
                    {'character': 'A', 'left_space': .25},
                    {'character': 'x', **invalid},
                ]})
        self.assertEqual(editor.info()['revision'], 0)
        self.assertFalse(editor.manifest.exists())
