let paperCatalog={templates:[],calibrations:[]},paperModel=null,paperRole='first',paperImage=null,paperNormalized=false,paperDrag=null,calModel=null,calScan=null,calImage=null,calDrag=null;
const paperKey=t=>t?.id?`${t.id}@${t.revision}`:'';
const calStatus=s=>({unmeasured:'未测量',pending_verification:'待复打验证',verified:'复打已通过',verification_failed:'复打未达标'}[s]||s);
const bodyMap={x:'bodyX',y:'bodyY',width:'bodyWidth',height:'bodyHeight',first:'bodyFirst',last:'bodyLast',lines:'bodyLines'};
function paperUrl(action,extra={}){return projectUrl('/api/paper?'+new URLSearchParams({action,...extra}))}
function paperPost(body){return request('/api/paper',fontJson(body))}
function paperError(e){$('paperStatus').textContent=e.message||String(e);toast(e.message||String(e),true)}
function imageLoad(src){return new Promise((resolve,reject)=>{const im=new Image();im.onload=()=>resolve(im);im.onerror=()=>reject(new Error('无法读取扫描图'));im.src=src})}
function defaultPaperPage(){const w=Number($('paperWidth').value),h=Number($('paperHeight').value);return {body:{x:25,y:25,width:w-50,height:h-50,first:35,last:h-30,lines:26},fields:[],corners:[],corners_confirmed:false}}
function pageNow(){return paperModel.pages[paperRole]||(paperModel.pages[paperRole]=defaultPaperPage())}
function newPaper(){paperModel={name:'病案单',width_mm:210,height_mm:297,revision:0,pages:{first:defaultPaperPage()}};paperRole='first';$('paperRole').value='first';paperImage=null;paperNormalized=false;fillPaper()}
function readPaper(){if(!paperModel)return;paperModel.name=$('paperName').value;paperModel.width_mm=Number($('paperWidth').value);paperModel.height_mm=Number($('paperHeight').value);const p=pageNow();for(const [k,id]of Object.entries(bodyMap))p.body[k]=Number($(id).value);p.corners_confirmed=$('paperCornersConfirmed').checked}
function fillPaper(){const p=pageNow();$('paperName').value=paperModel.name;$('paperWidth').value=paperModel.width_mm;$('paperHeight').value=paperModel.height_mm;for(const[k,id]of Object.entries(bodyMap))$(id).value=p.body[k];$('paperCornersConfirmed').checked=!!p.corners_confirmed;renderFields();paperCornerInputs();drawPaper()}
function selectOptions(el, items, value, empty) {
  const options = items.map(item => {
    if (!item.template) return new Option(item.name + ' · v' + item.revision, paperKey(item));
    const mode = item.mode === 'text' ? '预印纸' : '白纸';
    const label = item.label || [item.paper, item.tray, item.feed, mode].join(' · ');
    return new Option(label + ' · ' + calStatus(item.status), item.id);
  });
  if (empty) options.unshift(new Option(empty, ''));
  el.replaceChildren(...options);
  if (options.some(option => option.value === value)) el.value = value;
}

async function refreshPaperCatalog() {
  paperCatalog = await request(paperUrl('list'));
  selectOptions($('templateList'), paperCatalog.templates, paperKey(paperModel), '新建模板');
  selectOptions($('calTemplate'), paperCatalog.templates, paperKey(calModel?.template || paperCatalog.default_template));
  selectOptions($('calibrationList'), paperCatalog.calibrations, calModel?.id, '新建校准');
  if (!$('calibrationPanel').hidden) selectFirstCalibration();
  fillFontPaperOptions();
}
async function showPaperView() {
  activateView('paper');
  try {
    await refreshPaperCatalog();
    if (!paperModel) newPaper();
  } catch (error) {
    paperError(error);
  }
}
$('paperTab').onclick = showPaperView;
$('paperTemplateTab').onclick = () => {
  $('templatePanel').hidden = false;
  $('calibrationPanel').hidden = true;
};
$('paperCalibrationTab').onclick = () => {
  $('templatePanel').hidden = true;
  $('calibrationPanel').hidden = false;
  selectFirstCalibration();
};
$('paperRefresh').onclick = () => refreshPaperCatalog().catch(paperError);

