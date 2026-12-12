import {test as base, expect} from '@playwright/test'
import {spawn} from 'node:child_process'
import {once} from 'node:events'
import {resolve} from 'node:path'

const test = base.extend<{backend: () => Promise<void>}>({
  backend: [async ({request}, use, info) => {
    // Every browser test gets its own database. Fail closed if the port is occupied.
    const start = () => spawn('.venv/bin/python', ['-c', [
      'from app.main import create_app',
      'from pathlib import Path',
      'import sys, uvicorn',
      'uvicorn.run(create_app(Path(sys.argv[1])), host="127.0.0.1", port=8011)',
    ].join('\n'), info.outputPath('test.sqlite3')], {cwd: '../backend'})
    let server = start()
    const waitForServer = async () => {
      await new Promise<void>((ready, fail) => {
        server.on('error', fail)
        server.on('exit', () => fail(new Error('Test backend exited early')))
        server.stderr.on('data', chunk => {
          if (String(chunk).includes('Uvicorn running')) ready()
        })
      })
      expect((await request.get('/api/v1/health')).ok()).toBeTruthy()
    }
    const stop = async () => {
      if (server.exitCode === null && server.pid) {
        const stopped = once(server, 'exit')
        server.kill()
        await stopped
      }
    }
    try {
      await waitForServer()
      await use(async () => {
        await stop()
        server = start()
        await waitForServer()
      })
    } finally {
      await stop()
    }
  }, {auto: true}],
})

test.beforeEach(async ({page}) => {
  page.on('dialog', dialog => dialog.accept())
  await page.goto('/')
  await expect(page.getByText('Start your first reconciliation')).toBeVisible()
})

test('demo, approval, repeat imports, history and reversal', async ({page}) => {
  const navigate = (name: string) => page.getByRole('navigation').getByText(name).click()
  await page.getByText('Load Demo Data').click()
  await expect(page.getByText(/1 duplicate skipped/)).toBeVisible()
  await expect(page.getByText('₹54,700.00')).toHaveCount(2)
  await expect(page.locator('.chart li b')).toHaveText(['1','1','1','1','0','0'])
  await page.getByText('Run reconciliation').click()
  await expect(page.getByText(/score of at least 90/)).toBeVisible()
  await page.getByText('TXN-002').first().click()
  await expect(page.getByText(/60-point review threshold/)).toBeVisible()
  await page.getByText('TXN-003').first().click()
  await expect(page.getByText('Ambiguous candidates')).toBeVisible()
  await expect(page.getByRole('radio')).toHaveCount(2)
  await expect(page.getByText('Approve match')).toBeDisabled()
  await page.getByText('TXN-001').first().click()
  await page.getByRole('radio').check()
  await page.getByText('Approve match').click()
  await expect(page.getByText('Match approved.', {exact:true})).toBeVisible()
  await navigate('Imports')
  await page.getByText('Load Demo Data').click()
  await expect(page.getByText(/5 duplicates skipped/)).toBeVisible()
  await page.reload()
  for (const value of ['₹42,200.00','₹16,200.00','₹12,500.00']) {
    await expect(page.getByText(value, {exact:true})).toBeVisible()
  }
  await navigate('Invoices')
  await expect(page.getByRole('row').filter({hasText:'INV-001'})).toContainText('PaidTXN-001')
  await navigate('Review')
  await page.getByRole('button', {name:'Reconciled',exact:true}).click()
  await page.getByLabel('Undo note').fill('Payment needs investigation')
  await page.getByText('Undo approval').click()
  await expect(page.getByText('Approval reversed.')).toBeVisible()
  await navigate('Activity')
  await expect(page.getByText('Match approved', {exact:true})).toBeVisible()
  await expect(page.getByText('Approval reversed', {exact:true})).toBeVisible()
  await expect(page.getByText('Payment needs investigation')).toBeVisible()
  await expect(page.getByText('Settlement #1', {exact:true})).toHaveCount(2)
  const approval = page.locator('.history > li').filter({hasText:'Match approved'})
  await approval.getByText('Event details').click()
  await expect(approval.getByText('Evidence at approval')).toBeVisible()
  await expect(approval.getByText(/Exact invoice reference/)).toBeVisible()
  await expect(approval.getByText(/Eligible → Active/)).toBeVisible()
  await navigate('Overview')
  await expect(page.getByText('₹54,700.00')).toHaveCount(2)
})

