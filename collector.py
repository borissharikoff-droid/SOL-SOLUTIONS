"""
SOL SOLUTIONS - Data Collector
Сбор транзакций через Helius API
"""
import asyncio
import aiohttp
import logging
from datetime import datetime
from typing import Optional, List, Dict, Callable, Any
from dataclasses import dataclass

from config import HELIUS_API_KEY, HELIUS_RPC_URL, SOL_MINT
from database import db, Trade, Wallet

logger = logging.getLogger(__name__)

# Known DEX program IDs
JUPITER_V6 = "JUP6LkbZbjS1jKKwapdHNy74zcZ3tLUZoi5QNyVTaV4"
RAYDIUM_AMM = "675kPX9MHTjS2zt1qfr1NYHuzeLXfQM9H24wFSUt1Mp8"
ORCA_WHIRLPOOL = "whirLbMiicVdio4qvUfM5KAg6Ct8VwpYzGff3uctyCc"


@dataclass
class ParsedSwap:
    """Распарсенный своп"""
    wallet: str
    signature: str
    timestamp: datetime
    
    # Входящий токен
    token_in_mint: str
    token_in_amount: float
    
    # Исходящий токен
    token_out_mint: str
    token_out_amount: float
    
    # Метаданные
    dex: str = "unknown"
    is_buy: bool = False  # True если покупка (SOL → Token)
    token_mint: str = ""  # Мемкоин (не SOL)
    token_symbol: str = ""


