import copy
import io
import json
import tempfile
import unittest
import zipfile
from pathlib import Path
from PIL import Image
from app.server import Store, Conflict

class StoreTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory(); self.addCleanup(self.tmp.cleanup)
        self.data=Path(self.tmp.name); (self.data/'pages').mkdir()
        Image.new('RGB',(200,100),'white').save(self.data/'pages/page-1.png')
        self.initial={'version':1,'revision':0,'source':{'name':'fixture.pdf','sha256':'test'},'pages':[{'id':1,'width':200,'height':100}], 'regions':[{'id':str(i),'page':1,'box':[i*40,10,i*40+30,50],'label':'e','original_label':'e','kind':'character','baseline':40,'status':'pending','origin':'test','note':'','needs_cleanup':True} for i in (1,2)],'history':[]}
        (self.data/'workspace.json').write_text(json.dumps(self.initial));self.store=Store(self.data)
    def act(self,op,**kw): return self.store.mutate({'revision':self.store.read()['revision'],'op':op,**kw})
    def approved(self): return [r for r in self.store.read()['regions'] if r['status']=='approved']
    def test_multiple_variants_export_and_reload(self):
        self.act('approve',id='1');self.act('approve',id='2')
        fresh=Store(self.data);self.assertEqual(len(fresh.public()['regions']),2)
        with zipfile.ZipFile(io.BytesIO(fresh.export())) as z:
            index=json.loads(z.read('index.json')); self.assertEqual(len(index['glyphs']),2)
            self.assertEqual({g['label'] for g in index['glyphs']},{'e'})
            self.assertEqual(index['glyphs'][0]['baseline_in_crop'],30)
            for g in index['glyphs']: self.assertEqual(Image.open(io.BytesIO(z.read(g['image']))).size,(30,40))
    def test_invalid_label_rejected(self):
        for kw in ({'label':''},{'label':'ee'}):
            with self.assertRaises(ValueError): self.act('approve',id='1',**kw)
        self.assertEqual(self.store.read()['revision'],0)
    def test_geometry_finite_bounds_baseline(self):
        for kw in ({'box':[-1,0,30,50]}, {'box':[0,0,201,50]}, {'box':[0,0,float('nan'),50]}, {'baseline':51}):
            with self.assertRaises(ValueError):self.act('update',id='1',**kw)
    def test_edit_invalidates_and_undo_restores_library(self):
        self.act('approve',id='1',reviewed=True)
        self.act('update',id='1',label='a');self.assertEqual(self.approved(),[])
        self.act('undo');self.assertEqual(self.approved()[0]['label'],'e')
        self.act('reject',id='1');self.assertEqual(self.approved(),[])
        with zipfile.ZipFile(io.BytesIO(self.store.export())) as z:self.assertEqual(json.loads(z.read('index.json'))['glyphs'],[])
    def test_split_has_unlabelled_children_and_undo(self):
        self.act('approve',id='1',reviewed=True)
        s=self.act('split',id='1',x=55)
        children=[r for r in s['regions'] if r.get('parents')==['1']]
        self.assertEqual(len(children),2);self.assertTrue(all(r['label']=='' and r['status']=='pending' for r in children))
        self.assertEqual(children[0]['box'],[40,10,55,50]);self.assertEqual(self.approved(),[])
        self.act('undo');self.assertEqual(len(self.approved()),1)
    def test_merge_reversible(self):
        s=self.act('merge',ids=['1','2']);r=s['regions'][-1]
        self.assertEqual(r['box'],[40,10,110,50]);self.assertEqual(r['status'],'pending')
        self.assertEqual(sum(r['status']=='superseded' for r in s['regions']),2)
        self.act('undo');self.assertEqual(len(self.store.read()['regions']),2)
    def test_revision_conflict(self):
        self.act('update',id='1',label='a')
        with self.assertRaises(Conflict):self.store.mutate({'op':'reject','id':'1','revision':0})
        self.assertEqual(self.store.read()['regions'][0]['label'],'a')
    def test_label_is_never_file_path(self):
        self.act('approve',id='1',label='../../name',kind='ligature',reviewed=True)
        with zipfile.ZipFile(io.BytesIO(self.store.export())) as z:self.assertEqual(set(z.namelist()),{'index.json','README.txt','1.png'})
    def test_create_and_correct_bounds(self):
        s=self.act('create',page=1,box=[1,2,20,40]);r=s['regions'][-1]
        self.assertEqual(r['label'],'');self.act('update',id=r['id'],box=[2,3,22,43],baseline=33,label='a')
        self.assertEqual(self.store.read()['regions'][-1]['box'],[2,3,22,43])

if __name__=='__main__':unittest.main()
