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
   if(await page.locator('#'+button).isDisabled()){data.actions.push({button,disabled:true,apiRequests:[],dialogs:[]});return;}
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
 await action('f407','btn-query-pps');
 await action('rtos','btn-ota-stage',async()=>{await page.locator('#inp-ota-file').setInputFiles({name:'invalid.bin',mimeType:'application/octet-stream',buffer:Buffer.from('not an OTA image')});});
 await action('conn','btn-start-record');
 await action('conn','btn-stop-record');
 await page.locator('.nav-tab-btn[data-view="view-jy"]').click();
 const downloadWait=page.waitForEvent('download');
 await page.locator('#btn-export-cal-csv').click();
 const download=await downloadWait;await download.saveAs(path.join(out,'calibration_export.csv'));
 const csv=fs.readFileSync(path.join(out,'calibration_export.csv'),'utf8');
 data.csvExport={contents:csv,rows:csv.trim().split('\n').length-1,source:'new rolling history; attitude-derived acceleration, not raw JY measurement'};
 const fakeSuccess=data.actions.filter(a=>a.apiRequests.length===0&&a.dialogs.length>0).map(a=>a.button);
 data.themeBefore=await page.evaluate(()=>document.documentElement.getAttribute('data-theme'));await page.locator('#btn-theme-toggle').click();data.themeAfter=await page.evaluate(()=>document.documentElement.getAttribute('data-theme'));
 data.fakeSuccessButtons=fakeSuccess;
 // Detailed decoder probes use the delivered Store module, not rewritten decoding.
 data.decoder=await page.evaluate(async()=>{
 const {Store}=await import('/js/core/store.js');const out=[];
 const hex=b=>Array.from(b,x=>x.toString(16).padStart(2,'0')).join(' ');
 const put=(s,c,b,rx='1000500')=>s.processRawFrame({rx_us:rx,cmd:c,seq:7,payload_hex:hex(b),is_telemetry:c===0xe0});
 const ts=(status=0,t0=1000000n,t1=2000000n,t2=2000100n)=>{let b=new Uint8Array(26);b.set([status,4]);let v=new DataView(b.buffer);v.setBigUint64(2,t0,true);v.setBigUint64(10,t1,true);v.setBigUint64(18,t2,true);return b;};
 let s=new Store();out.push({probe:'initial',sync:s.state.time_sync.valid,offset:s.state.time_sync.offset_us,motorPing:s.state.motors[0].ping});
 put(s,0xa0,ts());out.push({probe:'real_t3',...s.state.time_sync});
 let now=Date.now;Date.now=()=>now()+6000;s.checkDataAging();out.push({probe:'sync_expiry',valid:s.state.time_sync.valid});Date.now=now;
 s=new Store();put(s,0xa0,ts(5));out.push({probe:'error_status_sync',valid:s.state.time_sync.valid,status:5});
 s=new Store();put(s,0xa0,ts(0,1000000n,2000100n,2000000n));out.push({probe:'device_time_reversal',valid:s.state.time_sync.valid,rtt:s.state.time_sync.rtt_us});
 s=new Store();put(s,0xa0,ts(), '1000000');out.push({probe:'negative_delay',valid:s.state.time_sync.valid});
 s=new Store();put(s,0xa0,ts(0,9007199254740993n,9007199255740993n,9007199255741093n),'9007199254741493');out.push({probe:'u64_exact',t0:s.state.time_sync.t0_str,t3:s.state.time_sync.t3_str,offset:s.state.time_sync.offset_us});
 s=new Store();put(s,0xa0,ts());s.updateFromSnapshot({connected:false,demo_mode:false,epoch:'NEW',controller:{}});out.push({probe:'disconnect_retains_mapping',valid:s.state.time_sync.valid,history:s.state.time_sync.history.length});
 s=new Store();put(s,0xa0,ts());let previous=s.state.time_sync.offset_us;put(s,0xa0,ts(0,1000000n,6000000n,6000100n),'1000100');out.push({probe:'single_jump_rebase',previous,offset:s.state.time_sync.offset_us,valid:s.state.time_sync.valid});
 s=new Store();Date.now=()=>now()+10000;put(s,0xa0,ts());out.push({probe:'old_reply_dispatch_fresh',valid:s.state.time_sync.valid,last_good_is_dispatch:s.state.time_sync.last_good_at===Date.now()});Date.now=now;
 s=new Store();const imu=new Uint8Array(56);imu.set([1,9,0,0]);new DataView(imu.buffer).setFloat32(28,1,true);put(s,0xe0,imu);out.push({probe:'schema9_invalid_imu',updated:s.state.attitude.updated_at,valid:s.state.attitude.valid,stale:s.state.attitude.is_stale});
 imu[1]=1;imu[2]=1;new DataView(imu.buffer).setFloat32(44,NaN,true);put(s,0xe0,imu);out.push({probe:'nonfinite_gyro',accepted:s.state.attitude.updated_at>0,gyro_nan:Number.isNaN(s.state.attitude.gx)});
 s=new Store();new DataView(imu.buffer).setFloat32(28,NaN,true);put(s,0xe0,imu);out.push({probe:'nonfinite_quaternion_rejected',updated:s.state.attitude.updated_at});
 s=new Store();let err='';try{put(s,0xe0,new Uint8Array([3,1,4,0]));}catch(e){err=e.name;}out.push({probe:'truncated_can',exception:err});
 const raw=new Uint8Array(10);raw.set([0xc5,1,0x24,1]);new DataView(raw.buffer).setFloat32(4,12.3,false);raw[8]=Array.from(raw.slice(0,8)).reduce((a,b)=>a+b,0)&255;raw[9]=0x5c;
 const can=new Uint8Array(52);can.set([3,1,2,0]);let cv=new DataView(can.buffer);cv.setUint32(12,1,true);can[16]=8;can.set(raw.slice(0,8),17);cv.setUint32(36,1,true);can[40]=2;can.set(raw.slice(8),41);put(s,0xe0,can);out.push({probe:'actual_can_id1',voltage:s.state.motors[0].voltage,expected:12.3});
 s=new Store();const arm=new Uint8Array(72);arm.set([2,1,1,1,1,0]);new DataView(arm.buffer).setFloat32(24,NaN,true);put(s,0xe0,arm);out.push({probe:'arm_nan',q_is_nan:Number.isNaN(s.state.arm.joints[0].q)});
 s=new Store();let pps=new Uint8Array(64);pps.set([5,4,9,2]);put(s,0xa1,pps);out.push({probe:'invalid_pps_locked',source:s.state.pps.source,boot:s.state.pps.boot_id_str});Date.now=()=>now()+10000;s.checkDataAging();out.push({probe:'pps_no_expiry',source:s.state.pps.source});Date.now=now;
 s=new Store();let rtos=new Uint8Array(80);rtos.set([0,1,1,1]);let calls=0;s.subscribe('rtos.mode',()=>calls++);put(s,0xc0,rtos);out.push({probe:'rtos_child_notification',mode:s.state.rtos.mode,header_calls:calls});
 s=new Store();function yaw(deg){let q=new Uint8Array(56);q.set([1,1,1,0]);let v=new DataView(q.buffer);v.setFloat32(28,Math.cos(deg*Math.PI/360),true);v.setFloat32(40,Math.sin(deg*Math.PI/360),true);return q;};put(s,0xe0,yaw(179));put(s,0xe0,yaw(-179));out.push({probe:'yaw_unwrap',yaw_cont:s.state.attitude.yaw_cont});
 s=new Store();put(s,0xa0,ts(0,1000000n,2000000n,2000900n),'1001000');put(s,0xa0,ts(0,1000000n,2000000n,2000000n),'1000500');out.push({probe:'wrong_minimum_delay',chosen_rtt:s.state.time_sync.rtt_us,minimum_actual_rtt:100,chosen_path:s.state.time_sync.path_delay_us});
 let jy=new Uint8Array([0,2,0x50,0x36,1,0,8]);put(s,0x90,jy);out.push({probe:'jy_read',reg:s.state.jy.reg_values[0x36],sensor_az:s.state.jy.az});
 return out;
 });
 data.networkRequests=requests;await ctx.close();
 console.log('BROWSER_RECHECK',data.screens.length,'captures;',data.actions.length,'actions;',data.decoder.length,'decoder probes; NO_REAL_SERIAL');
} finally { await browser.close(); fs.writeFileSync(path.join(out,'BROWSER.json'),JSON.stringify(data,null,2)); }
})().catch(e=>{console.error(e);process.exitCode=1;});