class DataCollector:
    """Сборщик данных транзакций"""
    
    def __init__(self):
        self._session: Optional[aiohttp.ClientSession] = None
        self._on_new_swap: Optional[Callable] = None
        self._running = False
    
    async def init(self):
        """Инициализация"""
        self._session = aiohttp.ClientSession()
        logger.info("[COLLECTOR] Initialized")
    
    async def close(self):
        """Закрыть"""
        self._running = False
        if self._session:
            await self._session.close()
    
    def on_swap(self, callback: Callable):
        """Установить callback для новых свопов"""
        self._on_new_swap = callback
    
    async def get_wallet_transactions(
        self, 
        address: str, 
        limit: int = 100,
        before: str = None
    ) -> List[Dict]:
        """Получить транзакции кошелька через Helius"""
        try:
            url = f"https://api.helius.xyz/v0/addresses/{address}/transactions"
            params = {
                "api-key": HELIUS_API_KEY,
                "limit": limit
            }
            if before:
                params["before"] = before
            
            async with self._session.get(url, params=params) as resp:
                if resp.status == 200:
                    return await resp.json()
                else:
                    error = await resp.text()
                    logger.error(f"[COLLECTOR] Helius error: {error}")
        except Exception as e:
            logger.error(f"[COLLECTOR] Error fetching transactions: {e}")
        
        return []
    
    async def parse_swap(self, tx: Dict) -> Optional[ParsedSwap]:
        """Распарсить транзакцию как своп"""
        try:
            # Проверяем что это своп
            tx_type = tx.get("type", "")
            if tx_type != "SWAP":
                return None
            
            source = tx.get("source", "")
            fee_payer = tx.get("feePayer", "")
            timestamp = datetime.fromtimestamp(tx.get("timestamp", 0))
            signature = tx.get("signature", "")
            
            # Парсим token transfers
            token_transfers = tx.get("tokenTransfers", [])
            if len(token_transfers) < 2:
                return None
            
            # Находим входящий и исходящий токены
            # Входящий = fromUserAccount == feePayer
            # Исходящий = toUserAccount == feePayer
            token_in = None
            token_out = None
            
            for transfer in token_transfers:
                if transfer.get("fromUserAccount") == fee_payer:
                    token_in = transfer
                elif transfer.get("toUserAccount") == fee_payer:
                    token_out = transfer
            
            if not token_in or not token_out:
                return None
            
            token_in_mint = token_in.get("mint", "")
            token_in_amount = token_in.get("tokenAmount", 0)
            token_out_mint = token_out.get("mint", "")
            token_out_amount = token_out.get("tokenAmount", 0)
            
            # Определяем направление (buy/sell)
            is_buy = token_in_mint == SOL_MINT
            token_mint = token_out_mint if is_buy else token_in_mint
            
            return ParsedSwap(
                wallet=fee_payer,
                signature=signature,
                timestamp=timestamp,
                token_in_mint=token_in_mint,
                token_in_amount=token_in_amount,
                token_out_mint=token_out_mint,
                token_out_amount=token_out_amount,
                dex=source,
                is_buy=is_buy,
                token_mint=token_mint
            )
            
        except Exception as e:
            logger.debug(f"[COLLECTOR] Parse error: {e}")
        
        return None
    
    async def analyze_wallet(self, address: str) -> Dict:
        """Проанализировать кошелёк - собрать все сделки"""
        logger.info(f"[COLLECTOR] Analyzing wallet {address[:8]}...")
        
        # Получаем все транзакции
        all_txs = []
        before = None
        
        while True:
            txs = await self.get_wallet_transactions(address, limit=100, before=before)
            if not txs:
                break
            
            all_txs.extend(txs)
            
            # Ограничиваем глубину анализа
            if len(all_txs) >= 500:
                break
            
            before = txs[-1].get("signature")
            await asyncio.sleep(0.1)  # Rate limiting
        
        # Парсим свопы
        swaps: List[ParsedSwap] = []
        for tx in all_txs:
            swap = await self.parse_swap(tx)
            if swap:
                swaps.append(swap)
        
        logger.info(f"[COLLECTOR] Found {len(swaps)} swaps for {address[:8]}")
        
        # Группируем по токенам и считаем PnL
        trades_by_token: Dict[str, List[ParsedSwap]] = {}
        for swap in swaps:
            if swap.token_mint not in trades_by_token:
                trades_by_token[swap.token_mint] = []
            trades_by_token[swap.token_mint].append(swap)
        
        # Анализ результатов
        total_pnl = 0.0
        total_trades = 0
        winning_trades = 0
        
        for token_mint, token_swaps in trades_by_token.items():
            # Сортируем по времени
            token_swaps.sort(key=lambda x: x.timestamp)
            
            # Считаем PnL для этого токена
            total_bought_sol = 0.0
            total_sold_sol = 0.0
            
            for swap in token_swaps:
                if swap.is_buy:
                    total_bought_sol += swap.token_in_amount
                else:
                    total_sold_sol += swap.token_out_amount
            
            # Если была продажа - считаем завершённую сделку
            if total_sold_sol > 0 and total_bought_sol > 0:
                pnl = total_sold_sol - total_bought_sol
                total_pnl += pnl
                total_trades += 1
                if pnl > 0:
                    winning_trades += 1
        
        winrate = (winning_trades / total_trades * 100) if total_trades > 0 else 0
        
        return {
            "address": address,
            "total_swaps": len(swaps),
            "total_trades": total_trades,
            "winning_trades": winning_trades,
            "winrate": winrate,
            "total_pnl": total_pnl,
            "tokens_traded": list(trades_by_token.keys())
        }
    
    async def process_wallet_history(self, address: str):
        """Обработать историю кошелька и сохранить в БД"""
        # Добавляем кошелёк если его нет
        wallet = await db.add_wallet(address)
        
        # Анализируем
        stats = await self.analyze_wallet(address)
        
        # Обновляем статистику
        wallet.total_pnl = stats["total_pnl"]
        wallet.winrate = stats["winrate"]
        wallet.trades_count = stats["total_trades"]
        wallet.winning_trades = stats["winning_trades"]
        wallet.last_trade = datetime.utcnow().isoformat()
        
        await db.update_wallet(wallet)
        
        logger.info(f"[COLLECTOR] Wallet {address[:8]}: PnL={stats['total_pnl']:.2f} SOL, WR={stats['winrate']:.1f}%")
        
        return stats
    
    async def start_monitoring(self, wallets: List[str], interval: int = 30):
        """Начать мониторинг кошельков"""
        self._running = True
        last_signatures: Dict[str, str] = {}
        
        logger.info(f"[COLLECTOR] Starting monitoring {len(wallets)} wallets")
        
        while self._running:
            for address in wallets:
                try:
                    txs = await self.get_wallet_transactions(address, limit=10)
                    
                    if not txs:
                        continue
                    
                    latest_sig = txs[0].get("signature", "")
                    
                    # Проверяем новые транзакции
                    if address in last_signatures:
                        for tx in txs:
                            sig = tx.get("signature", "")
                            if sig == last_signatures[address]:
                                break
                            
                            swap = await self.parse_swap(tx)
                            if swap and self._on_new_swap:
                                await self._on_new_swap(swap)
                    
                    last_signatures[address] = latest_sig
                    
                except Exception as e:
                    logger.error(f"[COLLECTOR] Monitoring error: {e}")
                
                await asyncio.sleep(1)  # Rate limiting между кошельками
            
            await asyncio.sleep(interval)
    
    async def get_token_info(self, mint: str) -> Dict:
        """Получить информацию о токене через Helius DAS API"""
        try:
            url = f"https://api.helius.xyz/v0/token-metadata"
            params = {"api-key": HELIUS_API_KEY}
            data = {"mintAccounts": [mint]}
            
            async with self._session.post(url, params=params, json=data) as resp:
                if resp.status == 200:
                    result = await resp.json()
                    if result:
                        return result[0]
        except Exception as e:
            logger.error(f"[COLLECTOR] Token info error: {e}")
        
        return {}


# Глобальный экземпляр
collector = DataCollector()
