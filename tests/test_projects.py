import io
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from PIL import Image
from pypdf import PdfWriter
from app.projects import ProjectManager
from app.processing import clean_region, process_library, coverage
from app.server import Store

class ProjectTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup)
        self.root=Path(self.tmp.name);self.manager=ProjectManager(self.root)
    def png(self):
        out=io.BytesIO();Image.new('RGB',(600,800),'white').save(out,format='PNG');return out.getvalue()
    def test_empty_install_and_project_isolation(self):
        self.assertEqual(Store(self.root).read()['pages'],[])
        a,sa=self.manager.create(self.png(),'a.png','Alice','alpha','none')
        b,sb=self.manager.create(self.png(),'b.png','Bob','beta','none')
        self.assertNotEqual(a,b)
        aa=Store(self.manager.resolve(a));bb=Store(self.manager.resolve(b))
        aa.mutate({'op':'create','revision':0,'page':1,'box':[20,20,60,60]})
        self.assertEqual(len(aa.read()['regions']),1);self.assertEqual(bb.read()['regions'],[])
        self.assertEqual(aa.reference_text(),'alpha');self.assertEqual(bb.reference_text(),'beta')
        self.assertEqual(Store(self.root).read()['regions'],[])
    def test_path_rejected_and_failed_import_not_listed(self):
        with self.assertRaises(ValueError):self.manager.resolve('../default')
        with self.assertRaises(Exception):self.manager.create(b'bad','a.png','Bad','','none')
        self.assertEqual(len(self.manager.list()),1)
    def test_fallback_engine_has_uniform_schema(self):
        word={'label':'hello','box':[10,10,50,40],'baseline':36,'origin':'test-engine'}
        with patch('app.projects.recognize_image',return_value=([word],'test-engine')):
            pid,state=self.manager.create(self.png(),'sample.png','External engine','','auto')
        r=state['regions'][0]
        self.assertEqual(r['status'],'pending');self.assertEqual(r['page'],1);self.assertEqual(r['label'],'hello')
    def test_pdf_ingestion_without_text_layer(self):
        writer=PdfWriter();writer.add_blank_page(width=200,height=300)
        pdf=io.BytesIO();writer.write(pdf)
        pid,state=self.manager.create(pdf.getvalue(),'blank.pdf','PDF','','embedded')
        self.assertEqual(len(state['pages']),1);self.assertEqual(state['regions'],[])
        self.assertTrue(state['warnings'])
    def test_processing_does_not_change_source_or_approvals(self):
        pid,state=self.manager.create(self.png(),'original.png','Ink','','none')
        store=Store(self.manager.resolve(pid));store.mutate({'op':'create','revision':0,'page':1,'box':[20,20,60,60]})
        rid=store.read()['regions'][0]['id'];store.mutate({'op':'approve','revision':1,'id':rid,'label':'e'})
        original=store.path.read_bytes();page=(store.data/'pages/page-1.png').read_bytes()
        index=process_library(store.read(),store.data)
        self.assertEqual(store.path.read_bytes(),original);self.assertEqual((store.data/'pages/page-1.png').read_bytes(),page)
        self.assertTrue(index['glyphs'][0]['needs_visual_check'] or index['glyphs'][0]['removed_ink_fraction']==1)
        self.assertFalse(store.processed()['stale'])
        store.mutate({'op':'update','revision':2,'id':rid,'label':'a'})
        self.assertTrue(store.processed()['stale'])
    def test_coverage_never_silently_falls_back(self):
        index={'glyphs':[{'label':'e','kind':'character','needs_visual_check':False}]}
        self.assertEqual(coverage(index,'e f')['missing'],{'f':1})

if __name__=='__main__':unittest.main()
