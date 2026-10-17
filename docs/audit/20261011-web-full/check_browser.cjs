// 浏览器真实页面/ES模块审计；只访问专用演示服务，绝不打开实际串口。
const fs=require('fs');
const path=require('path');
const {chromium}=require(process.env.AUDIT_PLAYWRIGHT || 'C:/Users/Administrator/.cache/codex-runtimes/codex-primary-runtime/dependencies/node/node_modules/playwright');
const out=path.resolve(process.argv[2]);
fs.mkdirSync(out,{recursive:true});
const data={meaning:'observational audit; BUG signatures are not acceptance PASS',screens:[],actions:[],decoder:[],console:[],pageErrors:[]};
function requireThat(ok,text){if(!ok)throw Error(text);}
(async()=>{
const browser=await chromium.launch({...(process.env.AUDIT_BROWSER?{executablePath:process.env.AUDIT_BROWSER}:{}),headless:true});
data.browser=browser.version();
try {
 const ctx=await browser.newContext({viewport:{width:1366,height:900},acceptDownloads:true});
 const page=await ctx.newPage(); const requests=[]; const dialogs=[];
 page.on('request',r=>{if(r.url().includes('/api/'))requests.push({url:r.url(),method:r.method(),body:r.postData()});});
 page.on('console',m=>{if(m.type()==='error')data.console.push(m.text());});
 page.on('pageerror',e=>data.pageErrors.push(e.message));
 page.on('dialog',async d=>{dialogs.push(d.message());await d.accept();});
 await page.goto(process.env.AUDIT_URL || 'http://127.0.0.1:18783');
 await page.waitForSelector('#btn-connect');
 await page.waitForFunction(()=>document.getElementById('log-terminal').textContent.includes('RX-E0'));
 data.buttonBindings=await page.evaluate(()=>Array.from(document.querySelectorAll('.view-container button')).map(b=>({id:b.id,text:b.textContent.trim(),bound:typeof b.onclick==='function',disabled:b.disabled})));
 // Capture six actual routes at PC/tablet/mobile/small-mobile widths.
 for(const [width,height] of [[1366,900],[768,1024],[390,844],[320,568]]) {
   await page.setViewportSize({width,height});
   for(const id of ['conn','jy','vqf','f407','motor','rtos']){
     const selector=width<768?`.bottom-nav-item[data-view="view-${id}"]`:`.nav-tab-btn[data-view="view-${id}"]`;
     await page.locator(selector).click();
     await page.evaluate(()=>window.scrollTo(0,0));
     const metrics=await page.evaluate(()=>{
       const stop=document.getElementById('btn-global-stop').getBoundingClientRect();
       const overflow=Array.from(document.querySelectorAll('.view-container.active *')).map(e=>({id:e.id,tag:e.tagName,rect:e.getBoundingClientRect()})).filter(x=>x.rect.right>innerWidth+2||x.rect.left< -2).map(x=>({id:x.id,tag:x.tag,left:x.rect.left,right:x.rect.right}));
       return {innerWidth,scrollWidth:document.documentElement.scrollWidth,stop:{x:stop.x,y:stop.y,w:stop.width,h:stop.height,visible:stop.left>=0&&stop.right<=innerWidth&&stop.top>=0&&stop.bottom<=innerHeight},overflow};
     });
     const shot=`${width}-${id}.png`; await page.screenshot({path:path.join(out,shot),fullPage:true,animations:'disabled'});
     data.screens.push({width,height,view:id,shot,...metrics});
   }
 }
 await page.setViewportSize({width:1366,height:900});
 async function action(view,button,prepare){
   await page.locator(`.nav-tab-btn[data-view="view-${view}"]`).click();
   if(prepare)await prepare(); const before=requests.length,diag=dialogs.length;
   const responseWait=['btn-trigger-sync','btn-start-record','btn-stop-record'].includes(button)?page.waitForResponse(r=>r.request().method()==='POST'):null;
   await page.locator('#'+button).click();
   if(responseWait) await responseWait;
   // Microtask fetch/action handlers settle; two render frames do not simulate hardware.
   await page.evaluate(()=>new Promise(r=>requestAnimationFrame(()=>requestAnimationFrame(r))));
   data.actions.push({button,apiRequests:requests.slice(before).filter(r=>r.method==='POST'),dialogs:dialogs.slice(diag)});
 }
 await action('conn','btn-echo-handshake');
 await action('conn','btn-query-info');
 await action('vqf','btn-toggle-axis');
 await action('motor','btn-run-speed',async()=>{await page.locator('#chk-motor-arm').check();await page.locator('#chk-vehicle-motion').check();});
 await action('motor','btn-trigger-homing');
 await action('motor','btn-abort-homing');
 await action('motor','btn-run-rel-pos');
 await action('motor','btn-read-21-params');
 await action('rtos','btn-apply-geom');
 await action('rtos','btn-ota-stage');
 await action('rtos','btn-ota-verify');
 await action('rtos','btn-ota-activate');
 await action('f407','btn-trigger-sync'); // expected HTTP500 recorded, not hardware.
 await action('conn','btn-start-record');
 await action('conn','btn-stop-record');
 await page.locator('.nav-tab-btn[data-view="view-jy"]').click();
 const downloadWait=page.waitForEvent('download');
 await page.locator('#btn-export-cal-csv').click();
 const download=await downloadWait;await download.saveAs(path.join(out,'calibration_export.csv'));
 const csv=fs.readFileSync(path.join(out,'calibration_export.csv'),'utf8');
 data.csvExport={contents:csv,rows:csv.trim().split('\n').length-1,source:'three literal rows in view_jy.js, no acquisition history'};
 const fakeSuccess=data.actions.filter(a=>a.apiRequests.length===0&&a.dialogs.length>0).map(a=>a.button);
 requireThat(fakeSuccess.includes('btn-echo-handshake')&&fakeSuccess.includes('btn-ota-verify'),'placeholders no longer reproduced');
 data.fakeSuccessButtons=fakeSuccess;
 // Exercise actual production ES modules, not a rewritten decoder.
 data.decoder=await page.evaluate(async()=>{
   const {Store}=await import('/js/core/store.js');
   const {ViewF407}=await import('/js/views/view_f407.js');
   const hex=b=>Array.from(b,x=>x.toString(16).padStart(2,'0')).join(' ');
   const frame=(s,cmd,payload)=>s.processRawFrame({rx_us:'7000000',cmd,seq:7,payload_hex:hex(payload),is_telemetry:cmd===0xE0});
   const results=[];
   let s=new Store(); s.updateFromSnapshot({connected:true,demo_mode:false,epoch:'REAL',controller:{}});
   results.push({probe:'real_defaults',syncValid:s.state.time_sync.valid,offset:s.state.time_sync.offset_us,ppsSource:s.state.pps.source,armOnline:s.state.arm.online,motorPing:s.state.motors[0].ping});
   const p=new Uint8Array(56);p.set([1,9,0,0]); const v=new DataView(p.buffer);v.setFloat32(28,1,true);
   frame(s,0xE0,p);results.push({probe:'invalid_schema_validity',updatedAt:s.state.attitude.updated_at,accepted:s.state.attitude.updated_at>0});
   v.setFloat32(28,NaN,true);frame(s,0xE0,p);results.push({probe:'nonfinite_quaternion',rollIsNaN:Number.isNaN(s.state.attitude.roll)});
   s=new Store();const raw=new Uint8Array(10);raw.set([0xc5,1,0x24,1]);new DataView(raw.buffer).setFloat32(4,12.3,false);raw[8]=Array.from(raw.slice(0,8)).reduce((a,b)=>a+b,0)&255;raw[9]=0x5c;
   const c=new Uint8Array(52);c.set([3,1,2,0]);const cv=new DataView(c.buffer);cv.setUint32(12,1,true);c[16]=8;c.set(raw.slice(0,8),17);cv.setUint32(36,1,true);c[40]=2;c.set(raw.slice(8),41);
   frame(s,0xE0,c);results.push({probe:'actual_can_id_1_ignored',voltage:s.state.motors[0].voltage,expected:12.3});
   let thrown='';try{frame(s,0xE0,new Uint8Array([3,1,4,0]));}catch(e){thrown=e.name;}
   results.push({probe:'truncated_can',exception:thrown});
   s=new Store();const r=new Uint8Array(80);r.set([0,1,1,1]);const rv=new DataView(r.buffer);rv.setUint32(16,444,true);rv.setUint32(36,12345,true);rv.setUint32(72,999,true);rv.setUint32(76,63,true);
   let headerNotifications=0;s.subscribe('rtos.mode',()=>headerNotifications++);frame(s,0xC0,r);
   results.push({probe:'parent_notification_only',mode:s.state.rtos.mode,rtosModeSubscriberCalls:headerNotifications});
   s=new Store();const t=new Uint8Array(26);t.set([0,4]);const tv=new DataView(t.buffer);tv.setBigUint64(2,1000000n,true);tv.setBigUint64(10,2000000n,true);tv.setBigUint64(18,2000100n,true);
   const fixture=document.createElement('div');fixture.id='audit-f407';document.body.append(fixture);new ViewF407('audit-f407',s,{});
   frame(s,0xA0,t);results.push({probe:'time_reply',actualReadUs:'7000000',displayT3:document.getElementById('val-t3').textContent,stateT3:s.state.time_sync.t3_str,rtt:s.state.time_sync.rtt_us,offset:s.state.time_sync.offset_us});
   const now=Date.now;Date.now=()=>now()+6000;
   s.updateFromSnapshot({connected:false,demo_mode:false,epoch:'NEW',controller:{}});
   results.push({probe:'expired_disconnected_mapping',valid:s.state.time_sync.valid,oldT0:s.state.time_sync.t0_str});Date.now=now;fixture.remove();
   const h=new Uint8Array(64);h.set([0,4,1,0]);frame(s,0xA1,h);results.push({probe:'pps_reply_ignored',ppsSource:s.state.pps.source});
   return results;
 });
 requireThat(data.decoder.find(x=>x.probe==='time_reply').displayT3==='1000420','fabricated t3 no longer reproduced');
 requireThat(data.decoder.find(x=>x.probe==='truncated_can').exception==='RangeError','bounds problem no longer reproduced');
 data.clientConnectedText=await page.locator('#header-conn-text').textContent();
 data.networkRequests=requests;
 await ctx.close();
 console.log('BROWSER_AUDIT 24 viewport/view captures;',data.actions.length,'UI actions; decoder probes',data.decoder.length,'NO_REAL_SERIAL');
} finally { await browser.close(); fs.writeFileSync(path.join(out,'BROWSER.json'),JSON.stringify(data,null,2)); }
})().catch(e=>{console.error(e);process.exitCode=1;});
