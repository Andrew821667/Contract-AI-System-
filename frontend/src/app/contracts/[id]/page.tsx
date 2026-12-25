'use client'

import { useState, useCallback, useEffect } from 'react'
import Link from 'next/link'
import { useParams, useRouter } from 'next/navigation'
import { useQuery, useMutation, useQueryClient } from '@tanstack/react-query'
import { motion } from 'framer-motion'
import { toast } from 'react-hot-toast'
import Button from '@/components/ui/Button'
import Card from '@/components/ui/Card'
import Badge from '@/components/ui/Badge'
import Modal from '@/components/ui/Modal'
import api, { DigitalContract, VerificationResult, RiskPredictionResponse, ContractVersionInfo, CompareChange, CompareResult } from '@/services/api'
import RelatedDocumentsSection from '@/components/RelatedDocumentsSection'
import AnalysisEvidenceSection from '@/components/AnalysisEvidenceSection'
import ContractObligationsSection from '@/components/ContractObligationsSection'
import { useAnalysisWebSocket, WSMessage } from '@/hooks/useAnalysisWebSocket'
import { useAuthGuard } from '@/hooks/useAuthGuard'
import { useAuthStore } from '@/stores/authStore'
import AppLayout from '@/components/AppLayout'
import AIPanel from '@/components/ai/AIPanel'
import { useAIPanelStore } from '@/stores/aiPanelStore'

interface Risk {
  risk_type: string
  severity: string
  probability: string
  title: string
  description: string
  consequences: string
  section_name?: string
}

interface Recommendation {
  id: number
  priority: string
  category: string
  title: string
  description: string
  reasoning: string
  expected_benefit: string
  decision?: 'pending' | 'accepted' | 'rejected'
  decided_at?: string | null
}

interface RequiredField {
  title: string
  description: string
  snippet?: string
  section_name?: string
  needs_user_input?: boolean
  user_question?: string
  missing_data_points?: string[]
  autofill_blocked?: boolean
}

interface AnalysisContext {
  analysis_date?: string
  analysis_perspective?: string
}

interface RecommendationSummary {
  accepted: number
  rejected: number
  pending: number
  total: number
}

