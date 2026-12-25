import { test, expect } from '@playwright/test'
import { mockAuth, mockApiRoute } from './helpers'
test('private pages remain guarded by middleware and landing is reachable',async ({page,request}) => {
  for (const path of ['/dashboard','/contracts','/contracts/obligations','/contracts/economics','/negotiations','/admin']) {
    const r=await request.get(path,{maxRedirects:0})
    expect([307,308]).toContain(r.status())
    expect(r.headers()['location']).toContain('/login')
  }
  await page.goto('/login')
  await expect(page).toHaveURL(/\/#login/)
  await expect(page.getByPlaceholder('user@example.com')).toBeVisible()
  await expect(page.getByRole('heading',{name:'Вход в систему'})).toBeVisible()
  await expect(page.getByRole('checkbox',{name:/Принимаю пользовательское/})).not.toBeChecked()
})
test('real login form denies invalid synthetic credentials',async ({page}) => {
  let calls=0, refreshes=0
  await mockApiRoute(page,'**/api/**',{})
  await page.route('**/api/v1/auth/refresh',route=>{refreshes++;return route.fulfill({status:401,json:{detail:'Expired'}})})
  await page.route('**/api/v1/auth/login',route=>{calls++;return route.fulfill({status:401,json:{detail:'Неверный email или пароль'}})})
  await page.goto('/login')
  await page.getByPlaceholder('user@example.com').fill('nonexistent@example.com')
  await page.locator('input[type=password]').fill('fake-password')
  await page.getByRole('checkbox',{name:/Принимаю пользовательское/}).check()
  await page.getByRole('button',{name:'Войти',exact:true}).click()
  await expect.poll(()=>calls).toBe(1)
  await expect(page.getByText('Неверный email или пароль',{exact:true})).toBeVisible()
  await expect(page).not.toHaveURL(/\/dashboard/)
  expect(refreshes).toBe(0)
})
test('synthetic authorized user can load dashboard',async ({page}) => {
  await mockApiRoute(page,'**/api/**',{})
  await mockAuth(page)
  await page.goto('/login')
  await expect(page).toHaveURL(/\/dashboard/)
})
test('expired refresh on protected page returns to login without recursion',async ({page}) => {
  let refreshes=0
  await mockApiRoute(page,'**/api/**',{})
  await mockAuth(page)
  await page.route('**/api/v1/auth/me',route=>route.fulfill({status:401,json:{detail:'Expired'}}))
  await page.route('**/api/v1/auth/refresh',route=>{refreshes++;return route.fulfill({status:401,json:{detail:'Expired'}})})
  await page.goto('/contracts')
  await expect(page).toHaveURL(/\/#login/, {timeout:10000})
  expect(refreshes).toBeGreaterThan(0)
  expect(refreshes).toBeLessThan(4)
})
