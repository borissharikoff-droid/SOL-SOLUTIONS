"""
SOL SOLUTIONS - Copy Trader
Логика копитрейдинга с AI фильтрацией
"""
import asyncio
import logging
from datetime import datetime
from typing import Optional, Callable, Dict, List

from database import db, Wallet, Trade
from wallet import wallet_manager
from jupiter import jupiter, SwapResult
from collector import collector, ParsedSwap
from ai import AIAnalyzer, WalletScorer, TradeFilter
from config import MAX_OPEN_POSITIONS, DEFAULT_SLIPPAGE_BPS

logger = logging.getLogger(__name__)


class CopyTrader:
    """Копитрейдер с AI фильтрацией"""
    
    def __init__(self):
        self.ai_analyzer = AIAnalyzer()
        self.wallet_scorer = WalletScorer()
        self.trade_filter = TradeFilter()
        
        self._running = False
        self._on_trade_callback: Optional[Callable] = None
        self._on_alert_callback: Optional[Callable] = None
    
    async def init(self):
        """Инициализация"""
        self.ai_analyzer.init()
        logger.info("[TRADER] Initialized")
    
    def on_trade(self, callback: Callable):
        """Callback при совершении сделки"""
        self._on_trade_callback = callback
    
    def on_alert(self, callback: Callable):
        """Callback для алертов"""
        self._on_alert_callback = callback
    
    async def start(self):
        """Запустить копитрейдинг"""
        self._running = True
        
        # Получаем отслеживаемые кошельки
        tracked_wallets = await db.get_tracked_wallets()
        addresses = [w.address for w in tracked_wallets]
        
        if not addresses:
            logger.warning("[TRADER] No tracked wallets, waiting...")
            return
        
        logger.info(f"[TRADER] Starting copy trading for {len(addresses)} wallets")
        
        # Устанавливаем callback на новые свопы
        collector.on_swap(self._handle_new_swap)
        
        # Запускаем мониторинг
        await collector.start_monitoring(addresses, interval=15)
    
    async def stop(self):
        """Остановить копитрейдинг"""
        self._running = False
        logger.info("[TRADER] Stopped")
    
    async def _handle_new_swap(self, swap: ParsedSwap):
        """Обработать новый своп от отслеживаемого кошелька"""
        try:
            logger.info(f"[TRADER] New swap detected: {swap.wallet[:8]}... {'BUY' if swap.is_buy else 'SELL'} {swap.token_mint[:8]}...")
            
            # Получаем данные кошелька
            wallet = await db.get_wallet(swap.wallet)
            if not wallet:
                return
            
            # Алерт о новой сделке
            await self._send_alert(
                f"🔔 New {'BUY' if swap.is_buy else 'SELL'} from {swap.wallet[:8]}...\n"
                f"Token: {swap.token_mint[:16]}...\n"
                f"Amount: {swap.token_in_amount:.4f} {'SOL' if swap.is_buy else 'tokens'}"
            )
            
            # Копируем только покупки
            if swap.is_buy:
                await self._process_buy(swap, wallet)
            else:
                await self._process_sell(swap, wallet)
                
        except Exception as e:
            logger.error(f"[TRADER] Handle swap error: {e}")
    
    async def _process_buy(self, swap: ParsedSwap, wallet: Wallet):
        """Обработать покупку - возможно копируем"""
        try:
            # Проверяем что у нас ещё нет этой позиции
            my_positions = await db.get_my_open_positions()
            for pos in my_positions:
                if pos["token_mint"] == swap.token_mint:
                    logger.info(f"[TRADER] Already have position in {swap.token_mint[:8]}")
                    return
            
            # Собираем данные для фильтра
            trade_data = {
                "token_mint": swap.token_mint,
                "token_symbol": swap.token_symbol,
                "amount_sol": swap.token_in_amount,
                "mcap": 0,  # TODO: получить через API
                "liquidity": 50000,  # TODO: получить через API
                "token_age_minutes": 60,  # TODO: получить
                "is_buy": True
            }
            
            wallet_data = {
                "address": wallet.address,
                "smart_score": wallet.smart_score,
                "winrate": wallet.winrate,
                "total_pnl": wallet.total_pnl,
                "is_banned": wallet.is_banned
            }
            
            # AI анализ
            ai_decision = await self.ai_analyzer.should_copy_trade(trade_data, wallet_data)
            
            # Фильтрация
            my_balance = await wallet_manager.get_balance()
            my_open_count = len(my_positions)
            
            filter_result = self.trade_filter.filter_trade(
                trade_data=trade_data,
                wallet_data=wallet_data,
                my_balance=my_balance,
                my_open_positions=my_open_count,
                ai_decision=ai_decision
            )
            
            if not filter_result.passed:
                logger.info(f"[TRADER] Trade filtered out: {filter_result.reason}")
                await self._send_alert(
                    f"⏭️ Skipped trade:\n{filter_result.reason}"
                )
                return
            
            # Рассчитываем размер позиции
            position_size = self.trade_filter.calculate_position_size(
                balance_sol=my_balance,
                filter_result=filter_result,
                original_amount_sol=swap.token_in_amount
            )
            
            # Предупреждения
            if filter_result.warnings:
                warnings_text = "\n".join(f"⚠️ {w}" for w in filter_result.warnings)
                await self._send_alert(f"Warnings:\n{warnings_text}")
            
            # Исполняем сделку
            await self._execute_buy(
                token_mint=swap.token_mint,
                token_symbol=swap.token_symbol,
                amount_sol=position_size,
                original_wallet=wallet.address
            )
            
        except Exception as e:
            logger.error(f"[TRADER] Process buy error: {e}")
    
    async def _process_sell(self, swap: ParsedSwap, wallet: Wallet):
        """Обработать продажу - возможно закрываем нашу позицию"""
        try:
            # Ищем нашу позицию по этому токену
            my_positions = await db.get_my_open_positions()
            
            for pos in my_positions:
                if pos["token_mint"] == swap.token_mint:
                    logger.info(f"[TRADER] Tracked wallet sold, closing our position")
                    await self._execute_sell(pos)
                    break
                    
        except Exception as e:
            logger.error(f"[TRADER] Process sell error: {e}")
    
    async def _execute_buy(
        self, 
        token_mint: str, 
        token_symbol: str,
        amount_sol: float,
        original_wallet: str
    ):
        """Выполнить покупку"""
        try:
            logger.info(f"[TRADER] Executing buy: {amount_sol:.4f} SOL → {token_mint[:8]}...")
            
            await self._send_alert(
                f"🟢 Executing BUY\n"
                f"Token: {token_symbol or token_mint[:16]}\n"
                f"Amount: {amount_sol:.4f} SOL\n"
                f"Copying: {original_wallet[:8]}..."
            )
            
            # Выполняем своп через Jupiter
            result = await jupiter.buy_token(
                token_mint=token_mint,
                amount_sol=amount_sol,
                keypair=wallet_manager.keypair,
                slippage_bps=DEFAULT_SLIPPAGE_BPS
            )
            
            if result.success:
                # Сохраняем позицию
                position_id = await db.add_my_position(
                    token_mint=token_mint,
                    token_symbol=token_symbol,
                    buy_amount_sol=amount_sol,
                    tokens_received=result.out_amount,
                    entry_price=amount_sol / result.out_amount if result.out_amount > 0 else 0,
                    tx_signature=result.signature
                )
                
                await self._send_alert(
                    f"✅ BUY successful!\n"
                    f"Received: {result.out_amount:,.0f} tokens\n"
                    f"TX: {result.signature[:16]}..."
                )
                
                if self._on_trade_callback:
                    await self._on_trade_callback({
                        "type": "buy",
                        "token": token_mint,
                        "amount_sol": amount_sol,
                        "signature": result.signature
                    })
            else:
                await self._send_alert(
                    f"❌ BUY failed!\n"
                    f"Error: {result.error}"
                )
                
        except Exception as e:
            logger.error(f"[TRADER] Execute buy error: {e}")
            await self._send_alert(f"❌ Buy error: {e}")
    
    async def _execute_sell(self, position: Dict):
        """Выполнить продажу"""
        try:
            token_mint = position["token_mint"]
            tokens_to_sell = int(position["tokens_received"])
            
            logger.info(f"[TRADER] Executing sell: {tokens_to_sell} of {token_mint[:8]}...")
            
            await self._send_alert(
                f"🔴 Executing SELL\n"
                f"Token: {position.get('token_symbol', token_mint[:16])}\n"
                f"Amount: {tokens_to_sell:,} tokens"
            )
            
            result = await jupiter.sell_token(
                token_mint=token_mint,
                amount_tokens=tokens_to_sell,
                keypair=wallet_manager.keypair,
                slippage_bps=DEFAULT_SLIPPAGE_BPS
            )
            
            if result.success:
                # Закрываем позицию
                await db.close_my_position(
                    position_id=position["id"],
                    exit_price=result.out_amount / tokens_to_sell if tokens_to_sell > 0 else 0,
                    sell_amount_sol=result.out_amount / 1e9,
                    tx_signature=result.signature
                )
                
                pnl_sol = (result.out_amount / 1e9) - position["buy_amount_sol"]
                pnl_percent = (pnl_sol / position["buy_amount_sol"]) * 100 if position["buy_amount_sol"] > 0 else 0
                
                await self._send_alert(
                    f"✅ SELL successful!\n"
                    f"Received: {result.out_amount / 1e9:.4f} SOL\n"
                    f"PnL: {pnl_sol:+.4f} SOL ({pnl_percent:+.1f}%)\n"
                    f"TX: {result.signature[:16]}..."
                )
                
                if self._on_trade_callback:
                    await self._on_trade_callback({
                        "type": "sell",
                        "token": token_mint,
                        "pnl_sol": pnl_sol,
                        "pnl_percent": pnl_percent,
                        "signature": result.signature
                    })
            else:
                await self._send_alert(
                    f"❌ SELL failed!\n"
                    f"Error: {result.error}"
                )
                
        except Exception as e:
            logger.error(f"[TRADER] Execute sell error: {e}")
            await self._send_alert(f"❌ Sell error: {e}")
    
    async def _send_alert(self, message: str):
        """Отправить алерт"""
        logger.info(f"[ALERT] {message}")
        if self._on_alert_callback:
            await self._on_alert_callback(message)
    
    async def manual_buy(self, token_mint: str, amount_sol: float) -> SwapResult:
        """Ручная покупка"""
        return await jupiter.buy_token(
            token_mint=token_mint,
            amount_sol=amount_sol,
            keypair=wallet_manager.keypair
        )
    
    async def manual_sell(self, token_mint: str, amount_tokens: int) -> SwapResult:
        """Ручная продажа"""
        return await jupiter.sell_token(
            token_mint=token_mint,
            amount_tokens=amount_tokens,
            keypair=wallet_manager.keypair
        )
    
    async def close_all_positions(self):
        """Закрыть все позиции"""
        positions = await db.get_my_open_positions()
        
        for pos in positions:
            await self._execute_sell(pos)
            await asyncio.sleep(1)


# Глобальный экземпляр
copy_trader = CopyTrader()
