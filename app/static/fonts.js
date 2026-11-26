let fontPaperDraft = {};
let projectFont = null;
let builtinFonts = null;
let savedPrintFont = null;
let previousPrintFont = '';
const printHeights = new Map();
const personalFontAction = 'manage-personal-font';
let fontSettingsLoad, fontDraftTimer;
let fontSettingsReady = false, fontDraftDirty = false;
let fontWrite = Promise.resolve();
let fontCheckVersion = 0, fontTrialVersion = 0, fontTrialBusy = false;
let editorReady = false, pendingEditorCharacter = null;
const fontEditor = $('projectFontEditor');
const fontJson = body => ({
  method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify(body),
});

function fontArtifact(job, name) {
  return projectUrl('/api/font-artifact?render=' + encodeURIComponent(job) + '&name=' + encodeURIComponent(name));
}

function hideFontResult() {
  fontTrialVersion++;
  $('fontOutput').hidden = true;
  const pages = $('fontPages');
  if (!$('fontBody').value.trim()) {
    pages.replaceChildren();
    $('fontTrialStatus').textContent = '输入正文后即可预览。';
  } else {
    $('fontTrialStatus').textContent = pages.childElementCount
      ? '排版有改动，点击「更新预览」查看。'
      : '点击「更新预览」查看排版。';
  }
}

function fontDraftBody() {
  return {
    text: $('fontBody').value,
    font: $('printFont').value || undefined,
    factor: Number($('fontFactor').value) / 100,
    ...fontPaperSettings(),
  };
}

function persistFontDraft() {
  if (!fontSettingsReady) return fontWrite;
  clearTimeout(fontDraftTimer);
  const body = fontDraftBody();
  fontDraftDirty = false;
  fontWrite = fontWrite.catch(() => {}).then(async () => {
    try {
      await request('/api/font-draft', fontJson(body));
      if (!fontDraftDirty) $('fontDraftStatus').textContent = '打印草稿已保存';
    } catch (error) {
      fontDraftDirty = true;
      $('fontDraftStatus').textContent = error.message;
      throw error;
    }
  });
  return fontWrite;
}

function flushFontDraft() {
  return fontDraftDirty ? persistFontDraft() : fontWrite;
}

function loadFontSettings() {
  if (!fontSettingsLoad) {
    fontSettingsLoad = (async () => {
      const [saved, presets] = await Promise.all([request('/api/font-draft'), request('/api/font-presets')]);
      builtinFonts = presets;
      savedPrintFont = saved.font || null;
      fontPaperDraft = saved;
      $('fontBody').value = saved.text || '';
      $('fontFactor').value = Math.round((saved.factor ?? .1) * 100);
      await refreshPaperCatalog();
      fillPrintFonts(saved.x_height_mm);
      fontSettingsReady = true;
      $('fontLoadStatus').textContent = '';
      updatePrintAvailability();
      if ($('fontTrial').disabled) hideFontResult();
      else await renderFontTrial(true);
    })().catch(error => {
      fontSettingsLoad = null;
      throw error;
    });
  }
  return fontSettingsLoad;
}

function updatePrintAvailability() {
  const key = $('printFont').value;
  const hasFont = Boolean(key && key !== personalFontAction && (key !== 'personal' || projectFont?.characters));
  $('fontPrint').hidden = !fontSettingsReady;
  $('fontTrial').disabled = !fontSettingsReady || !hasFont || !$('fontBody').value.trim() || fontTrialBusy;
}

function defaultPrintHeight(key) {
  return builtinFonts?.find(font => font.key === key)?.x_height_mm ?? 2.8;
}

function fillPrintFonts(initialHeight) {
  if (!builtinFonts || !projectFont) return;
  const select = $('printFont');
  const key = select.value || savedPrintFont;
  const options = builtinFonts.map(font => new Option(font.family, font.key));
  if (projectFont.characters) options.push(new Option('个人字体 · ' + projectFont.family, 'personal'));
  if (!options.length) options.push(new Option('请选择字体', ''));
  const action = new Option(projectFont.attached ? '创建或编辑个人字体…' : '创建个人字体…', personalFontAction);
  select.replaceChildren(...options, action);
  select.value = options.some(option => option.value === key) ? key : (options[0]?.value || '');
  if (!previousPrintFont || previousPrintFont !== select.value) {
    $('fontXHeight').value = initialHeight ?? defaultPrintHeight(select.value);
    previousPrintFont = select.value;
  }
  updatePrintAvailability();
}

