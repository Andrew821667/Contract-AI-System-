'use client'

import { useState } from 'react'
import Link from 'next/link'
import { useQuery } from '@tanstack/react-query'
import { useAuthGuard } from '@/hooks/useAuthGuard'
import AppLayout from '@/components/AppLayout'
import Card from '@/components/ui/Card'
import Button from '@/components/ui/Button'
import { dueLabel } from '@/components/ContractObligationsSection'
import api from '@/services/api'
import { useAuthStore } from '@/stores/authStore'

export default function ObligationDuePage() {
  const { isReady } = useAuthGuard()
  const [offset, setOffset] = useState(0)
  const ownerId = useAuthStore((s) => s.user?.id)
  const list = useQuery({
    queryKey: ['due-obligations', ownerId, offset],
    queryFn: () => api.listDueObligations(offset),
    enabled: isReady && !!ownerId,
    retry: false,
  })
  if (!isReady || !ownerId) return null
  return (
    <AppLayout title="Контроль исполнения">
      <Card className="max-w-4xl mx-auto space-y-4">
        <h1 className="text-xl font-bold">Обязательства по договорам</h1>
        <p className="text-sm text-gray-500">Только подтверждённые открытые обязательства. Сначала ближайшие и просроченные даты, затем сроки без даты.</p>
        {list.isLoading && <p>Загрузка…</p>}
        {list.isError && <p role="alert">Не удалось загрузить сроки. <button className="underline" onClick={() => list.refetch()}>Повторить</button></p>}
        {list.data && <>
          <p className="text-sm">На {list.data.as_of} · Открыто: {list.data.total}</p>
          {list.data.items.length === 0 && <p>Открытых обязательств нет. <Link className="underline" href="/contracts">Перейти к договорам</Link></p>}
          {list.data.items.map((row) => (
            <article key={row.id} className="rounded-xl border border-slate-300 p-3 space-y-2">
              <p className="font-semibold">{row.party} · <span className={row.due_state === 'overdue' ? 'text-red-600' : 'text-primary-500'}>{dueLabel(row)}</span></p>
              <p className="text-sm break-words whitespace-pre-wrap">{row.action}</p>
              <p className="text-sm break-words">Срок: {row.due_date || row.trigger || 'не определён'}</p>
              <Link className="text-sm text-primary-500 underline" href={`/contracts/${row.contract_id}`}>Открыть договор и реестр</Link>
            </article>
          ))}
          <div className="flex flex-wrap gap-2">
            {offset > 0 && <Button size="sm" variant="outline" onClick={() => setOffset(Math.max(0, offset - 100))}>Назад</Button>}
            {offset + 100 < list.data.total && <Button size="sm" variant="outline" onClick={() => setOffset(offset + 100)}>Далее</Button>}
          </div>
        </>}
      </Card>
    </AppLayout>
  )
}
