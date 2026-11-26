"""Plan a personal font without mistaking reviewed bitmap crops for font coverage."""
import json
import string
from pathlib import Path

BASIC = string.ascii_uppercase + string.ascii_lowercase + string.digits + ".,:;!?'-()"

def build_font_plan(state, text=''):
    required=list(dict.fromkeys(BASIC+''.join(c for c in text if not c.isspace() and c.isprintable())))
    crops={r['label'] for r in state.get('regions',[]) if r.get('status')=='approved' and r.get('kind')=='character' and len(r.get('label',''))==1}
    return {'version':1,'required_characters':required,'capture_characters':required,
            'bitmap_labels':sorted(crops),'without_bitmap':[c for c in required if c not in crops],
            'with_bitmap_needing_font_capture':[c for c in required if c in crops],
            'font_coverage_verified':False,'source_revision':state.get('revision'),
            'note':'Bitmap approval is not font coverage or proof of intact strokes. Capture the full basic set once; variants are optional later.'}

def write_font_plan(plan, dest):
    dest=Path(dest);dest.mkdir(parents=True,exist_ok=True)
    (dest/'font-plan.json').write_text(json.dumps(plan,ensure_ascii=False,indent=2))
    chars=''.join(plan['capture_characters'])
    (dest/'characters.txt').write_text(chars+'\n')
    missing=''.join(plan['without_bitmap'])
    existing=''.join(plan['with_bitmap_needing_font_capture'])
    (dest/'开始制字.md').write_text(f'''# 个人字体采集清单

先建立完整、可用的个人字体，再补充变体。第一轮每字写一次，不需要反复填表。

## 本轮字符（{len(chars)} 个）

```text
{chars}
```

目前连裁片候选也没有的字符：

```text
{missing}
```

已有裁片但仍建议在规范模板上重写的字符：

```text
{existing}
```

旧裁片不是 TTF 字体，也不保证笔画完整；因此第一轮不据此跳过字符。

## 操作步骤

1. 在本地工作台进入「字体与试排」→「本地制作字体」。创建空白字体，或沿用项目中的 TrueType 字体。
2. 从本清单复制需要采集的英文字母、数字和标点，生成带页码和定位标记的 PDF 字表。
3. 按实际大小打印，用黑色笔填写。沿基线书写并把笔画留在格内。扫描时保留页首和四个黑色方块。
4. 逐页上传 PNG 或 JPEG 扫描，浏览预览后批量导入。需要个别补字时也可直接用画板。
5. 用相邻字符对照调整字高和基线，下载当前 TTF，或在项目内继续试排。

第一轮暂不采集多种写法、整词和连写。后续按实际文字覆盖需要再补；现有扫描素材保留供可选复用。

## 验收文字

The quick brown fox jumps over the lazy dog.
ABCDEFGHIJKLMNOPQRSTUVWXYZ
abcdefghijklmnopqrstuvwxyz
0123456789
He has a blue hat and a red rose. He reads the note.

Penpad 当前按单个 Unicode 字符读取轮廓，不能据此保证自动使用字体内的 OpenType 连字或随机替换。先验证基础字体，再决定这些高级特性的接法。
''')
    return dest/'开始制字.md'