$('printFont').onchange = () => {
  if ($('printFont').value === personalFontAction) {
    $('printFont').value = previousPrintFont;
    openPersonalFontWorkshop(true);
    return;
  }
  printHeights.set(previousPrintFont, Number($('fontXHeight').value));
  previousPrintFont = $('printFont').value;
  $('fontXHeight').value = printHeights.get(previousPrintFont) ?? defaultPrintHeight(previousPrintFont);
  fontInput();
};

async function openPersonalFontWorkshop(focus = false) {
  activateView('workshop');
  try {
    if (!projectFont) await refreshProjectFont();
    if (focus && !$('workshopView').hidden) {
      $(projectFont.attached ? 'fontWorkshopTitle' : 'newFontFamily').focus();
    }
    await showFontWorkshop();
  } catch (error) {
    toast(error.message, true);
  }
}

function sendEditorSelection() {
  if (!editorReady || pendingEditorCharacter === null) return;
  fontEditor.contentWindow.postMessage({
    type: 'handwriting-font-editor-select', character: pendingEditorCharacter,
  }, location.origin);
  pendingEditorCharacter = null;
}

fontEditor.addEventListener('load', () => {
  if (!fontEditor.hasAttribute('src')) return;
  editorReady = true;
  sendEditorSelection();
});

function selectCharInEditor(character) {
  openPersonalFontWorkshop();
  $('fontEditSection').open = true;
  pendingEditorCharacter = character;
  sendEditorSelection();
  $('fontEditSection').scrollIntoView({block: 'start'});
}

function missingButtons(chars) {
  const result = $('fontMissing');
  result.replaceChildren();
  if (!chars.length) return;
  const title = document.createElement('p');
  title.textContent = '缺字将原位留白。病案单预览用红框标出留白位置。';
  result.append(title);
  if ($('printFont').value !== 'personal') {
    const list = document.createElement('p');
    list.textContent = chars.join('　');
    result.append(list);
    return;
  }
  for (const character of chars) {
    const button = document.createElement('button');
    button.textContent = character;
    button.setAttribute('aria-label', '补写 ' + character);
    button.onclick = () => selectCharInEditor(character);
    result.append(button);
  }
}

async function checkFont() {
  const version = ++fontCheckVersion;
  if (!fontSettingsReady || !$('printFont').value) {
    $('fontMissing').replaceChildren();
    return;
  }
  try {
    const body = fontDraftBody();
    const result = await request('/api/font-check', fontJson({text: body.text, fields: body.fields, font: body.font}));
    if (version === fontCheckVersion) missingButtons(result.missing);
  } catch (error) {
    if (version === fontCheckVersion) $('fontMissing').textContent = error.message;
  }
}

function displayProjectFont(font, savedInEditor = false) {
  const previous = projectFont;
  const bindingChanged = previous?.id !== font.id;
  const revisionChanged = previous?.revision !== font.revision;
  if (!bindingChanged && previous && previous.revision > font.revision) return;
  projectFont = font;

  $('fontEditSection').hidden = !font.attached;
  $('projectFontStatus').hidden = !font.attached;
  if (font.attached) {
    $('projectFontStatus').textContent = font.family + ' · 版本 ' + font.revision
      + ' · ' + Array.from(font.characters).length + ' 个字符';
    if (!fontEditor.hasAttribute('src') || bindingChanged || (revisionChanged && !savedInEditor)) {
      editorReady = false;
      fontEditor.src = projectUrl('/font-editor?embed=1&v=' + font.revision);
    }
  }
  if ((bindingChanged || revisionChanged) && $('printFont').value === 'personal') hideFontResult();
  refreshWorkshopFont(font, bindingChanged);
  fillPrintFonts();
  updatePrintAvailability();
}

window.addEventListener('message', event => {
  if (event.origin !== location.origin || event.source !== fontEditor.contentWindow) return;
  const data = event.data;
  if (data?.type === 'handwriting-font-editor-height' && Number.isFinite(data.height) && data.height > 0) {
    fontEditor.style.height = Math.ceil(data.height) + 'px';
  }
  if (data?.type === 'handwriting-font-editor-saved' && projectFont?.attached
      && Number.isInteger(data.revision) && data.revision > projectFont.revision
      && typeof data.characters === 'string') {
    displayProjectFont({
      ...projectFont,
      revision: data.revision,
      characters: data.characters,
      family: typeof data.family === 'string' ? data.family : projectFont.family,
    }, true);
    checkFont();
  }
});

async function refreshProjectFont() {
  displayProjectFont(await request('/api/font-info'));
  await checkFont();
}

