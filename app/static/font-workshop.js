let workshopSheets = [];
let workshopBatch = null;
let workshopExcluded = new Set();

function workshopRequest(action, data) {
  return request('/api/font-workshop', fontJson({action, ...data}));
}

async function showFontWorkshop() {
  const result = await request('/api/font-workshop');
  workshopSheets = result.sheets;
  if (!$('worksheetCharacters').value) $('worksheetCharacters').value = result.basic;
  const current = $('worksheetList').value || workshopSheets[0]?.id;
  $('worksheetList').replaceChildren(...workshopSheets.map(sheet => {
    const option = new Option(
      `${sheet.characters.length} 字 · ${sheet.pages} 页 · ${sheet.id.slice(0, 8)}`, sheet.id
    );
    return option;
  }));
  if (workshopSheets.some(sheet => sheet.id === current)) $('worksheetList').value = current;
  showWorksheet();
}

function refreshWorkshopFont(font, bindingChanged) {
  $('fontIdentityTitle').textContent = font.attached ? '更换个人字体' : '创建或导入个人字体';
  $('switchWorkshopFont').hidden = !font.attached;
  $('worksheetSetup').hidden = !font.attached;
  if (bindingChanged || !font.attached) {
    $('allowFontSwitch').checked = false;
    $('fontIdentity').open = !font.attached;
    $('fontEditSection').open = false;
  }
  $('useWorkshopFont').hidden = !font.characters;
  $('exportWorkshopFont').hidden = !font.characters;
  if (font.characters) {
    $('exportWorkshopFont').href = projectUrl('/api/font-file?v=' + font.revision);
    $('exportWorkshopFont').download = font.family + '.ttf';
  }
}

function clearWorkshopBatch() {
  workshopBatch = null;
  workshopExcluded = new Set();
  $('worksheetReview').hidden = true;
  $('worksheetGlyphs').replaceChildren();
  $('replaceScannedGlyphs').checked = false;
}

function showWorksheet() {
  const sheet = workshopSheets.find(item => item.id === $('worksheetList').value);
  $('worksheetSelection').hidden = !sheet;
  $('downloadWorksheet').hidden = !sheet;
  $('worksheetActions').hidden = !sheet;
  $('downloadWorksheet').href = sheet
    ? projectUrl('/api/font-workshop?sheet=' + sheet.id)
    : '#';
}

async function workshopAction(button, progress, action, statusId = 'workshopStatus') {
  const status = $(statusId);
  button.disabled = true;
  status.textContent = progress;
  try {
    status.textContent = await action();
  } catch (error) {
    status.textContent = error.message;
  } finally {
    button.disabled = false;
  }
}

$('createFontForm').onsubmit = event => {
  event.preventDefault();
  return workshopAction($('createLocalFont'), '正在创建字体…', async () => {
    await workshopRequest('create', {
      family: $('newFontFamily').value,
      replace: $('allowFontSwitch').checked,
    });
    clearWorkshopBatch();
    $('newFontFamily').value = '';
    await refreshProjectFont();
    if (!$('workshopView').hidden) $('worksheetTitle').focus();
    return '';
  }, 'newFontStatus');
};

$('createWorksheet').onclick = () => workshopAction($('createWorksheet'), '正在生成字表…', async () => {
  const sheet = await workshopRequest('sheet', {characters: $('worksheetCharacters').value});
  clearWorkshopBatch();
  await showFontWorkshop();
  $('worksheetList').value = sheet.id;
  showWorksheet();
  return `已生成 ${sheet.pages} 页。下载 PDF 后用黑色笔填写，扫描时保留四个黑色方块和页首。`;
});

$('worksheetList').onchange = () => {
  clearWorkshopBatch();
  showWorksheet();
  $('workshopStatus').textContent = '';
};

$('worksheetScan').onchange = clearWorkshopBatch;
$('worksheetThreshold').oninput = () => {
  clearWorkshopBatch();
  $('workshopStatus').textContent = '识别阈值已修改，请重新分析扫描图。';
};

