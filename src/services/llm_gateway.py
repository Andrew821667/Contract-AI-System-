"""
LLM Gateway - Единая точка доступа ко всем LLM провайдерам
Поддержка: Claude, GPT-4, Perplexity, YandexGPT, DeepSeek, Qwen
"""
import json
import asyncio
import hashlib
from concurrent.futures import ThreadPoolExecutor
from typing import Dict, Any, Literal, Optional, Union
from tenacity import Retrying, stop_after_attempt, wait_exponential
from loguru import logger
from datetime import datetime, timezone
from config.settings import settings
from src.core.llm_models import (
    DEEPSEEK_FLASH_MODEL,
    DEEPSEEK_PRO_MODEL,
    ensure_deepseek_model,
    is_reasoning_model,
    normalize_model_name,
    openai_compatible_client_options,
    openai_compatible_model_options,
)
from ..utils.rate_limiter import get_global_rate_limiter, RateLimitExceeded

# Dedicated thread pool for LLM calls — keeps blocking LLM I/O off the event loop.
# 32 workers: each thread holds ~2-8 MB stack + one blocking HTTP connection.
# At 32 workers × 30s avg LLM latency = up to ~1 req/s sustained throughput.
# Scale up only if profiling shows queue buildup under real load.
_LLM_THREAD_POOL = ThreadPoolExecutor(max_workers=32, thread_name_prefix="llm")


class LLMOutputTruncated(ValueError):
    """Модель упёрлась в max_tokens и JSON оборвался на середине.

    Повторять тот же запрос бессмысленно — ответ оборвётся снова на том же
    месте; нужен больший лимит. Найдено в сквозном прогоне демо: список
    правок к договору не влезал в 4000 токенов, парсер падал на
    «Unterminated string», и клиент получал ноль правок без объяснений.
    """

    def __init__(self, max_tokens: int):
        super().__init__(f"LLM output truncated at max_tokens={max_tokens}")
        self.max_tokens = max_tokens


MAX_OUTPUT_TOKENS_CEILING = 32000


