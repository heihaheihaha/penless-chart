"""Regression cases for rulings crossing real ink; no private scans required."""
import unittest
import numpy as np
from PIL import Image, ImageDraw
from app.processing import clean_region, ink_alpha


class RuleRemovalTests(unittest.TestCase):
    def clean(self, image, box, baseline, lines=()):
        result, meta = clean_region(image, {'box':box, 'baseline':baseline}, list(lines))
        restored = np.zeros((box[3]-box[1], box[2]-box[0]), dtype=np.uint8)
        l,t,r,b = meta['trim_box']
        restored[t:b,l:r] = np.asarray(result)[:,:,3]
        return restored, meta

    def test_letter_crossbar_is_not_a_paper_rule(self):
        page=Image.new('RGB',(250,100),'white');d=ImageDraw.Draw(page)
        d.line((110,15,110,75),fill='black',width=3)
        d.line((130,15,130,75),fill='black',width=3)
        d.line((110,62,130,62),fill='black',width=2)
        alpha,meta=self.clean(page,[108,10,133,80],75)
        self.assertTrue(np.all(alpha[52,2:23]>200))
        self.assertEqual(meta['rulings_crossed'],0)

    def test_thin_diagonal_crossing_survives(self):
        page=Image.new('RGB',(240,100),'white');d=ImageDraw.Draw(page)
        d.line((0,60,239,60),fill='black',width=3)
        d.line((105,40,135,80),fill='black',width=2)
        source=page.tobytes()
        alpha,meta=self.clean(page,[100,30,141,90],60)
        for y in range(27,35):
            expected=105+(y+30-40)*.75-100
            self.assertGreater(alpha[y,max(0,int(expected)-2):int(expected)+3].max(),150)
        self.assertFalse(alpha[:,0:3].any())
        self.assertEqual(page.tobytes(),source)

    def test_stroke_ending_on_rule_is_not_amputated(self):
        page=Image.new('RGB',(240,100),'white');d=ImageDraw.Draw(page)
        d.line((0,60,239,60),fill='black',width=3)
        d.rectangle((118,20,122,60),fill='black')
        alpha,_=self.clean(page,[110,10,131,70],60)
        self.assertTrue(np.all(alpha[47:51,8:13]>200))
        self.assertFalse(alpha[50,:5].any())

    def test_no_detached_underline_below_letter(self):
        page=Image.new('RGB',(240,100),'white');d=ImageDraw.Draw(page)
        d.ellipse((110,30,130,57),outline='black',width=3)
        d.line((0,60,239,60),fill='black',width=2)
        alpha,_=self.clean(page,[105,25,136,62],60)
        self.assertFalse(alpha[34:].any())
        self.assertGreater(alpha[:33].sum(),20000)

    def test_rule_at_crop_boundary_uses_page_context(self):
        page=Image.new('RGB',(240,100),'white');d=ImageDraw.Draw(page)
        d.line((0,60,239,60),fill='black',width=3)
        d.line((120,20,120,80),fill='black',width=3)
        alpha,_=self.clean(page,[110,15,130,61],60)
        self.assertTrue(np.all(alpha[-1,9:12]>200))
        self.assertFalse(alpha[-1,:6].any())

    def test_loop_touching_rule_keeps_its_bottom(self):
        ink=Image.new('RGB',(240,100),'white')
        ImageDraw.Draw(ink).ellipse((110,30,130,61),outline='black',width=3)
        page=ink.copy();ImageDraw.Draw(page).line((0,60,239,60),fill='black',width=3)
        alpha,_=self.clean(page,[100,20,141,75],60)
        expected=ink_alpha(ink.crop((100,20,141,75)))>100
        self.assertGreater((alpha[expected]>100).mean(),.96)
        self.assertTrue(np.all(alpha[40,18:23]>100))

    def test_sloped_rule_and_one_sided_page_margin(self):
        page=Image.new('RGB',(300,100),'white');d=ImageDraw.Draw(page)
        d.line((95,59,299,63),fill='black',width=2)
        d.line((104,25,104,75),fill='black',width=3)
        alpha,meta=self.clean(page,[96,20,116,80],60,
                              [{'y':60,'slope':.02,'cx':150}])
        self.assertEqual(meta['rulings_crossed'],1)
        self.assertTrue(np.all(alpha[35:46,8]>200))
        self.assertFalse(alpha[35:46,16:].any())

    def test_rule_through_loop_middle_does_not_fill_counter(self):
        page=Image.new('RGB',(240,100),'white');d=ImageDraw.Draw(page)
        d.ellipse((112,25,128,85),outline='black',width=3)
        d.line((0,60,239,60),fill='black',width=3)
        alpha,_=self.clean(page,[105,20,136,90],60)
        self.assertFalse(alpha[38:43,14:17].any())

    def test_no_rule_leaves_strokes_and_dot_unchanged(self):
        page=Image.new('RGB',(240,100),'white');d=ImageDraw.Draw(page)
        d.line((112,30,130,65),fill='black',width=2)
        d.ellipse((118,19,121,22),fill='black')
        box=[105,15,137,75]
        alpha,meta=self.clean(page,box,65)
        np.testing.assert_array_equal(alpha,ink_alpha(page.crop(box)))
        self.assertEqual(meta['rulings_crossed'],0)


if __name__=='__main__':unittest.main()
