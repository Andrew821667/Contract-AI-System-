# Contract AI System — ЧИТАЙ ПЕРВЫМ!

**Последнее обновление:** 2026-12-25
**Статус:** углублённый аудит; исправления локально, production не изменён.
**Ветка:** test/contract-local-regression-20261225


## 2026-12-25 — углублённая проверка перед демонстрацией (отдельная ветка)

- Production по-прежнему `7c776ab`; текущие изменения только локально. Публичный `/health` healthy, `/` и `/demo` HTTP 200; закрытые API без авторизации HTTP 401. Демо-токены не создавались.
- Воспроизведены и исправлены непрозрачные ограничения: внутренний предел 50 разделов и 2000 символов в извлечении, 500 символов в пакетном промпте; таблицы/спецификации теперь включаются построчно с заголовками и XPath. Лимит размера пакета учитывается по фактическому тексту. Длинный одиночный раздел разбивается с перекрытием текста, результаты объединяются по исходному пункту. Непроверенный фрагмент завершает анализ явной ошибкой, а не скрытой потерей текста.
- Ответы модели связываются с исходным номером, ID, заголовком и XPath, а не с порядком ответа/выдуманным XPath. Пропущенные, дублирующиеся или некорректные ответы не выдаются за законченный анализ, для всех провайдеров.
- Исправлены фильтры: реальные истёкшие сроки не игнорируются по ключевым словам; ложная будущая дата отбрасывается только при явной более ранней дате; строки подписи не превращаются в обязательные поля, банковские реквизиты остаются.
- Фактическая проверка локальной Qwen 3.6 через DocumentParser → ClauseExtractor → RiskAnalyzer → LLMGateway: до исправления потерян риск бессрочного удержания оплаты, после исправления выявлены оба целевых риска (удержание и штраф 100%/день), источники /clauses/clause[2] и [3], 28,7 с, 1460/1526 токенов. Отдельный DOCX со спецификацией: найдены неопределённый срок платежа и безлимитная ответственность, XPath /tables/table[1]/row[2], 28,3 с, 1284/1497 токенов. Только вымышленные документы.
- Единственная разрешённая контрольная попытка DeepSeek Flash на том же синтетическом договоре: HTTP 401, сохранённый локальный ключ отклонён, модель не вернула результат, повтор не выполнялся. Production-ключ не проверялся.
- Исходный офлайн-прогон 816 тестов: 696 passed, 4 skipped, 11 failed, 105 errors. Выявлена несовместимость тестового Starlette 0.36.3 / httpx 0.28.1; временная изолированная установка httpx 0.27.2 из локального кэша, без изменения рабочего окружения. Исправлен тестовый SessionLocal нового threadpool login, протекающие mock-ключи, устаревшие ожидания тарифов, event loop и экспорт JSON/CSV. 175 повторных целевых тестов (анализ, авторизация, договоры, платежи, шаблоны, квоты) прошли. Полный прогон 828 тестов: 822 passed, 4 skipped, 2 failed на устаревшей фикстуре WebSocket (сырой токен вместо хеша). Фикстура заменена реальным login, повтор 4/4. Дополнительно 34 теста полноты, локальной LLM, рекомендаций и WS после разбиения длинных разделов прошли. Сеть заблокирована.
- Андрей одобрил пять следующего этапа: карта действующих условий, обязательства/сроки, экономический калькулятор, матрица переговоров, доказательность анализа. Разработки ведутся отдельно; не объединять до проверки изоляции данных, тестов и совместимости.

---

## 2026-12-25 — «Что действует сейчас?» (MVP, локальная ветка)

- [x] Добавлена отдельная owner/org-scoped карта условий по основному договору и связанным документам; исходные файлы перечитываются без подмены усечённым `parsed_text`. Не читает скрытые/удалённые договоры, не делает запросов к LLM и не сохраняет сценарии или изменения в БД.
- [x] Юрист явно подтверждает применимость и дату начала действия на выбранную дату. Текстовое заявление о подписи только подсказка, а не проверка подписи. Проект, неизвестный статус, будущий документ и исключённый документ различаются.
- [x] Для явной замены/исключения пронумерованного пункта допсоглашением показаны текущий источник, заменённые редакции, исключения и конфликт изменений с одной датой. Каждая редакция содержит извлечённую цитату и XPath. Спецификации, таблицы, условные/вложенные изменения, расторжение и неоднозначные связи не превращаются в универсальную замену; требуют ручной проверки.
- [x] Доступ через карточку договора → «Связанные документы и стороны» → «Что действует сейчас?», сессионные подтверждения, пересчёт и источники. 11 backend тестов без сети/облачной LLM, один Playwright сценарий с моками реальных API и TypeScript type-check. На документах 14/30/45 дней фактически: п. 4.2 — 30 дней, источник подписанного по сценарию допсоглашения; 14 заменено, 45 проект; обязательство уведомить за два рабочих дня сохранено.
- [ ] Интеграция с остальными ветками и проверка целой системы; production не изменён. Дальнейшее развитие: сохранение подтверждений с журналом и ревизией источника, расширение семантического сопоставления и сроков/областей действия, привязка к страницам исходника. MVP не устанавливает подлинность/приоритет подписей и не обещает полноту автоматического юридического вывода.