export default function ContractDetailPage() {
  const { isReady } = useAuthGuard()
  const currentUser = useAuthStore((s) => s.user)
  const isAdmin = currentUser?.role === 'admin'
  const params = useParams()
  const router = useRouter()
  const queryClient = useQueryClient()
  const contractId = params.id as string
  const [showDeleteModal, setShowDeleteModal] = useState(false)
  const [deleteReason, setDeleteReason] = useState('')
  const [analysisJustStarted, setAnalysisJustStarted] = useState(false)
  const [showPerspectiveModal, setShowPerspectiveModal] = useState(false)
  const [perspectiveOptions, setPerspectiveOptions] = useState<string[]>([])
  const [selectedPerspective, setSelectedPerspective] = useState('')
  const [customPerspective, setCustomPerspective] = useState('')
  const [showTemplateModal, setShowTemplateModal] = useState(false)
  const [templateName, setTemplateName] = useState('')
  const [templateType, setTemplateType] = useState('')
  const [refetchMs, setRefetchMs] = useState<number | false>(false)
  const [decisionLoadingId, setDecisionLoadingId] = useState<number | null>(null)
  const [pendingLossyExport, setPendingLossyExport] = useState<'docx' | 'pdf' | null>(null)
  const [lossyExportLoading, setLossyExportLoading] = useState(false)

  const { data, isLoading, isError, error } = useQuery({
    queryKey: ['contract', contractId],
    queryFn: () => api.getContract(contractId),
    refetchInterval: refetchMs,
  })

  const contractStatus = data?.contract?.status
  useEffect(() => {
    if (contractStatus === 'completed' || contractStatus === 'error') {
      setAnalysisJustStarted(false)
      setRefetchMs(false)
    } else if (analysisJustStarted || contractStatus === 'analyzing' || contractStatus === 'parsing') {
      setRefetchMs(2000)
    }
  }, [contractStatus, analysisJustStarted])

  const handleWsComplete = useCallback((_msg: WSMessage) => {
    setAnalysisJustStarted(false)
    queryClient.invalidateQueries({ queryKey: ['contract', contractId] })
  }, [queryClient, contractId])

  const handleWsError = useCallback((msg: WSMessage) => {
    setAnalysisJustStarted(false)
    toast.error(msg.message || 'Ошибка анализа')
    queryClient.invalidateQueries({ queryKey: ['contract', contractId] })
  }, [queryClient, contractId])

  const wsEnabled = analysisJustStarted || data?.contract?.status === 'analyzing' || data?.contract?.status === 'parsing'

  const {
    progress: wsProgress,
    message: wsMessage,
    isConnected: wsConnected,
  } = useAnalysisWebSocket(contractId, {
    onComplete: handleWsComplete,
    onError: handleWsError,
    enabled: wsEnabled,
  })

  const analyzeMutation = useMutation({
    mutationFn: (analysisPerspective?: string) => api.analyzeContract(contractId, {
      analysis_perspective: analysisPerspective,
    }),
    onSuccess: (response: any) => {
      setShowPerspectiveModal(false)
      setSelectedPerspective('')
      setCustomPerspective('')
      setAnalysisJustStarted(true)
      toast.success(response?.message || 'Анализ запущен')
      queryClient.invalidateQueries({ queryKey: ['contract', contractId] })
    },
    onError: (err: any) => {
      const detail = err?.response?.data?.detail
      if (detail?.code === 'analysis_perspective_required') {
        const options = Array.isArray(detail?.parties) ? detail.parties.filter(Boolean) : []
        setPerspectiveOptions(options)
        setSelectedPerspective(options[0] || '')
        setCustomPerspective('')
        setShowPerspectiveModal(true)
        return
      }
      toast.error(err?.response?.data?.message || err?.response?.data?.detail || 'Ошибка запуска анализа')
    },
  })

  const handleAnalyze = (analysisPerspective?: string) => {
    analyzeMutation.mutate(analysisPerspective)
  }

  const cancelMutation = useMutation({
    mutationFn: () => api.cancelAnalysis(contractId),
    onSuccess: () => {
      toast.success('Анализ остановлен')
      setAnalysisJustStarted(false)
      setRefetchMs(false)
      queryClient.invalidateQueries({ queryKey: ['contract', contractId] })
    },
    onError: (err: any) => {
      toast.error(err?.response?.data?.detail || 'Ошибка остановки анализа')
    },
  })

  const deleteMutation = useMutation({
    mutationFn: () => api.deleteContract(contractId, deleteReason),
    onSuccess: () => {
      toast.success('Документ удален')
      setShowDeleteModal(false)
      router.push('/contracts')
    },
    onError: (err: any) => {
      toast.error(err?.response?.data?.detail || 'Ошибка удаления')
    },
  })

  // Template status — проверяем, сохранён ли как образец
  const templateStatusQuery = useQuery({
    queryKey: ['template-status', contractId],
    queryFn: () => api.getTemplateStatus(contractId),
    enabled: contractStatus === 'completed',
  })

  const saveTemplateMutation = useMutation({
    mutationFn: () => api.saveAsTemplate(contractId, { name: templateName, contract_type: templateType }),
    onSuccess: (data) => {
      toast.success(data.message)
      setShowTemplateModal(false)
      setTemplateName('')
      setTemplateType('')
      queryClient.invalidateQueries({ queryKey: ['template-status', contractId] })
    },
    onError: (err: any) => {
      toast.error(err?.response?.data?.detail || 'Ошибка сохранения шаблона')
    },
  })

  const runExport = async (format: string, allowLossyConversion = false) => {
    try {
      const blob = await api.exportContract(contractId, format, { allowLossyConversion })
      const url = window.URL.createObjectURL(blob)
      const a = document.createElement('a')
      a.href = url
      const exportBaseName = (contract?.file_name || `contract_${contractId}`).replace(/\.[^.]+$/, '')
      const needsWarning = (format === 'docx' && originalExtension !== 'docx') || (format === 'pdf' && originalExtension !== 'pdf')
      const downloadSuffix = allowLossyConversion && needsWarning ? '_converted' : ''
      a.download = `${exportBaseName}${downloadSuffix}.${format}`
      document.body.appendChild(a)
      a.click()
      window.URL.revokeObjectURL(url)
      document.body.removeChild(a)
      toast.success(
        allowLossyConversion
          ? `Конверсия в ${format.toUpperCase()} выполнена с предупреждением о возможной потере форматирования`
          : `Экспорт в ${format.toUpperCase()} выполнен`
      )
    } catch (err: any) {
      toast.error(err?.response?.data?.detail || 'Ошибка экспорта')
    }
  }

  const handleExport = async (format: string) => {
    const needsLossyWarning =
      (format === 'docx' && originalExtension !== 'docx') ||
      (format === 'pdf' && originalExtension !== 'pdf')

    if (needsLossyWarning) {
      setPendingLossyExport(format as 'docx' | 'pdf')
      return
    }

    await runExport(format)
  }

  const handleRecommendationDecision = async (
    recommendationId: number,
    decision: 'accepted' | 'rejected'
  ) => {
    try {
      setDecisionLoadingId(recommendationId)
      const result = await api.setRecommendationDecision(contractId, recommendationId, decision)
      toast.success(
        decision === 'accepted'
          ? 'Рекомендация принята и попадет в итоговый результат'
          : 'Рекомендация отклонена'
      )
      queryClient.setQueryData(['contract', contractId], (oldData: any) => {
        if (!oldData?.analysis) return oldData
        return {
          ...oldData,
          analysis: {
            ...oldData.analysis,
            recommendations: (oldData.analysis.recommendations || []).map((item: Recommendation) =>
              item.id === recommendationId
                ? { ...item, decision, decided_at: new Date().toISOString() }
                : item
            ),
            recommendation_summary: result.summary,
          },
        }
      })
      queryClient.invalidateQueries({ queryKey: ['contract', contractId] })
    } catch (err: any) {
      toast.error(err?.response?.data?.detail || 'Не удалось сохранить решение по рекомендации')
    } finally {
      setDecisionLoadingId(null)
    }
  }

  const formatAnalysisDate = (value?: string) => {
    if (!value) return null
    const date = new Date(value.includes('T') ? value : `${value}T00:00:00`)
    if (Number.isNaN(date.getTime())) return value
    return date.toLocaleDateString('ru-RU', {
      day: 'numeric',
      month: 'long',
      year: 'numeric',
    })
  }

  const contract = data?.contract
  const analysis = data?.analysis

  const getSeverityBadge = (severity: string) => {
    const map: Record<string, { variant: 'success' | 'warning' | 'danger' | 'info'; label: string }> = {
      low: { variant: 'success', label: 'Низкий' },
      medium: { variant: 'warning', label: 'Средний' },
      high: { variant: 'danger', label: 'Высокий' },
      critical: { variant: 'danger', label: 'Критический' },
    }
    return map[severity] || { variant: 'info' as const, label: severity }
  }

  const getPriorityLabel = (priority: string) => {
    const map: Record<string, string> = {
      critical: 'Критичный',
      high: 'Высокий',
      medium: 'Средний',
      low: 'Низкий',
    }
    return map[priority] || priority
  }

  const typeLabels: Record<string, string> = {
    supply: 'Договор поставки',
    service: 'Договор услуг',
    lease: 'Договор аренды',
    purchase: 'Договор купли-продажи',
    employment: 'Трудовой договор',
    unknown: 'Не определен',
  }

  const statusLabels: Record<string, { variant: 'success' | 'warning' | 'danger' | 'info' | 'default'; text: string }> = {
    completed: { variant: 'success', text: 'Анализ завершен' },
    parsing: { variant: 'info', text: 'Подготовка анализа...' },
    analyzing: { variant: 'info', text: 'Анализируется...' },
    error: { variant: 'danger', text: 'Ошибка' },
    uploaded: { variant: 'default', text: 'Загружен' },
    pending: { variant: 'warning', text: 'Ожидание' },
    generated: { variant: 'success', text: 'Сгенерирован' },
  }

  if (!isReady || isLoading) {
    return (
      <div className="min-h-screen bg-gradient-to-br from-stone-50 via-amber-50/30 to-orange-50/20 flex items-center justify-center">
        <div className="text-center">
          <svg className="animate-spin h-12 w-12 text-primary-500 mx-auto mb-4" fill="none" viewBox="0 0 24 24">
            <circle className="opacity-25" cx="12" cy="12" r="10" stroke="currentColor" strokeWidth="4" />
            <path className="opacity-75" fill="currentColor" d="M4 12a8 8 0 018-8V0C5.373 0 0 5.373 0 12h4zm2 5.291A7.962 7.962 0 014 12H0c0 3.042 1.135 5.824 3 7.938l3-2.647z" />
          </svg>
          <p className="text-gray-600 text-lg">Загрузка договора...</p>
        </div>
      </div>
    )
  }

  if (isError) {
    return (
      <div className="min-h-screen bg-gradient-to-br from-stone-50 via-amber-50/30 to-orange-50/20 flex items-center justify-center">
        <Card className="max-w-md text-center">
          <div className="text-6xl mb-4">⚠️</div>
          <h2 className="text-2xl font-bold text-gray-900 mb-2">Ошибка</h2>
          <p className="text-gray-600 mb-6">
            {(error as any)?.response?.data?.detail || 'Не удалось загрузить договор'}
          </p>
          <div className="flex justify-center space-x-3">
            <Button variant="outline" onClick={() => router.push('/contracts')}>
              ← К списку
            </Button>
            <Button variant="primary" onClick={() => router.push('/login')}>
              Войти
            </Button>
          </div>
        </Card>
      </div>
    )
  }

  const statusInfo = statusLabels[contract?.status] || statusLabels.pending
  const originalExtension = (contract?.file_name?.split('.').pop() || '').toLowerCase()
  const risks: Risk[] = analysis?.risks || []
  const recommendations: Recommendation[] = analysis?.recommendations || []
  const requiredFields: RequiredField[] = analysis?.required_fields || []
  const analysisContext: AnalysisContext = analysis?.analysis_context || {}
  const recommendationSummary: RecommendationSummary = analysis?.recommendation_summary || {
    accepted: recommendations.filter((item) => item.decision === 'accepted').length,
    rejected: recommendations.filter((item) => item.decision === 'rejected').length,
    pending: recommendations.filter((item) => item.decision !== 'accepted' && item.decision !== 'rejected').length,
    total: recommendations.length,
  }
  const acceptedRecommendations = recommendations.filter((item) => item.decision === 'accepted')

  const getRecommendationDecisionBadge = (decision?: string) => {
    if (decision === 'accepted') {
      return { variant: 'success' as const, label: 'Принята' }
    }
    if (decision === 'rejected') {
      return { variant: 'danger' as const, label: 'Отклонена' }
    }
    return { variant: 'default' as const, label: 'Ожидает решения' }
  }

  return (
    <AppLayout title={contract?.file_name || 'Договор'}>
      <div className="max-w-7xl mx-auto">
        <Modal
          isOpen={pendingLossyExport !== null}
          onClose={() => {
            if (lossyExportLoading) return
            setPendingLossyExport(null)
          }}
          title={`Предупреждение о конверсии в ${pendingLossyExport?.toUpperCase() || ''}`}
          size="md"
        >
          <div className="space-y-4">
            <div className="rounded-xl border border-amber-200 bg-amber-50 p-4">
              <p className="text-sm font-semibold text-amber-900 mb-2">
                Исходный файл не является {pendingLossyExport?.toUpperCase()}-документом.
              </p>
              <p className="text-sm text-amber-900">
                Мы сформируем best-effort версию по разобранному содержимому договора. Исходное форматирование,
                переносы страниц, таблицы, подписи, штампы, колонтитулы и визуальная верстка могут измениться.
              </p>
            </div>
            <div className="rounded-xl border border-gray-200 bg-gray-50 p-4">
              <p className="text-sm font-semibold text-gray-900 mb-2">Что безопаснее</p>
              <ul className="list-disc pl-5 text-sm text-gray-700 space-y-1">
                <li>Для сохранения исходного оформления используйте экспорт в родной формат документа.</li>
                <li>XML, JSON и TXT отражают содержимое документа, а не оригинальную верстку.</li>
                <li>Конвертированный файл подходит для редактирования и сверки текста, но не как точная копия оригинала.</li>
              </ul>
            </div>
            <div className="flex justify-end gap-3">
              <Button
                variant="outline"
                size="sm"
                disabled={lossyExportLoading}
                onClick={() => setPendingLossyExport(null)}
              >
                Отмена
              </Button>
              <Button
                variant="primary"
                size="sm"
                loading={lossyExportLoading}
                onClick={async () => {
                  if (!pendingLossyExport) return
                  try {
                    setLossyExportLoading(true)
                    await runExport(pendingLossyExport, true)
                    setPendingLossyExport(null)
                  } finally {
                    setLossyExportLoading(false)
                  }
                }}
              >
                Продолжить конверсию
              </Button>
            </div>
          </div>
        </Modal>

        {showPerspectiveModal && (
          <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/40 p-4">
            <Card className="w-full max-w-xl">
              <h2 className="text-2xl font-bold text-gray-900 mb-3">Чьи интересы защищать при анализе</h2>
              <p className="text-sm text-gray-600 mb-4">
                Мы не смогли надежно определить сторону автоматически. Выберите сторону договора или укажите свой вариант.
              </p>

              {perspectiveOptions.length > 0 && (
                <div className="space-y-2 mb-4">
                  {perspectiveOptions.map((option) => (
                    <button
                      key={option}
                      type="button"
                      onClick={() => setSelectedPerspective(option)}
                      className={`w-full rounded-lg border px-4 py-3 text-left transition ${
                        selectedPerspective === option
                          ? 'border-primary-500 bg-primary-50 text-primary-800'
                          : 'border-gray-200 bg-white text-gray-700 hover:border-primary-300'
                      }`}
                    >
                      {option}
                    </button>
                  ))}
                </div>
              )}

              <div className="mb-5">
                <label className="block text-sm font-medium text-gray-700 mb-2">Свой вариант</label>
                <input
                  type="text"
                  value={customPerspective}
                  onChange={(e) => setCustomPerspective(e.target.value)}
                  placeholder="Например: Пациент, Покупатель, Арендатор"
                  className="w-full rounded-lg border border-gray-200 px-3 py-2 text-sm focus:outline-none focus:ring-2 focus:ring-primary-500"
                />
              </div>

              <div className="flex justify-end gap-3">
                <Button
                  variant="outline"
                  size="sm"
                  onClick={() => {
                    setShowPerspectiveModal(false)
                    setCustomPerspective('')
                  }}
                >
                  Отмена
                </Button>
                <Button
                  variant="primary"
                  size="sm"
                  loading={analyzeMutation.isPending}
                  disabled={!customPerspective.trim() && !selectedPerspective}
                  onClick={() => handleAnalyze(customPerspective.trim() || selectedPerspective)}
                >
                  Запустить анализ
                </Button>
              </div>
            </Card>
          </div>
        )}

        <motion.div
          initial={{ opacity: 0, y: 20 }}
          animate={{ opacity: 1, y: 0 }}
          className="mb-8"
        >
          <Card>
            <div className="flex flex-col gap-5">
              <div>
                <h1 className="text-3xl font-bold text-gray-900 mb-2">
                  {contract?.file_name || 'Договор'}
                </h1>
                <div className="flex items-center flex-wrap gap-3">
                  <Badge variant={statusInfo.variant} size="md">
                    {statusInfo.text}
                  </Badge>
                  <span className="text-gray-500">
                    {typeLabels[contract?.contract_type] || contract?.contract_type}
                  </span>
                  {contract?.created_at && (
                    <span className="text-gray-400">
                      {new Date(contract.created_at).toLocaleDateString('ru-RU', {
                        day: 'numeric',
                        month: 'long',
                        year: 'numeric',
                      })}
                    </span>
                  )}
                </div>
              </div>

              <div className="w-full border-t border-gray-100 pt-4">
                <div className="flex w-full flex-wrap items-center justify-start gap-3">
                  {contract?.status === 'uploaded' && (
                    <Button
                      variant="primary"
                      size="sm"
                      loading={analyzeMutation.isPending}
                      onClick={() => handleAnalyze()}
                    >
                      🔍 Запустить анализ
                    </Button>
                  )}
                  {contract?.status === 'completed' && (
                    <Button
                      variant="outline"
                      size="sm"
                      loading={analyzeMutation.isPending}
                      onClick={() => handleAnalyze()}
                    >
                      🔄 Повторный анализ
                    </Button>
                  )}
                  <Button
                    variant="outline"
                    size="sm"
                    onClick={() => useAIPanelStore.getState().openPanel(contractId)}
                  >
                    <span className="flex items-center gap-1.5">
                      <svg className="w-4 h-4" fill="none" viewBox="0 0 24 24" stroke="currentColor">
                        <path strokeLinecap="round" strokeLinejoin="round" strokeWidth={2} d="M9.663 17h4.673M12 3v1m6.364 1.636l-.707.707M21 12h-1M4 12H3m3.343-5.657l-.707-.707m2.828 9.9a5 5 0 117.072 0l-.548.547A3.374 3.374 0 0014 18.469V19a2 2 0 11-4 0v-.531c0-.895-.356-1.754-.988-2.386l-.548-.547z" />
                      </svg>
                      AI Помощник
                    </span>
                  </Button>
                  <Button
                    variant="outline"
                    size="sm"
                    onClick={() => router.push(`/negotiations?doc=${contractId}`)}
                  >
                    <span className="flex items-center gap-1.5">
                      <svg className="w-4 h-4" fill="none" viewBox="0 0 24 24" stroke="currentColor">
                        <path strokeLinecap="round" strokeLinejoin="round" strokeWidth={2} d="M17 8h2a2 2 0 012 2v6a2 2 0 01-2 2h-2v4l-4-4H9a1.994 1.994 0 01-1.414-.586m0 0L11 14h4a2 2 0 002-2V6a2 2 0 00-2-2H5a2 2 0 00-2 2v6a2 2 0 002 2h2v4l.586-.586z" />
                      </svg>
                      Переговоры
                    </span>
                  </Button>
                  {isAdmin && contract?.status !== 'deleted' && (
                    <Button
                      variant="outline"
                      size="sm"
                      className="!text-red-600 !border-red-200 hover:!bg-red-50"
                      onClick={() => setShowDeleteModal(true)}
                    >
                      Удалить
                    </Button>
                  )}
                </div>
              </div>
            </div>
          </Card>
        </motion.div>

        {showDeleteModal && (
          <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/40">
            <motion.div
              initial={{ opacity: 0, scale: 0.95 }}
              animate={{ opacity: 1, scale: 1 }}
              className="bg-white rounded-2xl p-6 max-w-md w-full mx-4 shadow-xl"
            >
              <h3 className="text-lg font-bold text-gray-900 mb-2">Удаление документа</h3>
              <p className="text-sm text-gray-600 mb-4">
                Укажите причину удаления. Документ будет скрыт, но информация сохранится в истории.
              </p>
              <textarea
                value={deleteReason}
                onChange={(e) => setDeleteReason(e.target.value)}
                placeholder="Причина удаления (обязательно, мин. 5 символов)..."
                rows={3}
                className="w-full px-4 py-3 border-2 border-gray-200 rounded-xl focus:border-red-400 focus:outline-none resize-none mb-4"
              />
              <div className="flex gap-3 justify-end">
                <Button variant="outline" size="sm" onClick={() => { setShowDeleteModal(false); setDeleteReason('') }}>
                  Отмена
                </Button>
                <Button
                  variant="primary"
                  size="sm"
                  className="!bg-red-600 hover:!bg-red-700"
                  disabled={deleteReason.length < 5}
                  loading={deleteMutation.isPending}
                  onClick={() => deleteMutation.mutate()}
                >
                  Удалить
                </Button>
              </div>
            </motion.div>
          </div>
        )}

        {/* Связанные документы и стороны */}
        {contract && (
          <motion.div
            initial={{ opacity: 0, y: 20 }}
            animate={{ opacity: 1, y: 0 }}
            transition={{ delay: 0.08 }}
          >
            <RelatedDocumentsSection contractId={contractId} />
          </motion.div>
        )}

        {contract && <ContractObligationsSection key={`${currentUser?.id || ''}:${contractId}`} contractId={contractId} />}

        {(contract?.status === 'analyzing' || contract?.status === 'parsing' || analysisJustStarted) && (
          <motion.div
            initial={{ opacity: 0, y: 20 }}
            animate={{ opacity: 1, y: 0 }}
            transition={{ delay: 0.1 }}
            className="mb-8"
          >
            <Card className="py-10 bg-amber-50 border-2 border-primary-200">
              <div className="max-w-md mx-auto text-center">
                <svg className="animate-spin h-10 w-10 text-primary-500 mx-auto mb-4" fill="none" viewBox="0 0 24 24">
                  <circle className="opacity-25" cx="12" cy="12" r="10" stroke="currentColor" strokeWidth="4" />
                  <path className="opacity-75" fill="currentColor" d="M4 12a8 8 0 018-8V0C5.373 0 0 5.373 0 12h4zm2 5.291A7.962 7.962 0 014 12H0c0 3.042 1.135 5.824 3 7.938l3-2.647z" />
                </svg>
                <h3 className="text-xl font-bold text-gray-900 mb-2">Анализ выполняется...</h3>

                <div className="w-full bg-gray-200 rounded-full h-3 mb-3 overflow-hidden">
                  <motion.div
                    className="h-full rounded-full bg-primary-500"
                    initial={{ width: 0 }}
                    animate={{ width: `${wsProgress}%` }}
                    transition={{ duration: 0.5, ease: 'easeOut' }}
                  />
                </div>
                <p className="text-sm font-medium text-gray-700 mb-1">{wsProgress}%</p>
                <p className="text-sm text-gray-500 mb-2">{wsMessage}</p>

                <div className="flex items-center justify-center gap-2 text-xs text-gray-400 mb-4">
                  <span className={`inline-block w-2 h-2 rounded-full ${wsConnected ? 'bg-green-400' : 'bg-yellow-400'}`} />
                  {wsConnected ? 'Real-time обновления' : 'Polling обновления'}
                </div>

                <Button
                  variant="outline"
                  size="sm"
                  loading={cancelMutation.isPending}
                  onClick={() => cancelMutation.mutate()}
                  className="text-red-600 border-red-300 hover:bg-red-50"
                >
                  Остановить анализ
                </Button>
              </div>
            </Card>
          </motion.div>
        )}

        {analysis && contract?.status === 'completed' && (
          <>
            {analysis.id && <AnalysisEvidenceSection contractId={contractId} analysisId={analysis.id} />}
            {(analysisContext.analysis_perspective || analysisContext.analysis_date) && (
              <motion.div
                initial={{ opacity: 0, y: 20 }}
                animate={{ opacity: 1, y: 0 }}
                transition={{ delay: 0.15 }}
                className="mb-8"
              >
                <Card>
                  <h2 className="text-xl font-bold text-gray-900 mb-4">Контекст анализа</h2>
                  <div className="grid gap-4 md:grid-cols-2">
                    <div className="rounded-xl bg-amber-50 p-4 border border-amber-100">
                      <p className="text-xs uppercase tracking-wide text-gray-500 mb-1">В интересах стороны</p>
                      <p className="text-base font-semibold text-gray-900">{analysisContext.analysis_perspective || 'Не указано'}</p>
                    </div>
                    <div className="rounded-xl bg-blue-50 p-4 border border-blue-100">
                      <p className="text-xs uppercase tracking-wide text-gray-500 mb-1">Дата анализа</p>
                      <p className="text-base font-semibold text-gray-900">{formatAnalysisDate(analysisContext.analysis_date) || 'Не указана'}</p>
                    </div>
                  </div>
                </Card>
              </motion.div>
            )}

            <motion.div
              initial={{ opacity: 0, y: 20 }}
              animate={{ opacity: 1, y: 0 }}
              transition={{ delay: 0.18 }}
              className="mb-8"
            >
              <h2 className="text-2xl font-bold text-gray-900 mb-4">
                Нужно заполнить ({requiredFields.length})
              </h2>

              {requiredFields.length === 0 ? (
                <Card>
                  <div className="text-center py-8">
                    <div className="text-4xl mb-2">📝</div>
                    <p className="text-gray-600">Незаполненных обязательных мест не найдено</p>
                  </div>
                </Card>
              ) : (
                <div className="space-y-4">
                  {requiredFields.map((field, idx) => (
                    <motion.div
                      key={`${field.title}-${idx}`}
                      initial={{ opacity: 0, x: -20 }}
                      animate={{ opacity: 1, x: 0 }}
                      transition={{ delay: 0.06 * idx }}
                    >
                      <Card>
                        <div className="flex items-start justify-between mb-3 gap-3">
                          <div>
                            <h3 className="text-lg font-semibold text-gray-900">{field.title}</h3>
                            {field.section_name && (
                              <p className="text-xs text-gray-500 mt-1">Раздел: {field.section_name}</p>
                            )}
                          </div>
                          <Badge variant="warning" size="sm">
                            {field.needs_user_input ? 'Нужны данные пользователя' : 'Требует заполнения'}
                          </Badge>
                        </div>
                        <p className="text-gray-700 mb-3">{field.description}</p>
                        {(field.user_question || (field.missing_data_points && field.missing_data_points.length > 0)) && (
                          <div className="rounded-lg border border-blue-100 bg-blue-50 p-3 mb-3">
                            <p className="text-sm font-semibold text-blue-900 mb-1">Что нужно запросить у пользователя</p>
                            {field.user_question && (
                              <p className="text-sm text-blue-800">{field.user_question}</p>
                            )}
                            {field.missing_data_points && field.missing_data_points.length > 0 && (
                              <div className="mt-2 flex flex-wrap gap-2">
                                {field.missing_data_points.map((item, itemIndex) => (
                                  <span
                                    key={`${item}-${itemIndex}`}
                                    className="inline-flex rounded-full bg-white px-2.5 py-1 text-xs font-medium text-blue-800 border border-blue-200"
                                  >
                                    {item}
                                  </span>
                                ))}
                              </div>
                            )}
                          </div>
                        )}
                        {field.snippet && (
                          <div className="rounded-lg border border-amber-100 bg-amber-50 p-3 text-sm text-amber-900 whitespace-pre-wrap">
                            {field.snippet}
                          </div>
                        )}
                      </Card>
                    </motion.div>
                  ))}
                </div>
              )}
            </motion.div>

            <motion.div
              initial={{ opacity: 0, y: 20 }}
              animate={{ opacity: 1, y: 0 }}
              transition={{ delay: 0.2 }}
              className="mb-8"
            >
              <h2 className="text-2xl font-bold text-gray-900 mb-4">
                Риски ({risks.length})
              </h2>

              {risks.length === 0 ? (
                <Card>
                  <div className="text-center py-8">
                    <div className="text-4xl mb-2">✅</div>
                    <p className="text-gray-600">Существенных рисков не обнаружено</p>
                  </div>
                </Card>
              ) : (
                <div className="space-y-4">
                  {risks.map((risk, idx) => {
                    const severity = getSeverityBadge(risk.severity)
                    return (
                      <motion.div
                        key={idx}
                        initial={{ opacity: 0, x: -20 }}
                        animate={{ opacity: 1, x: 0 }}
                        transition={{ delay: 0.1 * idx }}
                      >
                        <Card>
                          <div className="flex items-start justify-between mb-3 gap-3">
                            <div className="flex-1">
                              <h3 className="text-lg font-semibold text-gray-900">
                                {risk.title}
                              </h3>
                              {risk.section_name && (
                                <p className="text-xs text-gray-500 mt-1">Раздел: {risk.section_name}</p>
                              )}
                            </div>
                            <div className="flex items-center space-x-2 ml-4">
                              <Badge variant={severity.variant} size="sm">
                                {severity.label}
                              </Badge>
                            </div>
                          </div>
                          <p className="text-gray-700 mb-3">{risk.description}</p>
                          {risk.consequences && (
                            <div className="bg-red-50 border border-red-100 rounded-lg p-3">
                              <span className="text-sm font-semibold text-red-700">Последствия: </span>
                              <span className="text-sm text-red-600">{risk.consequences}</span>
                            </div>
                          )}
                          <div className="flex items-center gap-4 mt-3 text-xs text-gray-500">
                            <span>Тип: {risk.risk_type}</span>
                            <span>Вероятность: {risk.probability}</span>
                          </div>
                        </Card>
                      </motion.div>
                    )
                  })}
                </div>
              )}
            </motion.div>

            <motion.div
              initial={{ opacity: 0, y: 20 }}
              animate={{ opacity: 1, y: 0 }}
              transition={{ delay: 0.3 }}
              className="mb-8"
            >
              <h2 className="text-2xl font-bold text-gray-900 mb-4">
                Рекомендации ({recommendations.length})
              </h2>

              {recommendations.length === 0 ? (
                <Card>
                  <div className="text-center py-8">
                    <div className="text-4xl mb-2">👍</div>
                    <p className="text-gray-600">
                      {risks.length > 0 || requiredFields.length > 0
                        ? 'Рекомендации не сформированы автоматически. Ориентируйтесь на риски и обязательные поля для заполнения.'
                        : 'Рекомендаций нет - явных проблем не обнаружено'}
                    </p>
                  </div>
                </Card>
              ) : (
                <div className="space-y-4">
                  <Card className="bg-stone-50 border border-stone-200">
                    <h3 className="text-lg font-semibold text-gray-900 mb-4">Итоговый результат по рекомендациям</h3>
                    <div className="grid gap-3 sm:grid-cols-4">
                      <div className="rounded-xl bg-green-50 border border-green-100 p-4">
                        <p className="text-xs uppercase tracking-wide text-green-700/70 mb-1">Принято</p>
                        <p className="text-2xl font-bold text-green-800">{recommendationSummary.accepted}</p>
                      </div>
                      <div className="rounded-xl bg-red-50 border border-red-100 p-4">
                        <p className="text-xs uppercase tracking-wide text-red-700/70 mb-1">Отклонено</p>
                        <p className="text-2xl font-bold text-red-800">{recommendationSummary.rejected}</p>
                      </div>
                      <div className="rounded-xl bg-amber-50 border border-amber-100 p-4">
                        <p className="text-xs uppercase tracking-wide text-amber-700/70 mb-1">Ожидает решения</p>
                        <p className="text-2xl font-bold text-amber-800">{recommendationSummary.pending}</p>
                      </div>
                      <div className="rounded-xl bg-blue-50 border border-blue-100 p-4">
                        <p className="text-xs uppercase tracking-wide text-blue-700/70 mb-1">Всего</p>
                        <p className="text-2xl font-bold text-blue-800">{recommendationSummary.total}</p>
                      </div>
                    </div>
                    {acceptedRecommendations.length > 0 && (
                      <div className="mt-4 rounded-xl bg-white border border-green-100 p-4">
                        <p className="text-sm font-semibold text-gray-900 mb-2">Войдут в итоговый результат</p>
                        <div className="flex flex-wrap gap-2">
                          {acceptedRecommendations.map((item) => (
                            <Badge key={item.id} variant="success" size="sm">
                              {item.title}
                            </Badge>
                          ))}
                        </div>
                      </div>
                    )}
                  </Card>
                  {recommendations.map((rec, idx) => (
                    <motion.div
                      key={rec.id}
                      initial={{ opacity: 0, x: -20 }}
                      animate={{ opacity: 1, x: 0 }}
                      transition={{ delay: 0.1 * idx }}
                    >
                      <Card className={
                        rec.decision === 'accepted'
                          ? 'bg-green-50 border border-green-200'
                          : rec.decision === 'rejected'
                            ? 'bg-red-50 border border-red-200'
                            : ''
                      }>
                        <div className="flex items-start justify-between mb-2 gap-3">
                          <div>
                            <h3 className="text-lg font-semibold text-gray-900">
                              {rec.title}
                            </h3>
                            <div className="flex items-center gap-2 mt-2 flex-wrap">
                              <Badge
                                variant={rec.priority === 'critical' || rec.priority === 'high' ? 'danger' : rec.priority === 'medium' ? 'warning' : 'info'}
                                size="sm"
                              >
                                {getPriorityLabel(rec.priority)}
                              </Badge>
                              <Badge variant={getRecommendationDecisionBadge(rec.decision).variant} size="sm">
                                {getRecommendationDecisionBadge(rec.decision).label}
                              </Badge>
                            </div>
                          </div>
                        </div>
                        <p className="text-gray-700 mb-3">{rec.description}</p>
                        {rec.reasoning && (
                          <div className="bg-amber-50 border border-blue-100 rounded-lg p-3 mb-2">
                            <span className="text-sm font-semibold text-blue-700">Обоснование: </span>
                            <span className="text-sm text-blue-600">{rec.reasoning}</span>
                          </div>
                        )}
                        {rec.expected_benefit && (
                          <div className="bg-green-50 border border-green-100 rounded-lg p-3">
                            <span className="text-sm font-semibold text-green-700">Ожидаемый эффект: </span>
                            <span className="text-sm text-green-600">{rec.expected_benefit}</span>
                          </div>
                        )}
                        <div className="mt-4 flex flex-wrap gap-3">
                          <Button
                            variant={rec.decision === 'accepted' ? 'success' : 'outline'}
                            size="sm"
                            loading={decisionLoadingId === rec.id && rec.decision !== 'accepted'}
                            disabled={decisionLoadingId === rec.id}
                            onClick={() => handleRecommendationDecision(rec.id, 'accepted')}
                            className={rec.decision === 'accepted' ? '' : '!border-green-600 !text-green-700 hover:!bg-green-600 hover:!text-white'}
                          >
                            Принять
                          </Button>
                          <Button
                            variant={rec.decision === 'rejected' ? 'danger' : 'outline'}
                            size="sm"
                            loading={decisionLoadingId === rec.id && rec.decision !== 'rejected'}
                            disabled={decisionLoadingId === rec.id}
                            onClick={() => handleRecommendationDecision(rec.id, 'rejected')}
                            className={rec.decision === 'rejected' ? '' : '!border-red-500 !text-red-600 hover:!bg-red-600 hover:!text-white'}
                          >
                            Отклонить
                          </Button>
                        </div>
                      </Card>
                    </motion.div>
                  ))}
                </div>
              )}
            </motion.div>
          </>
        )}

        {/* Save as Template — предложение добавить как образец для генерации */}
        {contract?.status === 'completed' && templateStatusQuery.data && !templateStatusQuery.data.has_template && (
          <motion.div
            initial={{ opacity: 0, y: 20 }}
            animate={{ opacity: 1, y: 0 }}
            transition={{ delay: 0.4 }}
            className="mb-8"
          >
            <Card>
              <div className="flex items-center justify-between">
                <div className="flex items-center gap-3">
                  <div className="w-10 h-10 rounded-lg bg-indigo-100 flex items-center justify-center text-xl">
                    📋
                  </div>
                  <div>
                    <h3 className="font-semibold text-gray-900">Добавить как образец для генерации</h3>
                    <p className="text-sm text-gray-500">
                      Этот договор можно использовать как шаблон для создания аналогичных документов
                    </p>
                  </div>
                </div>
                <Button
                  variant="primary"
                  size="sm"
                  onClick={() => {
                    setTemplateName(contract.file_name?.replace(/\.[^.]+$/, '') || '')
                    setTemplateType(contract.contract_type || 'other')
                    setShowTemplateModal(true)
                  }}
                >
                  Сохранить как образец
                </Button>
              </div>
            </Card>
          </motion.div>
        )}

        {/* Уже сохранён как образец */}
        {contract?.status === 'completed' && templateStatusQuery.data?.has_template && (
          <motion.div
            initial={{ opacity: 0, y: 20 }}
            animate={{ opacity: 1, y: 0 }}
            transition={{ delay: 0.4 }}
            className="mb-8"
          >
            <Card>
              <div className="flex items-center gap-3">
                <div className="w-10 h-10 rounded-lg bg-green-100 flex items-center justify-center text-xl">
                  ✅
                </div>
                <div>
                  <h3 className="font-semibold text-gray-900">Образец для генерации</h3>
                  <p className="text-sm text-gray-500">
                    Сохранён как «{templateStatusQuery.data.template_name}» (тип: {templateStatusQuery.data.contract_type})
                  </p>
                </div>
              </div>
            </Card>
          </motion.div>
        )}

        {/* Template Save Modal */}
        {showTemplateModal && (
          <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/40">
            <motion.div
              initial={{ opacity: 0, scale: 0.95 }}
              animate={{ opacity: 1, scale: 1 }}
              className="bg-white rounded-2xl p-6 max-w-md w-full mx-4 shadow-xl"
            >
              <h3 className="text-lg font-bold text-gray-900 mb-2">Сохранить как образец</h3>
              <p className="text-sm text-gray-600 mb-4">
                Этот договор будет доступен как шаблон при генерации новых документов.
              </p>
              <div className="space-y-4">
                <div>
                  <label className="block text-sm font-medium text-gray-700 mb-1">Название шаблона</label>
                  <input
                    type="text"
                    value={templateName}
                    onChange={(e) => setTemplateName(e.target.value)}
                    className="w-full px-3 py-2 border border-gray-300 rounded-lg text-sm focus:ring-2 focus:ring-indigo-500 focus:border-indigo-500"
                    placeholder="Например: Договор поставки оборудования"
                  />
                </div>
                <div>
                  <label className="block text-sm font-medium text-gray-700 mb-1">Тип договора</label>
                  <select
                    value={templateType}
                    onChange={(e) => setTemplateType(e.target.value)}
                    className="w-full px-3 py-2 border border-gray-300 rounded-lg text-sm focus:ring-2 focus:ring-indigo-500 focus:border-indigo-500"
                  >
                    <option value="supply">Договор поставки</option>
                    <option value="service">Договор услуг</option>
                    <option value="lease">Договор аренды</option>
                    <option value="purchase">Договор купли-продажи</option>
                    <option value="confidentiality">Соглашение о конфиденциальности (NDA)</option>
                    <option value="employment">Трудовой договор</option>
                    <option value="loan">Договор займа</option>
                    <option value="license">Лицензионный договор</option>
                    <option value="construction">Договор подряда</option>
                    <option value="settlement">Мировое соглашение</option>
                    <option value="other">Другой</option>
                  </select>
                </div>
              </div>
              <div className="flex justify-end gap-3 mt-6">
                <Button
                  variant="outline"
                  size="sm"
                  onClick={() => setShowTemplateModal(false)}
                >
                  Отмена
                </Button>
                <Button
                  variant="primary"
                  size="sm"
                  loading={saveTemplateMutation.isPending}
                  onClick={() => saveTemplateMutation.mutate()}
                  disabled={!templateName.trim()}
                >
                  Сохранить
                </Button>
              </div>
            </motion.div>
          </div>
        )}

        <MLRiskSection contractId={contractId} contract={contract} onAnalyze={() => handleAnalyze()} />
        <VersionComparisonSection contractId={contractId} />
        <DigitalVerificationSection contractId={contractId} />

        <motion.div
          initial={{ opacity: 0, y: 20 }}
          animate={{ opacity: 1, y: 0 }}
          transition={{ delay: 0.4 }}
        >
          <Card>
            <h2 className="text-xl font-bold text-gray-900 mb-4">Экспорт</h2>
            <div className="flex flex-wrap gap-3">
              <Button variant="outline" size="sm" onClick={() => handleExport('docx')}>
                📄 DOCX
                {originalExtension !== 'docx' ? ' *' : ''}
              </Button>
              <Button variant="outline" size="sm" onClick={() => handleExport('pdf')}>
                📑 PDF
                {originalExtension !== 'pdf' ? ' *' : ''}
              </Button>
              <Button variant="outline" size="sm" onClick={() => handleExport('xml')}>
                🧩 XML
              </Button>
              <Button variant="outline" size="sm" onClick={() => handleExport('json')}>
                📊 JSON
              </Button>
              <Button variant="outline" size="sm" onClick={() => handleExport('txt')}>
                📝 TXT
              </Button>
            </div>
            <div className="mt-4 rounded-xl border border-amber-100 bg-amber-50 p-3 text-sm text-amber-900">
              Форматы, отмеченные <span className="font-semibold">*</span>, будут созданы через конверсию по разобранному содержимому
              документа. Перед скачиванием мы отдельно предупредим о риске потери исходного форматирования.
            </div>
          </Card>
        </motion.div>
      </div>

      <AIPanel contractId={contractId} />
    </AppLayout>
  )
}

