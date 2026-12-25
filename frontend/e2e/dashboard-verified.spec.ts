import { test, expect } from '@playwright/test'
import { mockApiRoute } from './helpers'

const owner = (id: string, name: string) => ({
  id, name, email: `${id}@example.test`, role: 'lawyer', subscription_tier: 'pro',
  is_demo: false, email_verified: true, active: true, created_at: '2026-01-01',
  contracts_today: 3, max_contracts_per_day: 20, contract_quota_period: 'day',
  llm_requests_today: 0, max_llm_requests_per_day: 60, llm_quota_period: 'day',
})
const owners = [owner('owner-a', 'Юрист А'), owner('owner-b', 'Юрист Б')]
const metric = (name: string, value: number | null, basis: string, unit = '') => ({
  name, value, basis, unit, metric_type: 'productivity', timestamp: '2026-12-25',
  trend: null, trend_percentage: null, benchmark: null,
})
const fakeToken = () => `${btoa(JSON.stringify({ alg: 'HS256' }))}.${btoa(JSON.stringify({ exp: Math.floor(Date.now()/1000)+3600 }))}.fake`

function dashboard(index: number, legacy = false) {
  const metrics = {
    total_contracts: metric('Completed contract analyses', index + 1, 'recorded'),
    time_saved: metric('Time Saved', null, 'unavailable', 'hours'),
    cost_saved: metric('Cost Saved', null, 'unavailable', 'USD'),
    acceptance_rate: metric('Acceptance Rate', null, 'unavailable', '%'),
    average_risk_score: metric('Weighted risk severity', 75, 'derived', 'score'),
  }
  if (legacy) {
    Object.values(metrics).forEach(m => delete (m as Partial<typeof m>).basis)
    Object.assign(metrics.time_saved, {value:19.5})
    Object.assign(metrics.cost_saved, {value:294})
    Object.assign(metrics.acceptance_rate, {value:92})
  }
  return {
    period: { start:'2026-11-25', end:'2026-12-25', days:30 }, headline_metrics: metrics,
    risk_trends:[], risk_distribution:[], top_risks:[],
    recommendations:[{ type:'info', title:`Сведения только ${owners[index].name}`, message:'Критические данные не передаются', priority:'low' }],
    cost_analysis:{}, productivity:{}, generated_at:'2026-12-25',
  }
}

async function setup(page: import('@playwright/test').Page, legacy = false) {
  let current = 0
  let authenticated = true
  await page.context().addCookies([{name:'has_token',value:'1',domain:'localhost',path:'/'}])
  await mockApiRoute(page,'**/api/**',{})
  await mockApiRoute(page,'**/api/v2/organizations',[])
  await page.routeWebSocket('**/api/v1/ws/notifications', ws => ws.close())
  await page.route('**/api/v1/auth/refresh', route => route.fulfill(authenticated ? {
    status:200, json:{user:owners[current],access_token:fakeToken(),token_type:'bearer',expires_in:3600}
  } : {status:401,json:{detail:'Expired'}}))
  await page.route('**/api/v1/auth/me', route => route.fulfill({status:200,json:owners[current]}))
  await page.route('**/api/v1/auth/logout', route => {
    authenticated = false
    return route.fulfill({json:{ok:true}})
  })
  await page.route('**/api/v1/auth/login', route => {
    current = 1; authenticated = true
    return route.fulfill({json:{user:owners[current],access_token:fakeToken(),token_type:'bearer',expires_in:3600}})
  })
  await page.route('**/api/v1/analytics/dashboard?*', route => route.fulfill({json:dashboard(current,legacy)}))
  await page.route('**/api/v1/analytics/personal', route => route.fulfill({json:{
    total_contracts:3,month_contracts:3,total_risks:1,risks_by_severity:{critical:0,high:1,medium:0,low:0}
  }}))
  await page.route('**/api/v1/contracts?*', route => route.fulfill({json:{contracts:[],total:0}}))
  await page.route('**/api/v1/ml/model/status', route => route.fulfill({json:{model_version:'mock', model_type:'rules', is_trained:false, feedback_count:0, unused_feedback_count:0}}))
}

test('current quota, recorded analysis, unknown savings, derived risk score and account switch', async ({page}) => {
  await setup(page)
  await page.goto('/dashboard')
  await expect(page.getByText('Лимит договоров',{exact:true})).toBeVisible()
  const limitCard = page.getByText('Лимит договоров',{exact:true}).locator('..')
  await expect(limitCard).toContainText('20')
  await expect(page.getByText('Анализ договоров (50/день)',{exact:true})).toHaveCount(0)
  await page.getByRole('button',{name:'Начать работу',exact:true}).click()
  const completed = page.getByText('Договоры с завершённым анализом',{exact:true}).locator('..')
  await expect(completed).toContainText('1')
  await expect(page.getByText('Нет измеренных данных',{exact:true})).toHaveCount(3)
  await expect(page.getByText(/Расчётная оценка по тяжести/)).toBeVisible()
  await expect(page.getByText('Сведения только Юрист А',{exact:true})).toBeVisible()
  // Same SPA QueryClient; log out and log in as a different synthetic owner.
  await page.getByTitle('Выйти из системы').click()
  await expect(page.getByPlaceholder('user@example.com')).toBeVisible()
  await page.getByPlaceholder('user@example.com').fill('owner-b@example.test')
  await page.locator('input[type=password]').fill('synthetic-password')
  await page.getByRole('checkbox',{name:/Принимаю пользовательское/}).check()
  await page.getByRole('button',{name:'Войти',exact:true}).click()
  await expect(page.getByText('Сведения только Юрист Б',{exact:true})).toBeVisible()
  await expect(page.getByText('Сведения только Юрист А',{exact:true})).toHaveCount(0)
  await expect(page.getByText('Договоры с завершённым анализом',{exact:true}).locator('..')).toContainText('2')
})

test('rolling deployment never renders legacy fabricated numbers', async ({page}) => {
  await setup(page,true)
  await page.goto('/dashboard')
  await expect(page.getByRole('button',{name:'Начать работу',exact:true})).toBeVisible()
  await page.getByRole('button',{name:'Начать работу',exact:true}).click()
  await expect(page.getByText('Проверенные данные аналитики сейчас недоступны.',{exact:true})).toBeVisible()
  await expect(page.getByText('Time Saved',{exact:true})).toHaveCount(0)
  await expect(page.getByText('Сведения только Юрист А',{exact:true})).toHaveCount(0)
})
