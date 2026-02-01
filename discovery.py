"""
SOL SOLUTIONS - Wallet Discovery
Автоматический поиск топовых кошельков
"""
import asyncio
import aiohttp
import logging
from datetime import datetime, timedelta
from typing import List, Dict, Optional
from dataclasses import dataclass

from config import HELIUS_API_KEY
from database import db
from collector import collector
from ai.scorer import wallet_scorer

logger = logging.getLogger(__name__)


@dataclass
class DiscoveredWallet:
    """Найденный кошелёк"""
    address: str
    source: str  # где нашли
    reason: str  # почему интересен
    preliminary_score: float = 0


class WalletDiscovery:
    """Автоматический поиск топовых кошельков"""
    
    def __init__(self):
        self._session: Optional[aiohttp.ClientSession] = None
        self._running = False
    
    async def init(self):
        """Инициализация"""
        self._session = aiohttp.ClientSession()
        logger.info("[DISCOVERY] Initialized")
    
    async def close(self):
        """Закрыть"""
        self._running = False
        if self._session:
            await self._session.close()
    
    async def discover_from_successful_tokens(self, min_gain: float = 500) -> List[DiscoveredWallet]:
        """
        Найти кошельки которые были в успешных токенах рано
        Ищем токены которые сделали 5x+ и берём первых покупателей
        """
        discovered = []
        
        try:
            # Получаем топ токены за последние 24 часа через Birdeye/DexScreener
            # Используем DexScreener API (бесплатный)
            url = "https://api.dexscreener.com/latest/dex/tokens/solana"
            
            async with self._session.get(
                "https://api.dexscreener.com/token-boosts/top/v1",
                timeout=aiohttp.ClientTimeout(total=10)
            ) as resp:
                if resp.status == 200:
                    data = await resp.json()
                    
                    # Берём топ токены
                    for token in data[:20]:
                        if token.get("chainId") != "solana":
                            continue
                        
                        token_address = token.get("tokenAddress", "")
                        if not token_address:
                            continue
                        
                        # Получаем ранних покупателей через Helius
                        early_buyers = await self._get_early_buyers(token_address)
                        
                        for buyer in early_buyers[:10]:
                            discovered.append(DiscoveredWallet(
                                address=buyer,
                                source="early_buyer",
                                reason=f"Early buyer of {token_address[:8]}..."
                            ))
                        
                        await asyncio.sleep(0.5)  # Rate limiting
                        
        except Exception as e:
            logger.error(f"[DISCOVERY] Error discovering from tokens: {e}")
        
        return discovered
    
    async def _get_early_buyers(self, token_mint: str, limit: int = 20) -> List[str]:
        """Получить ранних покупателей токена"""
        buyers = []
        
        try:
            # Используем Helius для получения истории токена
            url = f"https://api.helius.xyz/v0/addresses/{token_mint}/transactions"
            params = {
                "api-key": HELIUS_API_KEY,
                "limit": 100,
                "type": "SWAP"
            }
            
            async with self._session.get(url, params=params) as resp:
                if resp.status == 200:
                    txs = await resp.json()
                    
                    seen = set()
                    for tx in txs:
                        fee_payer = tx.get("feePayer", "")
                        if fee_payer and fee_payer not in seen:
                            # Проверяем что это покупка (SOL → Token)
                            token_transfers = tx.get("tokenTransfers", [])
                            for transfer in token_transfers:
                                if transfer.get("toUserAccount") == fee_payer:
                                    if transfer.get("mint") == token_mint:
                                        buyers.append(fee_payer)
                                        seen.add(fee_payer)
                                        break
                        
                        if len(buyers) >= limit:
                            break
                            
        except Exception as e:
            logger.debug(f"[DISCOVERY] Error getting early buyers: {e}")
        
        return buyers
    
    async def discover_from_gmgn(self) -> List[DiscoveredWallet]:
        """
        Парсим топ трейдеров с GMGN.ai
        """
        discovered = []
        
        try:
            # GMGN API endpoints
            urls = [
                "https://gmgn.ai/defi/quotation/v1/rank/sol/wallets?orderby=pnl_7d&direction=desc",
                "https://gmgn.ai/defi/quotation/v1/rank/sol/wallets?orderby=winrate&direction=desc",
            ]
            
            for url in urls:
                try:
                    async with self._session.get(
                        url,
                        headers={"User-Agent": "Mozilla/5.0"},
                        timeout=aiohttp.ClientTimeout(total=15)
                    ) as resp:
                        if resp.status == 200:
                            data = await resp.json()
                            
                            wallets = data.get("data", {}).get("wallets", [])
                            for w in wallets[:30]:
                                address = w.get("address", "")
                                if address:
                                    pnl = w.get("pnl_7d", 0)
                                    winrate = w.get("winrate", 0)
                                    discovered.append(DiscoveredWallet(
                                        address=address,
                                        source="gmgn",
                                        reason=f"GMGN top: PnL={pnl:.1f} SOL, WR={winrate:.0f}%",
                                        preliminary_score=winrate
                                    ))
                except Exception as e:
                    logger.debug(f"[DISCOVERY] GMGN request error: {e}")
                
                await asyncio.sleep(1)
                
        except Exception as e:
            logger.error(f"[DISCOVERY] Error discovering from GMGN: {e}")
        
        return discovered
    
    async def discover_from_trending(self) -> List[DiscoveredWallet]:
        """
        Найти кошельки которые торгуют трендовые токены
        """
        discovered = []
        
        try:
            # Получаем трендовые токены с DexScreener
            async with self._session.get(
                "https://api.dexscreener.com/latest/dex/search?q=sol",
                timeout=aiohttp.ClientTimeout(total=10)
            ) as resp:
                if resp.status == 200:
                    data = await resp.json()
                    pairs = data.get("pairs", [])[:10]
                    
                    for pair in pairs:
                        if pair.get("chainId") != "solana":
                            continue
                        
                        token_address = pair.get("baseToken", {}).get("address", "")
                        if not token_address:
                            continue
                        
                        # Получаем топ холдеров/трейдеров
                        traders = await self._get_recent_traders(token_address)
                        
                        for trader in traders[:5]:
                            discovered.append(DiscoveredWallet(
                                address=trader,
                                source="trending",
                                reason=f"Active in trending token {token_address[:8]}..."
                            ))
                        
                        await asyncio.sleep(0.3)
                        
        except Exception as e:
            logger.error(f"[DISCOVERY] Error discovering from trending: {e}")
        
        return discovered
    
    async def _get_recent_traders(self, token_mint: str) -> List[str]:
        """Получить недавних трейдеров токена"""
        traders = []
        
        try:
            url = f"https://api.helius.xyz/v0/addresses/{token_mint}/transactions"
            params = {
                "api-key": HELIUS_API_KEY,
                "limit": 50,
                "type": "SWAP"
            }
            
            async with self._session.get(url, params=params) as resp:
                if resp.status == 200:
                    txs = await resp.json()
                    
                    seen = set()
                    for tx in txs:
                        fee_payer = tx.get("feePayer", "")
                        if fee_payer and fee_payer not in seen:
                            traders.append(fee_payer)
                            seen.add(fee_payer)
                            
        except Exception as e:
            logger.debug(f"[DISCOVERY] Error getting traders: {e}")
        
        return traders
    
    async def run_full_discovery(self, on_progress=None) -> List[Dict]:
        """
        Запустить полный процесс поиска кошельков
        """
        all_discovered: Dict[str, DiscoveredWallet] = {}
        
        if on_progress:
            await on_progress("🔍 Starting wallet discovery...")
        
        # 1. GMGN топы
        if on_progress:
            await on_progress("📊 Fetching GMGN leaderboards...")
        
        gmgn_wallets = await self.discover_from_gmgn()
        for w in gmgn_wallets:
            if w.address not in all_discovered:
                all_discovered[w.address] = w
        
        if on_progress:
            await on_progress(f"Found {len(gmgn_wallets)} wallets from GMGN")
        
        # 2. Trending tokens
        if on_progress:
            await on_progress("📈 Analyzing trending tokens...")
        
        trending_wallets = await self.discover_from_trending()
        for w in trending_wallets:
            if w.address not in all_discovered:
                all_discovered[w.address] = w
        
        if on_progress:
            await on_progress(f"Found {len(trending_wallets)} wallets from trending")
        
        # 3. Успешные токены
        if on_progress:
            await on_progress("🚀 Finding early buyers of successful tokens...")
        
        early_wallets = await self.discover_from_successful_tokens()
        for w in early_wallets:
            if w.address not in all_discovered:
                all_discovered[w.address] = w
        
        if on_progress:
            await on_progress(f"Found {len(early_wallets)} early buyers")
        
        # 4. Анализируем каждый найденный кошелёк
        if on_progress:
            await on_progress(f"\n🔬 Analyzing {len(all_discovered)} unique wallets...")
        
        results = []
        analyzed = 0
        
        for address, wallet in all_discovered.items():
            try:
                # Анализируем историю
                stats = await collector.process_wallet_history(address)
                
                # Скорим
                score = wallet_scorer.calculate_score_simple(stats)
                
                # Обновляем в базе
                db_wallet = await db.get_wallet(address)
                if db_wallet:
                    db_wallet.smart_score = score
                    await db.update_wallet(db_wallet)
                
                results.append({
                    "address": address,
                    "source": wallet.source,
                    "reason": wallet.reason,
                    "smart_score": score,
                    "winrate": stats.get("winrate", 0),
                    "total_pnl": stats.get("total_pnl", 0),
                    "trades_count": stats.get("total_trades", 0)
                })
                
                analyzed += 1
                
                if on_progress and analyzed % 10 == 0:
                    await on_progress(f"Analyzed {analyzed}/{len(all_discovered)}...")
                
                await asyncio.sleep(0.3)  # Rate limiting
                
            except Exception as e:
                logger.debug(f"[DISCOVERY] Error analyzing {address[:8]}: {e}")
        
        # Сортируем по скору
        results.sort(key=lambda x: x["smart_score"], reverse=True)
        
        if on_progress:
            await on_progress(f"\n✅ Discovery complete! Found {len(results)} wallets")
        
        return results
    
    async def get_recommendations(self, limit: int = 10) -> List[Dict]:
        """Получить рекомендации кого отслеживать"""
        top_wallets = await db.get_top_wallets(limit=limit * 2)
        
        recommendations = []
        for w in top_wallets:
            if w.is_tracking:
                continue  # Уже отслеживаем
            if w.is_banned:
                continue
            if w.smart_score < 50:
                continue
            
            tier = wallet_scorer.get_tier(w.smart_score)
            
            recommendations.append({
                "address": w.address,
                "smart_score": w.smart_score,
                "tier": tier,
                "winrate": w.winrate,
                "total_pnl": w.total_pnl,
                "trades_count": w.trades_count
            })
            
            if len(recommendations) >= limit:
                break
        
        return recommendations


# Глобальный экземпляр
discovery = WalletDiscovery()