class LLMGateway:
    """Unified gateway for all LLM providers"""

    def __init__(self, provider: Optional[str] = None, model: Optional[str] = None):
        """
        =8F80;870F8O gateway

        Args:
            provider: 0720=85 ?@>20945@0 8;8 None 4;O 8A?>;L7>20=8O default
        """
        # The platform's implicit primary route is always DeepSeek. Other
        # providers remain available through explicit selection and fallbacks.
        if provider:
            self.provider = provider
        elif not model or normalize_model_name(model).startswith("deepseek-"):
            self.provider = "deepseek"
        else:
            self.provider = settings.default_llm_provider
        if self.provider == "deepseek":
            self.model = ensure_deepseek_model(model or settings.llm_quick_model)
        else:
            self.model = normalize_model_name(model) if model else None
        self._client = None
        self._initialize_client()
        self.total_input_tokens = 0
        self.total_output_tokens = 0
        self._last_finish_reason: Optional[str] = None

        # Rate limiting
        self.use_rate_limiter = True
        self.rate_limiter = get_global_rate_limiter()

    def _initialize_client(self):
        """Инициализирует клиента для выбранного провайдера"""
        # Mapping provider -> (settings attribute for API key, human-readable name)
        _KEY_ATTRS = {
            "claude": "anthropic_api_key",
            "openai": "openai_api_key",
            "perplexity": "perplexity_api_key",
            "yandex": "yandex_api_key",
            "deepseek": "deepseek_api_key",
            "qwen": "qwen_api_key",
        }

        # Validate API key for providers that require one (ollama is excluded)
        if self.provider in _KEY_ATTRS:
            key_value = getattr(settings, _KEY_ATTRS[self.provider], None)
            if not key_value or not str(key_value).strip():
                logger.warning(
                    f"API key for provider '{self.provider}' is empty or missing "
                    f"(settings.{_KEY_ATTRS[self.provider]}). Skipping initialization."
                )
                self._client = None
                return

        if self.provider == "claude":
            from anthropic import Anthropic
            self._client = Anthropic(api_key=settings.anthropic_api_key)

        elif self.provider == "openai":
            from openai import OpenAI
            self._client = OpenAI(api_key=settings.openai_api_key)

        elif self.provider == "perplexity":
            from openai import OpenAI
            self._client = OpenAI(
                api_key=settings.perplexity_api_key,
                base_url="https://api.perplexity.ai"
            )

        elif self.provider == "yandex":
            from yandex_cloud_ml_sdk import YCloudML
            self._client = YCloudML(
                folder_id=settings.yandex_folder_id,
                auth=settings.yandex_api_key
            )

        elif self.provider == "deepseek":
            from openai import OpenAI
            client_options = openai_compatible_client_options(
                self.model,
                api_key=settings.deepseek_api_key,
            )
            self._client = OpenAI(**client_options)

        elif self.provider == "qwen":
            import dashscope
            dashscope.api_key = settings.qwen_api_key
            self._client = dashscope

        elif self.provider == "ollama":
            from openai import OpenAI
            ollama_base_url = getattr(settings, 'ollama_base_url', 'http://localhost:11434')
            self._client = OpenAI(
                api_key="ollama",  # Ollama не требует ключа, но OpenAI client требует непустое значение
                base_url=f"{ollama_base_url}/v1",
            )

        else:
            raise ValueError(f"Unknown provider: {self.provider}")

        logger.info(f"LLM Gateway initialized with provider: {self.provider}")

    def is_local_provider(self) -> bool:
        """Return True for self-hosted/local providers that need stricter guardrails."""
        return self.provider == "ollama"

    def get_timeout(self) -> int:
        """Provider-aware request timeout in seconds."""
        if self.is_local_provider():
            return max(1, int(getattr(settings, "llm_local_timeout", settings.llm_timeout)))
        return max(1, int(settings.llm_timeout))

    def get_retry_attempts(self) -> int:
        """Provider-aware retry attempts."""
        if self.is_local_provider():
            return max(1, int(getattr(settings, "llm_local_retry_attempts", 1)))
        return max(1, int(getattr(settings, "llm_retry_attempts", 3)))

    def _generate_cache_key(self, prompt: str, system_prompt: Optional[str], temperature: float, max_tokens: int, response_format: str) -> str:
        """Генерирует хэш-ключ для кэширования"""
        cache_string = f"{self.provider}:{self.model}:{prompt}:{system_prompt}:{temperature}:{max_tokens}:{response_format}"
        if self.is_local_provider():
            cache_string = f"ollama:no-thinking:v2:{cache_string}"
        return hashlib.sha256(cache_string.encode('utf-8')).hexdigest()

    def _get_from_cache(self, cache_key: str, db_session=None) -> Optional[str]:
        """Получает ответ из кэша"""
        if not db_session:
            return None
        
        try:
            from src.models.database import LLMCache
            cached = db_session.query(LLMCache).filter(
                LLMCache.prompt_hash == cache_key
            ).first()
            
            if cached:
                # Update hit count and last accessed
                cached.hit_count += 1
                cached.last_accessed = datetime.now(timezone.utc)
                db_session.commit()
                
                logger.info(f"Cache HIT: {cache_key[:16]}... (hits: {cached.hit_count})")
                return cached.response
            
            return None
        except Exception as e:
            logger.warning(f"Cache read failed: {e}")
            return None

    def _save_to_cache(self, cache_key: str, prompt: str, system_prompt: Optional[str], response: str, 
                      temperature: float, max_tokens: int, response_format: str, 
                      input_tokens: int, output_tokens: int, cost: float, db_session=None):
        """Сохраняет ответ в кэш"""
        if not db_session:
            return
        
        try:
            from src.models.database import LLMCache
            
            cache_entry = LLMCache(
                prompt_hash=cache_key,
                provider=self.provider,
                model=self.model or DEEPSEEK_FLASH_MODEL,
                prompt=prompt[:5000],  # Truncate prompt for storage (cache key uses full hash)
                system_prompt=system_prompt[:2000] if system_prompt else None,
                response=response if isinstance(response, str) else json.dumps(response),  # Store full response
                response_format=response_format,
                temperature=temperature,
                max_tokens=max_tokens,
                input_tokens=input_tokens,
                output_tokens=output_tokens,
                cost_usd=cost,
                hit_count=0
            )
            
            db_session.add(cache_entry)
            db_session.commit()
            logger.info(f"Cache SAVE: {cache_key[:16]}...")
        except Exception as e:
            logger.warning(f"Cache save failed: {e}")
            db_session.rollback()

    def call(
        self,
        prompt: str,
        system_prompt: Optional[str] = None,
        response_format: Literal["text", "json"] = "text",
        temperature: Optional[float] = None,
        max_tokens: Optional[int] = None,
        use_cache: bool = True,
        db_session = None,
        **kwargs
    ) -> Union[str, Dict[str, Any]]:
        """
        Универсальный вызов LLM

        Args:
            prompt: "5:AB 70?@>A0
            system_prompt: !8AB5<=K9 ?@><?B (>?F8>=0;L=>)
            response_format: $>@<0B >B25B0: "text" 8;8 "json"
            temperature: "5<?5@0BC@0 35=5@0F88
            max_tokens: 0:A8<0;L=>5 :>;8G5AB2> B>:5=>2
            **kwargs: >?>;=8B5;L=K5 ?0@0<5B@K 4;O :>=:@5B=>3> ?@>20945@0

        Returns:
            str 8;8 dict 2 7028A8<>AB8 >B response_format
        """
        retry_attempts = kwargs.pop("retry_attempts", None)
        retry_attempts = max(1, int(retry_attempts or self.get_retry_attempts()))

        for attempt in Retrying(
            stop=stop_after_attempt(retry_attempts),
            wait=wait_exponential(multiplier=1, min=2, max=10),
            reraise=True,
        ):
            with attempt:
                try:
                    return self._call_once(
                        prompt=prompt,
                        system_prompt=system_prompt,
                        response_format=response_format,
                        temperature=temperature,
                        max_tokens=max_tokens,
                        use_cache=use_cache,
                        db_session=db_session,
                        **kwargs,
                    )
                except LLMOutputTruncated as truncated:
                    # Следующая попытка — с удвоенным лимитом, а не тем же самым.
                    max_tokens = min(truncated.max_tokens * 2, MAX_OUTPUT_TOKENS_CEILING)
                    logger.warning(f"Retrying LLM call with max_tokens={max_tokens} after truncated output")
                    raise

        raise RuntimeError("LLM call exhausted retries without returning a response")

    def _call_once(
        self,
        prompt: str,
        system_prompt: Optional[str] = None,
        response_format: Literal["text", "json"] = "text",
        temperature: Optional[float] = None,
        max_tokens: Optional[int] = None,
        use_cache: bool = True,
        db_session = None,
        **kwargs
    ) -> Union[str, Dict[str, Any]]:
        """Single LLM request attempt without outer retry loop."""
        temperature = temperature if temperature is not None else settings.llm_temperature
        max_tokens = max_tokens if max_tokens is not None else settings.llm_max_tokens

        logger.debug(f"LLM call to {self.provider}: prompt_length={len(prompt)}")

        # Check cache first
        if use_cache and db_session:
            cache_key = self._generate_cache_key(prompt, system_prompt, temperature, max_tokens, response_format)
            cached_response = self._get_from_cache(cache_key, db_session)
            if cached_response:
                # Parse if JSON format
                if response_format == "json":
                    try:
                        return json.loads(cached_response)
                    except (json.JSONDecodeError, ValueError):
                        logger.warning("Failed to parse cached JSON response, fetching fresh")
                        pass
                return cached_response

        # Token limit check — warn/truncate if prompt exceeds model context
        estimated_input_tokens = len(prompt) // 4 + (len(system_prompt) // 4 if system_prompt else 0)
        MODEL_CONTEXT_LIMITS = {
            DEEPSEEK_FLASH_MODEL: 1000000, DEEPSEEK_PRO_MODEL: 1000000,
            "gpt-5.4": 128000, "gpt-5.4-mini": 128000,
            "claude-sonnet-4-6-20250227": 200000, "claude-haiku-4-5-20251001": 200000,
            "gemini-2.5-flash": 1000000, "gemini-2.5-pro": 1000000,
            "qwen3:7b": 32768, "llama4:8b": 131072,
        }
        context_limit = MODEL_CONTEXT_LIMITS.get(self.model or "", 128000)
        if estimated_input_tokens + max_tokens > context_limit:
            logger.warning(
                f"Token estimate ({estimated_input_tokens}+{max_tokens}={estimated_input_tokens+max_tokens}) "
                f"exceeds model context ({context_limit}). Truncating max_tokens."
            )
            max_tokens = min(max_tokens, max(1000, context_limit - estimated_input_tokens))

        # Rate limiting check
        estimated_tokens = estimated_input_tokens + max_tokens
        estimated_cost = self._estimate_cost(estimated_tokens)
        self._last_finish_reason = None

        if self.use_rate_limiter and self.rate_limiter:
            try:
                # Acquire rate limit (will raise exception if exceeded)
                with self.rate_limiter.acquire(tokens=estimated_tokens, cost=estimated_cost):
                    # Make API call within rate limit context
                    response = self._make_api_call(prompt, system_prompt, temperature, max_tokens, **kwargs)
            except RateLimitExceeded as e:
                logger.error(f"Rate limit exceeded: {e}")
                raise
        else:
            # No rate limiting
            response = self._make_api_call(prompt, system_prompt, temperature, max_tokens, **kwargs)

        if self.is_local_provider():
            if self._last_finish_reason == "length":
                raise LLMOutputTruncated(max_tokens)
            if not isinstance(response, str) or not response.strip():
                raise ValueError("Локальная LLM вернула пустой ответ")

        # Парсинг JSON если требуется (applies to both rate-limited and non-rate-limited paths)
        if response_format == "json":
            truncated = self._last_finish_reason == "length"
            try:
                # Clean markdown code blocks if present
                cleaned_response = response.strip()

                # Remove markdown code fences
                if cleaned_response.startswith("```"):
                    lines = cleaned_response.split('\n')
                    if lines[0].startswith("```"):
                        lines = lines[1:]
                    if lines and lines[-1].strip() == "```":
                        lines = lines[:-1]
                    cleaned_response = '\n'.join(lines).strip()

                return json.loads(cleaned_response)
            except json.JSONDecodeError as e:
                if truncated:
                    logger.error(f"JSON response cut off at max_tokens={max_tokens}: {e}")
                    raise LLMOutputTruncated(max_tokens) from e
                logger.error(f"Failed to parse JSON response: {e}")
                logger.debug(f"Raw response (truncated): {response[:500]}")

                # Попытка извлечь JSON из текста — ищем первый { или [
                # и пытаемся распарсить от него до конца
                logger.info("Attempting to extract JSON from text response...")
                for start_char, end_char in [('{', '}'), ('[', ']')]:
                    start_idx = response.find(start_char)
                    if start_idx == -1:
                        continue
                    # Ищем с конца строки подходящую закрывающую скобку
                    end_idx = response.rfind(end_char)
                    if end_idx == -1 or end_idx <= start_idx:
                        continue
                    candidate = response[start_idx:end_idx + 1]
                    try:
                        return json.loads(candidate)
                    except (json.JSONDecodeError, ValueError):
                        continue

                raise ValueError("LLM returned invalid JSON — could not extract valid JSON from response")

        return response

    async def acall(
        self,
        prompt: str,
        system_prompt: Optional[str] = None,
        response_format: Literal["text", "json"] = "text",
        temperature: Optional[float] = None,
        max_tokens: Optional[int] = None,
        use_cache: bool = True,
        db_session=None,
        **kwargs
    ) -> Union[str, Dict[str, Any]]:
        """Async wrapper for call() — runs sync LLM call in dedicated thread pool (32 workers)."""
        loop = asyncio.get_running_loop()
        return await loop.run_in_executor(
            _LLM_THREAD_POOL,
            lambda: self.call(
                prompt=prompt,
                system_prompt=system_prompt,
                response_format=response_format,
                temperature=temperature,
                max_tokens=max_tokens,
                use_cache=use_cache,
                db_session=db_session,
                **kwargs,
            ),
        )

    def _make_api_call(self, prompt: str, system_prompt: Optional[str], temperature: float, max_tokens: int, **kwargs) -> str:
        """Execute actual API call to LLM provider"""
        if self.provider == "claude":
            return self._call_claude(prompt, system_prompt, temperature, max_tokens, **kwargs)
        elif self.provider in ["openai", "perplexity", "deepseek", "ollama"]:
            return self._call_openai_compatible(prompt, system_prompt, temperature, max_tokens, **kwargs)
        elif self.provider == "yandex":
            return self._call_yandex(prompt, system_prompt, temperature, max_tokens, **kwargs)
        elif self.provider == "qwen":
            return self._call_qwen(prompt, system_prompt, temperature, max_tokens, **kwargs)
        else:
            raise ValueError(f"Unsupported LLM provider: {self.provider}")

    def _estimate_cost(self, tokens: int) -> float:
        """Estimate cost based on tokens (rough approximation)"""
        model = self.model or DEEPSEEK_FLASH_MODEL
        pricing = settings.llm_pricing.get(
            model,
            settings.llm_pricing[DEEPSEEK_FLASH_MODEL],
        )

        # Assume 60% input, 40% output split
        input_tokens = int(tokens * 0.6)
        output_tokens = int(tokens * 0.4)

        input_cost = (input_tokens / 1_000_000) * pricing["input"]
        output_cost = (output_tokens / 1_000_000) * pricing["output"]

        return input_cost + output_cost

    def _call_claude(self, prompt: str, system_prompt: Optional[str], temperature: float, max_tokens: int, **kwargs) -> str:
        """Вызов Claude API"""
        messages = [{"role": "user", "content": prompt}]

        params = {
            "model": self.model or "claude-sonnet-4-6-20250227",
            "max_tokens": max_tokens,
            "temperature": temperature,
            "messages": messages
        }

        if system_prompt:
            params["system"] = system_prompt

        response = self._client.messages.create(**params)
        return response.content[0].text

    def _call_openai_compatible(self, prompt: str, system_prompt: Optional[str], temperature: float, max_tokens: int, **kwargs) -> str:
        """Вызов OpenAI-совместимого API (OpenAI, Perplexity, DeepSeek)"""
        messages = []

        if system_prompt:
            messages.append({"role": "system", "content": system_prompt})

        messages.append({"role": "user", "content": prompt})

        # >45;L 2 7028A8<>AB8 >B ?@>20945@0
        # Используем модель из self.model, если она указана
        if self.model:
            model = self.model
        elif self.provider == "deepseek":
            model = DEEPSEEK_FLASH_MODEL
        elif self.provider == "openai":
            model = "gpt-5.4-mini"
        elif self.provider == "perplexity":
            model = "llama-3.1-sonar-large-128k-online"
        elif self.provider == "ollama":
            model = getattr(settings, 'ollama_model', 'qwen3:7b')
        elif self.provider == "google":
            model = "gemini-2.5-flash"
        else:
            model = DEEPSEEK_FLASH_MODEL

        if self.provider == "deepseek":
            requested_model = model
            model = ensure_deepseek_model(model)
            if model != normalize_model_name(requested_model):
                logger.warning(
                    f"Model {requested_model} is not supported by DeepSeek provider, "
                    f"forcing {DEEPSEEK_FLASH_MODEL}"
                )
            self.model = model

        timeout = kwargs.pop("timeout", None)
        if timeout is None:
            timeout = self.get_timeout()

        logger.info(
            f"🔍 DEBUG: API call with model = {model}, self.model = {self.model}, "
            f"prompt_len={sum(len(m['content']) for m in messages)}, timeout={timeout}s"
        )
        try:
            params = {
                "messages": messages,
                "max_tokens": max_tokens,
                "timeout": timeout,
                **openai_compatible_model_options(model),
            }
            if self.provider == "ollama":
                # Ollama считает reasoning в max_tokens. Отключаем по умолчанию,
                # чтобы токены оставались для ответа, а не скрытого рассуждения.
                params["extra_body"] = {**params.get("extra_body", {}), "reasoning_effort": "none"}
            if not is_reasoning_model(model):
                params["temperature"] = temperature
            response = self._client.chat.completions.create(**params)
        except Exception as e:
            logger.error(f"API call failed: {type(e).__name__}: {e}")
            raise

        # Отслеживаем использование токенов
        if hasattr(response, 'usage'):
            self.total_input_tokens += response.usage.prompt_tokens
            self.total_output_tokens += response.usage.completion_tokens
            logger.debug(f"Tokens used: {response.usage.prompt_tokens} input, {response.usage.completion_tokens} output")

        choice = response.choices[0]
        self._last_finish_reason = getattr(choice, "finish_reason", None)
        if self._last_finish_reason == "length":
            logger.warning(f"LLM output hit max_tokens={max_tokens} (finish_reason=length)")
        return choice.message.content

    def _call_yandex(self, prompt: str, system_prompt: Optional[str], temperature: float, max_tokens: int, **kwargs) -> str:
        """Вызов YandexGPT API"""
        model = self._client.models.completions("yandexgpt")

        messages = []
        if system_prompt:
            messages.append({"role": "system", "text": system_prompt})
        messages.append({"role": "user", "text": prompt})

        result = model.configure(temperature=temperature).run(messages)

        # 72;5:05< B5:AB 87 @57C;LB0B0
        for alternative in result:
            return alternative.text

        return ""

    def _call_qwen(self, prompt: str, system_prompt: Optional[str], temperature: float, max_tokens: int, **kwargs) -> str:
        """K7>2 Qwen API (Alibaba Cloud)"""
        from dashscope import Generation

        messages = []
        if system_prompt:
            messages.append({"role": "system", "content": system_prompt})
        messages.append({"role": "user", "content": prompt})

        response = Generation.call(
            model="qwen-max",
            messages=messages,
            temperature=temperature,
            max_tokens=max_tokens,
            result_format='message'
        )

        if response.status_code == 200:
            return response.output.choices[0].message.content
        else:
            raise Exception(f"Qwen API error: {response.message}")

    async def stream(
        self,
        prompt: str,
        system_prompt: Optional[str] = None,
        temperature: Optional[float] = None,
        max_tokens: Optional[int] = None,
    ):
        """
        Streaming LLM call — yields text chunks as they arrive.
        Supports OpenAI-compatible providers and Claude.
        """
        temperature = temperature if temperature is not None else settings.llm_temperature
        max_tokens = max_tokens if max_tokens is not None else settings.llm_max_tokens

        if self.provider == "claude":
            from anthropic import Anthropic
            messages = [{"role": "user", "content": prompt}]
            params = {
                "model": self.model or "claude-sonnet-4-6-20250227",
                "max_tokens": max_tokens,
                "temperature": temperature,
                "messages": messages,
                "stream": True,
            }
            if system_prompt:
                params["system"] = system_prompt

            with self._client.messages.stream(**{k: v for k, v in params.items() if k != "stream"}) as stream_resp:
                for text in stream_resp.text_stream:
                    yield text

        elif self.provider in ["openai", "perplexity", "deepseek"]:
            messages = []
            if system_prompt:
                messages.append({"role": "system", "content": system_prompt})
            messages.append({"role": "user", "content": prompt})

            model = self.model
            if not model:
                if self.provider == "deepseek":
                    model = DEEPSEEK_FLASH_MODEL
                elif self.provider == "openai":
                    model = "gpt-5.4-mini"
                elif self.provider == "perplexity":
                    model = "llama-3.1-sonar-large-128k-online"
                else:
                    model = DEEPSEEK_FLASH_MODEL

            if self.provider == "deepseek":
                model = ensure_deepseek_model(model)
                self.model = model

            params = {
                "messages": messages,
                "max_tokens": max_tokens,
                "stream": True,
                **openai_compatible_model_options(model),
            }
            if not is_reasoning_model(model):
                params["temperature"] = temperature
            response = self._client.chat.completions.create(**params)

            for chunk in response:
                if chunk.choices and chunk.choices[0].delta.content:
                    yield chunk.choices[0].delta.content
        else:
            # Fallback: non-streaming call, yield all at once
            result = self.call(prompt, system_prompt=system_prompt, temperature=temperature, max_tokens=max_tokens)
            yield result

    def count_tokens(self, text: str) -> int:
        """
        >4AGQB B>:5=>2 (?@81;878B5;L=K9)

        Args:
            text: "5:AB 4;O ?>4AGQB0

        Returns:
            @8<5@=>5 :>;8G5AB2> B>:5=>2
        """
        # @>AB0O M2@8AB8:0: ~4 A8<2>;0 = 1 B>:5= 4;O @CAA:>3> O7K:0
        return len(text) // 4


    def get_token_stats(self) -> Dict[str, Any]:
        """
        Статистика использования токенов

        Returns:
            Словарь с информацией о токенах и стоимости
        """
        # Определяем текущую модель
        current_model = self.model or DEEPSEEK_FLASH_MODEL
        
        # Получаем цены из настроек
        pricing = settings.llm_pricing.get(current_model, {"input": 0, "output": 0})
        
        # Расчёт стоимости (цена за 1M токенов)
        input_cost = (self.total_input_tokens / 1_000_000) * pricing["input"]
        output_cost = (self.total_output_tokens / 1_000_000) * pricing["output"]
        total_cost = input_cost + output_cost
        
        return {
            "input_tokens": self.total_input_tokens,
            "output_tokens": self.total_output_tokens,
            "total_tokens": self.total_input_tokens + self.total_output_tokens,
            "input_cost_usd": round(input_cost, 6),
            "output_cost_usd": round(output_cost, 6),
            "total_cost_usd": round(total_cost, 6),
            "model": current_model
        }

    def reset_token_stats(self):
        """Сбросить счётчик токенов"""
        self.total_input_tokens = 0
        self.total_output_tokens = 0

    def get_provider_info(self) -> Dict[str, Any]:
        """
        =D>@<0F8O > B5:CI5< ?@>20945@5

        Returns:
            !;>20@L A 8=D>@<0F859 > ?@>20945@5
        """
        return {
            "provider": self.provider,
            "available": self._client is not None,
            "temperature": settings.llm_temperature,
            "max_tokens": settings.llm_max_tokens
        }


# Utility DC=:F88 4;O 8A?>;L7>20=8O 2 4@C38E <>4C;OE
def llm_call(
    prompt: str,
    provider: Optional[str] = None,
    system_prompt: Optional[str] = None,
    response_format: Literal["text", "json"] = "text",
    **kwargs
) -> Union[str, Dict[str, Any]]:
    """
    KAB@K9 2K7>2 LLM 157 A>740=8O M:75<?;O@0 gateway

    Args:
        prompt: "5:AB 70?@>A0
        provider: @>20945@ (None 4;O default)
        system_prompt: !8AB5<=K9 ?@><?B
        response_format: $>@<0B >B25B0
        **kwargs: >?>;=8B5;L=K5 ?0@0<5B@K

    Returns:
        B25B LLM
    """
    gateway = LLMGateway(provider=provider)
    return gateway.call(
        prompt=prompt,
        system_prompt=system_prompt,
        response_format=response_format,
        **kwargs
    )


__all__ = ["LLMGateway", "llm_call"]