async function showFontView() {
  activateView('font');
  try {
    await refreshProjectFont();
    await loadFontSettings();
    $('fontLoadStatus').textContent = '';
  } catch (error) {
    $('fontLoadStatus').textContent = error.message;
  }
}

$('fontTab').onclick = showFontView;
$('workshopTab').onclick = () => openPersonalFontWorkshop(true);
$('returnToPrint').onclick = async () => {
  await showFontView();
  $('fontPrintTitle').focus();
};
$('useWorkshopFont').onclick = async () => {
  await showFontView();
  if (!$('printFont').querySelector('option[value="personal"]')) return;
  if ($('printFont').value !== 'personal') {
    $('printFont').value = 'personal';
    $('printFont').dispatchEvent(new Event('change'));
  }
  if (!$('fontView').hidden && !$('fontTrial').disabled && $('fontOutput').hidden) {
    await renderFontTrial();
  }
  $('fontPrintTitle').focus();
};

$('attachFont').onclick = async () => {
  const file = $('projectFontFile').files[0];
  if (!file) return toast('请选择个人字体', true);
  if (file.size > 5 * 1024 * 1024) return toast('字体须小于 5 MB', true);
  $('attachFont').disabled = true;
  try {
    const font = await request('/api/font-attach', fontJson({content: await readBase64(file)}));
    clearWorkshopBatch();
    displayProjectFont({...font, attached: true});
    $('projectFontFile').value = '';
    await checkFont();
    toast('字体已关联到当前项目');
  } catch (error) {
    toast(error.message, true);
  } finally {
    $('attachFont').disabled = false;
  }
};

function fontInput() {
  if (!fontSettingsReady) return;
  updatePrintAvailability();
  hideFontResult();
  fontDraftDirty = true;
  $('fontDraftStatus').textContent = '正在保存草稿…';
  clearTimeout(fontDraftTimer);
  fontDraftTimer = setTimeout(() => persistFontDraft().catch(() => {}), 400);
  checkFont();
}

$('fontBody').oninput = fontInput;
$('fontFactor').oninput = fontInput;
async function renderFontTrial(reuse = false) {
  fontTrialBusy = true;
  updatePrintAvailability();
  hideFontResult();
  const version = fontTrialVersion;
  const body = fontDraftBody();
  $('fontTrialStatus').textContent = '正在生成试排…';
  try {
    await flushFontDraft();
    if (version !== fontTrialVersion) return;
    const response = await fetch('/api/font-trial', {
      ...fontJson({...body, reuse}), headers: {'Content-Type': 'application/json', 'X-Workspace-ID': workspaceId},
    });
    const result = await response.json();
    if (version !== fontTrialVersion) return;
    if (!response.ok) throw new Error(result.error || '试排失败');
    missingButtons(result.missing || []);
    $('fontPdfText').href = fontArtifact(result.render_id, 'personal-font-text.pdf');
    $('fontPdfTemplate').href = fontArtifact(result.render_id, 'personal-font-template.pdf');
    $('fontPages').replaceChildren();
    for (let i = 1; i <= result.pages; i++) {
      const image = new Image();
      const suffix = result.pages === 1 ? '' : '-' + String(i).padStart(2, '0');
      image.src = fontArtifact(result.render_id, 'personal-font-template' + suffix + '.png');
      image.alt = '病案单预览第 ' + i + ' 页';
      if (i > 1) image.loading = 'lazy';
      $('fontPages').append(image);
    }
    $('fontPages').scrollTop = 0;
    $('fontPdfText').hidden = result.mode === 'template';
    $('fontPdfTemplate').hidden = result.mode === 'text';
    $('fontOutput').hidden = false;
    $('fontTrialStatus').textContent = '已生成 ' + result.pages + ' 页。'
      + (result.missing?.length ? ' ' + result.missing.length + ' 种缺字已原位留白。' : '')
      + (result.manual_alignment ? ' 已应用横向 ' + result.offset_mm.x + ' mm、纵向 ' + result.offset_mm.y + ' mm。请试打确认。' : '')
      + (result.calibration_status && result.calibration_status !== 'verified' ? ' 校准尚未通过复打，仅供试排。' : '');
  } catch (error) {
    if (version === fontTrialVersion) $('fontTrialStatus').textContent = error.message;
  } finally {
    fontTrialBusy = false;
    updatePrintAvailability();
  }
}

$('fontTrial').onclick = () => {
  $('fontPreview').scrollIntoView({block: 'start'});
  return renderFontTrial();
};
