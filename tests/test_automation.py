import copy
import json
import tempfile
import unittest
from pathlib import Path
from PIL import Image, ImageDraw
from app.automation import split_clear_letters, build_plan
from app.server import Store

class AutomationTests(unittest.TestCase):
    def image(self):
        im=Image.new('L',(100,70),240);d=ImageDraw.Draw(im)
        d.rectangle((10,10,25,55),fill=30);d.rectangle((45,10,62,55),fill=30)
        d.line((0,50,99,50),fill=30,width=2)
        return im
    def test_split_ignores_rule_without_changing_original(self):
        im=self.image();original=im.tobytes()
        self.assertEqual([p['label'] for p in split_clear_letters(im,'ab')],['a','b'])
        self.assertEqual(im.tobytes(),original)
    def test_does_not_force_count_or_split_punctuation(self):
        im=self.image()
        self.assertEqual(split_clear_letters(im,'abc'),[])
        self.assertEqual(split_clear_letters(im,'ab.'),[])
        ImageDraw.Draw(im).rectangle((25,20,45,35),fill=30)
        self.assertEqual(split_clear_letters(im,'ab'),[])
    def test_batch_validation_is_atomic_and_undoable(self):
        with tempfile.TemporaryDirectory() as tmp:
            data=Path(tmp);(data/'pages').mkdir();self.image().save(data/'pages/page-1.png')
            (data/'reference').mkdir();(data/'reference/admission-reference-unverified.md').write_text('ab')
            r={'id':'word','page':1,'box':[0,0,100,70],'label':'ab','kind':'word','baseline':50,'status':'pending','origin':'embedded-ocr','note':'','needs_cleanup':True}
            initial={'settings':{'min_source_width':0},'version':1,'revision':0,'source':{},'pages':[{'id':1,'width':100,'height':70}],'regions':[r],'history':[]}
            (data/'workspace.json').write_text(json.dumps(initial));store=Store(data)
            s=store.mutate({'op':'auto_prepare','revision':0})
            auto=[r for r in s['regions'] if r['origin']=='auto-gap']
            self.assertEqual(len(auto),2);self.assertTrue(all(r['status']=='pending' for r in auto))
            s=store.mutate({'op':'auto_prepare','revision':1});self.assertEqual(len(s['regions']),3)
            with self.assertRaises(ValueError):store.mutate({'op':'batch_approve','revision':2,'ids':[auto[0]['id'],'missing'],'reviewed':True})
            self.assertTrue(all(r['status']=='pending' for r in store.read()['regions']))
            s=store.mutate({'op':'batch_approve','revision':2,'ids':[r['id'] for r in auto],'reviewed':True})
            self.assertEqual(sum(r['status']=='approved' for r in s['regions']),2)
            s=store.mutate({'op':'undo','revision':3});self.assertTrue(all(r['status']=='pending' for r in s['regions']))

if __name__=='__main__':unittest.main()
