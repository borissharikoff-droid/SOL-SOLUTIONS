"""
SOL SOLUTIONS - Wallet Scorer
Скоринг кошельков на основе метрик
"""
import logging
from typing import Dict, List, Optional
from dataclasses import dataclass

from config import SCORE_WEIGHTS

logger = logging.getLogger(__name__)


@dataclass
class ScoreBreakdown:
    """Разбивка скора по компонентам"""
    pnl_score: float = 0
    winrate_score: float = 0
    risk_reward_score: float = 0
    timing_score: float = 0
    activity_score: float = 0
    total_score: float = 0
    tier: str = "D"


class WalletScorer:
    """Скоринг кошельков"""
    
    def __init__(self):
        self.weights = SCORE_WEIGHTS
    
    def calculate_score(self, wallet_stats: Dict) -> ScoreBreakdown:
        """Рассчитать Smart Score кошелька"""
        breakdown = ScoreBreakdown()
        
        # 1. PnL Score (0-100)
        total_pnl = wallet_stats.get("total_pnl", 0)
        if total_pnl >= 100:  # 100+ SOL
            breakdown.pnl_score = 100
        elif total_pnl >= 50:
            breakdown.pnl_score = 80
        elif total_pnl >= 20:
            breakdown.pnl_score = 60
        elif total_pnl >= 5:
            breakdown.pnl_score = 40
        elif total_pnl > 0:
            breakdown.pnl_score = 20
        else:
            breakdown.pnl_score = 0
        
        # 2. Winrate Score (0-100)
        winrate = wallet_stats.get("winrate", 0)
        if winrate >= 80:
            breakdown.winrate_score = 100
        elif winrate >= 70:
            breakdown.winrate_score = 85
        elif winrate >= 60:
            breakdown.winrate_score = 70
        elif winrate >= 50:
            breakdown.winrate_score = 50
        elif winrate >= 40:
            breakdown.winrate_score = 30
        else:
            breakdown.winrate_score = 10
        
        # 3. Risk/Reward Score (0-100)
        avg_win = wallet_stats.get("avg_win_pnl", 0)
        avg_loss = abs(wallet_stats.get("avg_loss_pnl", 1))
        
        if avg_loss > 0:
            risk_reward = avg_win / avg_loss
        else:
            risk_reward = avg_win if avg_win > 0 else 0
        
        if risk_reward >= 3:
            breakdown.risk_reward_score = 100
        elif risk_reward >= 2:
            breakdown.risk_reward_score = 80
        elif risk_reward >= 1.5:
            breakdown.risk_reward_score = 60
        elif risk_reward >= 1:
            breakdown.risk_reward_score = 40
        else:
            breakdown.risk_reward_score = 20
        
        # 4. Timing Score (0-100) - как рано входит в токены
        avg_entry_percentile = wallet_stats.get("avg_entry_percentile", 50)
        if avg_entry_percentile <= 5:  # Топ 5% ранних
            breakdown.timing_score = 100
        elif avg_entry_percentile <= 10:
            breakdown.timing_score = 85
        elif avg_entry_percentile <= 20:
            breakdown.timing_score = 70
        elif avg_entry_percentile <= 35:
            breakdown.timing_score = 50
        else:
            breakdown.timing_score = 30
        
        # 5. Activity Score (0-100)
        trades_count = wallet_stats.get("trades_count", 0)
        if trades_count >= 100:
            breakdown.activity_score = 100
        elif trades_count >= 50:
            breakdown.activity_score = 80
        elif trades_count >= 20:
            breakdown.activity_score = 60
        elif trades_count >= 10:
            breakdown.activity_score = 40
        elif trades_count >= 5:
            breakdown.activity_score = 20
        else:
            breakdown.activity_score = 10
        
        # Итоговый скор
        breakdown.total_score = (
            breakdown.pnl_score * self.weights["pnl"] +
            breakdown.winrate_score * self.weights["winrate"] +
            breakdown.risk_reward_score * self.weights["risk_reward"] +
            breakdown.timing_score * self.weights["timing"] +
            breakdown.activity_score * self.weights["activity"]
        )
        
        # Tier
        if breakdown.total_score >= 90:
            breakdown.tier = "S"
        elif breakdown.total_score >= 75:
            breakdown.tier = "A"
        elif breakdown.total_score >= 60:
            breakdown.tier = "B"
        elif breakdown.total_score >= 40:
            breakdown.tier = "C"
        else:
            breakdown.tier = "D"
        
        return breakdown
    
    def calculate_score_simple(self, wallet_stats: Dict) -> float:
        """Упрощённый расчёт скора"""
        breakdown = self.calculate_score(wallet_stats)
        return breakdown.total_score
    
    def get_tier(self, score: float) -> str:
        """Получить tier по скору"""
        if score >= 90:
            return "S"
        elif score >= 75:
            return "A"
        elif score >= 60:
            return "B"
        elif score >= 40:
            return "C"
        return "D"
    
    def adjust_score_after_trade(
        self, 
        current_score: float, 
        trade_pnl_percent: float,
        was_winning: bool
    ) -> float:
        """Корректировка скора после сделки"""
        adjustment = 0
        
        if was_winning:
            # Успешная сделка
            if trade_pnl_percent >= 100:
                adjustment = 3
            elif trade_pnl_percent >= 50:
                adjustment = 2
            elif trade_pnl_percent >= 20:
                adjustment = 1
            else:
                adjustment = 0.5
        else:
            # Убыточная сделка
            if trade_pnl_percent <= -50:
                adjustment = -5
            elif trade_pnl_percent <= -30:
                adjustment = -3
            elif trade_pnl_percent <= -10:
                adjustment = -1
            else:
                adjustment = -0.5
        
        new_score = current_score + adjustment
        return max(0, min(100, new_score))  # Clamp to 0-100
    
    def should_ban(self, wallet_stats: Dict, ai_analysis: Dict) -> tuple:
        """Проверить нужно ли банить кошелёк"""
        reasons = []
        
        # AI детект скама
        if ai_analysis.get("is_scammer", False):
            reasons.append(f"AI detected scam: {ai_analysis.get('scam_indicators', [])}")
        
        if ai_analysis.get("scam_probability", 0) > 70:
            reasons.append(f"High scam probability: {ai_analysis.get('scam_probability')}%")
        
        # Статистические аномалии
        winrate = wallet_stats.get("winrate", 0)
        trades = wallet_stats.get("trades_count", 0)
        
        # Подозрительно высокий winrate при большом количестве сделок
        if winrate > 95 and trades > 20:
            reasons.append(f"Suspiciously high winrate: {winrate}% with {trades} trades")
        
        # Паттерн pump & dump
        if ai_analysis.get("recommendation") == "ban":
            reasons.append("AI recommendation: ban")
        
        should_ban = len(reasons) > 0
        return should_ban, reasons


# Глобальный экземпляр
wallet_scorer = WalletScorer()
