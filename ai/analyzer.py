"""
SOL SOLUTIONS - AI Analyzer
Анализ сделок и паттернов через DeepSeek
"""
import logging
import json
from typing import Optional, Dict, List
from openai import OpenAI

from config import DEEPSEEK_API_KEY, DEEPSEEK_BASE_URL, DEEPSEEK_MODEL

logger = logging.getLogger(__name__)


class AIAnalyzer:
    """AI анализатор сделок через DeepSeek"""
    
    def __init__(self):
        self._client: Optional[OpenAI] = None
    
    def init(self):
        """Инициализация"""
        self._client = OpenAI(
            api_key=DEEPSEEK_API_KEY,
            base_url=DEEPSEEK_BASE_URL
        )
        logger.info("[AI] Analyzer initialized with DeepSeek")
    
    async def analyze_trade(self, trade_data: Dict) -> Dict:
        """Анализ одной сделки"""
        try:
            prompt = f"""Проанализируй эту крипто-сделку на Solana:

Токен: {trade_data.get('token_symbol', 'Unknown')} ({trade_data.get('token_mint', '')[:16]}...)
Тип: {'Покупка' if trade_data.get('is_buy') else 'Продажа'}
Сумма: {trade_data.get('amount_sol', 0):.4f} SOL
Market Cap при входе: ${trade_data.get('mcap', 0):,.0f}
Ликвидность: ${trade_data.get('liquidity', 0):,.0f}
Время удержания: {trade_data.get('hold_time', 'N/A')}
PnL: {trade_data.get('pnl_percent', 0):.1f}%

Контекст кошелька:
- Общий PnL: {trade_data.get('wallet_pnl', 0):.2f} SOL
- Winrate: {trade_data.get('wallet_winrate', 0):.1f}%
- Всего сделок: {trade_data.get('wallet_trades', 0)}

Ответь в JSON формате:
{{
    "entry_reason": "краткая причина входа (1-2 предложения)",
    "exit_reason": "краткая причина выхода (1-2 предложения) или null если позиция открыта",
    "trade_quality": "число от 0 до 100 - качество сделки",
    "risk_level": "low/medium/high",
    "pattern": "название паттерна если есть (early_entry/momentum/dip_buy/whale_follow и т.д.)",
    "is_suspicious": true/false,
    "suspicion_reason": "причина подозрения если есть"
}}"""

            response = self._client.chat.completions.create(
                model=DEEPSEEK_MODEL,
                messages=[
                    {"role": "system", "content": "Ты эксперт по анализу крипто-трейдинга на Solana. Отвечай только в JSON формате."},
                    {"role": "user", "content": prompt}
                ],
                temperature=0.3,
                max_tokens=500
            )
            
            content = response.choices[0].message.content
            
            # Парсим JSON из ответа
            # Ищем JSON в ответе
            start = content.find('{')
            end = content.rfind('}') + 1
            if start >= 0 and end > start:
                json_str = content[start:end]
                return json.loads(json_str)
            
            logger.warning(f"[AI] Could not parse response: {content}")
            return {}
            
        except Exception as e:
            logger.error(f"[AI] Analyze trade error: {e}")
            return {}
    
    async def analyze_wallet_pattern(self, wallet_data: Dict) -> Dict:
        """Анализ паттернов кошелька"""
        try:
            trades_summary = wallet_data.get('trades_summary', [])
            trades_text = "\n".join([
                f"- {t.get('token', '?')}: {t.get('pnl', 0):+.1f}% за {t.get('hold_time', '?')}"
                for t in trades_summary[:20]
            ])
            
            prompt = f"""Проанализируй этот крипто-кошелёк на Solana:

Адрес: {wallet_data.get('address', '')[:16]}...
Общий PnL: {wallet_data.get('total_pnl', 0):.2f} SOL
Winrate: {wallet_data.get('winrate', 0):.1f}%
Всего сделок: {wallet_data.get('trades_count', 0)}
Средний PnL на сделку: {wallet_data.get('avg_pnl', 0):.1f}%

Последние сделки:
{trades_text}

Ответь в JSON формате:
{{
    "trader_type": "sniper/swing/scalper/whale/degen/smart_money",
    "risk_profile": "conservative/moderate/aggressive",
    "strengths": ["сильные стороны"],
    "weaknesses": ["слабые стороны"],
    "is_scammer": true/false,
    "scam_indicators": ["индикаторы скама если есть"],
    "copy_recommendation": "число от 0 до 100 - рекомендация копировать",
    "notes": "дополнительные заметки"
}}"""

            response = self._client.chat.completions.create(
                model=DEEPSEEK_MODEL,
                messages=[
                    {"role": "system", "content": "Ты эксперт по анализу крипто-кошельков. Определяй скамеров и манипуляторов. Отвечай только в JSON."},
                    {"role": "user", "content": prompt}
                ],
                temperature=0.3,
                max_tokens=600
            )
            
            content = response.choices[0].message.content
            
            start = content.find('{')
            end = content.rfind('}') + 1
            if start >= 0 and end > start:
                json_str = content[start:end]
                return json.loads(json_str)
            
            return {}
            
        except Exception as e:
            logger.error(f"[AI] Analyze wallet error: {e}")
            return {}
    
    async def should_copy_trade(self, trade_data: Dict, wallet_data: Dict) -> Dict:
        """Решение копировать ли сделку"""
        try:
            prompt = f"""Нужно ли копировать эту сделку?

СДЕЛКА:
Токен: {trade_data.get('token_symbol', 'Unknown')}
Сумма: {trade_data.get('amount_sol', 0):.4f} SOL
Market Cap: ${trade_data.get('mcap', 0):,.0f}
Ликвидность: ${trade_data.get('liquidity', 0):,.0f}
Возраст токена: {trade_data.get('token_age_minutes', 0)} минут

КОШЕЛЁК ТРЕЙДЕРА:
Smart Score: {wallet_data.get('smart_score', 0):.0f}/100
Winrate: {wallet_data.get('winrate', 0):.1f}%
PnL: {wallet_data.get('total_pnl', 0):.2f} SOL

Ответь в JSON:
{{
    "should_copy": true/false,
    "confidence": число от 0 до 100,
    "reason": "краткая причина",
    "suggested_amount_percent": число от 1 до 100 - процент от обычного размера позиции,
    "risk_warnings": ["предупреждения о рисках"]
}}"""

            response = self._client.chat.completions.create(
                model=DEEPSEEK_MODEL,
                messages=[
                    {"role": "system", "content": "Ты риск-менеджер для крипто-копитрейдинга. Будь консервативен. Лучше пропустить сделку чем потерять деньги."},
                    {"role": "user", "content": prompt}
                ],
                temperature=0.2,
                max_tokens=300
            )
            
            content = response.choices[0].message.content
            
            start = content.find('{')
            end = content.rfind('}') + 1
            if start >= 0 and end > start:
                json_str = content[start:end]
                return json.loads(json_str)
            
            return {"should_copy": False, "confidence": 0, "reason": "AI parse error"}
            
        except Exception as e:
            logger.error(f"[AI] Should copy error: {e}")
            return {"should_copy": False, "confidence": 0, "reason": str(e)}
    
    async def detect_scam_pattern(self, wallet_address: str, trades: List[Dict]) -> Dict:
        """Детект скам-паттернов"""
        try:
            trades_text = "\n".join([
                f"- {t.get('token', '?')}: вход ${t.get('entry_mcap', 0):,.0f} mcap, выход ${t.get('exit_mcap', 0):,.0f} mcap, PnL {t.get('pnl', 0):+.1f}%"
                for t in trades[:30]
            ])
            
            prompt = f"""Проанализируй этот кошелёк на скам-паттерны:

Адрес: {wallet_address[:16]}...

Сделки:
{trades_text}

Проверь на:
1. Pump & Dump на подписчиков (покупает → цена растёт → подписчики заходят → он продаёт)
2. Wash trading (торгует сам с собой)
3. Связь с dev кошельками
4. Rugpull история
5. Манипуляции ценой

Ответь в JSON:
{{
    "is_scammer": true/false,
    "scam_probability": число от 0 до 100,
    "detected_patterns": ["список обнаруженных паттернов"],
    "evidence": ["доказательства"],
    "recommendation": "ban/watch/safe"
}}"""

            response = self._client.chat.completions.create(
                model=DEEPSEEK_MODEL,
                messages=[
                    {"role": "system", "content": "Ты детектор мошенничества в крипте. Анализируй паттерны и выявляй манипуляторов."},
                    {"role": "user", "content": prompt}
                ],
                temperature=0.2,
                max_tokens=400
            )
            
            content = response.choices[0].message.content
            
            start = content.find('{')
            end = content.rfind('}') + 1
            if start >= 0 and end > start:
                json_str = content[start:end]
                return json.loads(json_str)
            
            return {"is_scammer": False, "scam_probability": 0}
            
        except Exception as e:
            logger.error(f"[AI] Scam detection error: {e}")
            return {"is_scammer": False, "scam_probability": 0}


# Глобальный экземпляр
ai_analyzer = AIAnalyzer()