async function showPageSource(){const p=pageNow();paperNormalized=false;paperImage=p.scan_id?await imageLoad(paperUrl('scan',{id:p.scan_id})):null;fillPaper()}
$('templateList').onchange=async()=>{try{const model=paperCatalog.templates.find(t=>paperKey(t)===$('templateList').value);if(!model){newPaper();return}paperModel=structuredClone(model);paperRole='first';$('paperRole').value='first';await showPageSource();$('exportPaperTemplate').hidden=false;$('exportPaperTemplate').href=paperUrl('package',{id:model.id,revision:model.revision})}catch(e){paperError(e)}};
$('paperRole').onchange=async()=>{try{readPaper();paperRole=$('paperRole').value;await showPageSource()}catch(e){paperError(e)}};
$('removeContinuation').onclick=()=>{delete paperModel.pages.continuation;paperRole='first';$('paperRole').value='first';showPageSource().catch(paperError)};
$('paperScanFile').onchange=async()=>{try{const file=$('paperScanFile').files[0];if(!file)return;if(file.size>20*1024*1024)throw new Error('扫描图最大 20 MB');const scan=await paperPost({action:'upload',content:await readBase64(file)});const p=pageNow();p.scan_id=scan.id;p.corners=scan.corners||[[0,0],[scan.width-1,0],[scan.width-1,scan.height-1],[0,scan.height-1]];p.corners_confirmed=false;await showPageSource();$('paperStatus').textContent='已保留原扫描。拖动四角，确认后校正。'}catch(e){paperError(e)}};
$('showPaperCorners').onclick=()=>{readPaper();showPageSource().catch(paperError)};
$('normalizePaper').onclick=async()=>{try{readPaper();const p=pageNow();if(!p.scan_id)throw new Error('先导入空白扫描');if(!p.corners_confirmed)throw new Error('请先确认四角');const result=await paperPost({action:'rectify',scan_id:p.scan_id,corners:p.corners,width_mm:paperModel.width_mm,height_mm:paperModel.height_mm});paperImage=await imageLoad(result.image);paperNormalized=true;drawPaper();$('paperStatus').textContent='已转换为毫米坐标，可框选正文与字段。'}catch(e){paperError(e)}};
function pointRows(container,points,names,callback){container.replaceChildren();points.forEach((p,i)=>{const label=document.createElement('label');label.textContent=names[i]+' ';for(let axis=0;axis<2;axis++){const input=document.createElement('input');input.type='number';input.step='.1';input.placeholder=axis?'y':'x';input.value=p?.[axis]??'';input.onchange=()=>{points[i]??=[0,0];points[i][axis]=Number(input.value);callback(i)};label.append(input)}container.append(label)})}
function paperCornerInputs(){pointRows($('paperCornerInputs'),pageNow().corners,['左上','右上','右下','左下'],()=>{pageNow().corners_confirmed=false;$('paperCornersConfirmed').checked=false;drawPaper()})}
function drawDot(c,p,label,color='#c05c38'){c.fillStyle=color;c.beginPath();c.arc(p[0],p[1],7,0,Math.PI*2);c.fill();c.font='16px sans-serif';c.fillText(label,p[0]+10,p[1]-10)}
function setupCanvas(canvas,im,zoom){canvas.width=im?.naturalWidth||800;canvas.height=im?.naturalHeight||1000;canvas.style.width=canvas.width*zoom/100+'px';canvas.style.height=canvas.height*zoom/100+'px';const c=canvas.getContext('2d');c.fillStyle='#fff';c.fillRect(0,0,canvas.width,canvas.height);if(im)c.drawImage(im,0,0);return c}
function drawPaper(){if(!paperModel)return;const canvas=$('paperCanvas'),c=setupCanvas(canvas,paperImage,Number($('paperZoom').value)),p=pageNow();if(!paperImage)return;if(!paperNormalized){p.corners.forEach((pt,i)=>drawDot(c,pt,['左上','右上','右下','左下'][i]));return}const sx=canvas.width/paperModel.width_mm,sy=canvas.height/paperModel.height_mm,b=p.body;function box(v,color){c.strokeStyle=color;c.lineWidth=3;c.strokeRect(v.x*sx,v.y*sy,v.width*sx,v.height*sy)}box(b,'#267768');for(let i=0;i<b.lines;i++){const y=(b.first+(b.lines>1?i*(b.last-b.first)/(b.lines-1):0))*sy;c.strokeStyle='#26776888';c.lineWidth=2;c.beginPath();c.moveTo(b.x*sx,y);c.lineTo((b.x+b.width)*sx,y);c.stroke()}for(const f of p.fields){box(f,'#a05828');c.fillStyle='#a05828';c.font='20px sans-serif';c.fillText(f.name,f.x*sx,f.y*sy-4)}for(const [pt,label]of [[[b.x*sx,b.y*sy],'正文左上'],[[(b.x+b.width)*sx,(b.y+b.height)*sy],'正文右下'],[[b.x*sx,b.first*sy],'首行'],[[b.x*sx,b.last*sy],'末行']])drawDot(c,pt,label)}
$('paperZoom').oninput=drawPaper;for(const id of Object.values(bodyMap))$(id).oninput=()=>{readPaper();drawPaper()};
function eventPoint(e,canvas){const r=canvas.getBoundingClientRect();return [Math.max(0,Math.min(canvas.width-1,(e.clientX-r.left)*canvas.width/r.width)),Math.max(0,Math.min(canvas.height-1,(e.clientY-r.top)*canvas.height/r.height))]}
$('paperCanvas').onpointerdown=e=>{if(!paperImage)return;const canvas=$('paperCanvas'),pt=eventPoint(e,canvas),p=pageNow();canvas.setPointerCapture(e.pointerId);if(!paperNormalized){const nearest=p.corners.map((v,i)=>[Math.hypot(v[0]-pt[0],v[1]-pt[1]),i]).sort((a,b)=>a[0]-b[0])[0];paperDrag={corner:nearest[1]};return}const x=pt[0]*paperModel.width_mm/canvas.width,y=pt[1]*paperModel.height_mm/canvas.height,b=p.body;const handles=[[b.x,b.y,'tl'],[b.x+b.width,b.y+b.height,'br'],[b.x,b.first,'first'],[b.x,b.last,'last']];const found=handles.find(h=>Math.hypot(h[0]-x,h[1]-y)<2);paperDrag={mode:found?.[2]||$('paperDrawMode').value,start:[x,y],original:{...b}};if(paperDrag.mode==='first'||paperDrag.mode==='last'){b[paperDrag.mode]=y;$(bodyMap[paperDrag.mode]).value=y.toFixed(2);drawPaper()}};
$('paperCanvas').onpointermove=e=>{if(!paperDrag)return;const canvas=$('paperCanvas'),pt=eventPoint(e,canvas),p=pageNow();if('corner'in paperDrag){p.corners[paperDrag.corner]=pt;p.corners_confirmed=false;$('paperCornersConfirmed').checked=false;paperCornerInputs();drawPaper();return}const x=pt[0]*paperModel.width_mm/canvas.width,y=pt[1]*paperModel.height_mm/canvas.height,d=paperDrag,b=p.body;if(d.mode==='first'||d.mode==='last')b[d.mode]=y;else if(d.mode==='tl'){b.width=d.original.x+d.original.width-x;b.height=d.original.y+d.original.height-y;b.x=x;b.y=y}else if(d.mode==='br'){b.width=x-b.x;b.height=y-b.y}else{const v={x:Math.min(x,d.start[0]),y:Math.min(y,d.start[1]),width:Math.abs(x-d.start[0]),height:Math.abs(y-d.start[1])};if(d.mode==='field'){const f=p.fields[Number($('paperFieldSelect').value)];if(f)Object.assign(f,v,{baseline:v.y+v.height*.75})}else Object.assign(b,v)}for(const[k,id]of Object.entries(bodyMap))$(id).value=Number(b[k].toFixed(2));drawPaper()};
$('paperCanvas').onpointerup=$('paperCanvas').onpointercancel=()=>{if(paperDrag?.mode==='field')renderFields();paperDrag=null};
function renderFields(){const p=pageNow();$('paperFields').replaceChildren();$('paperFieldSelect').replaceChildren();const table=document.createElement('table'),head=document.createElement('tr');for(const name of ['名称','左','上','宽','高','基线','自动页码','']){const th=document.createElement('th');th.textContent=name;head.append(th)}table.append(head);p.fields.forEach((f,i)=>{const option=document.createElement('option');option.value=i;option.textContent=f.name;$('paperFieldSelect').append(option);const row=document.createElement('tr');for(const key of ['name','x','y','width','height','baseline','auto_page']){const td=document.createElement('td'),input=document.createElement('input');input.type=key==='auto_page'?'checkbox':key==='name'?'text':'number';if(key==='name')input.className='field-name';input.step='.1';input.value=f[key]??'';input.checked=!!f[key];input.onchange=()=>{f[key]=key==='auto_page'?input.checked:key==='name'?input.value:Number(input.value);drawPaper()};td.append(input);row.append(td)}const td=document.createElement('td'),del=document.createElement('button');del.textContent='删除';del.onclick=()=>{p.fields.splice(i,1);renderFields();drawPaper()};td.append(del);row.append(td);table.append(row)});$('paperFields').append(table)}
$('addPaperField').onclick=()=>{pageNow().fields.push({name:'字段'+(pageNow().fields.length+1),x:25,y:10,width:40,height:10,baseline:17,auto_page:false});renderFields();$('paperFieldSelect').value=pageNow().fields.length-1;drawPaper()};
$('savePaperTemplate').onclick=async()=>{try{readPaper();const payload=structuredClone(paperModel);for(const role of Object.keys(payload.pages))if(!payload.pages[role].scan_id)delete payload.pages[role];paperModel=await paperPost({action:'save',...payload});$('paperStatus').textContent='模板已保存为版本 '+paperModel.revision;await refreshPaperCatalog();$('exportPaperTemplate').hidden=false;$('exportPaperTemplate').href=paperUrl('package',{id:paperModel.id,revision:paperModel.revision})}catch(e){paperError(e)}};
$('importPaperTemplate').onchange=async()=>{try{const file=$('importPaperTemplate').files[0];if(!file)return;if(file.size>30*1024*1024)throw new Error('模板包过大');paperModel=await paperPost({action:'import',content:await readBase64(file)});paperRole='first';$('paperRole').value='first';await refreshPaperCatalog();await showPageSource();$('paperStatus').textContent='模板包已作为独立模板导入'}catch(e){paperError(e)}};
// Calibration
for(let i=0;i<9;i++){const o=document.createElement('option');o.value='m'+i;o.textContent='定位标记 '+(i+1);$('calPoint').append(o)}
const calibrationForm = {paper: 'calPaper', tray: 'calTray', feed: 'calFeed', mode: 'calMode'};
const scan3Notice = 'Scan 3 当时约以 90.7% 打印，沿用当时的设置才适用。补偿后末行可能超出纸边，请先按实际大小 100% 试打定位页。';
let calibrationPanelInitialized = false;