$('analyzeWorksheet').onclick = () => workshopAction($('analyzeWorksheet'), '正在定位字表和提取笔画…', async () => {
  const file = $('worksheetScan').files[0];
  const sheetId = $('worksheetList').value;
  const threshold = Number($('worksheetThreshold').value);
  if (!file) throw new Error('请上传填写后的 PNG 或 JPEG 扫描图');
  if (file.size > 20 * 1024 * 1024) throw new Error('扫描图最多 20 MB');
  clearWorkshopBatch();
  const batch = await workshopRequest('analyze', {
    sheet_id: sheetId,
    threshold,
    content: await readBase64(file),
  });
  if ($('worksheetList').value !== sheetId || $('worksheetScan').files[0] !== file ||
      Number($('worksheetThreshold').value) !== threshold) {
    return '输入已改变，请重新分析。';
  }
  workshopBatch = batch;
  renderWorkshopBatch();
  return `已匹配字表第 ${batch.page} 页。请浏览整页预览，点选需要跳过的字符。`;
});

function updateWorkshopSelection() {
  const replace = $('replaceScannedGlyphs').checked;
  const count = workshopBatch.glyphs.filter(glyph => glyph.status === 'ready'
    && (!glyph.existing || replace) && !workshopExcluded.has(glyph.character)).length;
  $('applyWorksheet').disabled = !count || !workshopBatch.font_id;
  $('worksheetCount').textContent = workshopBatch.font_id
    ? `将导入 ${count} 个字符`
    : '请先创建或关联字体，再重新分析本页。';
  for (const tile of $('worksheetGlyphs').querySelectorAll('button')) {
    const skipped = workshopExcluded.has(tile.dataset.character);
    tile.setAttribute('aria-pressed', String(skipped));
    tile.querySelector('small').textContent = skipped ? '手动跳过'
      : tile.dataset.existing === 'true' ? (replace ? '将替换' : '已有字形，保留') : '可导入';
    tile.classList.toggle('glyph-skipped', skipped || (tile.dataset.existing === 'true' && !replace));
  }
}

function renderWorkshopBatch() {
  const glyphs = $('worksheetGlyphs');
  glyphs.replaceChildren();
  $('worksheetReview').hidden = false;
  $('replaceScannedLabel').hidden = !workshopBatch.glyphs.some(g => g.existing && g.status === 'ready');
  for (const item of workshopBatch.glyphs) {
    const ready = item.status === 'ready';
    const tile = document.createElement(ready ? 'button' : 'div');
    tile.className = 'worksheet-glyph';
    tile.dataset.character = item.character;
    tile.dataset.existing = item.existing;
    const name = document.createElement('strong');
    name.textContent = item.character;
    const status = document.createElement('small');
    status.textContent = {blank: '空白 · 跳过', edge: '贴边 · 跳过', unclear: '墨迹异常 · 跳过'}[item.status] || '';
    tile.append(name, status);
    if (item.preview) {
      const preview = new Image();
      preview.src = item.preview;
      preview.alt = `${item.character} 的墨迹预览`;
      tile.insertBefore(preview, status);
    }
    if (ready) {
      tile.onclick = () => {
        if (workshopExcluded.has(item.character)) workshopExcluded.delete(item.character);
        else workshopExcluded.add(item.character);
        updateWorkshopSelection();
      };
    } else {
      tile.classList.add('glyph-skipped');
    }
    glyphs.append(tile);
  }
  updateWorkshopSelection();
}

$('replaceScannedGlyphs').onchange = updateWorkshopSelection;

$('applyWorksheet').onclick = async () => {
  if (!workshopBatch) return;
  const batch = workshopBatch;
  $('applyWorksheet').disabled = true;
  $('workshopStatus').textContent = '正在构建字体…';
  try {
    const result = await workshopRequest('apply', {
      sheet_id: batch.sheet_id,
      batch_id: batch.id,
      excluded: [...workshopExcluded],
      replace: $('replaceScannedGlyphs').checked,
    });
    clearWorkshopBatch();
    await refreshProjectFont();
    $('workshopStatus').textContent =
      `已导入 ${result.imported.length} 个字符 · 字体版本 ${result.font.revision}。可下载 TTF 或继续试排。`;
  } catch (error) {
    $('workshopStatus').textContent = error.message;
    if (workshopBatch === batch) updateWorkshopSelection();
  }
};
