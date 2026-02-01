"""
SOL SOLUTIONS - Jupiter Integration
Свопы через Jupiter Aggregator
"""
import aiohttp
import base64
import logging
from typing import Optional, Dict, Any
from dataclasses import dataclass

from solders.keypair import Keypair
from solders.transaction import VersionedTransaction
from solana.rpc.async_api import AsyncClient

from config import (
    JUPITER_QUOTE_URL, JUPITER_SWAP_URL, 
    HELIUS_RPC_URL, SOL_MINT, DEFAULT_SLIPPAGE_BPS
)

logger = logging.getLogger(__name__)


@dataclass
class SwapQuote:
    """Котировка для свопа"""
    input_mint: str
    output_mint: str
    in_amount: int
    out_amount: int
    price_impact_pct: float
    slippage_bps: int
    route_plan: list
    raw_quote: dict


@dataclass
class SwapResult:
    """Результат свопа"""
    success: bool
    signature: str = ""
    error: str = ""
    in_amount: float = 0
    out_amount: float = 0


class JupiterClient:
    """Клиент для Jupiter API"""
    
    def __init__(self):
        self._session: Optional[aiohttp.ClientSession] = None
        self._rpc: Optional[AsyncClient] = None
    
    async def init(self):
        """Инициализация"""
        self._session = aiohttp.ClientSession()
        self._rpc = AsyncClient(HELIUS_RPC_URL)
        logger.info("[JUPITER] Initialized")
    
    async def close(self):
        """Закрыть соединения"""
        if self._session:
            await self._session.close()
        if self._rpc:
            await self._rpc.close()
    
    async def get_quote(
        self,
        input_mint: str,
        output_mint: str,
        amount: int,
        slippage_bps: int = DEFAULT_SLIPPAGE_BPS
    ) -> Optional[SwapQuote]:
        """Получить котировку для свопа"""
        try:
            params = {
                "inputMint": input_mint,
                "outputMint": output_mint,
                "amount": amount,
                "slippageBps": slippage_bps,
                "onlyDirectRoutes": False,
                "asLegacyTransaction": False
            }
            
            async with self._session.get(JUPITER_QUOTE_URL, params=params) as resp:
                if resp.status == 200:
                    data = await resp.json()
                    
                    return SwapQuote(
                        input_mint=data["inputMint"],
                        output_mint=data["outputMint"],
                        in_amount=int(data["inAmount"]),
                        out_amount=int(data["outAmount"]),
                        price_impact_pct=float(data.get("priceImpactPct", 0)),
                        slippage_bps=slippage_bps,
                        route_plan=data.get("routePlan", []),
                        raw_quote=data
                    )
                else:
                    error = await resp.text()
                    logger.error(f"[JUPITER] Quote error: {error}")
        except Exception as e:
            logger.error(f"[JUPITER] Quote exception: {e}")
        
        return None
    
    async def execute_swap(
        self,
        quote: SwapQuote,
        keypair: Keypair,
        priority_fee_lamports: int = 10000
    ) -> SwapResult:
        """Выполнить своп"""
        try:
            # Получаем транзакцию
            swap_data = {
                "quoteResponse": quote.raw_quote,
                "userPublicKey": str(keypair.pubkey()),
                "wrapAndUnwrapSol": True,
                "dynamicComputeUnitLimit": True,
                "prioritizationFeeLamports": priority_fee_lamports
            }
            
            async with self._session.post(JUPITER_SWAP_URL, json=swap_data) as resp:
                if resp.status != 200:
                    error = await resp.text()
                    return SwapResult(success=False, error=f"Swap API error: {error}")
                
                data = await resp.json()
                swap_tx_base64 = data.get("swapTransaction")
                
                if not swap_tx_base64:
                    return SwapResult(success=False, error="No swap transaction returned")
            
            # Десериализуем транзакцию
            swap_tx_bytes = base64.b64decode(swap_tx_base64)
            tx = VersionedTransaction.from_bytes(swap_tx_bytes)
            
            # Подписываем
            tx.sign([keypair])
            
            # Отправляем
            result = await self._rpc.send_transaction(
                tx,
                opts={
                    "skip_preflight": True,
                    "max_retries": 3
                }
            )
            
            if result.value:
                signature = str(result.value)
                logger.info(f"[JUPITER] Swap sent: {signature}")
                
                # Ждём подтверждения
                confirmed = await self._wait_for_confirmation(signature)
                
                if confirmed:
                    return SwapResult(
                        success=True,
                        signature=signature,
                        in_amount=quote.in_amount / 1e9,  # lamports to SOL
                        out_amount=quote.out_amount
                    )
                else:
                    return SwapResult(success=False, error="Transaction not confirmed")
            else:
                return SwapResult(success=False, error="Failed to send transaction")
                
        except Exception as e:
            logger.error(f"[JUPITER] Swap exception: {e}")
            return SwapResult(success=False, error=str(e))
    
    async def _wait_for_confirmation(self, signature: str, timeout: int = 60) -> bool:
        """Ждать подтверждения транзакции"""
        import asyncio
        from solders.signature import Signature
        
        sig = Signature.from_string(signature)
        
        for _ in range(timeout // 2):
            try:
                resp = await self._rpc.get_signature_statuses([sig])
                if resp.value and resp.value[0]:
                    status = resp.value[0]
                    if status.confirmation_status:
                        if str(status.confirmation_status) in ["confirmed", "finalized"]:
                            return True
                    if status.err:
                        logger.error(f"[JUPITER] Transaction error: {status.err}")
                        return False
            except Exception as e:
                logger.warning(f"[JUPITER] Status check error: {e}")
            
            await asyncio.sleep(2)
        
        return False
    
    async def buy_token(
        self,
        token_mint: str,
        amount_sol: float,
        keypair: Keypair,
        slippage_bps: int = DEFAULT_SLIPPAGE_BPS
    ) -> SwapResult:
        """Купить токен за SOL"""
        amount_lamports = int(amount_sol * 1e9)
        
        quote = await self.get_quote(
            input_mint=SOL_MINT,
            output_mint=token_mint,
            amount=amount_lamports,
            slippage_bps=slippage_bps
        )
        
        if not quote:
            return SwapResult(success=False, error="Failed to get quote")
        
        logger.info(f"[JUPITER] Buying {token_mint} for {amount_sol} SOL")
        return await self.execute_swap(quote, keypair)
    
    async def sell_token(
        self,
        token_mint: str,
        amount_tokens: int,
        keypair: Keypair,
        slippage_bps: int = DEFAULT_SLIPPAGE_BPS
    ) -> SwapResult:
        """Продать токен за SOL"""
        quote = await self.get_quote(
            input_mint=token_mint,
            output_mint=SOL_MINT,
            amount=amount_tokens,
            slippage_bps=slippage_bps
        )
        
        if not quote:
            return SwapResult(success=False, error="Failed to get quote")
        
        logger.info(f"[JUPITER] Selling {amount_tokens} of {token_mint}")
        return await self.execute_swap(quote, keypair)
    
    async def get_token_price(self, token_mint: str) -> Optional[float]:
        """Получить цену токена в SOL"""
        try:
            # Запрашиваем котировку на 1 SOL
            quote = await self.get_quote(
                input_mint=SOL_MINT,
                output_mint=token_mint,
                amount=int(1e9),  # 1 SOL
                slippage_bps=100
            )
            
            if quote:
                # Цена = сколько SOL за 1 токен
                tokens_per_sol = quote.out_amount
                if tokens_per_sol > 0:
                    return 1.0 / tokens_per_sol
        except Exception as e:
            logger.error(f"[JUPITER] Price error: {e}")
        
        return None


# Глобальный экземпляр
jupiter = JupiterClient()
