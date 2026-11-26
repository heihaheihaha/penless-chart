import json
from pathlib import Path
import unittest
from unittest.mock import patch
import test_font_render

@unittest.skipUnless(test_font_render.AVAILABLE,'install .[font]')
class FontProjectTests(unittest.TestCase):
    setUp=test_font_render.FontRenderTests.setUp

    def test_project_isolation_and_reimport_preserves_edits(self):
        from app import font_projects as f
        a=Path(self.tmp.name)/'a';b=Path(self.tmp.name)/'b'
        f.attach(a,self.font.read_bytes());f.attach(b,self.font.read_bytes())
        f.editor_for(a).update({'action':'scale','character':'A','scale':1.5,'baseline':10,'revision':0})
        self.assertEqual(f.info(a)['revision'],1)
        self.assertEqual(f.info(b)['revision'],0)
        self.assertEqual(f.attach(a,self.font.read_bytes())['revision'],1)
        with self.assertRaises(ValueError):f.editor_for(Path(self.tmp.name)/'none')

    def test_missing_character_can_be_added(self):
        from app import font_projects as f
        root=Path(self.tmp.name)/'project';f.attach(root,self.font.read_bytes())
        result=f.trial(root,{'text':'A1'})
        self.assertEqual(result['missing'],['1'])
        self.assertTrue(f.artifact(root,result['render_id'],'personal-font-text.pdf').read_bytes().startswith(b'%PDF'))
        f.editor_for(root).update({'action':'draw','character':'1','width':8,'strokes':[[[180,120],[180,300]]],'revision':0})
        self.assertEqual(f.check(root,'A1')['missing'],[])

    def test_snapshot_is_immutable_after_font_edit(self):
        from app import font_projects as f
        root=Path(self.tmp.name)/'project';f.attach(root,self.font.read_bytes())
        with patch.object(f,'render',return_value={'pages':1}):
            result=f.trial(root,{'text':'Ax','factor':.25})
        folder=root/'font-renders'/result['render_id'];original=(folder/'font.ttf').read_bytes()
        f.editor_for(root).update({'action':'scale','character':'A','scale':2,'revision':0})
        self.assertEqual((folder/'font.ttf').read_bytes(),original)
        self.assertEqual(json.loads((folder/'snapshot.json').read_text())['font_revision'],0)
        with self.assertRaises(ValueError):f.artifact(root,'../x','personal-font-text.pdf')
        with self.assertRaises(ValueError):f.artifact(root,result['render_id'],'../../font.json')