## ТЕКУЩАЯ ЗАДАЧА — ДАТЫ ПОДПИСИ И ЛОКАЛЬНАЯ LLM (2026-12-24)

**Статус:** исправлено и проверено локально в ветке `fix/contract-date-local-llm-20261224` на базе актуального `origin/main` (b5c9e14). Production пока не изменён.

- [x] Парсер отделяет явно указанную `document_date` от `declared_signature_date` (заявление в тексте). Не синтезирует `signature_date` из первой найденной даты и не выводит дату подписи для неподписанного проекта. Устаревший XML-кэш не переиспользуется (`xml_cache:v2`). Уже сохранённые в БД XML не мигрировали.
- [x] Ollama через штатный шлюз запрашивает `reasoning_effort=none`; пустой либо оборванный ответ сообщает об ошибке, не выдаётся как успешный. Политика облачных провайдеров не изменена.
- [x] 71 офлайн-тест: парсер, локальная LLM, обработка обрыва, политика моделей, сравнение редакций, безопасность XML и запрет платных вызовов.
- [x] Повтор на трёх вымышленных DOCX (14/30/45 дней) через штатный `DocumentParser` и `LLMGateway`, Ollama `qwen3.6-main:q2xl`, лимит 2500: 16 секунд, finish_reason=stop, 749 выходных токенов, верные действующее обязательство и источники, неподписанный проект не принят за действующее соглашение; ответственный покупатель, ФИО не выдумано. DeepSeek и внешние модели не использованы.
- [ ] Публикация и проверка на сервере после согласования.

---

## ПРЕДЫДУЩАЯ ЗАДАЧА — СОГЛАСИЕ ТОЛЬКО ЯВНЫМ ДЕЙСТВИЕМ

**Цель:** стартовая форма входа не должна отмечать согласие за пользователя, даже если прежнее принятие сохранено в браузере.

- [x] Убрать восстановление галочки из `localStorage` на главной странице.
- [x] Сделать checkbox нативно обязательным.
- [x] Добавить регрессионный e2e-тест с заранее заполненным `localStorage`.
- [x] Проверить type-check, production build и браузерный сценарий.
- [x] Адресно развернуть frontend и проверить production.

### 2026-09-22 — согласие на главной начинается с пустой галочки
- Сохранённое ранее согласие остаётся в профиле и используется там, где это необходимо, но больше не подставляется в форму нового входа.
- Каждая новая загрузка стартовой страницы требует самостоятельного действия пользователя.
- TypeScript-проверка, production-сборка и Playwright-сценарий с заранее заполненным `localStorage` прошли успешно.
- Frontend-контейнер `contract-ai-frontend:0d8dff1` развернут без перезапуска backend; в production подтверждены HTTP 200, пустая галочка, атрибут `required` и отсутствие ошибок страницы.

---

## ПРЕДЫДУЩАЯ ЗАДАЧА — ДЕМО НА DEEPSEEK V4.1 FLASH

**Цель:** перед выдачей демо-доступа по заявке обновить ключ DeepSeek, сделать V4.1 Flash моделью по умолчанию, честно сказать клиенту, что демо идёт на облегчённой модели, и прогнать весь сценарий демо на production.