test('CSV errors, real uploads, stale review and manual reconsideration', async ({page, request, backend: restart}) => {
  async function verifyBalances(active: number) {
    const summary = await (await request.get('/api/v1/dashboard')).json()
    const {items} = await (await request.get('/api/v1/settlements')).json()
    const current = items.filter((s: {reversed_at: string | null}) => !s.reversed_at)
    expect(current).toHaveLength(active)
    for (const key of ['invoice_id', 'transaction_id']) {
      expect(new Set(current.map((s: Record<string,string>) => s[key])).size).toBe(active)
    }
    const paid = BigInt(summary.total_reconciled_paise)
    expect(paid).toBe(BigInt(active) * 1250000n)
    expect(BigInt(summary.total_invoiced_paise) - paid).toBe(BigInt(summary.outstanding_paise))
    expect(BigInt(summary.total_received_paise) - paid).toBe(BigInt(summary.unreconciled_received_paise))
  }
  await page.getByRole('navigation').getByText('Imports').click()
  const invoices = page.getByLabel('Upload invoices CSV')
  await invoices.setInputFiles({name:'invalid.csv', mimeType:'text/csv', buffer:Buffer.from('invoice_id\nA')})
  await expect(page.getByText(/Missing invoice_date/)).toBeVisible()
  await verifyBalances(0)
  await invoices.setInputFiles(resolve('../sample_data/invoices.csv'))
  await expect(page.getByText('invoices.csv · accepted', {exact:true})).toBeVisible()
  await verifyBalances(0)
  await page.getByLabel('Upload bank payments CSV').setInputFiles(resolve('../sample_data/payments.csv'))
  await expect(page.getByText('payments.csv · accepted', {exact:true})).toBeVisible()
  await page.getByText('Run reconciliation').click()
  await page.getByRole('radio').check()
  await verifyBalances(0)
  const second = await page.context().newPage()
  second.on('dialog', dialog => dialog.accept())
  await second.goto('/')
  await second.getByText('Run reconciliation').click()
  await second.getByRole('radio').check()
  await second.getByRole('button', {name:'Reject', exact:true}).click()
  await expect(second.getByText('Suggestion rejected.')).toBeVisible()
  await verifyBalances(0)
  await page.getByText('Approve match').click()
  await expect(page.getByRole('alert')).toContainText('Refresh records')
  await expect(page.getByText('Approve match')).toBeDisabled()
  await page.getByRole('combobox').selectOption('INV-001')
  await page.getByText('Approve match').click()
  await expect(page.getByText('Match approved.')).toBeVisible()
  await verifyBalances(1)
  await second.getByRole('combobox').selectOption('INV-001')
  await second.getByText('Approve match').click()
  await expect(second.getByText('Match approved.', {exact:true})).toBeVisible()
  await verifyBalances(1)
  await second.close()
  await restart()
  await page.reload()
  await page.getByRole('navigation').getByText('Review').click()
  await page.getByRole('button', {name:'Reconciled',exact:true}).click()
  await expect(page.getByText('Approved against INV-001')).toBeVisible()
  await verifyBalances(1)
  await page.getByText('Undo approval').click()
  await expect(page.getByText('Approval reversed.')).toBeVisible()
  await verifyBalances(0)
  await page.getByRole('button', {name:'Pending',exact:true}).click()
  await page.getByText('TXN-002').first().click()
  await page.getByRole('radio').check()
  await page.getByRole('button', {name:'Reject',exact:true}).click()
  await expect(page.getByText('Suggestion rejected.')).toBeVisible()
  await page.getByRole('navigation').getByText('Activity').click()
  await expect(page.getByText('Invoices import · rejected')).toBeVisible()
  await expect(page.getByText('Match approved', {exact:true})).toHaveCount(1)
  await expect(page.getByText('Match rejected', {exact:true})).toHaveCount(2)
  await expect(page.getByText('Approval reversed', {exact:true})).toHaveCount(1)
  await expect(page.locator('.history > li')).toHaveCount(7)
  await verifyBalances(0)
})

test('loading, recovery and discrepancy evidence', async ({page, request}) => {
  let release!: () => void
  const gate = new Promise<void>(resolve => { release = resolve })
  await page.route('**/api/v1/dashboard', async route => {
    await gate
    await route.fulfill({status:503, json:{error:{message:'Database busy'}}})
  })
  await page.getByLabel('Refresh workspace').click()
  await expect(page.getByRole('status')).toHaveText('Updating workspace…')
  await expect(page.getByLabel('Refresh workspace')).toBeDisabled()
  release()
  await expect(page.getByRole('alert')).toContainText('Database busy')
  await page.unroute('**/api/v1/dashboard')
  const files = {
    invoices:'invoice_id,customer_name,invoice_date,due_date,amount\nINV-9,Nova,2020-01-01,2020-01-03,10000',
    payments:'transaction_id,transaction_date,amount,description\nT9,2020-01-03,9000,INV-9',
  }
  for (const [dataset, csv] of Object.entries(files)) {
    const response = await request.post('/api/v1/imports', {
      multipart:{dataset, file:{name:'test.csv', mimeType:'text/csv', buffer:Buffer.from(csv)}},
    })
    expect(response.ok()).toBeTruthy()
  }
  await page.getByText('Retry').click()
  await page.getByText('Run reconciliation').click()
  await expect(page.getByText('Underpayment', {exact:true})).toBeVisible()
  await expect(page.getByText(/Shortfall ₹1,000.00/)).toBeVisible()
  await expect(page.getByText('Approve match')).toBeDisabled()
})