function selectFirstCalibration() {
  if (calibrationPanelInitialized || !paperCatalog.templates.length) return;
  calibrationPanelInitialized = true;
  const preset = paperCatalog.calibrations.find(profile => profile.source === 'scan3');
  if (preset) $('calibrationList').value = preset.id;
  $('calibrationList').onchange();
}

function showCalibration() {
  const preset = calModel?.source === 'scan3';
  $('calibrationSettings').hidden = preset;
  $('calibrationMeasurements').hidden = !calModel || preset;
  $('initialSheet').hidden = !calModel;
  $('verifySheet').hidden = !calModel?.compensation || preset;
  if (!calModel) {
    $('calibrationSummary').textContent = '';
    return;
  }
  for (const [key, id] of Object.entries(calibrationForm)) $(id).value = calModel[key];
  $('calMargin').value = calModel.margin_mm || 12;
  $('calTemplate').value = paperKey(calModel.template);
  $('calSheetRevision').value = calModel.revision;
  $('calibrationSummary').textContent = preset
    ? scan3Notice
    : `版本 ${calModel.revision} · ${calStatus(calModel.status)}。模板版本 ${calModel.template.revision}，打印条件改变后请新建校准。`;
  $('initialSheet').textContent = preset ? '下载 100% 定位页' : '下载初次校准页';
  $('initialSheet').href = paperUrl('sheet', {id: calModel.id, stage: 'initial'});
  $('verifySheet').href = paperUrl('sheet', {id: calModel.id, stage: 'verify'});
  renderCalReport();
}