// ==================== ML Quick Risk Assessment Section ====================

function MLRiskSection({ contractId, contract, onAnalyze }: { contractId: string; contract: any; onAnalyze: () => void }) {
  const [prediction, setPrediction] = useState<RiskPredictionResponse | null>(null)
  const [loading, setLoading] = useState(false)
  const [feedbackSent, setFeedbackSent] = useState(false)
  const [selectedActual, setSelectedActual] = useState('')
  const [feedbackReason, setFeedbackReason] = useState('')
  const [submittingFeedback, setSubmittingFeedback] = useState(false)

  const riskLevelLabels: Record<string, { label: string; color: string; bg: string }> = {
    critical: { label: 'Критический', color: 'text-red-700', bg: 'bg-red-100' },
    high: { label: 'Высокий', color: 'text-orange-700', bg: 'bg-orange-100' },
    medium: { label: 'Средний', color: 'text-yellow-700', bg: 'bg-yellow-100' },
    low: { label: 'Низкий', color: 'text-green-700', bg: 'bg-green-100' },
    minimal: { label: 'Минимальный', color: 'text-emerald-700', bg: 'bg-emerald-100' },
  }

  const handlePredict = async () => {
    setLoading(true)
    setPrediction(null)
    setFeedbackSent(false)
    try {
      const result = await api.predictRisk({
        contract_type: contract?.contract_type || 'unknown',
        amount: contract?.amount || 100000,
        duration_days: contract?.duration_days || 365,
        clause_count: contract?.clause_count || 0,
        doc_length: contract?.doc_length || 0,
      })
      setPrediction(result)
    } catch (err: any) {
      toast.error(err?.response?.data?.detail || 'Ошибка ML-предсказания')
    } finally {
      setLoading(false)
    }
  }

  const handleFeedback = async () => {
    if (!prediction || !selectedActual) return
    setSubmittingFeedback(true)
    try {
      await api.submitRiskFeedback({
        contract_id: parseInt(contractId) || undefined,
        contract_features: prediction.features_used,
        predicted_risk_level: prediction.risk_level,
        predicted_confidence: prediction.confidence,
        actual_risk_level: selectedActual,
        feedback_reason: feedbackReason || undefined,
        model_version: prediction.model_version,
      })
      toast.success('Спасибо за обратную связь!')
      setFeedbackSent(true)
    } catch (err: any) {
      toast.error(err?.response?.data?.detail || 'Ошибка отправки')
    } finally {
      setSubmittingFeedback(false)
    }
  }

  const riskInfo = prediction ? riskLevelLabels[prediction.risk_level] || riskLevelLabels.medium : null

  return (
    <motion.div
      initial={{ opacity: 0, y: 20 }}
      animate={{ opacity: 1, y: 0 }}
      transition={{ delay: 0.25 }}
      className="mb-8"
    >
      <Card>
        <div className="flex items-center justify-between mb-4">
          <h2 className="text-xl font-bold text-gray-900">ML Быстрая оценка</h2>
          <Button
            variant="primary"
            size="sm"
            loading={loading}
            onClick={handlePredict}
          >
            Быстрая оценка (ML)
          </Button>
        </div>

        {!prediction && !loading && (
          <p className="text-gray-500 text-sm">
            Мгновенная оценка рисков на основе машинного обучения. Работает в 100 раз быстрее и в 60 раз дешевле полного LLM-анализа.
          </p>
        )}

        {prediction && riskInfo && (
          <div className="space-y-4">
            {/* Risk Result Card */}
            <div className="grid grid-cols-1 sm:grid-cols-3 gap-4">
              {/* Risk Level */}
              <div className={`rounded-xl p-4 ${riskInfo.bg} text-center`}>
                <p className="text-xs text-gray-500 mb-1">Уровень риска</p>
                <p className={`text-2xl font-bold ${riskInfo.color}`}>{riskInfo.label}</p>
              </div>

              {/* Risk Score */}
              <div className="rounded-xl p-4 bg-gray-50 text-center">
                <p className="text-xs text-gray-500 mb-1">Оценка риска</p>
                <p className="text-2xl font-bold text-gray-900">{prediction.risk_score.toFixed(0)}<span className="text-sm text-gray-400">/100</span></p>
              </div>

              {/* Confidence */}
              <div className="rounded-xl p-4 bg-blue-50 text-center">
                <p className="text-xs text-gray-500 mb-1">Уверенность</p>
                <p className="text-2xl font-bold text-blue-700">{(prediction.confidence * 100).toFixed(0)}%</p>
              </div>
            </div>

            {/* Confidence Bar */}
            <div>
              <div className="flex justify-between text-xs text-gray-500 mb-1">
                <span>Уверенность модели</span>
                <span>{(prediction.confidence * 100).toFixed(1)}%</span>
              </div>
              <div className="h-2 bg-gray-200 rounded-full overflow-hidden">
                <motion.div
                  initial={{ width: 0 }}
                  animate={{ width: `${prediction.confidence * 100}%` }}
                  transition={{ duration: 0.8 }}
                  className={`h-full rounded-full ${
                    prediction.confidence >= 0.8 ? 'bg-green-500' :
                    prediction.confidence >= 0.6 ? 'bg-yellow-500' : 'bg-red-500'
                  }`}
                />
              </div>
            </div>

            {/* Recommendation */}
            <div className="bg-amber-50 border border-amber-200 rounded-lg p-3">
              <p className="text-sm text-amber-800">{prediction.recommendation}</p>
            </div>

            {/* Should use LLM suggestion */}
            {prediction.should_use_llm && (
              <div className="bg-blue-50 border border-blue-200 rounded-lg p-3 flex items-center justify-between">
                <p className="text-sm text-blue-800">
                  Рекомендуется запустить полный LLM-анализ для детальных результатов.
                </p>
                <Button variant="primary" size="sm" onClick={onAnalyze}>
                  Запустить LLM
                </Button>
              </div>
            )}

            {/* Prediction time */}
            <div className="flex items-center gap-4 text-xs text-gray-400">
              <span>Время: {prediction.prediction_time_ms.toFixed(0)} мс</span>
              <span>Модель: {prediction.model_version}</span>
            </div>

            {/* Feedback section */}
            {!feedbackSent ? (
              <div className="border-t border-gray-200 pt-4 mt-4">
                <p className="text-sm font-semibold text-gray-700 mb-2">Согласны с оценкой?</p>
                <div className="flex flex-wrap gap-2 mb-3">
                  {Object.entries(riskLevelLabels).map(([level, info]) => (
                    <button
                      key={level}
                      onClick={() => setSelectedActual(level)}
                      className={`px-3 py-1.5 rounded-lg text-sm font-medium border transition-all ${
                        selectedActual === level
                          ? `${info.bg} ${info.color} border-current`
                          : 'bg-gray-50 text-gray-600 border-gray-200 hover:bg-gray-100'
                      }`}
                    >
                      {info.label}
                    </button>
                  ))}
                </div>
                {selectedActual && selectedActual !== prediction.risk_level && (
                  <input
                    type="text"
                    placeholder="Причина несогласия (опционально)"
                    value={feedbackReason}
                    onChange={(e) => setFeedbackReason(e.target.value)}
                    className="w-full px-3 py-2 border border-gray-200 rounded-lg text-sm mb-3 focus:outline-none focus:ring-2 focus:ring-primary-500"
                  />
                )}
                {selectedActual && (
                  <Button
                    variant={selectedActual === prediction.risk_level ? 'outline' : 'primary'}
                    size="sm"
                    loading={submittingFeedback}
                    onClick={handleFeedback}
                  >
                    {selectedActual === prediction.risk_level ? 'Подтвердить оценку' : 'Отправить коррекцию'}
                  </Button>
                )}
              </div>
            ) : (
              <div className="border-t border-gray-200 pt-4 mt-4 text-center text-sm text-green-600 font-medium">
                Спасибо! Ваш отзыв поможет улучшить модель.
              </div>
            )}
          </div>
        )}
      </Card>
    </motion.div>
  )
}


