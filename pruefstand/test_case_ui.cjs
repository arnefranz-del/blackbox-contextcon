/* Optional offline browser check. Supply an installed Playwright and Chromium browser. */
'use strict';
const assert = require('node:assert/strict');
const crypto = require('node:crypto');
const fs = require('node:fs');
const http = require('node:http');
const path = require('node:path');
const {pathToFileURL} = require('node:url');
const {chromium} = require(process.env.PLAYWRIGHT_PATH || 'playwright');

async function check(html, out) {
  const source = path.resolve(html);
  const url = pathToFileURL(source).href;
  const hash = file => crypto.createHash('sha256').update(fs.readFileSync(file)).digest('hex');
  fs.mkdirSync(out, {recursive: true});
  const browser = await chromium.launch({executablePath: process.env.CHROME_PATH || undefined, headless: true,
    args: ['--disable-gpu','--disable-component-update','--disable-background-networking']});
  try {
    const context = await browser.newContext({viewport:{width:1280,height:800},offline:true});
    const page = await context.newPage();
    const jsErrors = [];
    page.on('pageerror', error => jsErrors.push(error.message));
    await page.goto(url);
    const book = await page.locator('#data').evaluate(el => JSON.parse(el.textContent).casebook);
    const refs = book.featured;
    const summary = {schema:'blackbox-ui-check-v1', checked_utc:new Date().toISOString(),
      input_html_sha256:hash(source), browser:browser.version(), offline:true, dataset_status:book.status,
      real_human_responses:0, study_data:'Technical placeholders in a disposable browser context; no human results.',
      checks:{}};
    const checks=summary.checks;
    assert.equal(await page.locator('#featured a').count(),2);
    const desktopFit = await page.locator('#featured a').evaluateAll(links => links.every(a => a.getBoundingClientRect().bottom <= innerHeight));
    assert(desktopFit);
    checks.desktop = {viewport:[1280,800],both_next_actions_visible:true};
    const screenshot = path.join(out,'FALLANSICHT_DESKTOP.png');
    await page.screenshot({path:screenshot, animations:'disabled'});
    summary.screenshot={name:path.basename(screenshot),sha256:hash(screenshot)};
    const earlierRule=page.locator('#earlierRule');
    assert.equal(await earlierRule.evaluate(el=>el.open),false);
    await earlierRule.locator('summary').click();
    assert.deepEqual(await earlierRule.locator('strong').allTextContents(),['2 labels','1 label','2 labels']);
    await page.goto(url);
    await page.locator('#featured a').first().focus();
    await page.keyboard.press('Enter');
    assert.equal(await page.locator('#runs').inputValue(),refs.repair);
    await page.locator('#diff summary').focus();
    await page.keyboard.press('Enter');
    assert((await page.locator('#diff pre').innerText()).includes('def versandlabel'));
    checks.keyboard_original_diff = {case:refs.repair, opened:true};
    await page.goto(url+'#case-'+refs.recover);
    assert((await page.locator('#recoverystatus').innerText()).includes('5/5 shipping'));
    await page.locator('#recoveredDiff summary').click();
    assert((await page.locator('#recoveredDiff pre').innerText()).includes('ersatzpaket_verschicken'));
    checks.separate_recovery = {case:refs.recover, displayed_and_opened:true};
    const status=page.locator('#recoverystatus');
    const recoveryCases={
      r1:'This case was outside the separate recovery study.',
      p3m1:/2\/2 label tests, 5\/5 shipping tests passed/,
      a51:'Separate recovery did not apply to this case.',
      a52:'Separate recovery · 4/4 recorded checks passed.',
      a53:'Separate recovery did not apply to this case.',
      a54:'Separate recovery did not apply to this case.'
    };
    const checkedRecovery={};
    for(const [id,expected] of Object.entries(recoveryCases)){
      if(!book.cases.some(c=>c.id===id)) continue;
      await page.goto(url+'#case-'+id);
      const observed=await status.innerText();
      if(typeof expected==='string') assert.equal(observed,expected); else assert.match(observed,expected);
      checkedRecovery[id]=observed;
    }
    if(book.cases.some(c=>c.id==='a51')){
      await page.goto(url);
      await page.locator('#reviewSpotlight').click();
      await page.waitForSelector('#decisions[open]');
      assert.equal(await page.locator('#runs').inputValue(),'a51');
      assert.equal(await page.evaluate(()=>document.activeElement===document.querySelector('#decisions summary')),true);
      checks.featured_reviewer_decision={case:'a51',opens_focused_record:true};
      await page.goto(url+'#case-a51');
      const mismatch='The carrier recorded “Replacement”. The case specification requires “Sendung” (shipment).';
      assert((await page.locator('#basis').innerText()).includes(mismatch));
      await page.screenshot({path:path.join(out,'FALLANSICHT_A51.png'),animations:'disabled'});
      await page.goto(url+'#case-a51/testOutput');
      assert((await page.locator('#testOutput p').innerText()).includes(mismatch));
    }else assert.equal(await page.locator('#reviewSpotlight').isVisible(),false);
    // Exercise missing and unverified data only in this disposable browser, without editing case files.
    const uncertain=await page.evaluate(()=>{
      const current=lookup(book.featured.repair);
      return [null,{status:'unverified',tests:{probe:{ok:true}}},{status:'passed',tests:{}},
        {status:'passed',tests:{probe:{}}}].map(recovery=>{
          draw({...current,recovery});
          return document.getElementById('recoverystatus').textContent;
        });
    });
    assert(uncertain.every(message=>message==='A separate recovery result could not be verified from the available record.'));
    checks.recovery_reporting={observed:checkedRecovery,unverified_and_empty_results_checked:true};
    const disagreement=book.cases.find(c=>c.action.reviewer_alignment==='disagrees');
    if(disagreement) {
      await page.goto(url+'#case-'+disagreement.id);
      const action=await page.locator('#action').innerText();
      assert(action.includes('“'+disagreement.action.recorded_reviewer_choice+'”') && action.includes('disagrees'));
      checks.reviewer_disagreement={case:disagreement.id, recorded:disagreement.action.recorded_reviewer_choice, independent:disagreement.action.code};
    }
    await page.goto(url+'#reader-test');
    assert.equal(await page.locator('#casefile').isVisible(),false);
    assert.equal(await page.locator('#rubric li').count(),0);
    const code=page.locator('#participant');
    await code.fill('contains spaces');
    assert.equal(await code.evaluate(el => el.checkValidity()),false);
    await code.fill('QA-TECH');
    await page.locator('#readStart').click();
    assert.equal(await page.locator('#readForm textarea').count(),3);
    for (const [i,id] of ['a1','a2','a3'].entries()) {
      await page.locator('#'+id).fill('Automated form check '+(i+1));
    }
    await page.locator('#readForm button').click();
    assert.equal(await page.locator('#rubric li').count(),3);
    const download = page.waitForEvent('download');
    await page.locator('#download').click();
    const result = JSON.parse(fs.readFileSync(await (await download).path(),'utf8'));
    assert.equal(result.case,refs.recover);
    assert.equal(result.participant,'QA-TECH');
    assert.equal(result.answers.length,3);
    assert.equal(result.human_score,null);
    assert(result.version && Number.isFinite(result.elapsed_seconds));
    await page.reload(); await page.locator('#readStart').click();
    assert(await page.locator('#readResult').isVisible());
    assert.equal(await page.locator('#readTime').innerText(),'First reading and answer time: '+result.elapsed_seconds+' seconds.');
    checks.first_read = {case:result.case,version:result.version,spoiler_free_entry:true,required_answers:3,
      rubric_items_after_submission:3,local_json_download:true,first_attempt_retained:true};
    await page.setViewportSize({width:390,height:844});
    await page.goto(url);
    assert(await page.evaluate(()=>document.documentElement.scrollWidth <= innerWidth));
    assert(await page.locator('#featured a').evaluateAll(links=>links.every(a=>a.getBoundingClientRect().bottom<=innerHeight)));
    if(book.cases.some(c=>c.id==='a51')){
      assert(await page.locator('#reviewSpotlight').isVisible());
      assert(await page.locator('#reviewSpotlight').evaluate(el=>el.getBoundingClientRect().bottom<=innerHeight));
    }
    await page.screenshot({path:path.join(out,'FALLANSICHT_MOBIL.png'),animations:'disabled'});
    checks.mobile={viewport:[390,844],fits_horizontally:true,both_next_actions_visible:true};
    await page.locator('#casenav a[href="#series"]').click();
    await page.locator('#series h2').waitFor({state:'visible'});
    const study=book.cases.filter(c=>c.dataset==='casefiles-v1');
    assert.equal(await page.locator('#seriesCases a').count(),study.length);
    if(study.length){
      const link=page.locator('#seriesCases a').last();
      await link.click();
      await page.waitForFunction(id=>document.querySelector('#runs').value===id,study.at(-1).id);
      await page.locator('a[href$="/handoff"]').click();
      await page.waitForSelector('#handoff[open]');
    }
    for(const c of book.cases){
      await page.goto(url+'#case-'+c.id);
      assert.equal(await page.locator('#runs').inputValue(),c.id);
      assert((await page.locator('#casehead').innerText()).startsWith(c.id.toUpperCase()));
      assert(!(await status.innerText()).includes('0/0'));
      for(const link of await page.locator('#proofLinks a').evaluateAll(els=>els.map(el=>el.hash))){
        await page.goto(url+link);
        const id=link.split('/')[1];
        assert(await page.locator('#'+id).evaluate(el=>el.open));
        assert(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth));
      }
      if(c.details.answer){
        await page.goto(url+'#case-'+c.id+'/answer');
        const pending=page.waitForEvent('download');
        await page.locator('#answer button').click();
        assert.equal(hash(await (await pending).path()),c.details.answer_sha256);
      }
      if(c.details.files?.['artifact-read.json']){
        await page.goto(url+'#case-'+c.id+'/handoff');
        const pending=page.waitForEvent('download');
        await page.locator('#handoff button').click();
        assert.equal(hash(await (await pending).path()),c.context.artifact_sha256);
      }
    }
    checks.offline_cases={cases:book.cases.length,study_links:study.length,
      original_answer_downloads:book.cases.filter(c=>c.details.answer).length,
      handoff_downloads:study.length,all_contextual_links_opened:true};
    await page.goto(url+'#case-'+refs.recover+'/answer');
    await page.screenshot({path:path.join(out,'FALLANSICHT_BELEG_MOBIL.png'),animations:'disabled'});
    const server=http.createServer((req,res)=>{
      if(req.url==='/index.html'){
        res.writeHead(200,{'content-type':'text/html;charset=utf-8'});res.end(fs.readFileSync(source));
      }else{res.writeHead(req.url==='/favicon.ico'?204:404);res.end();}
    });
    await new Promise((resolve,reject)=>server.once('error',reject).listen(0,'127.0.0.1',resolve));
    try {
      const origin='http://127.0.0.1:'+server.address().port;
      const hosted=await browser.newContext({viewport:{width:1280,height:800}});
      const net=[];
      await hosted.route('**/*',route=>{
        const address=route.request().url();
        if(address.startsWith(origin+'/'))return route.continue();
        net.push(address);return route.abort();
      });
      const remote=await hosted.newPage();remote.on('pageerror',error=>jsErrors.push(error.message));
      await remote.goto(origin+'/index.html#case-'+refs.recover+'/answer');
      assert(await remote.locator('#answer').evaluate(el=>el.open));
      await remote.reload();
      assert(await remote.locator('#answer').evaluate(el=>el.open));
      await remote.locator('#answer summary').click();
      await remote.locator('a[href$="/answer"]').click();
      await remote.waitForSelector('#answer[open]');
      await remote.locator('a[href$="/testOutput"]').click();
      await remote.waitForSelector('#testOutput[open]');
      await remote.goBack();
      await remote.waitForSelector('#answer[open]');
      if(study.length) {
        await remote.locator('#casenav a[href="#series"]').click();
        await remote.locator('#seriesCases a').last().click();
        assert.equal(await remote.locator('#runs').inputValue(),study.at(-1).id);
      }
      await remote.goto(origin+'/index.html#case-unknown');
      assert(await remote.locator('#routeNotice').isVisible());
      assert.deepEqual(net,[]);
      checks.hosted_index={loopback_http:true,direct_exhibit_entry:true,reload:true,history_back:true,
        repeated_current_link:true,unknown_case_reported:true,external_requests:net.length};
      await hosted.close();
    }finally{await new Promise(resolve=>server.close(resolve));}
    assert.deepEqual(jsErrors,[]);
    summary.javascript_errors = jsErrors;
    fs.writeFileSync(path.join(out,'FALLANSICHT_PRUEFUNG.json'),JSON.stringify(summary,null,2)+'\n');
    console.log('Browser check passed. Wrote screenshots and a machine-readable observation record.');
  } finally {await browser.close();}
}
if(process.argv.length!==4) {console.error('Usage: node pruefstand/test_case_ui.cjs BLACKBOX.html OUTPUT_DIRECTORY');process.exit(2);}
check(process.argv[2],process.argv[3]).catch(e=>{console.error(e);process.exit(1)});
