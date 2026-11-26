'use strict';

const $ = id => document.getElementById(id);
let workspaceId = new URLSearchParams(location.search).get('workspace')
  || localStorage.getItem('handwriting-project') || 'default';

function toast(text, error = false) {
  const alert = $('toast');
  alert.textContent = text;
  alert.classList.toggle('error', error);
  alert.style.display = 'block';
  clearTimeout(toast.timer);
  toast.timer = setTimeout(() => { alert.style.display = 'none'; }, 4200);
}

async function request(url, options) {
  const response = await fetch(url, {
    ...options, headers: {...options?.headers, 'X-Workspace-ID': workspaceId},
  });
  const value = await response.json();
  if (!response.ok) throw new Error(value.error || '请求失败');
  return value;
}

function projectUrl(url) {
  return url + (url.includes('?') ? '&' : '?') + 'workspace=' + encodeURIComponent(workspaceId);
}

function activateView(view) {
  const selectedTab = view === 'paper' ? 'paper' : 'font';
  for (const name of ['font', 'paper', 'workshop']) {
    $(name + 'View').hidden = name !== view;
  }
  for (const name of ['font', 'paper', 'workshop']) {
    const button = $(name + 'Tab');
    button.classList.toggle('active', name === view);
    if (name === view) button.setAttribute('aria-current', 'page');
    else button.removeAttribute('aria-current');
  }
  const url = new URL(location.href);
  if (url.searchParams.get('view') !== selectedTab) {
    url.searchParams.set('view', selectedTab);
    url.hash = '';
    history.replaceState(null, '', url);
  }
  window.scrollTo(0, 0);
}

window.addEventListener('DOMContentLoaded', async () => {
  try {
    await initializeProjects();
    $('workshopTab').disabled = false;
    if (new URLSearchParams(location.search).get('view') === 'paper') await showPaperView();
    else await showFontView();
  } catch (error) {
    toast('加载失败：' + error.message, true);
  }
});