// ==================== Version Comparison Section ====================

function VersionComparisonSection({ contractId }: { contractId: string }) {
  const queryClient = useQueryClient()
  const [showUpload, setShowUpload] = useState(false)
  const [uploadFile, setUploadFile] = useState<File | null>(null)
  const [uploadSource, setUploadSource] = useState('unknown')
  const [uploadDescription, setUploadDescription] = useState('')
  const [uploading, setUploading] = useState(false)

  const [fromVersionId, setFromVersionId] = useState<number | null>(null)
  const [toVersionId, setToVersionId] = useState<number | null>(null)
  const [comparing, setComparing] = useState(false)
  const [compareResult, setCompareResult] = useState<CompareResult | null>(null)

  const [filterType, setFilterType] = useState<string>('all')
  const [filterCategory, setFilterCategory] = useState<string>('all')

  const { data: versionsData, isLoading: loadingVersions, refetch } = useQuery({
    queryKey: ['contract-versions', contractId],
    queryFn: () => api.getVersions(contractId),
  })

  const versions: ContractVersionInfo[] = versionsData?.versions || []

  const handleUpload = async () => {
    if (!uploadFile) return
    setUploading(true)
    try {
      await api.uploadVersion(contractId, uploadFile, uploadSource, uploadDescription)
      toast.success('Версия загружена')
      setShowUpload(false)
      setUploadFile(null)
      setUploadDescription('')
      setUploadSource('unknown')
      refetch()
    } catch (err: any) {
      toast.error(err?.response?.data?.detail || 'Ошибка загрузки версии')
    } finally {
      setUploading(false)
    }
  }

  const handleCompare = async () => {
    if (fromVersionId === null || toVersionId === null) return
    setComparing(true)
    setCompareResult(null)
    try {
      const result = await api.compareVersions(contractId, fromVersionId, toVersionId)
      setCompareResult(result)
      toast.success(`Найдено ${result.total_changes} изменений`)
    } catch (err: any) {
      toast.error(err?.response?.data?.detail || 'Ошибка сравнения')
    } finally {
      setComparing(false)
    }
  }

  const sourceLabels: Record<string, string> = {
    initial: 'Исходный',
    counterparty_response: 'Ответ контрагента',
    internal_revision: 'Внутренняя правка',
    final: 'Финальный',
    unknown: 'Не указано',
  }

  const changeTypeLabels: Record<string, { label: string; color: string }> = {
    addition: { label: 'Добавление', color: 'text-green-700 bg-green-100' },
    deletion: { label: 'Удаление', color: 'text-red-700 bg-red-100' },
    modification: { label: 'Изменение', color: 'text-blue-700 bg-blue-100' },
    relocation: { label: 'Перемещение', color: 'text-purple-700 bg-purple-100' },
  }

  const categoryLabels: Record<string, string> = {
    textual: 'Текстовое',
    structural: 'Структурное',
    semantic: 'Семантическое',
    legal: 'Юридическое',
  }

  const assessmentBadge: Record<string, { label: string; variant: 'success' | 'warning' | 'danger' | 'info' }> = {
    favorable: { label: 'Благоприятно', variant: 'success' },
    unfavorable: { label: 'Неблагоприятно', variant: 'danger' },
    mixed: { label: 'Смешанно', variant: 'warning' },
    neutral: { label: 'Нейтрально', variant: 'info' },
  }

  const filteredChanges = compareResult?.changes.filter((ch) => {
    if (filterType !== 'all' && ch.change_type !== filterType) return false
    if (filterCategory !== 'all' && ch.change_category !== filterCategory) return false
    return true
  }) || []

  return (
    <motion.div
      initial={{ opacity: 0, y: 20 }}
      animate={{ opacity: 1, y: 0 }}
      transition={{ delay: 0.3 }}
      className="mb-8"
    >
      <Card>
        <div className="flex items-center justify-between mb-4">
          <h2 className="text-xl font-bold text-gray-900">Сравнение версий</h2>
          <Button variant="outline" size="sm" onClick={() => setShowUpload(!showUpload)}>
            {showUpload ? 'Отмена' : '+ Загрузить версию'}
          </Button>
        </div>

        {/* Upload modal */}
        {showUpload && (
          <div className="bg-gray-50 rounded-lg p-4 mb-4 border border-gray-200">
            <h3 className="text-sm font-semibold text-gray-700 mb-3">Загрузить новую версию</h3>
            <div className="space-y-3">
              <div>
                <label className="block text-xs text-gray-500 mb-1">Файл</label>
                <input
                  type="file"
                  accept=".docx,.pdf,.txt,.xml"
                  onChange={(e) => setUploadFile(e.target.files?.[0] || null)}
                  className="block w-full text-sm text-gray-500 file:mr-4 file:py-2 file:px-4 file:rounded-lg file:border-0 file:text-sm file:font-semibold file:bg-primary-50 file:text-primary-700 hover:file:bg-primary-100"
                />
              </div>
              <div>
                <label className="block text-xs text-gray-500 mb-1">Источник</label>
                <select
                  value={uploadSource}
                  onChange={(e) => setUploadSource(e.target.value)}
                  className="w-full px-3 py-2 border border-gray-200 rounded-lg text-sm focus:outline-none focus:ring-2 focus:ring-primary-500"
                >
                  {Object.entries(sourceLabels).map(([val, label]) => (
                    <option key={val} value={val}>{label}</option>
                  ))}
                </select>
              </div>
              <div>
                <label className="block text-xs text-gray-500 mb-1">Описание (опционально)</label>
                <input
                  type="text"
                  value={uploadDescription}
                  onChange={(e) => setUploadDescription(e.target.value)}
                  placeholder="Краткое описание изменений"
                  className="w-full px-3 py-2 border border-gray-200 rounded-lg text-sm focus:outline-none focus:ring-2 focus:ring-primary-500"
                />
              </div>
              <Button
                variant="primary"
                size="sm"
                loading={uploading}
                onClick={handleUpload}
                disabled={!uploadFile}
              >
                Загрузить
              </Button>
            </div>
          </div>
        )}

        {/* Version timeline */}
        {loadingVersions && (
          <div className="text-center py-4 text-gray-400 text-sm">Загрузка...</div>
        )}

        {!loadingVersions && versions.length === 0 && (
          <div className="text-center py-6 text-gray-500">
            <div className="text-3xl mb-2">{'\uD83D\uDCC4'}</div>
            <p className="text-sm">Нет загруженных версий. Загрузите первую версию для начала.</p>
          </div>
        )}

        {versions.length > 0 && (
          <div className="space-y-3 mb-4">
            {versions.map((v, idx) => (
              <div key={v.id} className="flex items-start gap-3">
                <div className="flex flex-col items-center">
                  <div className={`w-8 h-8 rounded-full flex items-center justify-center text-sm font-bold border-2 ${
                    v.is_current
                      ? 'bg-green-100 border-green-400 text-green-700'
                      : 'bg-gray-100 border-gray-300 text-gray-500'
                  }`}>
                    {v.version_number}
                  </div>
                  {idx < versions.length - 1 && (
                    <div className="w-0.5 h-6 bg-gray-300 mt-1" />
                  )}
                </div>
                <div className="flex-1 min-w-0">
                  <div className="flex items-center gap-2 flex-wrap">
                    <span className="text-sm font-medium text-gray-900">Версия {v.version_number}</span>
                    {v.is_current && <Badge variant="success" size="sm">Текущая</Badge>}
                    <span className="text-xs text-gray-500">{sourceLabels[v.source] || v.source}</span>
                  </div>
                  {v.description && (
                    <p className="text-xs text-gray-500 mt-0.5">{v.description}</p>
                  )}
                  {v.uploaded_at && (
                    <div className="text-xs text-gray-400 mt-0.5">
                      {new Date(v.uploaded_at).toLocaleString('ru-RU')}
                    </div>
                  )}
                  {v.file_hash && (
                    <div className="text-xs text-gray-400 mt-0.5 font-mono truncate">
                      SHA-256: {v.file_hash.substring(0, 16)}...
                    </div>
                  )}
                </div>
              </div>
            ))}
          </div>
        )}

        {/* Compare controls */}
        {versions.length >= 2 && (
          <div className="border-t border-gray-200 pt-4">
            <h3 className="text-sm font-semibold text-gray-700 mb-3">Сравнить версии</h3>
            <div className="flex flex-wrap items-end gap-3">
              <div>
                <label className="block text-xs text-gray-500 mb-1">Старая версия</label>
                <select
                  value={fromVersionId ?? ''}
                  onChange={(e) => setFromVersionId(e.target.value ? Number(e.target.value) : null)}
                  className="px-3 py-2 border border-gray-200 rounded-lg text-sm focus:outline-none focus:ring-2 focus:ring-primary-500"
                >
                  <option value="">Выберите...</option>
                  {versions.map((v) => (
                    <option key={v.id} value={v.id}>v{v.version_number} — {sourceLabels[v.source] || v.source}</option>
                  ))}
                </select>
              </div>
              <div>
                <label className="block text-xs text-gray-500 mb-1">Новая версия</label>
                <select
                  value={toVersionId ?? ''}
                  onChange={(e) => setToVersionId(e.target.value ? Number(e.target.value) : null)}
                  className="px-3 py-2 border border-gray-200 rounded-lg text-sm focus:outline-none focus:ring-2 focus:ring-primary-500"
                >
                  <option value="">Выберите...</option>
                  {versions.map((v) => (
                    <option key={v.id} value={v.id}>v{v.version_number} — {sourceLabels[v.source] || v.source}</option>
                  ))}
                </select>
              </div>
              <Button
                variant="primary"
                size="sm"
                loading={comparing}
                onClick={handleCompare}
                disabled={fromVersionId === null || toVersionId === null || fromVersionId === toVersionId}
              >
                Сравнить
              </Button>
              {/* Юридический отчёт — открывает /revisions/compare с пред-выбранным
                  договором (и, если уже выбраны версии, с ними). Не блокируется,
                  даже если не выбраны версии — на самой странице можно
                  доуточнить выбор. */}
              <Link
                href={(() => {
                  const params = new URLSearchParams({ contractId })
                  if (fromVersionId !== null) params.set('old', String(fromVersionId))
                  if (toVersionId !== null) params.set('new', String(toVersionId))
                  return `/revisions/compare?${params.toString()}`
                })()}
                className="inline-flex items-center px-3 py-2 rounded-lg border border-gray-200 text-sm font-medium text-gray-700 hover:border-primary-300 hover:text-primary-700"
                title="Открыть юридический отчёт по сравнению редакций с perspective, оценкой и xlsx/PDF"
              >
                📋 Юр. отчёт
              </Link>
            </div>
          </div>
        )}

        {/* Compare results */}
        {compareResult && (
          <div className="border-t border-gray-200 pt-4 mt-4">
            {/* Summary stats */}
            <div className="grid grid-cols-2 sm:grid-cols-4 gap-3 mb-4">
              <div className="rounded-xl p-3 bg-gray-50 text-center">
                <p className="text-xs text-gray-500 mb-1">Всего изменений</p>
                <p className="text-2xl font-bold text-gray-900">{compareResult.total_changes}</p>
              </div>
              <div className="rounded-xl p-3 bg-green-50 text-center">
                <p className="text-xs text-gray-500 mb-1">Добавлений</p>
                <p className="text-2xl font-bold text-green-700">{compareResult.by_type.addition || 0}</p>
              </div>
              <div className="rounded-xl p-3 bg-red-50 text-center">
                <p className="text-xs text-gray-500 mb-1">Удалений</p>
                <p className="text-2xl font-bold text-red-700">{compareResult.by_type.deletion || 0}</p>
              </div>
              <div className="rounded-xl p-3 bg-blue-50 text-center">
                <p className="text-xs text-gray-500 mb-1">Изменений</p>
                <p className="text-2xl font-bold text-blue-700">{compareResult.by_type.modification || 0}</p>
              </div>
            </div>

            {/* Assessment badge */}
            {compareResult.overall_assessment && (
              <div className="mb-4 flex items-center gap-2">
                <span className="text-sm text-gray-600">Оценка:</span>
                <Badge
                  variant={assessmentBadge[compareResult.overall_assessment]?.variant || 'info'}
                  size="sm"
                >
                  {assessmentBadge[compareResult.overall_assessment]?.label || compareResult.overall_assessment}
                </Badge>
              </div>
            )}

            {/* Executive summary */}
            {compareResult.executive_summary && (
              <div className="bg-amber-50 border border-amber-200 rounded-lg p-3 mb-4">
                <p className="text-sm text-amber-800">{compareResult.executive_summary}</p>
              </div>
            )}

            {/* Filters */}
            <div className="flex flex-wrap items-center gap-3 mb-4">
              <div>
                <label className="text-xs text-gray-500 mr-1">Тип:</label>
                <select
                  value={filterType}
                  onChange={(e) => setFilterType(e.target.value)}
                  className="px-2 py-1 border border-gray-200 rounded text-xs focus:outline-none focus:ring-2 focus:ring-primary-500"
                >
                  <option value="all">Все</option>
                  {Object.entries(changeTypeLabels).map(([val, info]) => (
                    <option key={val} value={val}>{info.label}</option>
                  ))}
                </select>
              </div>
              <div>
                <label className="text-xs text-gray-500 mr-1">Категория:</label>
                <select
                  value={filterCategory}
                  onChange={(e) => setFilterCategory(e.target.value)}
                  className="px-2 py-1 border border-gray-200 rounded text-xs focus:outline-none focus:ring-2 focus:ring-primary-500"
                >
                  <option value="all">Все</option>
                  {Object.entries(categoryLabels).map(([val, label]) => (
                    <option key={val} value={val}>{label}</option>
                  ))}
                </select>
              </div>
              <span className="text-xs text-gray-400">
                Показано: {filteredChanges.length} из {compareResult.total_changes}
              </span>
            </div>

            {/* Changes list */}
            <div className="space-y-3 max-h-[600px] overflow-y-auto">
              {filteredChanges.map((ch, idx) => {
                const typeInfo = changeTypeLabels[ch.change_type] || { label: ch.change_type, color: 'text-gray-700 bg-gray-100' }
                return (
                  <div key={idx} className="border border-gray-200 rounded-lg p-3">
                    <div className="flex items-center gap-2 mb-2 flex-wrap">
                      <span className={`px-2 py-0.5 rounded text-xs font-medium ${typeInfo.color}`}>
                        {typeInfo.label}
                      </span>
                      <span className="text-xs text-gray-500">
                        {categoryLabels[ch.change_category] || ch.change_category}
                      </span>
                      {ch.section_name && (
                        <span className="text-xs text-gray-400">{ch.section_name}</span>
                      )}
                      {ch.clause_number && (
                        <span className="text-xs text-gray-400 font-mono">п. {ch.clause_number}</span>
                      )}
                    </div>
                    <div className="space-y-1">
                      {ch.old_content && (
                        <div className="bg-red-50 border border-red-100 rounded p-2">
                          <span className="text-xs font-semibold text-red-600 mr-1">-</span>
                          <span className="text-sm text-red-800 break-words">{ch.old_content}</span>
                        </div>
                      )}
                      {ch.new_content && (
                        <div className="bg-green-50 border border-green-100 rounded p-2">
                          <span className="text-xs font-semibold text-green-600 mr-1">+</span>
                          <span className="text-sm text-green-800 break-words">{ch.new_content}</span>
                        </div>
                      )}
                    </div>
                  </div>
                )
              })}
              {filteredChanges.length === 0 && compareResult.total_changes > 0 && (
                <div className="text-center py-4 text-gray-400 text-sm">
                  Нет изменений, соответствующих фильтру
                </div>
              )}
              {compareResult.total_changes === 0 && (
                <div className="text-center py-4 text-gray-500 text-sm">
                  Версии идентичны — изменений не найдено
                </div>
              )}
            </div>
          </div>
        )}
      </Card>
    </motion.div>
  )
}