$('calibrationList').onchange = () => {
  const selected = paperCatalog.calibrations.find(profile => profile.id === $('calibrationList').value);
  calModel = selected ? structuredClone(selected) : null;
  calScan = calImage = null;
  if (!calModel) {
    $('calTemplate').value = paperKey(paperCatalog.default_template);
    for (const id of Object.values(calibrationForm)) {
      const control = $(id);
      if (control instanceof HTMLSelectElement) control.selectedIndex = 0;
      else control.value = control.defaultValue;
    }
    $('calMargin').value = $('calMargin').defaultValue;
  }
  calPointInputs();
  drawCal();
  showCalibration();
};

$('createCalibration').onclick = async () => {
  try {
    const template = paperCatalog.templates.find(item => paperKey(item) === $('calTemplate').value);
    if (!template) throw new Error('先保存模板');
    const settings = Object.fromEntries(Object.entries(calibrationForm).map(([key, id]) => [key, $(id).value]));
    calModel = await paperPost({
      action: 'cal-create', template: {id: template.id, revision: template.revision},
      ...settings, margin_mm: Number($('calMargin').value),
    });
    calScan = calImage = null;
    $('calScanFile').value = '';
    calPointInputs();
    drawCal();
    await refreshPaperCatalog();
    showCalibration();
    $('paperStatus').textContent = '配置已建立，下载初次校准页打印后回传扫描';
  } catch (error) {
    paperError(error);
  }
};
$('calScanFile').onchange=async()=>{try{if(!calModel)throw new Error('先选择或创建校准配置');const file=$('calScanFile').files[0];if(!file)return;if(file.size>20*1024*1024)throw new Error('扫描图最大 20 MB');const scan=await paperPost({action:'upload',content:await readBase64(file)});calScan={id:scan.id,corners:scan.corners||[[0,0],[scan.width-1,0],[scan.width-1,scan.height-1],[0,scan.height-1]],marks:Array(9).fill(null)};calImage=await imageLoad(paperUrl('scan',{id:scan.id}));$('calCornersConfirmed').checked=false;calPointInputs();drawCal()}catch(e){paperError(e)}};
function calPointInputs(){if(!calScan){$('calPointInputs').replaceChildren();return}const all=[...calScan.corners,...calScan.marks];pointRows($('calPointInputs'),all,['左上','右上','右下','左下',...Array.from({length:9},(_,i)=>'标记 '+(i+1))],i=>{if(i<4)$('calCornersConfirmed').checked=false;calScan.corners=all.slice(0,4);calScan.marks=all.slice(4);drawCal()})}
function drawCal(){const c=setupCanvas($('calCanvas'),calImage,Number($('calZoom').value));if(!calScan)return;calScan.corners.forEach((p,i)=>drawDot(c,p,['左上','右上','右下','左下'][i],'#267768'));calScan.marks.forEach((p,i)=>{if(p)drawDot(c,p,String(i+1),'#be553d')})}
$('calZoom').oninput=drawCal;
$('calCanvas').onpointerdown=e=>{if(!calScan)return;const pt=eventPoint(e,$('calCanvas'));const all=[...calScan.corners,...calScan.marks];let near=all.map((p,i)=>p?[Math.hypot(pt[0]-p[0],pt[1]-p[1]),i]:[Infinity,i]).sort((a,b)=>a[0]-b[0])[0];const pick=$('calPoint').value;calDrag=near[0]<20?near[1]:Number(pick.slice(1))+(pick[0]==='m'?4:0);$('calCanvas').setPointerCapture(e.pointerId);moveCal(pt)};
function moveCal(pt){if(calDrag<4){calScan.corners[calDrag]=pt;$('calCornersConfirmed').checked=false}else calScan.marks[calDrag-4]=pt;drawCal();calPointInputs()}
$('calCanvas').onpointermove=e=>{if(calDrag!==null)moveCal(eventPoint(e,$('calCanvas')))};$('calCanvas').onpointerup=$('calCanvas').onpointercancel=()=>{if(calDrag!==null&&calDrag>=4)$('calPoint').value='m'+Math.min(8,calDrag-3);calDrag=null};
function calPayload(){if(!calModel||!calScan)throw new Error('先选择配置并上传扫描');if(paperKey(calModel.template)!==$('calTemplate').value||Object.entries(calibrationForm).some(([key,id])=>calModel[key]!==$(id).value))throw new Error('打印条件已改变，请为新条件建立校准配置');if(Number($('calSheetRevision').value)!==calModel.revision)throw new Error('打印页版本与当前配置不同，请下载当前版本校准页');return {action:'cal-analyze',id:calModel.id,revision:calModel.revision,scan_id:calScan.id,corners:calScan.corners,marks:calScan.marks,corners_confirmed:$('calCornersConfirmed').checked,stage:$('calStage').value}}
$('suggestCalMarks').onclick=async()=>{try{const r=await paperPost({...calPayload(),propose_only:true});calScan.marks=r.marks;calPointInputs();drawCal();$('paperStatus').textContent=`提出 ${r.marks.filter(Boolean).length}/9 个标记；请检查编号并补齐空点。`}catch(e){paperError(e)}};
$('measureCalibration').onclick=async()=>{try{calModel=await paperPost(calPayload());await refreshPaperCatalog();showCalibration();$('paperStatus').textContent=calModel.status==='verified'?'复打九点实测通过 0.5 mm 目标':'测量已保存；请查看误差并按状态复打验证'}catch(e){paperError(e)}};
function renderCalReport(){const r=calModel?.last_measurement;$('calReport').replaceChildren();const c=$('calErrorCanvas').getContext('2d');c.clearRect(0,0,620,420);if(!r)return;const p=document.createElement('p');p.textContent=`${r.note}；本次最大偏差 ${Math.max(...r.before_mm).toFixed(3)} mm；${r.stage==='initial'?'预测补偿后':'复打实测'}最大偏差 ${Math.max(...r.after_mm).toFixed(3)} mm`;$('calReport').append(p);const sx=540/calModel.width_mm,sy=340/calModel.height_mm;const targets=calModel.targets;targets.forEach(([x,y],i)=>{const px=40+x*sx,py=40+y*sy,obs=r.observed_mm[i],dx=(obs[0]-x)*sx*10,dy=(obs[1]-y)*sy*10;c.strokeStyle='#347da3';c.beginPath();c.moveTo(px-5,py);c.lineTo(px+5,py);c.moveTo(px,py-5);c.lineTo(px,py+5);c.stroke();c.strokeStyle='#b74d34';c.beginPath();c.moveTo(px,py);c.lineTo(px+dx,py+dy);c.stroke();c.fillStyle='#b74d34';c.beginPath();c.arc(px+dx,py+dy,3,0,Math.PI*2);c.fill();c.fillStyle='#222';c.font='12px sans-serif';c.fillText(String(i+1),px+7,py-6);if(r.stage==='initial'){const m=calModel.compensation,u=m[0][0]*obs[0]+m[0][1]*obs[1]+m[0][2],v=m[1][0]*obs[0]+m[1][1]*obs[1]+m[1][2];c.fillStyle='#24805c';c.beginPath();c.arc(px+(u-x)*sx*10,py+(v-y)*sy*10,3,0,Math.PI*2);c.fill()}})}
// Main workbench template/calibration binding.
let positionedTemplate = null;
let paperOptionsReady = false;

