import { test, expect, type Page } from '@playwright/test';
const endpoint = '**/api/v1/locations/query?*';
const floor = { outcome: 'FLOOR_FOUND', building: 'Office building', floor: 'Floor 3' };
async function point(page: Page, values = ['11', '11', '11']) {
  for (const [i, axis] of ['x', 'y', 'z'].entries()) await page.locator(`#${axis}`).fill(values[i]);
}
async function submit(page: Page) { await page.getByRole('button', { name: 'Find location' }).click(); }
test.beforeEach(async ({page}) => { await page.goto('/'); await expect(page.locator('#submit')).toBeEnabled(); });

test('real API sample via keyboard uses GET without changing page URL', async ({page, baseURL}) => {
  await page.getByRole('button', {name:'Use example point'}).click();
  const request = page.waitForRequest(endpoint);
  await page.locator('#z').press('Enter');
  const sent = await request;
  expect(sent.method()).toBe('GET'); expect(sent.postData()).toBeNull();
  expect(new URL(sent.url()).origin).toBe(new URL(page.url()).origin);
  await expect(page.locator('#result')).toContainText('Office building');
  await expect(page.locator('#result')).toContainText('Floor 3');
  await expect(page).toHaveURL(new URL('/', baseURL).href);
  await page.screenshot({path:'test-results/desktop.png', fullPage:true});
});
for (const z of ['2.8', '13']) test(`real API building only at height ${z}`, async ({page}) => {
  await point(page,['11','11',z]); await submit(page);
  await expect(page.locator('#result')).toContainText('No floor was found at this location.');
});
test('real API negative decimals outside buildings', async ({page}) => {
  await point(page,['-1.25','0','0']); await submit(page);
  await expect(page.locator('#result')).toContainText('Outside the buildings');
});
test('empty dataset', async ({page}) => {
  await page.route(endpoint, r=>r.fulfill({json:{outcome:'NO_BUILDING',building:null,floor:null,reason:'EMPTY_DATASET'}}));
  await point(page); await submit(page); await expect(page.locator('#result')).toContainText('No buildings available');
});
test('blank and overflow values never reach API', async ({page}) => {
  let requests=0; page.on('request',r=>{if(r.url().includes('/locations/query')) requests++;});
  await submit(page); await expect(page.locator('#x')).toHaveAttribute('aria-invalid','true');
  await expect(page.locator('#x')).toBeFocused();
  await point(page,['1e309','11','11']); await submit(page);
  await expect(page.locator('#x')).toHaveAttribute('aria-invalid','true'); expect(requests).toBe(0);
});
for (const [status,message] of [[422,'could not accept'],[500,'could not complete'],[503,'not ready']] as const) {
  test(`HTTP ${status} and retry`,async({page})=>{
    await page.route(endpoint,r=>r.fulfill({status,contentType:'text/html',body:'<h1>private upstream error</h1>'}));
    await point(page); await submit(page); await expect(page.locator('#error-message')).toContainText(message);
    await expect(page.locator('#error-message')).not.toContainText('private');
    await page.unroute(endpoint); await page.getByRole('button',{name:'Try again'}).click();
    await expect(page.locator('#result')).toContainText('Floor 3');
  });
}
test('422 marks only known coordinate fields',async({page})=>{
  await page.route(endpoint,r=>r.fulfill({status:422,json:{detail:[{loc:['query','z'],type:'finite_number',msg:'Input should be a finite number',input:'NaN'},{loc:['query','unknown']},{loc:['body','x']}]}}));
  await point(page); await submit(page); await expect(page.locator('#z')).toHaveAttribute('aria-invalid','true');
  await expect(page.locator('#x')).not.toHaveAttribute('aria-invalid');
});
test('network failure',async({page})=>{
  await page.route(endpoint,r=>r.abort()); await point(page); await submit(page);
  await expect(page.locator('#error-message')).toContainText('Cannot reach');
});
test('request times out after ten seconds and can be retried',async({page})=>{
  await page.clock.install({time:new Date('2026-01-01T00:00:00Z')});
  await page.clock.pauseAt(new Date('2026-01-01T00:00:01Z'));
  let release!:()=>void;
  const gate=new Promise<void>(resolve=>{release=resolve;});
  await page.route(endpoint,async r=>{await gate; await r.fulfill({json:floor}).catch(()=>{});});
  await point(page);
  const request=page.waitForRequest(endpoint);
  await submit(page); await request;
  await page.clock.runFor(9999);
  await expect(page.locator('#request-error')).toBeHidden();
  await expect(page.locator('#result-panel')).toHaveAttribute('aria-busy','true');
  await page.clock.runFor(1);
  await expect(page.locator('#error-message')).toContainText('timed out');
  release(); await page.unroute(endpoint);
  await page.getByRole('button',{name:'Try again'}).click();
  await expect(page.locator('#result')).toContainText('Floor 3');
});
test('invalid success response',async({page})=>{
  await page.route(endpoint,r=>r.fulfill({json:{outcome:'FLOOR_FOUND',building:null}}));
  await point(page); await submit(page); await expect(page.locator('#error-message')).toContainText('unexpected response');
});
test('unknown reason has generic fallback',async({page})=>{
  await page.route(endpoint,r=>r.fulfill({json:{outcome:'NO_BUILDING',building:null,floor:null,reason:'FUTURE_REASON'}}));
  await point(page); await submit(page); await expect(page.locator('#result')).toContainText('No building was found at this location.');
});
test('names are rendered as text',async({page})=>{
  const name='<img src=x onerror=alert(1)>';
  await page.route(endpoint,r=>r.fulfill({json:{...floor,building:name}}));
  await point(page); await submit(page); await expect(page.locator('#result')).toContainText(name);
  await expect(page.locator('#result img')).toHaveCount(0);
});
test('editing cancels in-flight request and clears previous result',async({page})=>{
  let release!:()=>void;
  const gate=new Promise<void>(resolve=>{release=resolve;});
  await page.route(endpoint,async r=>{
    if(new URL(r.request().url()).searchParams.get('x')==='11'){await gate; await r.fulfill({json:{...floor,building:'Obsolete building'}}).catch(()=>{});}
    else await r.fulfill({json:floor});
  });
  await point(page); const firstRequest = page.waitForRequest(endpoint); await submit(page); await firstRequest; await expect(page.locator('#result-panel')).toHaveAttribute('aria-busy','true');
  await page.locator('#x').fill('12'); await expect(page.locator('#result')).toContainText('Ready for a new point');
  await submit(page); await expect(page.locator('#result')).toContainText('Office building');
  release(); await expect(page.locator('#result')).not.toContainText('Obsolete');
  await page.locator('#x').fill('13'); await expect(page.locator('#queried-point')).toBeHidden();
});
test('form is ready without startup fetches',async({page})=>{
  const requests:string[]=[];
  page.on('request',r=>{if(['fetch','xhr'].includes(r.resourceType())) requests.push(r.url());});
  await page.reload();
  await expect(page.locator('#submit')).toBeEnabled();
  await page.getByRole('button',{name:'Use example point'}).click();
  await expect(page.locator('#x')).toHaveValue('11');
  expect(requests).toEqual([]);
});
test('mobile layout has no horizontal overflow',async({page})=>{
  await page.setViewportSize({width:375,height:812}); await point(page); await submit(page);
  await expect(page.locator('#result')).toContainText('Floor 3');
  expect(await page.evaluate(()=>document.documentElement.scrollWidth)).toBe(375);
  await page.screenshot({path:'test-results/mobile.png',fullPage:true});
});
