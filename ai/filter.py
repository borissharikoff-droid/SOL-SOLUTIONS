"""
SOL SOLUTIONS - Trade Filter
Фильтрация сделок перед копированием
"""
import logging
from typing import Dict, Tuple, List
from dataclasses import dataclass

from config import (
    MIN_LIQUIDITY_USD, MIN_SMART_SCORE, 
    MAX_POSITION_PERCENT, MAX_OPEN_POSITIONS
)

logger = logging.getLogger(__name__)


@dataclass
class FilterResult:
    """Результат фильтрации"""
    passed: bool
    reason: str
    confidence: float = 0
    suggested_amount_percent: float = 100
    warnings: List[str] = None
    
    def __post_init__(self):
        if self.warnings is None:
            self.warnings = []


class TradeFilter:
    """Фильтр сделок"""
    
    def __init__(self):
        self.min_liquidity = MIN_LIQUIDITY_USD
        self.min_smart_score = MIN_SMART_SCORE
        self.max_position_percent = MAX_POSITION_PERCENT
        self.max_open_positions = MAX_OPEN_POSITIONS
    
    def filter_trade(
        self,
        trade_data: Dict,
        wallet_data: Dict,
        my_balance: float,
        my_open_positions: int,
        ai_decision: Dict = None
    ) -> FilterResult:
        """Фильтровать сделку"""
        warnings = []
        
        # 1. Проверка кошелька
        if wallet_data.get("is_banned", False):
            return FilterResult(
                passed=False,
                reason=f"Wallet is banned: {wallet_data.get('ban_reason', 'unknown')}"
            )
        
        smart_score = wallet_data.get("smart_score", 0)
        if smart_score < self.min_smart_score:
            return FilterResult(
                passed=False,
                reason=f"Smart score too low: {smart_score:.0f} < {self.min_smart_score}"
            )
        
        # 2. Проверка токена
        liquidity = trade_data.get("liquidity", 0)
        if liquidity < self.min_liquidity:
            return FilterResult(
                passed=False,
                reason=f"Liquidity too low: ${liquidity:,.0f} < ${self.min_liquidity:,.0f}"
            )
        
        mcap = trade_data.get("mcap", 0)
        if mcap > 50_000_000:  # > $50M mcap
            warnings.append("High mcap - limited upside potential")
        
        token_age = trade_data.get("token_age_minutes", 0)
        if token_age < 5:
            warnings.append("Very new token - high risk")
        
        # 3. Проверка позиций
        if my_open_positions >= self.max_open_positions:
            return FilterResult(
                passed=False,
                reason=f"Max open positions reached: {my_open_positions}/{self.max_open_positions}"
            )
        
        # 4. Проверка баланса
        trade_amount_sol = trade_data.get("amount_sol", 0)
        max_amount = my_balance * (self.max_position_percent / 100)
        
        if trade_amount_sol > max_amount:
            warnings.append(f"Trade amount exceeds max position size, will be reduced")
        
        # 5. AI решение
        confidence = 70  # Базовая уверенность
        suggested_amount = 100
        
        if ai_decision:
            if not ai_decision.get("should_copy", True):
                return FilterResult(
                    passed=False,
                    reason=f"AI rejected: {ai_decision.get('reason', 'unknown')}",
                    confidence=ai_decision.get("confidence", 0)
                )
            
            confidence = ai_decision.get("confidence", 70)
            suggested_amount = ai_decision.get("suggested_amount_percent", 100)
            
            ai_warnings = ai_decision.get("risk_warnings", [])
            warnings.extend(ai_warnings)
        
        # 6. Корректировка размера позиции на основе уверенности
        if confidence < 50:
            suggested_amount = min(suggested_amount, 50)
        elif confidence < 70:
            suggested_amount = min(suggested_amount, 75)
        
        # Корректировка на основе smart score
        if smart_score < 70:
            suggested_amount = min(suggested_amount, 75)
        elif smart_score >= 90:
            suggested_amount = min(suggested_amount * 1.2, 100)
        
        return FilterResult(
            passed=True,
            reason="All checks passed",
            confidence=confidence,
            suggested_amount_percent=suggested_amount,
            warnings=warnings
        )
    
    def filter_token(self, token_data: Dict) -> FilterResult:
        """Фильтровать токен (без привязки к сделке)"""
        warnings = []
        
        # Ликвидность
        liquidity = token_data.get("liquidity", 0)
        if liquidity < self.min_liquidity:
            return FilterResult(
                passed=False,
                reason=f"Liquidity too low: ${liquidity:,.0f}"
            )
        
        # Holders
        holders = token_data.get("holders", 0)
        if holders < 100:
            warnings.append(f"Low holder count: {holders}")
        
        # Проверки безопасности
        if token_data.get("has_mint_authority", False):
            return FilterResult(
                passed=False,
                reason="Token has mint authority - can be rugged"
            )
        
        if token_data.get("has_freeze_authority", False):
            warnings.append("Token has freeze authority")
        
        # Top holders concentration
        top10_percent = token_data.get("top10_holders_percent", 0)
        if top10_percent > 80:
            return FilterResult(
                passed=False,
                reason=f"Top 10 holders own {top10_percent}% - high concentration"
            )
        elif top10_percent > 50:
            warnings.append(f"High holder concentration: {top10_percent}%")
        
        return FilterResult(
            passed=True,
            reason="Token passed all checks",
            confidence=80,
            warnings=warnings
        )
    
    def calculate_position_size(
        self,
        balance_sol: float,
        filter_result: FilterResult,
        original_amount_sol: float = None
    ) -> float:
        """Рассчитать размер позиции"""
        # Максимальный размер
        max_position = balance_sol * (self.max_position_percent / 100)
        
        # Базовый размер
        if original_amount_sol:
            base_amount = min(original_amount_sol, max_position)
        else:
            base_amount = max_position
        
        # Корректировка на основе фильтра
        adjusted_amount = base_amount * (filter_result.suggested_amount_percent / 100)
        
        # Минимум 0.01 SOL
        return max(0.01, min(adjusted_amount, max_position))


# Глобальный экземпляр
trade_filter = TradeFilter()