function currentFontTemplate() {
  return paperCatalog.templates.find(template => paperKey(template) === $('fontPaperTemplate').value);
}

function updateFontPositioning() {
  const template = currentFontTemplate();
  const key = template ? paperKey(template) : '';
  if (key !== positionedTemplate) {
    const offset = key === paperKey(fontPaperDraft.template) ? fontPaperDraft.offset_mm : null;
    $('fontOffsetX').value = offset?.x ?? 0;
    $('fontOffsetY').value = offset?.y ?? 0;
    positionedTemplate = key;
  }
  $('fontPositioning').hidden = !template || $('fontPaperMode').value !== 'text';
  if (!$('fontPositioning').hidden) $('fontPrintSettings').open = true;
  $('fontPaperSize').hidden = !template;
  $('fontPaperSize').textContent = template
    ? `输出尺寸 ${template.width_mm} × ${template.height_mm} mm。打印前核对实物纸张尺寸。` : '';
  if (template) {
    $('fontAlignmentSheet').href = paperUrl('alignment', {id: template.id, revision: template.revision,
      x: Number($('fontOffsetX').value), y: Number($('fontOffsetY').value)});
  }
}

function fontPaperSettings() {
  const template = currentFontTemplate();
  const profile = paperCatalog.calibrations.find(item => item.id === $('fontCalibration').value);
  const mode = $('fontPaperMode').value;
  const fields = {};
  for (const input of $('fontTemplateFields').querySelectorAll('input')) fields[input.dataset.field] = input.value;
  const offset = template && mode === 'text'
    ? {x: Number($('fontOffsetX').value), y: Number($('fontOffsetY').value)} : {x: 0, y: 0};
  return {
    template: template ? {id: template.id, revision: template.revision} : null,
    mode,
    calibration: profile ? {id: profile.id, revision: profile.revision} : null,
    print_settings: profile ? {printer: profile.printer, paper: profile.paper, tray: profile.tray, feed: profile.feed} : null,
    fields, x_height_mm: Number($('fontXHeight').value),
    allow_unverified: $('fontAllowUnverified').checked,
    offset_mm: offset,
  };
}