// ==================== Digital Verification Section ====================

function DigitalVerificationSection({ contractId }: { contractId: string }) {
  const [verifyResult, setVerifyResult] = useState<VerificationResult | null>(null)
  const [verifying, setVerifying] = useState(false)

  const { data: digitalData, isLoading: loadingVersions, refetch } = useQuery({
    queryKey: ['digital-versions', contractId],
    queryFn: () => api.getDigitalVersions(contractId),
  })

  const { data: chainData } = useQuery({
    queryKey: ['digital-chain', contractId],
    queryFn: () => api.getHashChain(contractId),
    enabled: (digitalData?.total ?? 0) > 0,
  })

  const digitalizeMutation = useMutation({
    mutationFn: () => api.digitalizeContract(contractId),
    onSuccess: () => {
      toast.success('Цифровая версия создана')
      refetch()
    },
    onError: (err: any) => {
      toast.error(err?.response?.data?.detail || 'Ошибка цифровизации')
    },
  })

  const handleVerify = async (digitalId: string) => {
    setVerifying(true)
    setVerifyResult(null)
    try {
      const result = await api.verifyDigital(contractId, digitalId)
      setVerifyResult(result)
      if (result.valid) {
        toast.success('Целостность подтверждена')
      } else {
        toast.error('Целостность нарушена!')
      }
    } catch (err: any) {
      toast.error(err?.response?.data?.detail || 'Ошибка верификации')
    } finally {
      setVerifying(false)
    }
  }

  const versions: DigitalContract[] = digitalData?.versions || []
  const activeVersion = versions.find((v) => v.status === 'active')
  const chain = chainData?.chain || []

  return (
    <motion.div
      initial={{ opacity: 0, y: 20 }}
      animate={{ opacity: 1, y: 0 }}
      transition={{ delay: 0.35 }}
      className="mb-8"
    >
      <Card>
        <div className="flex items-center justify-between mb-4">
          <h2 className="text-xl font-bold text-gray-900">Цифровая верификация</h2>
          <div className="flex items-center gap-3">
            {activeVersion ? (
              <Badge variant="success" size="sm">Цифровая версия v{activeVersion.version}</Badge>
            ) : (
              <Badge variant="default" size="sm">Не цифровизирован</Badge>
            )}
            <Button
              variant="outline"
              size="sm"
              loading={digitalizeMutation.isPending}
              onClick={() => digitalizeMutation.mutate()}
            >
              {activeVersion ? 'Новая версия' : 'Цифровизировать'}
            </Button>
          </div>
        </div>

        {/* Verification result */}
        {verifyResult && (
          <div className={`rounded-lg p-4 mb-4 border ${verifyResult.valid ? 'bg-green-50 border-green-200' : 'bg-red-50 border-red-200'}`}>
            <div className="flex items-center gap-2 mb-2">
              <span className="text-lg">{verifyResult.valid ? '\u2705' : '\u274C'}</span>
              <span className={`font-semibold ${verifyResult.valid ? 'text-green-800' : 'text-red-800'}`}>
                {verifyResult.valid ? 'Целостность подтверждена' : 'Целостность нарушена'}
              </span>
            </div>
            <div className="grid grid-cols-1 sm:grid-cols-3 gap-2 text-sm">
              <div className="flex items-center gap-1">
                <span>{verifyResult.signature_valid ? '\u2705' : '\u274C'}</span>
                <span className="text-gray-700">HMAC-подпись</span>
              </div>
              <div className="flex items-center gap-1">
                <span>{verifyResult.content_hash_match === null ? '\u2754' : verifyResult.content_hash_match ? '\u2705' : '\u274C'}</span>
                <span className="text-gray-700">Хеш содержимого</span>
              </div>
              <div className="flex items-center gap-1">
                <span>{verifyResult.chain_valid ? '\u2705' : '\u274C'}</span>
                <span className="text-gray-700">Цепочка версий</span>
              </div>
            </div>
          </div>
        )}

        {/* Hash chain timeline */}
        {chain.length > 0 && (
          <div className="mt-4">
            <h3 className="text-sm font-semibold text-gray-600 uppercase tracking-wide mb-3">
              Цепочка версий ({chain.length})
            </h3>
            <div className="space-y-3">
              {chain.map((item: any, idx: number) => (
                <div key={item.id} className="flex items-start gap-3">
                  {/* Timeline connector */}
                  <div className="flex flex-col items-center">
                    <div className={`w-8 h-8 rounded-full flex items-center justify-center text-sm font-bold border-2 ${
                      item.status === 'active'
                        ? 'bg-green-100 border-green-400 text-green-700'
                        : item.status === 'revoked'
                          ? 'bg-red-100 border-red-400 text-red-700'
                          : 'bg-gray-100 border-gray-300 text-gray-500'
                    }`}>
                      {item.version}
                    </div>
                    {idx < chain.length - 1 && (
                      <div className="w-0.5 h-6 bg-gray-300 mt-1" />
                    )}
                  </div>

                  {/* Version info */}
                  <div className="flex-1 min-w-0">
                    <div className="flex items-center gap-2 flex-wrap">
                      <span className="text-sm font-medium text-gray-900">Версия {item.version}</span>
                      <Badge
                        variant={item.status === 'active' ? 'success' : item.status === 'revoked' ? 'danger' : 'default'}
                        size="sm"
                      >
                        {item.status === 'active' ? 'Активна' : item.status === 'revoked' ? 'Отозвана' : 'Заменена'}
                      </Badge>
                      {item.status === 'active' && (
                        <button
                          onClick={() => handleVerify(item.id)}
                          disabled={verifying}
                          className="text-xs text-primary-600 hover:text-primary-800 font-medium disabled:opacity-50"
                        >
                          {verifying ? 'Проверка...' : 'Верифицировать'}
                        </button>
                      )}
                    </div>
                    <div className="text-xs text-gray-500 mt-0.5 font-mono truncate">
                      SHA-256: {item.content_hash}
                    </div>
                    {item.created_at && (
                      <div className="text-xs text-gray-400 mt-0.5">
                        {new Date(item.created_at).toLocaleString('ru-RU')}
                      </div>
                    )}
                  </div>
                </div>
              ))}
            </div>
          </div>
        )}

        {/* Empty state */}
        {!loadingVersions && versions.length === 0 && (
          <div className="text-center py-6 text-gray-500">
            <div className="text-3xl mb-2">{'\uD83D\uDD10'}</div>
            <p className="text-sm">Нет цифровых версий. Нажмите «Цифровизировать» для создания.</p>
          </div>
        )}

        {loadingVersions && (
          <div className="text-center py-4 text-gray-400 text-sm">Загрузка...</div>
        )}
      </Card>
    </motion.div>
  )
}
