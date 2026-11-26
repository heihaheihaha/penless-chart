import io
import tempfile
import unittest
from pathlib import Path
from PIL import Image, ImageDraw
from pypdf import PdfReader
from app.rendering import layout,pdf,preview,MissingGlyphs
from app.processing import clean_region

class RenderingTests(unittest.TestCase):
    def index(self):
        return {'source_revision':4,'glyphs':[{'id':c+str(i),'label':c,'kind':'character','image':c+'.png','width':12,'height':20,'baseline':18,'x_height':18,'needs_visual_check':False} for c in 'ab' for i in (1,2)]}
    def test_seeded_layout_pagination_and_content(self):
        text='ab ab ab ab ab ab ab ab ab ab'
        settings={'writing_width_mm':15,'lines':2}
        plan=layout(self.index(),text,settings)
        self.assertEqual(plan,layout(self.index(),text,settings))
        self.assertGreater(plan['pages'],1)
        self.assertEqual(''.join(p['label'] for p in plan['placements']),text.replace(' ',''))
        for p in plan['placements']:
            self.assertLessEqual(p['x_mm']+p['width_mm'],40)
            self.assertLess(p['line'],2)
    def test_unknown_char_and_stale_library_block_output(self):
        with self.assertRaises(MissingGlyphs):layout(self.index(),'abc')
        with self.assertRaises(ValueError):layout({**self.index(),'stale':True},'ab')
    def test_two_modes_same_pages_and_images(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)
            for c in 'ab':Image.new('RGBA',(12,20),(20,30,30,255)).save(root/(c+'.png'))
            plan=layout(self.index(),'ab ab')
            for mode in ('text','template'):
                doc=PdfReader(io.BytesIO(pdf(plan,root,mode)))
                self.assertEqual(len(doc.pages),1)
                self.assertAlmostEqual(float(doc.pages[0].mediabox.width),210*72/25.4,places=3)
                ops=doc.pages[0].get_contents().operations
                self.assertEqual(sum(operator==b'Do' for _,operator in ops),4)
                image=Image.open(io.BytesIO(preview(plan,root,mode)))
                self.assertGreater(image.width,900)
    def test_ruling_cleanup_preserves_crossing_and_source(self):
        im=Image.new('RGB',(100,70),'white');d=ImageDraw.Draw(im)
        d.line((0,45,99,45),fill='black',width=3);d.rectangle((48,10,52,60),fill='black')
        original=im.tobytes();region={'box':[0,0,100,70],'baseline':45}
        clean,meta=clean_region(im,region,[{'y':45,'slope':0,'cx':50}])
        self.assertEqual(original,im.tobytes())
        self.assertLess(clean.width,15)
        self.assertGreater(clean.height,45)
        self.assertEqual(meta['rulings_crossed'],1)

if __name__=='__main__':unittest.main()