function fillFontPaperOptions() {
  const restoring = Object.hasOwn(fontPaperDraft, 'text');
  const selected = restoring || !paperOptionsReady
    ? (Object.hasOwn(fontPaperDraft, 'template') ? paperKey(fontPaperDraft.template) : paperKey(paperCatalog.default_template))
    : $('fontPaperTemplate').value;
  selectOptions($('fontPaperTemplate'), paperCatalog.templates, selected, '通用横线纸');
  if (restoring) positionedTemplate = null;
  if (fontPaperDraft.mode) $('fontPaperMode').value = fontPaperDraft.mode;
  if (fontPaperDraft.x_height_mm) $('fontXHeight').value = fontPaperDraft.x_height_mm;
  updateFontPositioning();
  fillFontCalibrations();
  fillFontFields();
  paperOptionsReady = true;
  fontPaperDraft = {};
}

let selectedCalibrationKey = '';

function fillFontCalibrations() {
  const template = currentFontTemplate();
  const mode = $('fontPaperMode').value;
  const previous = fontPaperDraft.calibration?.id || $('fontCalibration').value;
  const items = paperCatalog.calibrations.filter(profile =>
    template && paperKey(profile.template) === paperKey(template) && profile.mode === mode && profile.compensation
  );
  selectOptions($('fontCalibration'), items, previous, '不使用校准');
  describeFontCalibration();
}