- [x] Ключ DeepSeek заменён в production `.env` (скрытый ввод), права файла ужесточены до 600, backend перезапущен; список моделей по ключу: `deepseek-flash`, `deepseek-v4-pro`.
- [x] Реестр моделей: Flash = `deepseek-flash` (V4.1, с 10.09.2026); `deepseek-v4-flash` и `-vision-exp` — псевдонимы; публичные названия в одном месте; цены Flash по прайсу сентября ($0.30 / $1.20 за 1M).
- [x] Миграция `026_deepseek_v41_flash`: сохранённые маршруты и политики переименованы на `deepseek-flash`.
- [x] Примечание клиенту «демо на облегчённой модели, по подписке — самые мощные»: страница демо (заявка и активация), приветствие демо-пользователя, счётчик лимитов, тарифы.
- [x] Скрипт `scripts/deploy_prod_macmini.sh`: код → миграции → backend → образ фронта → единственный контейнер на 3103 → проверка снаружи.
- [x] Опубликовать PR, дождаться CI, выкатить на production скриптом (#76 → #79).
- [x] Сквозной прогон демо в браузере по тестовой ссылке: активация → загрузка договора → анализ → результат → лимиты → примечание. Найдено и исправлено по ходу: выбор стороны анализа (409 терял `code/parties`, #77), лишняя модалка смены пароля у демо (#77), пустые правки/аннотации из-за обрыва ответа по `max_tokens` (#78), AI-панель без текста договора (#79 — не тот слой, #80 — сам маршрут).
- [x] Выдать доступ по реальной заявке: заявка от 16.09 одобрена серверным скриптом с логикой approve-эндпоинта; лимиты 3 договора / 15 AI-запросов / 72 ч; ссылка привязана к email заявителя и передана владельцу.

### 2026-09-16 — найдено на production до изменений
- Публичный домен обслуживал rollback-контейнер `d03f963` (11.08): после перезагрузки хоста 14.09 он занял порт 3103, а актуальная сборка `bab7af0` поднялась без порта. Backend был актуальным.
- В production `.env` стояло `DEEPSEEK_MODEL=deepseek-v3` (нормализовалось на лету), файл был читаем всем пользователям хоста.
- Демо и до изменений шло только через Flash: анализ жёстко использует `llm_quick_model`, глубокий анализ (Pro) демо-роли недоступен, задачи AI-панели не доходят до порога expert.
- Маршрут AI-панели `POST /api/v2/ai/sessions/{id}/messages` не использует `AICollaboratorService`: он вызывает LLM напрямую и собирал контекст из `meta_info.full_text`, которого никто не пишет. Теперь контекст документа для него строит тот же `AIContextBuilderService` и общий блок `render_document_context` (#80).
- После #78 на production: 20 рисков, 17 рекомендаций, 22 правки, 22 аннотации по тестовому договору (до этого правки и аннотации были 0).

---

## ПРЕДЫДУЩАЯ ЗАДАЧА — DEEPSEEK FLASH ПО УМОЛЧАНИЮ

**Цель:** вернуть экономичную двухуровневую схему: Flash обслуживает обычную работу без thinking, Pro включается только для глубоких и экспертных задач.

- [x] Добавить единый реестр актуальных моделей и цен.
- [x] Явно отключить thinking для Flash и включить high-effort thinking для Pro.
- [x] Перевести gateway, прямые клиенты, RAG и ассистента на единую политику.
- [x] Оставить Pro только на `expert`, высокой сложности и `analyze_deep`.
- [x] Нормализовать старые значения из окружения, Redis и БД без ручной миграции.
- [x] Обновить админку, frontend-селекторы и тестовые сценарии.
- [x] Добавить изолированные тесты без live LLM API-вызовов: 11 passed.
- [x] Опубликовать и проверить production без тестового расходования LLM-токенов.

### 2026-08-25 — повторный полный аудит
- [x] Проверены tracked-код, скрипты, тесты, документация, compose/CI, Redis override и запущенные процессы.
- [x] Удалены два опасных live-теста; RAG eval и остальные live-тесты требуют явного подтверждения платного запуска.
- [x] Прямые OpenAI-compatible клиенты централизованно выбирают DeepSeek endpoint для Flash/Pro.
- [x] Неявный gateway всегда начинает с DeepSeek Flash, даже если в старом окружении остался default OpenAI.
- [x] Порог автоматического перехода на Pro выровнен до `0.8`; сам факт скана больше не включает Pro.
- [x] Добавлена миграция `025_deepseek_v4_routing` для `system_config` и LLM-политик.
- [x] Обновлены production-пример, Docker Compose, CI, документация и публичное название моделей.
- [x] Офлайн-проверки: 19 passed, блокировка live eval сработала, frontend type-check/build прошли.
- [x] Опубликовать повторный аудит и применить миграцию в production.

### 2026-08-25 — повторный аудит опубликован
- Коммиты `4bea4de`, `cab2073` и `bab7af0` применены в `/Users/legalai/projects/Contract-AI-System-`.
- Миграция `025_deepseek_v4_routing` применена к production SQLite; отсутствие неиспользуемой legacy-таблицы `system_config` обрабатывается штатно.
- Production Python 3.11: 19 офлайн-тестов passed; LLM-ключи в тестовых процессах были пустыми, live API-вызовов не было.
- Публичный frontend пересобран как `contract-ai-frontend:bab7af0` и занимает единственный активный маршрут `127.0.0.1:3103`.
- `verify_deploy.sh` подтвердил публичный BUILD_ID и API proxy; `/`, `/health`, backend и frontend возвращают HTTP 200.
- Старый frontend остановлен и сохранён только как rollback-контейнер; временный canary и неработающий дубль удалены.

### 2026-08-25 — production
- Коммит `a46b94b` опубликован и применён fast-forward в `/Users/legalai/projects/Contract-AI-System-`.
- Изолированные тесты в production Python 3.11: 11 passed; переменные LLM-ключей удалены из окружения тестового процесса.
- Backend и frontend пересобраны/перезапущены отдельно; локальный и публичный health, а также главная страница возвращают HTTP 200.
- Live-запросы к DeepSeek, OpenAI, Anthropic и другим LLM API для проверки не выполнялись.

### Обязательная LLM-политика
- Стандартная модель: `deepseek-flash` (DeepSeek V4.1 Flash; прежнее имя `deepseek-v4-flash` — псевдоним), всегда `thinking: disabled`.
- Думающая модель: `deepseek-v4-pro`, только explicit expert/deep routes, `thinking: enabled`, `reasoning_effort: high`.
- Старые `deepseek-chat`, `deepseek-v3`, `deepseek-v3.2` в стандартном поле становятся Flash; старые значения глубокого поля становятся Pro.
- Unit-тесты не должны обращаться к live LLM API. Все ключи LLM при таких проверках удаляются из окружения процесса.

---

## ПРЕДЫДУЩАЯ ЗАДАЧА — ДЕМО-ДОСТУП ТОЛЬКО ПО ЗАЯВКЕ

**Цель:** закрыть публичную регистрацию и выдавать ограниченный персональный демо-доступ только после ручного рассмотрения заявки.

**Границы:** только standalone Contract AI; LawTable и другие сервисы AI Verdict не затрагивать.

- [x] Закрыть legacy endpoint публичной регистрации и перенаправить `/register` на `/demo`.
- [x] Добавить заявку с контактом, задачей, согласием, honeypot и дедупликацией.
- [x] Добавить Telegram-уведомление без потери заявки при сбое уведомления.
- [x] Добавить список, одобрение и отклонение заявок в React-админке.
- [x] Привязать одноразовую ссылку к email и production-домену.
- [x] Применить лимиты приглашения ко всему демо, без ежемесячного сброса.
- [x] Сохранить версионное согласие при входе, активации демо и загрузке документов.
- [x] Обновить публичные тексты, SEO, условия и политику конфиденциальности.
- [x] Удалить старую отдельную админку, её контейнер, маршруты, зависимости и документацию.
- [x] Проверить API-тесты, type-check, production build и desktop/mobile.
- [x] Сверить параллельные изменения пользователя, опубликовать PR и проверить production.

### 2026-07-16 — персональное демо по заявке
- Добавлена миграция `024_demo_access_requests` и модель заявок.
- Публичная заявка не создаёт пользователя; аккаунт появляется только при активации одобренной ссылки.
- Демо-ссылка ограничена email, сроком, количеством договоров и общим количеством AI-запросов.
- Отдельная Python-админка удалена вместе с compose-сервисом, proxy-маршрутами, launchd, зависимостью и устаревшими руководствами; `/admin` обслуживается Next.js.
- Параллельная production-правка согласий объединена с закрытой регистрацией: согласие записывается версионно, а загрузка без него блокируется.
- Проверки: 98 API/auth/quota/upload/consent тестов, auth/admin script, TypeScript, production build, compose config, Alembic head, desktop/mobile screenshots.
- PR #52 опубликован в production; backend, публичный и нативный frontend проверены, прежний маршрут возвращает 404, старые frontend-контейнеры и образы удалены.

---

## ПРЕДЫДУЩАЯ ЗАДАЧА — HERO-ФОН СТАРТОВОЙ СТРАНИЦЫ

### 2026-07-16 — тематический hero Contract AI
- Добавлен локальный оптимизированный фон с договором и визуализацией AI-проверки.
- Фон подключён только к hero главной страницы; остальные auth-страницы не изменены.
- Desktop и mobile проверены в браузере: переполнения и ошибок консоли нет.

---

## ПРЕДЫДУЩАЯ ЗАДАЧА — КОНТРАСТ ТЕМ CONTRACT AI

**Цель:** сохранить светлую палитру AI Verdict и сделать стальную тему визуально самостоятельной между light и dark.

**Границы:** не менять аутентификацию, договорную логику, SEO-разметку, тарифные расчёты и API.

- [x] Зафиксированы точные light-ops токены AI Verdict: `#dfe6ef`, `#d1d9e6`, `#111827`, `#d97706`.
- [x] Убраны бежевый фон и декоративная сетка.
- [x] Подключён hero-фон AI Verdict с тем же светлым градиентным наложением.
- [x] Оболочка кабинета переведена на белые поверхности, slate-границы и графитовый текст.
- [x] Проверить type-check, сборку, тесты и ключевые экраны локально.
- [x] Найдена причина совпадения тем: класс `steel` не имел CSS-правил.
- [x] Steel подключён к dark-вариантам компонентов и получил собственную slate-шкалу.
- [x] Сравнить light, steel и dark в браузере.
- [x] Опубликовать PR, дождаться CI и проверить production.
- [x] Подпись и пиктограмма переключателя показывают текущую тему.
- [x] Действие кнопки описывает следующую тему через `aria-label` и `title`.
- [x] Опубликовать исправление подписей и проверить production.
- [x] Удалить устаревший пункт отдельной админки из sidebar.
- [x] Переименовать `/admin` из «Управление» в «Админ-панель».
- [ ] Опубликовать исправление ссылки и проверить production.

### 2026-07-15 — точная палитра основного сайта
- Тёплая beige-схема отклонена как не соответствующая основному сайту.
- Принята холодная light-ops схема AI Verdict с фотографическим hero-фоном и янтарными CTA.

### 2026-07-15 — самостоятельная стальная тема
- Steel использует тёмные варианты компонентов, но более светлые графитно-стальные поверхности.
- Cyan удалён из декоративных акцентов dark; amber остаётся единым фирменным акцентом.

### 2026-07-15 — корректные названия тем
- Название и пиктограмма теперь отражают текущую тему, а не следующую в цикле.
- Логотип в steel использует светлый вариант и сохраняет контраст.

### 2026-07-15 — полноценная админ-панель
- Sidebar ведёт на единственную React-админку `/admin`.
- Дублирующий legacy-пункт удалён; права `canManageUsers` сохранены.

---

## ЧТО МЫ СТРОИМ

### Миссия
**AI-collaborative contract operating system** — система, в которой AI является центральным коллаборатором в работе с договорами, а не пассивным чат-виджетом рядом с документом.

### Архитектурная формула
```
Contract-AI-System = hierarchical LLM cascade
                   + AI collaborator layer
                   + agent orchestrator layer
                   + specialized agents
                   + controlled tool ecosystem
                   + user/org-aware policy system
                   + standalone/branch-ready contract domain
```

### Ключевые принципы (НАРУШАТЬ НЕЛЬЗЯ)
1. **AI-first** — AI встроен в КАЖДЫЙ этап lifecycle документа, не прикручен сбоку
2. **Policy-first execution** — ни один AI action, tool call или orchestration step не выполняется без permission/policy/audit
3. **Tool-first execution** — оркестратор действует ТОЛЬКО через зарегистрированные tools и agents, никогда напрямую
4. **User/org-aware** — AI ведёт себя по-разному в зависимости от пользователя, роли, организации
5. **Deterministic orchestration** — планы детерминированные (Lobster-паттерн), LLM только для creative work
6. **Branch-ready** — standalone + embedded branch mode с самого начала
7. **Каскадная LLM** — orchestration/agent (DeepSeek Flash) → expert/deep (DeepSeek Pro) → tool (deterministic)

---

## 14 АРХИТЕКТУРНЫХ СЛОЁВ

| # | Слой | Бэкенд | Фронтенд | Готовность |
|---|------|--------|----------|------------|
| 1 | **Identity / Organization** | ✅ Модели, API, OrganizationContext | ✅ Admin panel (orgs, members, roles) | 🟢 90% |
| 2 | **Policy** | ✅ MultiLevelPolicyResolver, CRUD API | ✅ Policy governance в admin | 🟢 95% |
| 3 | **LLM Routing** | ✅ CascadeManager, FallbackHandler, RoutingPolicy | ✅ LLM model settings в admin | 🟢 95% |
| 4 | **AI Collaboration** | ✅ Sessions, context, actions, lifecycle | ✅ AI Panel (Chat + Plan + Actions + QuickActions) | 🟢 95% |
| 5 | **Agent Orchestration** | ✅ Runs, plans, steps, checkpoints | ✅ Goal Box + Execution Plan + PlanStepItem | 🟢 95% |
| 6 | **Specialized Agents** | ✅ Registry, 7 агентов, delegation | ✅ Agent registry в admin | 🟢 90% |
| 7 | **Tool Registry / Execution** | ✅ 16 tool-адаптеров, invocation pipeline | ✅ Tool registry в admin | 🟢 95% |
| 8 | **Workflow** | ✅ Engine, definitions, tasks, SLA, AI-triggered routing | ✅ Timeline + TaskCards + 3-tab page | 🟢 95% |
| 9 | **Collaboration** | ✅ Comments, threads, mentions, anchors | ✅ CommentThread + useComments | 🟢 90% |
| 10 | **Template Governance** | ✅ Versioning, clause policy | ✅ Templates tab + clause policies в admin | 🟢 90% |
| 11 | **Contract Domain** | ✅ Documents, versions, findings, risk | ✅ Contracts CRUD, analysis, upload | 🟢 95% |
| 12 | **Integration** | ✅ Events, webhooks, dispatching | ✅ Webhooks CRUD + Event viewer + Delivery history в admin | 🟢 90% |
| 13 | **Audit / Compliance** | ✅ AI audit, security events, integrity | ✅ Audit logs в системе | 🟢 90% |
| 14 | **Frontend Workspace** | — | ✅ AI Panel, Negotiation, Workflow, Admin | 🟢 95% |

---

## ЗАВЕРШЁННЫЕ ФАЗЫ

### Phase 0-8: Architecture + Core Backend + Core Frontend ✅
**Завершено:** 2026-03-16

- `src/core/` — 13 подмодулей, 37 SQLAlchemy таблиц, 34 API v2 эндпоинта
- 8 Protocol-интерфейсов, 16 tool-адаптеров, 7 агентов
- CoreServices DI bootstrap
- 74 core-тестов

### Phase 9: Negotiation & Version Intelligence ✅
**Завершено:** 2026-03-17

- NegotiationService, VersionIntelligenceService
- API v2: 5 negotiation + 4 version intelligence endpoints
- **Frontend:** NegotiationWizard (4 steps), ObjectionCard, PositionView

### Phase 10: Integration Core + Event Model ✅
**Завершено:** 2026-03-17

- 20 domain event types, EventDispatcher, WebhookService
- API v2: 7 integration endpoints
- **Frontend:** НЕ реализован (Integration Settings UI) — единственный пробел

### Phase 11: LLM Cascade Hardening ✅
**Завершено:** 2026-03-17

- CascadeManager, FallbackHandler, LLMRoutingPolicy
- Circuit breaker (3 failures/5min), 4 fallback modes

### Phase 12: Branch Mode + Enterprise Hardening ✅
**Завершено:** 2026-03-17

- BranchModeService, RBACService, TenantIsolationService, IntegrityService

### Frontend: Full Workspace ✅
**Завершено:** 2026-03-23

| Компонент | Файлы | Статус |
|-----------|-------|--------|
| AI Panel (Chat + Plan) | `components/ai/AIPanel.tsx`, `ChatMessage.tsx`, `AIActionCard.tsx`, `ChatInput.tsx`, `QuickActions.tsx` | ✅ |
| Execution Plan + Goal Box | `components/ai/ExecutionPlan.tsx`, `PlanStepItem.tsx` | ✅ |
| Document Sidebar | `components/ai/DocumentSidebar.tsx` | ✅ |
| AI Workspace Page | `app/ai/page.tsx` | ✅ |
| Workflow Timeline | `components/workflow/WorkflowTimeline.tsx`, `TaskCard.tsx` | ✅ |
| Workflow Page (3 tabs) | `app/workflow/page.tsx` | ✅ |
| Negotiation Wizard | `components/negotiations/NegotiationWizard.tsx`, `ObjectionCard.tsx`, `PositionView.tsx` | ✅ |
| Comments/Threads | `components/negotiations/CommentThread.tsx` | ✅ |
| Org Admin Panel | `app/admin/page.tsx` (6 tabs: LLM, Orgs, Policies, Tools, Agents, Templates) | ✅ |

### Security Hardening ✅
**Завершено:** 2026-03-28

- 2 архитектурных аудита + 4-агентный security/load audit
- Atomic SQL UPDATE для login attempts
- Pessimistic locking для demo tokens
- Token theft detection в refresh_session
- Password reset хранит только SHA-256 hash
- Promise deduplication для concurrent API refresh
- Exponential backoff для WebSocket reconnection
- Убраны ID из 404 ошибок (anti-enumeration)
- PostgreSQL-only (SQLite только для тестов)
- 89 тестов для auth/admin/upload validation

### CI/CD ✅
- `.github/workflows/ci.yml` — 3 jobs: backend (lint+test), frontend (lint+build), docker

---

## ROADMAP — АКТИВНЫЙ ПЛАН РАЗВИТИЯ

### Этап 0 — Мерж AI_first → main ✅
- [x] Fast-forward мерж (61 коммит, 0 конфликтов)
- [x] Все дальнейшие изменения — только в main

### Этап 1 — "Условия компании" (Company Policies) ✅
**Цель:** Пользователь задаёт стандартные условия своей компании. При анализе договора система сравнивает пункты с этими стандартами и предлагает корректировки.

- [x] Новая таблица `company_conditions` + миграция Alembic (016)
  - user_id, category, title, description, condition_text, priority, is_active
- [x] CRUD API `/api/v1/conditions` (добавить/редактировать/удалить/список/категории)
- [x] Frontend: раздел "Условия" в sidebar вместо "Клаузулы"
- [x] Карточки условий с добавлением/редактированием/удалением
- [x] Категоризация: 11 категорий (финансовые, сроки, ответственность, расторжение, конфиденциальность и т.д.)

### Этап 2 — Интеграция условий в анализ ✅
**Цель:** Стандарты компании влияют на результаты анализа — персональный RAG-слой.

- [x] При анализе загружать активные условия пользователя из БД
- [x] Передавать в промпт RiskAnalyzer как "Стандарты компании"
- [x] Для каждого пункта договора — проверка соответствия стандартам (compliance_status)
- [x] Новый тип риска "compliance" — несоответствие стандартам компании
- [x] Генерация рекомендаций с привязкой к конкретному стандарту (related_condition)
- [x] Категория рекомендаций "company_standard" для стандартов компании

### Этап 3 — RAG и база знаний ✅
**Цель:** Загрузка и управление документами базы знаний (законы, судебная практика, шаблоны).

- [x] Загрузка: файл (TXT/MD/PDF/DOCX) или ручной ввод текста
- [x] При загрузке: тип → md с разметкой → чанки → векторизация в ChromaDB
- [x] UI для просмотра документов с превью, фильтрами по типу
- [x] Удаление документов (с диска + ChromaDB)
- [x] Статистика: кол-во документов, символов, чанков, статус ChromaDB
- [x] Подключён `enhanced_rag.py` — `add_company_knowledge()` для индексации

### Этап 4 — Автоиндексация и RAG-контекст ✅
**Цель:** Каждый проанализированный договор автоматически обогащает RAG.

- [x] После анализа — автоиндексация текста договора в ChromaDB через `EnhancedRAGSystem`
- [x] Fallback в `_get_rag_context`: если основной RAG пуст → поиск через EnhancedRAGSystem
- [x] RAG-контекст (contracts + company_kb + legal_docs) передаётся в анализ
- [ ] GraphRAGPipeline.ingest_xml() — отложено до появления графовых данных

### Этап 5 — Извлечённые клаузулы как внутренние данные ✅
**Цель:** Извлечённые пункты — внутренний инструмент, не для пользователя.

- [x] Убран раздел "Клаузулы" из пользовательского sidebar (заменён на "Условия" в Этапе 1)
- [x] Фильтрация по договору, типу клаузулы, уровню риска, тексту
- [x] Статистика: всего клаузул, договоров, распределение по типам
- [x] Просмотр анализа LLM, рисков, рекомендаций для каждой клаузулы

### Этап 6 — Полнотекстовый анализ договоров ✅
**Цель:** Отправлять ВЕСЬ текст договора в LLM, а не обрезанные клаузулы по 500 символов.

- [x] Убраны все обрезки текста: `clause_extractor.py` (3 места `[:2000]`), `risk_analyzer.py` (`[:500]`), `recommendation_generator.py` (`[:200]`)
- [x] Новый метод `analyze_full_text()` в `RiskAnalyzer` — полнотекстовый анализ всего договора
- [x] Двухпроходный анализ в `_identify_risks()`: Pass 1 (full-text) + Pass 2 (clause-level)
- [x] `_extract_plain_text()` — извлечение чистого текста из XML
- [x] Обновлён legacy метод: `xml[:5000]` → полный plain text
- [x] `llm_max_tokens`: 8000→16000, `llm_timeout`: 120→180, `llm_batch_size`: 15→10
- [x] Новая настройка `full_text_analysis: bool = True`

### Этап 7 — Bridge API (интеграция с Legal AI Platform) ✅
**Цель:** API для бесшовной интеграции с legal-ai-platform и Telegram-ботом.

- [x] `src/api/bridge/routes.py` — 6 эндпоинтов:
  - `GET /status` — режим работы (online/busy/offline), capabilities
  - `POST /analyze` — приём файла на анализ, создание пользователя, запуск анализа
  - `GET /progress/{job_id}` — прогресс анализа (percent, message)
  - `GET /result/{job_id}` — полные результаты (risks, recommendations, changes)
  - `GET /result/{job_id}/summary` — краткий markdown-отчёт для Telegram (до 4096 символов)
  - `GET /result/{job_id}/pdf` — PDF-отчёт
- [x] SSO-эндпоинт `POST /api/v1/auth/sso-token` — обмен platform-токена на JWT
- [x] Аутентификация через `X-Bridge-Secret` header (shared secret)
- [x] `BRIDGE_SECRET` в config/settings.py и docker-compose.yml
- [x] Роутер подключён в `src/main.py`

---

## ЗАВЕРШЁННЫЕ ЗАДАЧИ (2026-03-29)

### Исправления анализа договоров ✅
- Анализ вынесен в `run_in_executor` — API не блокируется во время LLM-вызовов
- CSRF: добавлена поддержка `*.ngrok-free.dev` для refresh token
- API `/contracts/{id}`: риски и рекомендации из нормализованных таблиц
- Все промпты risk_analyzer и recommendation_generator переведены на русский
- `llm_max_tokens` увеличен 4000 → 8000

---

## LEGACY — ЗАВЕРШЁННЫЕ ЗАДАЧИ

### 4. Ротация секретов 🔲
- `.env.docker` был в git — нужна ручная ротация ключей на сервере

---

## СТЕК

- **Backend:** FastAPI, SQLAlchemy, Pydantic v2, Python 3.11 (`python3`)
- **Frontend:** Next.js 14, React 18, TypeScript, Tailwind CSS, Zustand
- **DB:** PostgreSQL 16 + pgvector (dev & prod), SQLite only in tests
- **LLM:** DeepSeek (primary), Claude (expert), GPT-4o (fallback), + Perplexity, Yandex, Qwen
- **Auth:** JWT (HS256) + bcrypt + session management + token rotation
- **Infra:** Docker Compose (6 services), Nginx, Redis, GitHub Actions CI/CD
- **Tests:** 89 auth/admin/upload + 74 core + существующие = ~430+ тестов

---

## ЭКСПЛУАТАЦИЯ

### Docker (рекомендуется)
```bash
docker compose --env-file .env.docker up --build -d
# http://localhost:8090
```

### Локально (dev)
```bash
python3 -m uvicorn src.main:app --host 0.0.0.0 --port 8000  # Бэкенд
cd frontend && npm run dev                                     # Фронтенд (порт 3000)
```

### Учётные записи
| Email | Роль | Пароль |
|-------|------|--------|
| admin@contractai.ru | admin | Admin123! |
| lawyer@contractai.ru | lawyer | Lawyer123! |
| vip@contractai.ru | senior_lawyer | Vip12345! |
| demo@contractai.ru | demo | Demo1234! |

---

## ПРАВИЛА РАЗРАБОТКИ

1. **UI и коммуникация на русском языке**
2. **Python 3.11** — используй `python3`, НЕ `python`
3. **`get_current_user`** — только из `src/api/dependencies.py`, НЕ дублировать
4. **Policy-first** — любой AI action через policy check + audit
5. **Tool-first** — оркестратор не выполняет действия напрямую, только через tools/agents
6. **Новый код в `src/core/`** — не ломай существующий `src/services/`
7. **API v2 рядом с v1** — backward-compatible
8. **.env не в git**, SECRET_KEY обязателен
