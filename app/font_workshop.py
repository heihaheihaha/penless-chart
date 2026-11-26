"""Project-scoped printable writing sheets and batch import of scanned characters."""

import base64
import hashlib
import io
import json
import math
from pathlib import Path
import tempfile
import uuid

import numpy as np
from PIL import Image, ImageFilter, ImageOps, UnidentifiedImageError
from reportlab.lib.units import mm
from reportlab.pdfgen.canvas import Canvas

from .font_plan import BASIC
from .font_projects import atomic_json, create_font, editor_for, info
from .font_trace import to_font_units, trace_mask
from .paper_geometry import homography, read_scan, validate_corners
from .paper_templates import ident


PAGE_WIDTH = 210
PAGE_HEIGHT = 297
MARKS = [(11, 11), (199, 11), (199, 286), (11, 286)]
MARK_SIZE = 5
COLUMNS = 6
PER_PAGE = 48
PIXELS_PER_MM = 9
TAG_BITS = 32
TAG_Y = 27
GUIDE_HEIGHT = 8


def _sheet_root(root):
    return Path(root) / 'font-sheets'


def _sheet(root, sheet_id):
    path = _sheet_root(root) / ident(sheet_id) / 'sheet.json'
    return json.loads(path.read_text(encoding='utf-8'))


def _pages(sheet):
    return [sheet['characters'][i:i + PER_PAGE]
            for i in range(0, len(sheet['characters']), PER_PAGE)]