function describeFontCalibration() {
  const profile = paperCatalog.calibrations.find(item => item.id === $('fontCalibration').value);
  const key = paperKey(profile);
  const unverified = profile && profile.status !== 'verified';
  const checkbox = $('fontAllowUnverified');
  $('fontAllowUnverifiedLabel').hidden = !unverified;
  if (!unverified || key !== selectedCalibrationKey) {
    checkbox.checked = Boolean(unverified && key === paperKey(fontPaperDraft.calibration)
      && fontPaperDraft.allow_unverified);
  }
  selectedCalibrationKey = key;
  let info = $('fontPaperMode').value === 'text'
    ? '首次使用或更换打印条件时，先试打四点定位页。'
    : '按纸张实际大小 100% 打印。';
  if (profile) {
    info = profile.source === 'scan3' ? scan3Notice
      : `${profile.paper} / ${profile.tray} / ${profile.feed} · ${calStatus(profile.status)}。按实际大小 100% 打印。`;
  }
  $('fontCalibrationInfo').textContent = info;
}

function fillFontFields() {
  const values = {...fontPaperDraft.fields};
  const fields = $('fontTemplateFields');
  for (const input of fields.querySelectorAll('input')) values[input.dataset.field] = input.value;
  fields.replaceChildren();
  const names = new Set();
  for (const page of Object.values(currentFontTemplate()?.pages || {})) {
    for (const field of page.fields) {
      if (field.auto_page || names.has(field.name)) continue;
      names.add(field.name);
      const label = document.createElement('label');
      label.textContent = field.name;
      const input = document.createElement('input');
      input.dataset.field = field.name;
      input.value = values[field.name] || '';
      input.maxLength = 500;
      input.oninput = fontInput;
      label.append(input);
      fields.append(label);
    }
  }
  $('fontOptionalFields').hidden = !names.size;
}
$('fontPaperTemplate').onchange = () => {
  updateFontPositioning();
  fillFontCalibrations();
  fillFontFields();
  fontInput();
};
$('fontPaperMode').onchange = () => { updateFontPositioning(); fillFontCalibrations(); fontInput(); };
$('fontCalibration').onchange = () => { describeFontCalibration(); fontInput(); };
$('fontXHeight').oninput = fontInput;
$('fontAllowUnverified').onchange = fontInput;
$('fontOffsetX').oninput = $('fontOffsetY').oninput = () => { updateFontPositioning(); fontInput(); };
