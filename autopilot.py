"""
SOL SOLUTIONS - Autopilot Mode
Полностью автономный режим работы
"""
import asyncio
import logging
from datetime import datetime, timedelta
from typing import Optional, Callable

from database import db
from wallet import wallet_manager
from collector import collector
from jupiter import jupiter
from trader import copy_trader
from discovery import discovery
from ai.scorer import wallet_scorer
from ai.analyzer import ai_analyzer

logger = logging.getLogger(__name__)


class Autopilot:
    """
    Полностью автономный режим:
    - Сам ищет топовые кошельки
    - Сам добавляет лучших в отслеживание
    - Сам копирует сделки
    - Сам выходит когда нужно
    - Сам банит плохих трейдеров
    """
    
    def __init__(self):
        self._running = False
        self._on_status: Optional[Callable] = None
        
        # Настройки автопилота
        self.discovery_interval_hours = 6  # Искать новые кошельки каждые 6 часов
        self.min_wallets_to_track = 5      # Минимум кошельков для отслеживания
        self.max_wallets_to_track = 15     # Максимум кошельков
        self.min_score_to_track = 60       # Минимальный скор для отслеживания
        self.min_balance_to_trade = 0.1    # Минимум SOL для торговли
        
        self._last_discovery: Optional[datetime] = None
    
    def on_status(self, callback: Callable):
        """Callback для статусов"""
        self._on_status = callback
    
    async def _notify(self, message: str):
        """Отправить уведомление"""
        logger.info(f"[AUTOPILOT] {message}")
        if self._on_status:
            await self._on_status(f"🤖 {message}")
    
    async def start(self):
        """Запустить автопилот"""
        self._running = True
        await self._notify("Autopilot STARTED")
        
        # Первичная инициализация
        await self._initial_setup()
        
        # Главный цикл
        while self._running:
            try:
                await self._autopilot_cycle()
            except Exception as e:
                logger.error(f"[AUTOPILOT] Cycle error: {e}")
                await self._notify(f"⚠️ Error: {e}")
            
            # Пауза между циклами
            await asyncio.sleep(60)  # Проверка каждую минуту
    
    async def stop(self):
        """Остановить автопилот"""
        self._running = False
        await copy_trader.stop()
        await self._notify("Autopilot STOPPED")
    
    async def _initial_setup(self):
        """Первичная настройка"""
        await self._notify("Running initial setup...")
        
        # Проверяем баланс
        balance = await wallet_manager.get_balance()
        await self._notify(f"Balance: {balance:.4f} SOL")
        
        if balance < self.min_balance_to_trade:
            await self._notify(
                f"⚠️ Low balance! Need at least {self.min_balance_to_trade} SOL\n"
                f"Wallet: {wallet_manager.address}"
            )
            return
        
        # Проверяем есть ли кошельки для отслеживания
        tracked = await db.get_tracked_wallets()
        
        if len(tracked) < self.min_wallets_to_track:
            await self._notify(f"Only {len(tracked)} wallets tracked. Running discovery...")
            await self._run_discovery()
        
        # Запускаем копитрейдинг
        await self._notify("Starting copy trading...")
        await copy_trader.init()
        
        # Устанавливаем callback для алертов
        copy_trader.on_alert(self._on_status)
        
        # Запускаем в фоне
        asyncio.create_task(copy_trader.start())
        
        await self._notify("✅ Autopilot fully operational!")
    
    async def _autopilot_cycle(self):
        """Один цикл автопилота"""
        
        # 1. Проверяем нужно ли искать новые кошельки
        if self._should_run_discovery():
            await self._run_discovery()
        
        # 2. Проверяем и обновляем скоры
        await self._update_wallet_scores()
        
        # 3. Автоматически добавляем/убираем кошельки
        await self._manage_tracked_wallets()
        
        # 4. Проверяем баланс
        balance = await wallet_manager.get_balance()
        if balance < 0.05:  # Критически низкий баланс
            await self._notify(f"⚠️ CRITICAL: Balance only {balance:.4f} SOL!")
    
    def _should_run_discovery(self) -> bool:
        """Нужно ли запускать поиск"""
        if self._last_discovery is None:
            return True
        
        hours_since = (datetime.utcnow() - self._last_discovery).total_seconds() / 3600
        return hours_since >= self.discovery_interval_hours
    
    async def _run_discovery(self):
        """Запустить поиск кошельков"""
        await self._notify("🔍 Running wallet discovery...")
        
        try:
            results = await discovery.run_full_discovery()
            self._last_discovery = datetime.utcnow()
            
            good_wallets = [w for w in results if w["smart_score"] >= self.min_score_to_track]
            await self._notify(f"Found {len(good_wallets)} good wallets (score >= {self.min_score_to_track})")
            
        except Exception as e:
            logger.error(f"[AUTOPILOT] Discovery error: {e}")
    
    async def _update_wallet_scores(self):
        """Обновить скоры кошельков на основе последних сделок"""
        tracked = await db.get_tracked_wallets()
        
        for wallet in tracked:
            try:
                # Получаем последние сделки
                trades = await db.get_wallet_trades(wallet.address, limit=10)
                
                if not trades:
                    continue
                
                # Считаем недавний перфоманс
                recent_pnl = sum(t.pnl_percent for t in trades if not t.is_open)
                recent_wins = sum(1 for t in trades if not t.is_open and t.pnl_percent > 0)
                recent_total = sum(1 for t in trades if not t.is_open)
                
                if recent_total == 0:
                    continue
                
                recent_winrate = (recent_wins / recent_total) * 100
                
                # Корректируем скор
                if recent_winrate < 30 and recent_total >= 5:
                    # Плохой перфоманс - понижаем скор
                    new_score = max(0, wallet.smart_score - 10)
                    wallet.smart_score = new_score
                    await db.update_wallet(wallet)
                    
                    if new_score < 40:
                        await self._notify(f"⚠️ Wallet {wallet.address[:8]}... score dropped to {new_score:.0f}")
                
                elif recent_winrate > 70 and recent_total >= 5:
                    # Хороший перфоманс - повышаем скор
                    new_score = min(100, wallet.smart_score + 5)
                    wallet.smart_score = new_score
                    await db.update_wallet(wallet)
                    
            except Exception as e:
                logger.debug(f"[AUTOPILOT] Score update error: {e}")
    
    async def _manage_tracked_wallets(self):
        """Автоматически управлять списком отслеживаемых"""
        tracked = await db.get_tracked_wallets()
        
        # Убираем плохих
        for wallet in tracked:
            if wallet.smart_score < 30:
                await db.set_tracking(wallet.address, False)
                await self._notify(f"❌ Removed {wallet.address[:8]}... (score: {wallet.smart_score:.0f})")
        
        # Добавляем хороших если мало отслеживаем
        tracked = await db.get_tracked_wallets()  # Обновляем список
        
        if len(tracked) < self.min_wallets_to_track:
            # Берём топ неотслеживаемых
            recommendations = await discovery.get_recommendations(limit=5)
            
            for rec in recommendations:
                if len(tracked) >= self.max_wallets_to_track:
                    break
                
                if rec["smart_score"] >= self.min_score_to_track:
                    await db.set_tracking(rec["address"], True)
                    await self._notify(
                        f"✅ Added {rec['address'][:8]}... (score: {rec['smart_score']:.0f})"
                    )
                    tracked = await db.get_tracked_wallets()
    
    async def get_status(self) -> dict:
        """Получить статус автопилота"""
        balance = await wallet_manager.get_balance()
        tracked = await db.get_tracked_wallets()
        positions = await db.get_my_open_positions()
        stats = await db.get_my_stats()
        
        return {
            "running": self._running,
            "balance_sol": balance,
            "tracked_wallets": len(tracked),
            "open_positions": len(positions),
            "total_trades": stats.get("total_trades", 0) or 0,
            "total_pnl": stats.get("total_pnl", 0) or 0,
            "last_discovery": self._last_discovery.isoformat() if self._last_discovery else None
        }


# Глобальный экземпляр
autopilot = Autopilot()