def _tag(sheet, page):
    digest = hashlib.sha256(f"{sheet['id']}:{page}".encode()).digest()
    return np.unpackbits(np.frombuffer(digest[:TAG_BITS // 8], dtype=np.uint8))


def _tag_x(index):
    return 65 + 2.5 * index


def _cells(characters):
    for index, character in enumerate(characters):
        row, column = divmod(index, COLUMNS)
        x = 16 + column * 30
        y = 36 + row * 29
        yield character, (x, y + 6, x + 28, y + 26), y + 21


def create_sheet(root, characters):
    if not isinstance(characters, str) or len(characters) > 4096:
        raise ValueError('请输入要采集的字符')
    characters = ''.join(dict.fromkeys(ch for ch in characters if not ch.isspace()))
    if not characters or any(not 33 <= ord(ch) <= 126 for ch in characters):
        raise ValueError('纸质字表支持英文字母、数字和可打印英文标点')
    sheet = {'id': uuid.uuid4().hex, 'characters': characters}
    atomic_json(_sheet_root(root) / sheet['id'] / 'sheet.json', sheet)
    return _sheet_summary(sheet)


def _sheet_summary(sheet):
    return {**sheet, 'pages': len(_pages(sheet))}


def sheet_pdf(sheet):
    output = io.BytesIO()
    pdf = Canvas(output, pagesize=(PAGE_WIDTH * mm, PAGE_HEIGHT * mm))
    pdf.setTitle('Handwriting Workbench - Writing Sheet')

    def stroke(x0, y0, x1, y1):
        pdf.line(x0 * mm, (PAGE_HEIGHT - y0) * mm, x1 * mm, (PAGE_HEIGHT - y1) * mm)

    def box(x, y, width, height, fill=False):
        pdf.rect(x * mm, (PAGE_HEIGHT - y - height) * mm,
                 width * mm, height * mm, stroke=int(not fill), fill=int(fill))

    pages = _pages(sheet)
    for index, characters in enumerate(pages, start=1):
        pdf.setFillGray(0)
        for x, y in MARKS:
            box(x - MARK_SIZE / 2, y - MARK_SIZE / 2, MARK_SIZE, MARK_SIZE, fill=True)
        for bit_index, bit in enumerate(_tag(sheet, index)):
            if bit:
                box(_tag_x(bit_index) - .8, TAG_Y - 1.1, 1.6, 2.2, fill=True)
        pdf.setFont('Helvetica-Bold', 18)
        pdf.drawCentredString(105 * mm, (PAGE_HEIGHT - 15) * mm, 'Handwriting practice sheet')
        pdf.setFont('Helvetica', 9)
        pdf.drawCentredString(105 * mm, (PAGE_HEIGHT - 21) * mm,
                              'Print at 100%. Use a black pen. Keep each letter inside its box.')
        pdf.setLineWidth(.26 * mm)
        for character, (x0, y0, x1, y1), baseline in _cells(characters):
            pdf.setFillGray(.15)
            pdf.setFont('Helvetica-Bold', 12)
            pdf.drawString((x0 + 1) * mm, (PAGE_HEIGHT - y0 + 1.6) * mm, character)
            pdf.setStrokeGray(.83)
            box(x0, y0, x1 - x0, y1 - y0)
            pdf.setStrokeGray(.76)
            stroke(x0, baseline, x1, baseline)
            pdf.setDash(2, 3)
            pdf.setStrokeGray(.83)
            stroke(x0, baseline - GUIDE_HEIGHT, x1, baseline - GUIDE_HEIGHT)
            pdf.setDash()
        pdf.setFillGray(.2)
        pdf.setFont('Helvetica', 8)
        pdf.drawCentredString(105 * mm, (PAGE_HEIGHT - 282) * mm,
                              'Solid line: baseline    /    Dashed line: lowercase height')
        pdf.drawCentredString(105 * mm, (PAGE_HEIGHT - 288) * mm,
                              f"Sheet {sheet['id'][:8]}    /    Page {index} of {len(pages)}")
        pdf.showPage()
    pdf.save()
    return output.getvalue()


def _find_marks(image):
    small = ImageOps.grayscale(image)
    small.thumbnail((900, 900))
    dark = small.point(lambda value: 0 if value < 115 else 255).filter(ImageFilter.MaxFilter(7))
    width, height = dark.size
    corners = [(0, 0), (width, 0), (width, height), (0, height)]
    window_w, window_h = round(width * .22), round(height * .17)
    marks = []
    for corner_x, corner_y in corners:
        left = width - window_w if corner_x else 0
        top = height - window_h if corner_y else 0
        ys, xs = np.nonzero(np.asarray(dark.crop((left, top, left + window_w, top + window_h))) == 0)
        if len(xs) < 5:
            raise ValueError('找不到四个黑色定位方块，请按正向重扫，保留四角方块及白边')
        points = np.column_stack((xs + left, ys + top))
        nearest = points[np.argmin(np.linalg.norm(points - (corner_x, corner_y), axis=1))]
        cluster = points[np.linalg.norm(points - nearest, axis=1) <= min(width, height) * .04]
        span = np.ptp(cluster, axis=0)
        if len(cluster) < 5 or min(span) < 2 or max(span) > 2.5 * min(span):
            raise ValueError('定位方块不完整或扫描分辨率过低，请保留白边并重新扫描')
        x, y = cluster.mean(axis=0) + .5
        marks.append((x * image.width / width, y * image.height / height))
    return validate_corners(marks, image.size)


def _rectify_scan(scan):
    observed = _find_marks(scan)
    # The sheet uses inset marks so a trimmed white outer margin is harmless.
    desired = np.asarray(MARKS) * PIXELS_PER_MM
    matrix = homography(desired, observed)
    return scan.convert('L').transform(
        (PAGE_WIDTH * PIXELS_PER_MM, PAGE_HEIGHT * PIXELS_PER_MM),
        Image.Transform.PERSPECTIVE, tuple(matrix.flat)[:8],
        Image.Resampling.BICUBIC, fillcolor=255,
    )


def _find_page(rectified, sheet):
    pixels = np.asarray(rectified)
    px = PIXELS_PER_MM
    y = TAG_Y * px
    sample = [np.median(pixels[y - 4:y + 5, round(_tag_x(i) * px) - 3:round(_tag_x(i) * px) + 4]) < 125
              for i in range(TAG_BITS)]
    for index in range(1, len(_pages(sheet)) + 1):
        if np.array_equal(sample, _tag(sheet, index)):
            return index
    raise ValueError('字表编号无法匹配，请选择本次打印的字表，并确认扫描方向正确、页首完整')


def _preview(mask, guide_y, guide_height):
    preview = Image.fromarray(np.where(mask, 30, 255).astype(np.uint8)).convert('RGB')
    pixels = np.asarray(preview).copy()
    for y in (guide_y, guide_y - guide_height):
        row = pixels[round(y)]
        row[~mask[round(y)]] = (178, 196, 195)
    preview = Image.fromarray(pixels)
    preview.thumbnail((140, 95), Image.Resampling.LANCZOS)
    output = io.BytesIO()
    preview.save(output, format='PNG')
    return 'data:image/png;base64,' + base64.b64encode(output.getvalue()).decode('ascii')


def _cell_results(rectified, characters, threshold):
    px = PIXELS_PER_MM
    for character, (x0, y0, x1, y1), baseline in _cells(characters):
        cell = rectified.crop(tuple(round(value * px) for value in (x0, y0, x1, y1)))
        mask = np.asarray(cell) < threshold
        contours = trace_mask(mask)
        guide_y = (baseline - y0) * px
        guide_height = GUIDE_HEIGHT * px
        result = {'character': character, 'status': 'blank'}
        if contours:
            margin = px * .6
            touches_edge = any(x < margin or y < margin or x > cell.width - margin or
                               y > cell.height - margin for contour in contours for x, y in contour)
            if sum(map(len, contours)) > 5000 or mask.mean() > .5:
                result['status'] = 'unclear'
            elif touches_edge:
                result['status'] = 'edge'
            else:
                result['status'] = 'ready'
                result.update(contours=contours, guide_y=guide_y, guide_height=guide_height)
            result['preview'] = _preview(mask, guide_y, guide_height)
        yield result


def analyze(root, sheet_id, content, threshold=155):
    sheet = _sheet(root, sheet_id)
    threshold = float(threshold)
    if not math.isfinite(threshold) or not 90 <= threshold <= 180:
        raise ValueError('墨迹阈值须在 90–180 之间')
    try:
        rectified = _rectify_scan(read_scan(content))
    except (UnidentifiedImageError, Image.DecompressionBombError, OSError) as exc:
        raise ValueError('无法读取扫描图，请使用 PNG 或 JPEG') from exc
    page = _find_page(rectified, sheet)
    results = list(_cell_results(rectified, _pages(sheet)[page - 1], threshold))
    font = info(root)
    existing = set(font.get('characters', ''))
    batch = {'id': uuid.uuid4().hex, 'sheet_id': sheet_id, 'page': page,
             'font_id': font.get('id'), 'revision': font.get('revision')}
    parent = _sheet_root(root) / sheet_id / 'scans'
    parent.mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(dir=parent) as tmp:
        folder = Path(tmp)
        (folder / 'original.bin').write_bytes(content)
        outlines = [{k: v for k, v in item.items() if k != 'preview'} for item in results]
        atomic_json(folder / 'batch.json', {**batch, 'threshold': threshold, 'glyphs': outlines})
        folder.rename(parent / batch['id'])
    for item in results:
        item['existing'] = item['character'] in existing
        for key in ('contours', 'guide_y', 'guide_height'):
            item.pop(key, None)
    return {**batch, 'glyphs': results}


def apply_batch(root, sheet_id, batch_id, excluded, replace=False):
    if not isinstance(excluded, list) or any(not isinstance(ch, str) for ch in excluded):
        raise ValueError('跳过字符列表无效')
    folder = _sheet_root(root) / ident(sheet_id) / 'scans' / ident(batch_id)
    batch = json.loads((folder / 'batch.json').read_text(encoding='utf-8'))
    editor = editor_for(root)
    current = editor.info()
    if batch['font_id'] != current['id'] or batch['revision'] != current['revision']:
        raise ValueError('字体关联或版本已改变，请重新分析扫描图')
    existing = set(current['characters'])
    edits = {}
    for item in batch['glyphs']:
        character = item['character']
        if item['status'] != 'ready' or character in excluded or (character in existing and replace is not True):
            continue
        edit = to_font_units(item['contours'], item['guide_y'], item['guide_height'], editor)
        edits[character] = {**edit, 'source': {'sheet_id': sheet_id, 'batch_id': batch_id}}
    if not edits:
        raise ValueError('本页没有可导入的新字符')
    return {'imported': ''.join(edits), 'font': editor.add_outlines(edits)}


def get(root, query):
    sheet_id = query.get('sheet', [''])[0]
    if sheet_id:
        return sheet_pdf(_sheet(root, sheet_id)), 'application/pdf'
    paths = sorted(_sheet_root(root).glob('*/sheet.json'), key=lambda path: path.stat().st_mtime, reverse=True)
    sheets = [_sheet_summary(json.loads(path.read_text(encoding='utf-8'))) for path in paths]
    return {'basic': BASIC, 'sheets': sheets}, 'application/json; charset=utf-8'


def post(root, body):
    action = body.get('action')
    if action == 'create':
        return create_font(root, body.get('family'), body.get('replace'))
    if action == 'sheet':
        return create_sheet(root, body.get('characters'))
    if action == 'analyze':
        return analyze(root, body['sheet_id'], base64.b64decode(body['content'], validate=True),
                       body.get('threshold', 155))
    if action == 'apply':
        return apply_batch(root, body['sheet_id'], body['batch_id'], body.get('excluded', []),
                           body.get('replace'))
    raise ValueError('未知制字操作')
