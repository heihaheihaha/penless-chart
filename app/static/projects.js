async function initializeProjects() {
  const info = await request('/api/projects');
  $('desktopQuit').hidden = !info.desktop;
  if (!info.projects.some(project => project.id === workspaceId)) {
    workspaceId = 'default';
    localStorage.setItem('handwriting-project', workspaceId);
  }
  const select = $('projectSelect');
  select.replaceChildren(...info.projects.map(project => new Option(project.name, project.id)));
  select.value = workspaceId;
  select.disabled = false;
  $('toggleNewProject').disabled = false;
}

function openProject(id) {
  localStorage.setItem('handwriting-project', id);
  const next = new URL(location.href);
  next.searchParams.set('workspace', id);
  next.searchParams.set('view', 'font');
  next.hash = '';
  location.href = next.href;
}

$('projectSelect').onchange = async () => {
  const select = $('projectSelect');
  const id = select.value;
  select.disabled = true;
  try {
    await flushFontDraft();
    openProject(id);
  } catch (error) {
    toast(error.message, true);
    select.value = workspaceId;
    select.disabled = false;
  }
};

function showProjectForm(show) {
  $('newProjectForm').hidden = !show;
  $('toggleNewProject').setAttribute('aria-expanded', String(show));
  $(show ? 'newProjectName' : 'toggleNewProject').focus();
}

$('toggleNewProject').onclick = () => showProjectForm($('newProjectForm').hidden);
$('cancelNewProject').onclick = () => showProjectForm(false);
$('newProjectForm').onsubmit = async event => {
  event.preventDefault();
  const button = $('saveNewProject');
  button.disabled = true;
  $('projectSelect').disabled = true;
  try {
    await flushFontDraft();
    const result = await request('/api/projects', fontJson({name: $('newProjectName').value}));
    openProject(result.project_id);
  } catch (error) {
    toast(error.message, true);
    button.disabled = false;
    $('projectSelect').disabled = false;
  }
};

function readBase64(file) {
  return new Promise((resolve, reject) => {
    const reader = new FileReader();
    reader.onload = () => resolve(reader.result.split(',')[1]);
    reader.onerror = () => reject(reader.error);
    reader.readAsDataURL(file);
  });
}

$('desktopQuit').onclick = async () => {
  if (fontTrialBusy) return toast('请等当前试排生成完成。', true);
  try {
    await flushFontDraft();
    await request('/api/desktop-stop', {method: 'POST'});
    document.body.replaceChildren(Object.assign(document.createElement('p'), {textContent: '工作台已退出。'}));
  } catch (error) {
    toast(error.message, true);
  }
};
